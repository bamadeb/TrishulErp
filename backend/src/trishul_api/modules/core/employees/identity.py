"""Aadhaar and PAN validation, encryption and masking for employee profiles.

Full values are encrypted with AES-256-GCM. The key comes from Secrets Manager
(TRISHUL_IDENTITY_DATA_KEY_SECRET_ID) or, for local development, TRISHUL_IDENTITY_DATA_KEY.
Duplicate checks use an HMAC of the normalized value, because ciphertext is not stable.
"""

from __future__ import annotations

import base64
import binascii
import hashlib
import hmac
import os
import re

from cryptography.hazmat.primitives.ciphers.aead import AESGCM

from trishul_api.common.errors import ApiError
from trishul_api.config import Settings
from trishul_api.secrets import SecretError, SecretProvider

_PAN = re.compile(r"^[A-Z]{5}[0-9]{4}[A-Z]$")
_NONCE = 12
_VERSION = b"\x01"
_AADHAAR_PURPOSE = b"employee-aadhaar"
_PAN_PURPOSE = b"employee-pan"

# Verhoeff tables used by UIDAI for the Aadhaar check digit.
_D = (
    (0, 1, 2, 3, 4, 5, 6, 7, 8, 9),
    (1, 2, 3, 4, 0, 6, 7, 8, 9, 5),
    (2, 3, 4, 0, 1, 7, 8, 9, 5, 6),
    (3, 4, 0, 1, 2, 8, 9, 5, 6, 7),
    (4, 0, 1, 2, 3, 9, 5, 6, 7, 8),
    (5, 9, 8, 7, 6, 0, 4, 3, 2, 1),
    (6, 5, 9, 8, 7, 1, 0, 4, 3, 2),
    (7, 6, 5, 9, 8, 2, 1, 0, 4, 3),
    (8, 7, 6, 5, 9, 3, 2, 1, 0, 4),
    (9, 8, 7, 6, 5, 4, 3, 2, 1, 0),
)
_P = (
    (0, 1, 2, 3, 4, 5, 6, 7, 8, 9),
    (1, 5, 7, 6, 2, 8, 3, 0, 9, 4),
    (5, 8, 0, 3, 7, 9, 6, 1, 4, 2),
    (8, 9, 1, 6, 0, 4, 3, 5, 2, 7),
    (9, 4, 5, 3, 1, 2, 6, 8, 7, 0),
    (4, 2, 8, 6, 5, 7, 3, 9, 0, 1),
    (2, 7, 9, 3, 8, 0, 6, 4, 1, 5),
    (7, 0, 4, 6, 9, 1, 3, 2, 5, 8),
)

_key: bytes | None = None


class IdentityKeyMissing(ApiError):
    status = 503
    title = "Identity encryption is not configured"


def configure_identity(settings: Settings, secrets: SecretProvider | None) -> None:
    """Load the identity key once at startup. Missing key leaves encryption unavailable."""
    global _key
    _key = _load_key(settings, secrets)


def _load_key(settings: Settings, secrets: SecretProvider | None) -> bytes | None:
    raw: str | None = None
    if settings.identity_data_key_secret_id:
        if secrets is None:
            return None
        try:
            raw = secrets.get_string(settings.identity_data_key_secret_id)
        except SecretError:
            return None
    elif settings.identity_data_key is not None:
        raw = settings.identity_data_key.get_secret_value()
    if not raw:
        return None
    try:
        key = base64.b64decode(raw.strip(), validate=True)
    except (binascii.Error, ValueError):
        return None
    return key if len(key) == 32 else None


def _require_key() -> bytes:
    if _key is None:
        raise IdentityKeyMissing("Aadhaar and PAN cannot be stored until the identity encryption key is configured.")
    return _key


def _verhoeff_ok(digits: str) -> bool:
    checksum = 0
    for index, char in enumerate(reversed(digits)):
        checksum = _D[checksum][_P[index % 8][int(char)]]
    return checksum == 0


def normalize_aadhaar(value: str) -> str:
    """Accept exactly 12 digits. Checksum verification is separate from this format check."""
    digits = re.sub(r"\D", "", value or "")
    if not re.fullmatch(r"[0-9]{12}", digits):
        raise ApiError(
            "Enter a valid 12-digit Aadhaar number.",
            errors={"aadhaarNumber": ["Enter a valid 12-digit Aadhaar number."]},
        )
    return digits


def normalize_pan(value: str) -> str:
    pan = (value or "").strip().upper()
    if not _PAN.fullmatch(pan):
        raise ApiError(
            "Enter a valid 10-character PAN.",
            errors={"panNumber": ["Enter a valid 10-character PAN (for example ABCDE1234F)."]},
        )
    return pan


def mask_aadhaar(digits: str | None) -> str | None:
    if not digits or len(digits) < 4:
        return None
    return f"XXXX-XXXX-{digits[-4:]}"


def mask_pan(pan: str | None) -> str | None:
    if not pan or len(pan) != 10:
        return None
    return f"{pan[:3]}XX{pan[5:]}"


def identity_hash(value: str) -> str:
    return hmac.new(_require_key(), value.encode("ascii"), hashlib.sha256).hexdigest()


def seal(value: str, purpose: bytes) -> str:
    nonce = os.urandom(_NONCE)
    sealed = _VERSION + nonce + AESGCM(_require_key()).encrypt(nonce, value.encode("ascii"), purpose)
    return base64.b64encode(sealed).decode("ascii")


def open_sealed(stored: str | None, purpose: bytes) -> str | None:
    if not stored:
        return None
    # Legacy plaintext PAN written before encryption.
    if purpose == _PAN_PURPOSE and _PAN.fullmatch(stored.strip().upper()):
        return stored.strip().upper()
    if purpose == _AADHAAR_PURPOSE and stored.isdigit() and len(stored) == 12:
        return stored
    try:
        raw = base64.b64decode(stored, validate=True)
        if not raw.startswith(_VERSION) or len(raw) <= 1 + _NONCE:
            return None
        nonce = raw[1 : 1 + _NONCE]
        return AESGCM(_require_key()).decrypt(nonce, raw[1 + _NONCE :], purpose).decode("ascii")
    except Exception:
        return None


def seal_aadhaar(digits: str) -> str:
    return seal(digits, _AADHAAR_PURPOSE)


def seal_pan(pan: str) -> str:
    return seal(pan, _PAN_PURPOSE)


def reveal_aadhaar(stored: str | None) -> str | None:
    return open_sealed(stored, _AADHAAR_PURPOSE)


def reveal_pan(stored: str | None) -> str | None:
    return open_sealed(stored, _PAN_PURPOSE)
