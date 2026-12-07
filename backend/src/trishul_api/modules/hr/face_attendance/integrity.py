"""Google Play Integrity: is the punch coming from our real app, on a real, unmodified phone?

The phone asks Google for an integrity token at the start of the face check, with the punch's one-time code
inside it (as ``integrity_nonce``: Play wants padded URL-safe base64), and sends the token with the punch.
The server sends the token to Google to decode (playintegrity.googleapis.com, signed in as a Google Cloud
service account) and reads the verdict:

  * requestDetails   our package name, our nonce (the token belongs to this punch), and not stale;
  * deviceIntegrity  MEETS_DEVICE_INTEGRITY: a genuine Android device with Google Play services, not an
                     emulator or a rooted / modified phone (how a video is fed in as the "camera");
  * appIntegrity     PLAY_RECOGNIZED: the APK is the one on Google Play. Only checked when
                     ``require_play_app`` is set: while the app is installed from an APK, it is not.

A failed check sends the punch to HR review; Google being unreachable does not hold a punch up.
Switched off until settings name the package and the service-account secret.
"""

from __future__ import annotations

import base64
import hashlib
import json
import logging
import threading
import time
from collections.abc import Mapping
from dataclasses import dataclass
from pathlib import Path
from typing import Any, Protocol

import httpx2 as httpx
import jwt

from trishul_api.config import Settings
from trishul_api.secrets import SecretError, SecretProvider

logger = logging.getLogger(__name__)

SCOPE = "https://www.googleapis.com/auth/playintegrity"
DECODE_URL = "https://playintegrity.googleapis.com/v1/{package}:decodeIntegrityToken"
GOOGLE_TOKEN_URL = "https://oauth2.googleapis.com/token"  # noqa: S105 (a URL, not a password)
# The token is asked for when the camera opens; the punch must arrive within the 2-minute code anyway.
MAX_AGE_MS = 10 * 60 * 1000


@dataclass(frozen=True, slots=True)
class IntegrityResult:
    verdict: str
    """Short text for the punch record (60 characters at most)."""
    problem: str | None = None
    """Why the punch goes to review, or None."""


def integrity_nonce(nonce: str) -> str:
    """The nonce the phone puts in the token: URL-safe base64 of the SHA-256 of the punch's one-time code."""
    return base64.urlsafe_b64encode(hashlib.sha256(nonce.encode("utf-8")).digest()).decode("ascii")


class IntegrityChecker(Protocol):
    def check(self, token: str, nonce: str | None) -> IntegrityResult: ...


def evaluate(
    payload: Mapping[str, Any], package: str, nonce: str | None, now_ms: int, require_play_app: bool
) -> IntegrityResult:
    """The verdict on a decoded token payload (``tokenPayloadExternal``)."""
    request = payload.get("requestDetails") or {}
    device = payload.get("deviceIntegrity") or {}
    app = payload.get("appIntegrity") or {}

    device_labels = device.get("deviceRecognitionVerdict") or []
    device_ok = "MEETS_DEVICE_INTEGRITY" in device_labels
    app_verdict = str(app.get("appRecognitionVerdict") or "UNEVALUATED")
    verdict = f"Device {'OK' if device_ok else 'failed'}; app {app_verdict}"[:60]

    if request.get("requestPackageName") != package:
        return IntegrityResult(verdict, "The app check came from a different app.")
    if nonce is None or request.get("nonce") != integrity_nonce(nonce):
        return IntegrityResult(verdict, "The app check does not belong to this punch.")
    try:
        issued = int(request.get("timestampMillis") or 0)
    except (TypeError, ValueError):
        issued = 0
    if now_ms - issued > MAX_AGE_MS:
        return IntegrityResult(verdict, "The app check is too old.")
    if not device_ok:
        return IntegrityResult(verdict, "The phone failed Google's device check (rooted, emulator or modified phone).")
    if require_play_app and app_verdict != "PLAY_RECOGNIZED":
        return IntegrityResult(verdict, "The app is not the official version from Google Play.")
    return IntegrityResult(verdict)


class PlayIntegrityChecker:
    """Decodes tokens with Google's API, signed in with a service account's key (JSON from Secrets Manager)."""

    def __init__(
        self,
        package: str,
        credentials: Mapping[str, Any],
        require_play_app: bool = False,
        client: httpx.Client | None = None,
    ) -> None:
        self._package = package
        self._email = str(credentials["client_email"])
        self._key = str(credentials["private_key"])
        self._token_url = str(credentials.get("token_uri") or GOOGLE_TOKEN_URL)
        self._require_play_app = require_play_app
        self._client = client or httpx.Client(timeout=8.0)
        self._lock = threading.Lock()
        self._access: tuple[str, float] | None = None

    def check(self, token: str, nonce: str | None) -> IntegrityResult:
        try:
            response = self._client.post(
                DECODE_URL.format(package=self._package),
                json={"integrity_token": token},
                headers={"Authorization": f"Bearer {self._access_token()}"},
            )
        except (httpx.HTTPError, KeyError, ValueError) as error:
            logger.warning("play integrity unavailable: %s", error)
            return IntegrityResult("Not checked (Google unreachable)")
        if response.status_code == 400:
            # Google could not read it: made up, damaged, or for another app.
            return IntegrityResult("Unreadable token", "The app check could not be read.")
        if response.status_code != 200:
            logger.warning("play integrity decode failed: HTTP %s", response.status_code)
            return IntegrityResult(f"Not checked (HTTP {response.status_code})")
        payload = response.json().get("tokenPayloadExternal") or {}
        return evaluate(payload, self._package, nonce, int(time.time() * 1000), self._require_play_app)

    def _access_token(self) -> str:
        with self._lock:
            if self._access is not None and self._access[1] > time.time() + 60:
                return self._access[0]
            now = int(time.time())
            assertion = jwt.encode(
                {"iss": self._email, "scope": SCOPE, "aud": self._token_url, "iat": now, "exp": now + 3600},
                self._key,
                algorithm="RS256",
            )
            response = self._client.post(
                self._token_url,
                data={"grant_type": "urn:ietf:params:oauth:grant-type:jwt-bearer", "assertion": assertion},
            )
            response.raise_for_status()
            body = response.json()
            self._access = (str(body["access_token"]), now + float(body.get("expires_in", 3600)))
            return self._access[0]


_checkers: dict[tuple[str, str], PlayIntegrityChecker] = {}
_checkers_lock = threading.Lock()


def load_checker(settings: Settings, secrets: SecretProvider | None) -> PlayIntegrityChecker | None:
    """The checker for the configured package, kept for the life of the process (it caches Google's sign-in).
    None when Play Integrity is not configured, or its key can't be read (logged; punches are not held up)."""
    package = settings.play_integrity_package
    source = settings.play_integrity_secret_id or settings.play_integrity_credentials_file
    if not package or not source:
        return None
    with _checkers_lock:
        checker = _checkers.get((package, source))
        if checker is not None:
            return checker
        try:
            if settings.play_integrity_secret_id:
                if secrets is None:
                    raise SecretError("Secrets Manager is not available.")
                credentials: Mapping[str, Any] = secrets.get_json(settings.play_integrity_secret_id)
            else:
                credentials = json.loads(Path(source).read_text(encoding="utf-8"))
            checker = PlayIntegrityChecker(package, credentials, settings.play_integrity_require_play_app)
        except (SecretError, OSError, ValueError, KeyError) as error:
            logger.error("play integrity not available: %s", error)
            return None
        _checkers[(package, source)] = checker
        return checker
