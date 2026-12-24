"""Face attendance punches: challenge, online / offline punch, and the accept / review / reject rules."""

import base64
import itertools
import json
import time
from collections.abc import Iterator
from dataclasses import replace
from datetime import timedelta
from pathlib import Path
from typing import Any

import cv2
import httpx2 as httpx
import numpy as np
import pytest
from cryptography.hazmat.primitives import serialization
from cryptography.hazmat.primitives.asymmetric import rsa
from fastapi.testclient import TestClient
from sqlalchemy import Engine, select, update
from sqlalchemy.orm import Session

from trishul_api.auth import get_current_user, get_db
from trishul_api.config import Settings
from trishul_api.db import set_audit_context
from trishul_api.db.models import AttendanceAudit, AttendancePunch, Employee, EmployeeAttendancePolicy
from trishul_api.main import create_app
from trishul_api.modules.hr.face_attendance import steps as steps_module
from trishul_api.modules.hr.face_attendance.engine import FaceAnalysis, hash_distance, perceptual_hash
from trishul_api.modules.hr.face_attendance.integrity import (
    IntegrityResult,
    PlayIntegrityChecker,
    evaluate,
    integrity_nonce,
)
from trishul_api.modules.hr.face_attendance.protect import FaceVault
from trishul_api.modules.hr.face_attendance.punches import Facts, Thresholds, decide, is_near_copy
from trishul_api.modules.hr.face_attendance.router import get_face_engine, get_face_vault, get_integrity_checker
from trishul_api.modules.hr.face_attendance.rules import india_date
from trishul_api.modules.hr.face_attendance.service import utc_now
from trishul_api.modules.hr.face_attendance.steps import (
    check_steps,
    new_steps,
    parse_steps,
    steps_text,
    tilt_ratio,
    turn_ratio,
)

from .conftest import make_user
from .sqlite_db import insert_row, sqlite_engine

TABLES = [
    "core.company",
    "core.branch",
    "core.employee",
    "hr.department",
    "hr.face_model",
    "hr.employee_face",
    "hr.work_location",
    "hr.attendance_policy",
    "hr.employee_attendance_policy",
    "hr.employee_attendance_location",
    "hr.attendance_challenge",
    "hr.attendance_punch",
    "hr.attendance_audit",
]
BASE = "/api/v1/hr/attendance"
EMPLOYEE = 20
KEY = bytes(range(32))
OFFICE = (20.296059, 85.824539)
LIMITS = Thresholds(match=0.363, review=0.30, max_score_gap=0.10, max_gps_accuracy_m=100)


def _vector(seed: int) -> np.ndarray:
    v = np.random.default_rng(seed).normal(size=128).astype(np.float32)
    return v / np.linalg.norm(v)


def _near(target: np.ndarray, score: float) -> np.ndarray:
    """A unit vector whose cosine with ``target`` is ``score``."""
    other = _vector(99)
    other = other - np.dot(other, target) * target
    other /= np.linalg.norm(other)
    result: np.ndarray = (score * target + np.sqrt(1 - score**2) * other).astype(np.float32)
    return result


class FakeEngine:
    def __init__(self) -> None:
        self.vector: np.ndarray | None = _vector(1)
        self.faces = 1
        self.queue: list[FaceAnalysis] = []
        """When set, the next photos get these results, in order."""

    def analyse(self, image: bytes) -> FaceAnalysis:
        if self.queue:
            return self.queue.pop(0)
        vector = self.vector if self.faces == 1 else None
        return FaceAnalysis(self.faces, 0.9, 150, 200.0, 120.0, vector, b"\xff\xd8\xffpunch")


# --- the rules (pure) ---------------------------------------------------------------------


def _facts(**overrides: Any) -> Facts:
    values: dict[str, Any] = {
        "face_count": 1,
        "server_score": 0.8,
        "challenge_result": "Passed",
        "gps_accuracy_m": 15.0,
    }
    return Facts(**(values | overrides))


def test_decide_present_when_everything_passes() -> None:
    assert decide(_facts(), LIMITS) == ("Present", [])


@pytest.mark.parametrize(
    ("overrides", "reason"),
    [
        ({"server_score": 0.2}, "does not match"),
        ({"face_count": 0, "server_score": None}, "No face"),
        ({"face_count": 2, "server_score": None}, "More than one face"),
        ({"is_mock_location": True}, "fake-location"),
        ({"challenge_result": "Failed"}, "check failed"),
        ({"nonce_problem": "The face check took too long."}, "too long"),
    ],
)
def test_decide_rejects(overrides: dict[str, Any], reason: str) -> None:
    status, reasons = decide(_facts(**overrides), LIMITS)
    assert status == "Rejected" and reason in " ".join(reasons)


@pytest.mark.parametrize(
    ("overrides", "reason"),
    [
        ({"server_score": 0.33}, "not certain"),
        ({"device_score": 0.5}, "differ"),
        ({"gps_accuracy_m": 250.0}, "GPS signal was weak"),
        ({"has_location": False}, "No GPS"),
        ({"geofence_required": True, "inside_geofence": False}, "outside the office"),
        ({"challenge_result": "Not done"}, "not completed"),
        ({"offline": True, "offline_auto_accept": False}, "checked by HR"),
        ({"offline": True, "clock_ahead": True}, "clock was ahead"),
        ({"offline": True, "offline_too_old": True}, "too late"),
    ],
)
def test_decide_sends_doubtful_punches_to_review(overrides: dict[str, Any], reason: str) -> None:
    status, reasons = decide(_facts(**overrides), LIMITS)
    assert status == "Pending" and reason in " ".join(reasons)


def test_rejection_wins_over_review() -> None:
    status, reasons = decide(_facts(server_score=0.1, gps_accuracy_m=500.0), LIMITS)
    assert status == "Rejected" and reasons == ["The face does not match the registered face."]  # only the rejection


# --- the API ------------------------------------------------------------------------------------


@pytest.fixture
def db() -> Engine:
    engine = sqlite_engine(TABLES)
    insert_row(engine, "core.company", id=1, code="TRISHUL", legal_name="Trishul Pvt Ltd")
    insert_row(engine, "core.branch", id=1, company_id=1, code="BBS", name="Bhubaneswar")
    insert_row(
        engine,
        "core.employee",
        id=EMPLOYEE,
        company_id=1,
        branch_id=1,
        employee_code="E020",
        first_name="Anita",
        is_active=True,
    )
    insert_row(
        engine,
        "hr.face_model",
        id=1,
        code="sface",
        kind="Face",
        version="2021dec",
        vector_size=128,
        default_match_threshold=0.363,
        default_review_threshold=0.3,
        is_current=True,
    )
    insert_row(
        engine,
        "hr.attendance_policy",
        id=1,
        code="OFFICE",
        name="Office",
        mode="Office",
        challenge="Blink and turn",
        max_score_gap=0.1,
        max_gps_accuracy_m=100,
        allow_offline=True,
        offline_auto_accept=True,
        max_offline_hours=72,
        challenge_on_check_out=False,
    )
    insert_row(
        engine,
        "hr.attendance_policy",
        id=2,
        code="FIELD",
        name="Field",
        mode="Field",
        challenge="Blink",
        max_score_gap=0.1,
        max_gps_accuracy_m=100,
        allow_offline=False,
        offline_auto_accept=True,
        max_offline_hours=72,
        challenge_on_check_out=False,
    )
    insert_row(
        engine,
        "hr.work_location",
        id=1,
        name="Bhubaneswar office",
        branch_id=1,
        latitude=OFFICE[0],
        longitude=OFFICE[1],
        radius_m=150,
    )
    insert_row(
        engine,
        "hr.employee_attendance_policy",
        id=1,
        employee_id=EMPLOYEE,
        policy_id=1,
        from_date=india_date(utc_now()) - timedelta(days=30),
    )
    insert_row(engine, "hr.employee_attendance_location", employee_attendance_policy_id=1, work_location_id=1)
    return engine


@pytest.fixture
def vault(tmp_path: Path) -> FaceVault:
    return FaceVault(KEY, root=tmp_path)


@pytest.fixture
def engine() -> FakeEngine:
    return FakeEngine()


@pytest.fixture
def registered(db: Engine, vault: FaceVault) -> None:
    insert_row(
        db,
        "hr.employee_face",
        id=1,
        employee_id=EMPLOYEE,
        status="Active",
        face_model_id=1,
        face_vector=vault.seal_vector(_vector(1)),
    )


@pytest.fixture
def client(db: Engine, engine: FakeEngine, vault: FaceVault) -> Iterator[TestClient]:
    settings = Settings(environment="test", auth_mode="dev", dev_username="tester", _env_file=None)
    app = create_app(settings, engine=db)
    api = app.state.api_v1
    actor = make_user(id=5, employee_id=EMPLOYEE, permissions=frozenset({"hr.attendance.mark"}))
    api.dependency_overrides[get_current_user] = lambda: actor

    def session() -> Iterator[Session]:
        with Session(db, expire_on_commit=False) as current:
            set_audit_context(current, user_id=5, source="Android", ip_address="127.0.0.1")
            yield current

    api.dependency_overrides[get_db] = session
    api.dependency_overrides[get_face_engine] = lambda: engine
    api.dependency_overrides[get_face_vault] = lambda: vault
    with TestClient(app, raise_server_exceptions=False) as c:
        yield c


_counter = iter(range(1, 10_000))


def _punch(
    client: TestClient, punch_type: str = "In", offline: bool = False, frame: bytes | None = None, **evidence: Any
) -> Any:
    body: dict[str, Any] = {
        "clientUuid": f"uuid-{next(_counter):06d}",
        "punchType": punch_type,
        "challengeResult": "Passed",
        "latitude": OFFICE[0],
        "longitude": OFFICE[1],
        "gpsAccuracyM": 12,
        "deviceScore": 0.99,
    }
    if not offline and "nonce" not in evidence:
        started = client.post(f"{BASE}/challenges", json={"punchType": punch_type})
        assert started.status_code == 201, started.text
        body["nonce"] = started.json()["nonce"]
    body |= evidence
    body = {k: v for k, v in body.items() if v is not None}
    data = frame or f"\xff\xd8\xff-{body['clientUuid']}".encode("latin-1")
    path = f"{BASE}/punches/offline" if offline else f"{BASE}/punches"
    return client.post(path, data={"evidence": json.dumps(body)}, files=[("frames", ("f.jpg", data, "image/jpeg"))])


def test_challenge_needs_a_registered_face(client: TestClient) -> None:
    response = client.post(f"{BASE}/challenges", json={"punchType": "In"})
    assert response.status_code == 403 and "not registered" in response.json()["detail"]


@pytest.mark.usefixtures("registered")
def test_challenge_asks_blink_and_a_random_turn_on_check_in_and_only_blink_on_check_out(client: TestClient) -> None:
    check_in = client.post(f"{BASE}/challenges", json={"punchType": "In"}).json()
    assert check_in["challenge"] in ("Blink, then turn left", "Blink, then turn right")
    assert len(check_in["nonce"]) >= 40 and "turn your head" in check_in["instruction"]
    assert client.post(f"{BASE}/challenges", json={"punchType": "Out"}).json()["challenge"] == "Blink"


@pytest.mark.usefixtures("registered")
def test_check_in_then_check_out_and_a_resend_is_not_saved_twice(client: TestClient, db: Engine) -> None:
    first = _punch(client, clientUuid="same-uuid-1")
    assert first.status_code == 200, first.text
    body = first.json()
    assert body["status"] == "Present" and body["message"] == "Check-in recorded."
    assert body["insideGeofence"] is True and body["workLocationName"] == "Bhubaneswar office"

    again = _punch(client, clientUuid="same-uuid-1", nonce="x" * 43)
    assert again.status_code == 200 and again.json()["alreadyReceived"] is True and again.json()["id"] == body["id"]

    wrong = _punch(client, "In")
    assert wrong.status_code == 409 and "check-out" in wrong.json()["detail"]
    out = _punch(client, "Out").json()
    assert out["status"] == "Present", out["statusReason"]

    today = client.get(f"{BASE}/me/today").json()
    assert [p["punchType"] for p in today["punches"]] == ["In", "Out"] and today["nextPunchType"] == "In"
    with Session(db) as s:
        row = s.scalars(select(AttendancePunch).order_by(AttendancePunch.id)).first()
    assert row is not None and row.face_status == "Matched" and float(row.server_score or 0) > 0.99
    assert row.photo_s3_key and row.photo_s3_key.endswith(".enc") and row.time_trust == "Server"


@pytest.mark.usefixtures("registered")
def test_nonce_problems_are_rejected(client: TestClient) -> None:
    started = client.post(f"{BASE}/challenges", json={"punchType": "In"}).json()["nonce"]
    assert _punch(client, nonce=started).json()["status"] == "Present"
    # Reusing a code, or none at all (not started from the app's camera), is refused.
    assert _punch(client, "Out", nonce=started).json()["status"] == "Rejected"


@pytest.mark.usefixtures("registered")
def test_missing_nonce_is_rejected(client: TestClient) -> None:
    result = _punch(client, nonce="").json()
    assert result["status"] == "Rejected" and "camera screen" in result["statusReason"]


@pytest.mark.usefixtures("registered")
def test_face_results(client: TestClient, engine: FakeEngine) -> None:
    engine.vector = _vector(7)  # someone else
    other = _punch(client).json()
    assert other["status"] == "Rejected" and "does not match" in other["statusReason"]
    engine.vector = _near(_vector(1), 0.33)
    unsure = _punch(client).json()
    assert unsure["status"] == "Pending" and "not certain" in unsure["statusReason"]
    engine.faces = 2  # the pending check-in counts, so the next punch is a check-out
    assert "More than one face" in _punch(client, "Out").json()["statusReason"]


@pytest.mark.usefixtures("registered")
def test_location_rules(client: TestClient) -> None:
    outside = _punch(client, latitude=20.31, longitude=85.83).json()
    assert outside["status"] == "Pending" and "outside the office" in outside["statusReason"]
    assert outside["insideGeofence"] is False

    fake = _punch(client, "Out", isMockLocation=True).json()
    assert fake["status"] == "Rejected" and "fake-location" in fake["statusReason"]

    weak = _punch(client, "Out", gpsAccuracyM=300).json()
    assert weak["status"] == "Pending" and "weak" in weak["statusReason"]


@pytest.mark.usefixtures("registered")
def test_a_photo_from_an_earlier_punch_is_refused(client: TestClient) -> None:
    frame = b"\xff\xd8\xff-the-same-photo"
    assert _punch(client, frame=frame).json()["status"] == "Present"
    replay = _punch(client, "Out", frame=frame).json()
    assert replay["status"] == "Rejected" and "earlier punch" in replay["statusReason"]


@pytest.mark.usefixtures("registered")
def test_offline_punch_uses_the_phone_time_and_flags_doubtful_clocks(client: TestClient, db: Engine) -> None:
    taken = (utc_now() - timedelta(hours=2)).isoformat() + "Z"
    result = _punch(client, offline=True, deviceCapturedAt=taken)
    assert result.status_code == 200, result.text
    body = result.json()
    assert body["status"] == "Present" and body["captureMode"] == "Offline"
    assert body["effectiveAt"].startswith(taken[:16])

    ahead = _punch(
        client, "Out", offline=True, deviceCapturedAt=(utc_now() + timedelta(hours=1)).isoformat() + "Z"
    ).json()
    assert ahead["status"] == "Pending" and "clock was ahead" in ahead["statusReason"]
    old = _punch(
        client, "In", offline=True, deviceCapturedAt=(utc_now() - timedelta(hours=80)).isoformat() + "Z"
    ).json()
    assert old["status"] == "Pending" and "too late" in old["statusReason"]

    assert _punch(client, offline=True).status_code == 400  # deviceCapturedAt is required offline
    with Session(db) as s:
        trusts = set(s.scalars(select(AttendancePunch.time_trust)).all())
    assert trusts == {"Device unverified"}


@pytest.mark.usefixtures("registered")
def test_offline_not_allowed_by_policy(client: TestClient, db: Engine) -> None:
    with Session(db) as s, s.begin():
        s.execute(update(EmployeeAttendancePolicy).values(policy_id=2))
    response = _punch(client, offline=True, deviceCapturedAt=utc_now().isoformat() + "Z")
    assert response.status_code == 403 and "Offline punches are not allowed" in response.json()["detail"]


@pytest.mark.usefixtures("registered")
def test_bad_evidence_and_frames(client: TestClient) -> None:
    bad = client.post(
        f"{BASE}/punches", data={"evidence": "{not json"}, files=[("frames", ("f.jpg", b"x", "image/jpeg"))]
    )
    assert bad.status_code == 400
    half = client.post(
        f"{BASE}/punches",
        data={"evidence": json.dumps({"clientUuid": "uuid-half-1", "punchType": "In", "latitude": 20.1})},
        files=[("frames", ("f.jpg", b"x", "image/jpeg"))],
    )
    assert half.status_code == 400
    many = [("frames", (f"{i}.jpg", b"\xff\xd8\xff" + bytes([i]), "image/jpeg")) for i in range(6)]
    body = {"clientUuid": "uuid-many-1", "punchType": "In", "nonce": "n"}
    assert client.post(f"{BASE}/punches", data={"evidence": json.dumps(body)}, files=many).status_code == 400


# --- review queue, photo, template ------------------------------------------------------------


def _as(client: TestClient, **user: Any) -> None:
    api = client.app.state.api_v1  # type: ignore[attr-defined]
    actor = make_user(**user)
    api.dependency_overrides[get_current_user] = lambda: actor


@pytest.mark.usefixtures("registered")
def test_hr_reviews_a_pending_punch_and_the_employee_cannot(client: TestClient, db: Engine) -> None:
    pending = _punch(client, latitude=20.31, longitude=85.83).json()
    assert pending["status"] == "Pending"
    mine = client.get(f"{BASE}/punches?status=Pending")  # an employee sees only their own punches
    assert mine.status_code == 200 and [p["id"] for p in mine.json()] == [pending["id"]]

    _as(client, id=9, employee_id=None, permissions=frozenset({"hr.attendance.manage", "hr.attendance.photo.view"}))
    queue = client.get(f"{BASE}/punches?status=Pending").json()
    assert [p["id"] for p in queue] == [pending["id"]]
    assert queue[0]["employeeCode"] == "E020" and queue[0]["hasPhoto"] is True and queue[0]["insideGeofence"] is False

    assert (
        client.post(f"{BASE}/punches/{pending['id']}/review", json={"decision": "Present", "remarks": ""}).status_code
        == 422
    )
    done = client.post(
        f"{BASE}/punches/{pending['id']}/review", json={"decision": "Present", "remarks": "Client site visit"}
    )
    assert done.status_code == 200 and done.json()["status"] == "Present" and done.json()["reviewedByUserId"] == 9
    assert (
        client.post(
            f"{BASE}/punches/{pending['id']}/review", json={"decision": "Rejected", "remarks": "again"}
        ).status_code
        == 409
    )

    photo = client.get(f"{BASE}/punches/{pending['id']}/photo")
    assert photo.status_code == 200 and photo.content == b"\xff\xd8\xffpunch"
    with Session(db) as s:
        actions = s.scalars(select(AttendanceAudit.action).order_by(AttendanceAudit.id)).all()
    assert actions == ["Reviewed", "Photo viewed"]


@pytest.mark.usefixtures("registered")
def test_reviewer_cannot_decide_their_own_punch(client: TestClient) -> None:
    pending = _punch(client, latitude=20.31, longitude=85.83).json()
    _as(client, id=5, employee_id=EMPLOYEE, permissions=frozenset({"hr.attendance.manage"}))
    response = client.post(f"{BASE}/punches/{pending['id']}/review", json={"decision": "Present", "remarks": "mine"})
    assert response.status_code == 403


@pytest.mark.usefixtures("registered")
def test_team_lead_sees_only_their_team(client: TestClient, db: Engine) -> None:
    _punch(client)
    _as(client, id=11, employee_id=77, permissions=frozenset({"hr.attendance.view.team"}))
    assert client.get(f"{BASE}/punches").json() == []
    with Session(db) as s, s.begin():
        s.execute(update(Employee).where(Employee.id == EMPLOYEE).values(reporting_manager_id=77))
    assert len(client.get(f"{BASE}/punches").json()) == 1


@pytest.mark.usefixtures("registered")
def test_my_face_template_is_my_own_vector_and_logged(client: TestClient, db: Engine) -> None:
    body = client.get(f"{BASE}/me/face-template").json()
    vector = np.frombuffer(base64.b64decode(body["vector"]), dtype="<f4")
    assert body["vectorSize"] == 128 and np.allclose(vector, _vector(1), atol=1e-6)
    assert body["modelCode"] == "sface" and float(body["matchThreshold"]) == pytest.approx(0.363)
    with Session(db) as s:
        assert s.scalars(select(AttendanceAudit.action)).all() == ["Template downloaded"]


# --- against a replayed video: server-checked steps, near-copies, Play Integrity --------------------------


# Eyes 60 px apart; the nose 12 px towards the picture's right is a turn to the person's left (ratio +0.2).
_EYES = ((100.0, 100.0), (160.0, 100.0))
_MOUTH = ((110.0, 170.0), (150.0, 170.0))


def _seen(
    nose_dx: float = 0.0,
    eyes: float = 0.5,
    vector: np.ndarray | None = None,
    faces: int = 1,
    nose_dy: float = 0.0,
) -> FaceAnalysis:
    # Facing the camera the nose is 40 px below the eye line and the mouth 70 px: tilt ratio 0.571.
    landmarks = (*_EYES, (130.0 + nose_dx, 140.0 + nose_dy), *_MOUTH)
    return FaceAnalysis(
        faces,
        0.9,
        150,
        200.0,
        120.0,
        (_vector(1) if vector is None else vector) if faces == 1 else None,
        b"\xff\xd8\xffpunch",
        landmarks=landmarks if faces == 1 else None,
        eye_contrast=eyes,
    )


_POSE = {"Front": 0.0, "Left": 12.0, "Right": -12.0, "Blink": 0.0, "Up": 0.0, "Down": 0.0}
_TILT = {"Up": -7.0, "Down": 7.0}  # tilt ratio -0.1 / +0.1 from the front photo


def _step_punch(
    client: TestClient,
    engine: FakeEngine,
    punch_type: str = "In",
    seen: list[FaceAnalysis] | None = None,
    frame_steps: list[str] | None = None,
    turn: float = 1.0,
    tilt_steps: bool = False,
    **evidence: Any,
) -> Any:
    """Start a step challenge, show the engine a face doing the asked steps, and punch with one photo each."""
    request = {"punchType": punch_type, "steps": True} | ({"tiltSteps": True} if tilt_steps else {})
    started = client.post(f"{BASE}/challenges", json=request)
    assert started.status_code == 201, started.text
    steps = started.json()["steps"]
    labels = frame_steps if frame_steps is not None else ["Front", *steps]
    engine.queue = (
        seen
        if seen is not None
        else [
            _seen(turn * _POSE[label], eyes=0.2 if label == "Blink" else 0.5, nose_dy=turn * _TILT.get(label, 0.0))
            for label in labels
        ]
    )
    body = {
        "clientUuid": f"uuid-{next(_counter):06d}",
        "punchType": punch_type,
        "nonce": started.json()["nonce"],
        "challengeResult": "Passed",
        "frameSteps": labels,
        "latitude": OFFICE[0],
        "longitude": OFFICE[1],
        "gpsAccuracyM": 12,
    } | evidence
    files = [
        ("frames", (f"{i}.jpg", f"ÿØÿ-{body['clientUuid']}-{i}".encode("latin-1"), "image/jpeg"))
        for i in range(max(1, len(engine.queue)))
    ]
    return client.post(f"{BASE}/punches", data={"evidence": json.dumps(body)}, files=files)


def test_new_steps_are_random_with_a_blink_and_a_turn_and_no_repeat() -> None:
    seen = set()
    for _ in range(300):
        for count in (2, 3):
            steps = new_steps(count)
            assert len(steps) == count and "Blink" in steps and {"Left", "Right"} & set(steps)
            assert all(a != b for a, b in itertools.pairwise(steps))
            assert parse_steps(steps_text(steps)) == steps
            seen.add(tuple(steps))
    assert len(seen) == 14  # 4 two-step and 10 three-step sequences
    assert parse_steps("Blink") is None and parse_steps("Blink, then turn left") is None
    assert not {"Up", "Down"} & {step for sequence in seen for step in sequence}


def test_new_steps_with_tilt_add_up_and_down(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(steps_module, "TILT_OFFERED", True)  # off for now; the sequences still work if switched on
    seen = set()
    for _ in range(3000):
        for count in (2, 3):
            steps = new_steps(count, tilt=True)
            assert len(steps) == count and "Blink" in steps and set(steps) - {"Blink"}
            assert all(a != b for a, b in itertools.pairwise(steps))
            assert parse_steps(steps_text(steps)) == steps
            seen.add(tuple(steps))
    assert len(seen) == 52  # 8 two-step and 44 three-step sequences
    assert {"Up", "Down"} <= {step for sequence in seen for step in sequence}


def test_tilt_ratio_is_smaller_looking_up() -> None:
    assert tilt_ratio(_seen().landmarks or ()) == pytest.approx(40 / 70)
    assert tilt_ratio(_seen(nose_dy=-7).landmarks or ()) == pytest.approx(33 / 70)
    assert tilt_ratio(_seen(nose_dy=7).landmarks or ()) == pytest.approx(47 / 70)
    # The whole face rolled 90 degrees: measured at right angles to the eye line, the same ratio.
    rolled = ((100.0, 100.0), (100.0, 160.0), (60.0, 130.0), (30.0, 110.0), (30.0, 150.0))
    assert tilt_ratio(rolled) == pytest.approx(40 / 70)


def test_check_steps_records_tilts_and_can_decide_on_them(monkeypatch: pytest.MonkeyPatch) -> None:
    registered = _vector(1)
    labels = ["Front", "Up", "Blink", "Down"]
    good = [_seen(), _seen(nose_dy=-7), _seen(eyes=0.2), _seen(nose_dy=7)]
    result = check_steps(labels[1:], labels, good, registered)
    assert result.result == "Verified", result.problem
    assert "tilt=0.571" in result.detail and "1.Up" in result.detail and "moved=-0.100" in result.detail
    swapped = [_seen(), _seen(nose_dy=7), _seen(eyes=0.2), _seen(nose_dy=-7)]
    assert check_steps(labels[1:], labels, swapped, registered).result == "Verified"  # only recorded for now
    monkeypatch.setattr(steps_module, "TILT_DECIDES", True)
    assert check_steps(labels[1:], labels, good, registered).result == "Verified"
    wrong = check_steps(labels[1:], labels, swapped, registered)
    assert wrong.result == "Not verified" and "did not tilt up" in (wrong.problem or "")


def test_turn_ratio_is_positive_for_a_turn_to_the_persons_left() -> None:
    assert turn_ratio(_seen(12).landmarks or ()) == pytest.approx(0.2)
    assert turn_ratio(_seen(-12).landmarks or ()) == pytest.approx(-0.2)
    # A tilted head (the eye line at 90 degrees): the offset is measured along the eye line.
    tilted = ((100.0, 100.0), (100.0, 160.0), (60.0, 142.0), (0.0, 0.0), (0.0, 0.0))
    assert turn_ratio(tilted) == pytest.approx(0.2)


def test_check_steps() -> None:
    registered = _vector(1)
    good = [_seen(), _seen(-12), _seen(eyes=0.2), _seen(12)]
    result = check_steps(["Right", "Blink", "Left"], ["Front", "Right", "Blink", "Left"], good, registered)
    assert result.result == "Verified" and result.problem is None
    assert "2.Blink" in result.detail and "ratio=0.400" in result.detail

    swapped = check_steps(["Left", "Blink", "Right"], ["Front", "Left", "Blink", "Right"], good, registered)
    assert swapped.result == "Not verified" and "did not turn left" in (swapped.problem or "")

    still = check_steps(["Left", "Blink"], ["Front", "Left", "Blink"], [_seen(), _seen(2), _seen()], registered)
    assert "did not turn left" in (still.problem or "")
    order = check_steps(["Left", "Blink"], ["Front", "Blink", "Left"], [_seen(), _seen(), _seen(12)], registered)
    assert "did not follow the steps" in (order.problem or "")

    def matched(left: float, blink: float) -> Any:
        photos = [_seen(), _seen(12, vector=_near(registered, left)), _seen(vector=_near(registered, blink))]
        return check_steps(["Left", "Blink"], ["Front", "Left", "Blink"], photos, registered)

    # A face turned sideways matches the registered (frontal) face less well: 0.10 is enough for a turn.
    assert matched(0.15, 0.5).result == "Verified"
    assert "different face" in (matched(0.05, 0.5).problem or "")
    assert "different face" in (matched(0.5, 0.15).problem or "")  # a blink photo faces the camera: 0.20
    sideways = check_steps(["Left", "Blink"], ["Front", "Left", "Blink"], [_seen(-12), _seen(12), _seen()], registered)
    assert "not taken facing the camera" in (sideways.problem or "")
    two = check_steps(["Left", "Blink"], ["Front", "Left", "Blink"], [_seen(), _seen(faces=2), _seen()], registered)
    assert "exactly one face" in (two.problem or "")


def test_check_steps_times_each_step() -> None:
    registered = _vector(1)
    labels = ["Front", "Left", "Blink"]
    photos = [_seen(), _seen(12), _seen(eyes=0.2)]

    def timed(millis: list[int] | None) -> Any:
        return check_steps(labels[1:], labels, photos, registered, millis)

    untimed = timed(None)  # an older app sends no times: nothing to check
    assert untimed.result == "Verified" and "times=" not in untimed.detail
    person = timed([1400, 900])
    assert person.result == "Verified" and "times=1400/900" in person.detail
    # A looping video waits for its part of the loop; a clip already in position is caught at once.
    assert timed([1400, 9500]).result == "Verified"  # a slow person, within 10 seconds
    assert "longer than 10 seconds" in (timed([1400, 10_500]).problem or "")
    assert "quicker than a head can move" in (timed([120, 900]).problem or "")
    assert timed([900, 120]).result == "Verified"  # a blink is quick: no minimum for it
    assert "did not match the steps" in (timed([900]).problem or "")


def test_perceptual_hash_finds_near_copies() -> None:
    rng = np.random.default_rng(3)
    picture = cv2.GaussianBlur(rng.integers(0, 255, (480, 360), dtype=np.uint8), (31, 31), 0)
    same = perceptual_hash(picture)
    assert len(same) == 16
    brighter = np.clip(picture.astype(np.int16) + 12, 0, 255).astype(np.uint8)
    smaller = cv2.resize(picture, (240, 320))
    other = cv2.GaussianBlur(rng.integers(0, 255, (480, 360), dtype=np.uint8), (31, 31), 0)
    assert hash_distance(same, perceptual_hash(brighter)) <= 5
    assert hash_distance(same, perceptual_hash(smaller)) <= 5
    assert hash_distance(same, perceptual_hash(other)) > 15


@pytest.mark.usefixtures("registered")
def test_step_challenge_checked_from_the_photos(client: TestClient, engine: FakeEngine, db: Engine) -> None:
    started = client.post(f"{BASE}/challenges", json={"punchType": "In", "steps": True}).json()
    assert len(started["steps"]) == 3 and started["challenge"] == ", ".join(started["steps"])
    assert client.post(f"{BASE}/challenges", json={"punchType": "Out", "steps": True}).json()["steps"].__len__() == 2

    ok = _step_punch(client, engine)
    assert ok.status_code == 200, ok.text
    assert ok.json()["status"] == "Present", ok.json()["statusReason"]
    with Session(db) as s:
        row = s.scalars(select(AttendancePunch).order_by(AttendancePunch.id.desc())).first()
    assert row is not None and row.step_check == "Verified" and row.step_detail and "Front turn=" in row.step_detail

    # A video that turns the other way: not accepted, the person punches again (HR is not asked).
    wrong = _step_punch(client, engine, "Out", turn=-1.0)  # every turn the other way
    assert wrong.json()["status"] == "Rejected" and "did not turn" in wrong.json()["statusReason"]
    assert "punch again" in wrong.json()["message"]
    # Photos not labelled as the steps asked: also punched again.
    missing = _step_punch(client, engine, "Out", frame_steps=[], seen=[_seen()])
    assert missing.json()["status"] == "Rejected" and "did not follow" in missing.json()["statusReason"]


@pytest.mark.usefixtures("registered")
def test_slow_steps_are_punched_again(client: TestClient, engine: FakeEngine, db: Engine) -> None:
    timely = _step_punch(client, engine, "In", stepMillis=[1200, 800, 1500])
    assert timely.status_code == 200 and timely.json()["status"] == "Present", timely.text
    slow = _step_punch(client, engine, "Out", stepMillis=[1200, 12_000])
    assert slow.status_code == 200, slow.text
    assert slow.json()["status"] == "Rejected" and "longer than 10 seconds" in slow.json()["statusReason"]
    with Session(db) as s:
        row = s.scalars(select(AttendancePunch).order_by(AttendancePunch.id.desc())).first()
    assert row is not None and row.step_check == "Not verified" and "times=1200/12000" in (row.step_detail or "")
    bad = _step_punch(client, engine, "Out", stepMillis=[1200, 200_000])
    assert bad.status_code == 400, bad.text


@pytest.mark.usefixtures("registered")
def test_up_and_down_only_for_an_app_that_asks(
    client: TestClient, engine: FakeEngine, db: Engine, monkeypatch: pytest.MonkeyPatch
) -> None:
    tilted_now = set().union(*(set(new_steps(3, tilt=True)) for _ in range(30)))
    assert not {"Up", "Down"} & tilted_now  # Up / Down are not asked for any more
    monkeypatch.setattr(steps_module, "TILT_OFFERED", True)  # the checks below still work if switched back on

    def asked(body: dict[str, Any]) -> set[str]:
        started = client.post(f"{BASE}/challenges", json=body)
        assert started.status_code == 201, started.text
        return set(started.json()["steps"])

    plain = set().union(*(asked({"punchType": "In", "steps": True}) for _ in range(12)))
    assert not {"Up", "Down"} & plain
    tilted = set().union(*(asked({"punchType": "In", "steps": True, "tiltSteps": True}) for _ in range(12)))
    assert {"Up", "Down"} & tilted
    for punch_type in ("In", "Out", "In", "Out"):
        ok = _step_punch(client, engine, punch_type, tilt_steps=True)
        assert ok.status_code == 200 and ok.json()["status"] == "Present", ok.text
        with Session(db) as s:
            row = s.scalars(select(AttendancePunch).order_by(AttendancePunch.id.desc())).first()
        assert row is not None and row.step_check == "Verified" and "tilt=" in (row.step_detail or "")


def test_near_copy_needs_two_close_photos_from_one_earlier_punch() -> None:
    a, b, c = "00ff00ff00ff00ff", "0f0f0f0f0f0f0f0f", "3333333333333333"
    a1, b1, c4 = "00ff00ff00ff00fe", "0f0f0f0f0f0f0f0e", "333333333333333c"  # 1, 1 and 4 bits away
    assert is_near_copy([a1, b1, "ffffffffffffffff"], [[a, b, c]])  # two photos match one earlier punch
    assert not is_near_copy([a1, "ffffffffffffffff", "aaaaaaaaaaaaaaaa"], [[a, b, c]])  # only one does
    assert not is_near_copy([a1, b1], [[a], [b]])  # each matches a different earlier punch
    assert not is_near_copy([c4, b1], [[c, "ffffffffffffffff"]])  # 4 bits: a genuine punch at the same desk
    assert is_near_copy([a1], [[a]])  # a one-photo punch (old app / offline): that photo is enough
    assert not is_near_copy([], [[a]]) and not is_near_copy([a1, b1], [])
    # Real punches 92 and 103 (2026-12-07/08), genuine but flagged by the old 5-bit rule (4 bits from 86 / 101).
    p86 = ["867f98a2ef80b638", "877f98a0ef80b638", "c16e9c91ef8892ab"]
    p101 = ["c136cdbab0483bb5", "c334cdbeb0492ab5", "c334cdbeb0492ab5"]
    assert not is_near_copy(["c17f9c85eb80962b", "c37f9880ef80b639", "d12a9ed5e8ccd328"], [p86])
    assert not is_near_copy(["d3348fb6305d22b5", "d3758bb6304f2691", "c334cfb6b04d22b5"], [p101])


@pytest.mark.usefixtures("registered")
def test_a_photo_nearly_identical_to_an_earlier_one_goes_to_review(client: TestClient, engine: FakeEngine) -> None:
    engine.queue = [replace(_seen(), phash="00ff00ff00ff00ff")]
    assert _punch(client).json()["status"] == "Present"
    engine.queue = [replace(_seen(), phash="00ff00ff00ff00fe")]  # 1 bit apart, different bytes
    near = _punch(client, "Out").json()
    assert near["status"] == "Pending" and "nearly identical" in near["statusReason"]
    engine.queue = [replace(_seen(), phash="ff00ff00ff00ff00")]
    assert _punch(client, "In").json()["status"] == "Present"


class FakeIntegrity:
    def __init__(self, result: IntegrityResult) -> None:
        self.result = result
        self.calls: list[tuple[str, str | None]] = []

    def check(self, token: str, nonce: str | None) -> IntegrityResult:
        self.calls.append((token, nonce))
        return self.result


@pytest.mark.usefixtures("registered")
def test_play_integrity_and_the_switch_for_old_apps(client: TestClient, engine: FakeEngine) -> None:
    api = client.app.state.api_v1  # type: ignore[attr-defined]
    checker = FakeIntegrity(IntegrityResult("Device OK; app PLAY_RECOGNIZED"))
    api.dependency_overrides[get_integrity_checker] = lambda: checker
    ok = _step_punch(client, engine, integrityToken="token-1")
    assert ok.json()["status"] == "Present" and checker.calls[0][0] == "token-1"

    checker.result = IntegrityResult("Device failed; app UNEVALUATED", "The phone failed Google's device check.")
    rooted = _step_punch(client, engine, "Out", integrityToken="token-2")
    assert rooted.json()["status"] == "Pending" and "device check" in rooted.json()["statusReason"]

    # Old app (no steps, no token): accepted until the switch is on, then sent to HR.
    assert _punch(client, "In").json()["status"] == "Present"
    api.state.settings = api.state.settings.model_copy(update={"face_attendance_require_new_app": True})
    old = _punch(client, "Out").json()
    assert old["status"] == "Pending"
    assert "step photos" in old["statusReason"] and "app check" in old["statusReason"]


def test_integrity_verdicts() -> None:
    now = 1_800_000_000_000
    payload = {
        "requestDetails": {
            "requestPackageName": "com.karma.loctrack",
            "nonce": integrity_nonce("n" * 43),
            "timestampMillis": now - 5000,
        },
        "appIntegrity": {"appRecognitionVerdict": "UNRECOGNIZED_VERSION"},
        "deviceIntegrity": {"deviceRecognitionVerdict": ["MEETS_DEVICE_INTEGRITY"]},
    }

    def verdict(changes: dict[str, Any] | None = None, nonce: str = "n" * 43, play: bool = False) -> IntegrityResult:
        body = json.loads(json.dumps(payload))
        for path, value in (changes or {}).items():
            group, key = path.split(".")
            body[group][key] = value
        return evaluate(body, "com.karma.loctrack", nonce, now, play)

    assert verdict() == IntegrityResult("Device OK; app UNRECOGNIZED_VERSION")
    assert "Google Play" in (verdict(play=True).problem or "")
    assert "device check" in (verdict({"deviceIntegrity.deviceRecognitionVerdict": []}).problem or "")
    assert "different app" in (verdict({"requestDetails.requestPackageName": "com.fake"}).problem or "")
    assert "this punch" in (verdict(nonce="other").problem or "")
    assert "too old" in (verdict({"requestDetails.timestampMillis": now - 3_600_000}).problem or "")


def test_play_integrity_checker_signs_in_and_decodes() -> None:
    key = rsa.generate_private_key(public_exponent=65537, key_size=2048)
    pem = key.private_bytes(
        serialization.Encoding.PEM, serialization.PrivateFormat.PKCS8, serialization.NoEncryption()
    ).decode()
    seen: list[str] = []

    def google(request: httpx.Request) -> httpx.Response:
        seen.append(str(request.url))
        if request.url.host == "oauth2.googleapis.com":
            return httpx.Response(200, json={"access_token": "access-1", "expires_in": 3600})
        assert request.headers["Authorization"] == "Bearer access-1"
        if json.loads(request.content)["integrity_token"] == "garbage":
            return httpx.Response(400, json={"error": {"message": "bad token"}})
        payload = {
            "requestDetails": {
                "requestPackageName": "com.karma.loctrack",
                "nonce": integrity_nonce("abc"),
                "timestampMillis": int(time.time() * 1000),
            },
            "deviceIntegrity": {"deviceRecognitionVerdict": ["MEETS_DEVICE_INTEGRITY"]},
        }
        return httpx.Response(200, json={"tokenPayloadExternal": payload})

    checker = PlayIntegrityChecker(
        "com.karma.loctrack",
        {"client_email": "sa@example.iam.gserviceaccount.com", "private_key": pem},
        client=httpx.Client(transport=httpx.MockTransport(google)),
    )
    assert checker.check("good", "abc").problem is None
    assert checker.check("garbage", "abc").problem == "The app check could not be read."
    assert sum("oauth2" in url for url in seen) == 1  # the sign-in is reused
