"""The step challenge, checked on the server from the photos (a defence against a replayed video).

The server picks a random sequence of steps (``Left``, ``Right``, ``Blink``), e.g. "Right, Blink, Left". The
phone takes one photo facing the camera, then one photo at each step: with the head turned, or mid-blink.
The server then checks each photo itself instead of trusting the phone's "Passed":

  * the photos are labelled in the order asked for (Front, then the steps);
  * every photo shows one face, and the same person (a lenient match: turned faces score lower);
  * a turn photo shows the nose moved to the asked side of the eyes, compared with the front photo.
    Ratio = nose offset from the eyes' midpoint along the eye line, / the eye distance; about 0.3 x tan(yaw):
    ~0.11 at a 20 degree turn. The photo is not mirrored: a turn to the person's left moves the nose to the
    right of the picture (a positive ratio);
  * a blink photo should show less detail around the eyes than the front photo. This is only recorded for now
    (``BLINK_DECIDES``): it is a brightness measure, and the line is set from real punches before it counts.

A pre-recorded video can't know the order, and the person would have to act it out live within the 2-minute
code. Everything here is pure (no database) so it is unit-tested.
"""

from __future__ import annotations

import secrets
from collections.abc import Sequence
from dataclasses import dataclass, field
from itertools import pairwise

import numpy as np

from trishul_api.modules.hr.face_attendance.engine import FaceAnalysis, FloatVector, Point, similarity

STEPS = ("Left", "Right", "Blink")
FRONT = "Front"

# Front photo: the nose must sit within this ratio of the eyes' midpoint (about 25 degrees).
FRONT_MAX = 0.15
# A turn photo must move the nose at least this far towards the asked side, compared with the front photo.
TURN_MIN = 0.06
# Same person in every photo: a turned face matches the registered (frontal) face less well than a front one.
SAME_PERSON_MIN = 0.20
# Blink photo: eye contrast at most this share of the front photo's.
BLINK_MAX_RATIO = 0.80
BLINK_DECIDES = False


def new_steps(count: int) -> list[str]:
    """``count`` (2 or 3) random steps: at least one blink and one turn, no step twice in a row."""
    while True:
        picked = [secrets.choice(STEPS) for _ in range(count)]
        if "Blink" in picked and any(step != "Blink" for step in picked) and all(a != b for a, b in pairwise(picked)):
            return picked


def steps_text(steps: Sequence[str]) -> str:
    """How the challenge is stored: "Left, Blink, Right"."""
    return ", ".join(steps)


def parse_steps(challenge: str | None) -> list[str] | None:
    """The steps of a stored step challenge, or None for the older kinds ("Blink", "Blink, then turn left").
    A step challenge always has 2 or 3 steps, so the older lone "Blink" is not one."""
    if not challenge:
        return None
    parts = [part.strip() for part in challenge.split(",")]
    return parts if len(parts) >= 2 and all(part in STEPS for part in parts) else None


def instruction(steps: Sequence[str]) -> str:
    words = {"Left": "turn your head to the left", "Right": "turn your head to the right", "Blink": "blink"}
    said = [words[step] for step in steps]
    return "Look at the camera, then " + ", then ".join(said) + ". Follow the steps on the screen."


def turn_ratio(landmarks: tuple[Point, ...]) -> float | None:
    """Nose offset from the eyes' midpoint along the eye line, over the eye distance (+ = the person's left)."""
    (rx, ry), (lx, ly), (nx, ny) = landmarks[0], landmarks[1], landmarks[2]
    dx, dy = lx - rx, ly - ry
    distance = float(np.hypot(dx, dy))
    if distance <= 0:
        return None
    mx, my = (rx + lx) / 2, (ry + ly) / 2
    return ((nx - mx) * dx + (ny - my) * dy) / (distance * distance)


@dataclass(slots=True)
class StepCheck:
    result: str
    """Verified | Not verified"""
    problem: str | None = None
    notes: list[str] = field(default_factory=list)

    @property
    def detail(self) -> str:
        """What was measured, for the punch record (tuning the lines later)."""
        return "; ".join(self.notes)[:700]


def check_steps(
    steps: Sequence[str],
    frame_steps: Sequence[str],
    analyses: Sequence[FaceAnalysis],
    registered: FloatVector,
) -> StepCheck:
    """Check the photos against the asked steps. ``analyses`` are in the order the photos were sent."""
    expected = [FRONT, *steps]
    if list(frame_steps) != expected or len(analyses) != len(expected):
        return StepCheck(
            "Not verified",
            "The photos did not follow the steps asked for.",
            [f"asked {'/'.join(expected)}, got {'/'.join(frame_steps)} ({len(analyses)} photos)"],
        )

    check = StepCheck("Verified")
    problems: list[str] = []
    front = analyses[0]
    front_turn = turn_ratio(front.landmarks) if front.face_count == 1 and front.landmarks else None
    if front_turn is None:
        return StepCheck("Not verified", "The first photo did not show one face clearly.", ["Front: no face"])
    check.notes.append(f"Front turn={front_turn:+.3f} eyes={_fmt(front.eye_contrast)}")
    if abs(front_turn) > FRONT_MAX:
        problems.append("The first photo was not taken facing the camera.")

    for index, (step, analysis) in enumerate(zip(steps, analyses[1:], strict=True), start=1):
        if analysis.face_count != 1 or analysis.vector is None or not analysis.landmarks:
            check.notes.append(f"{index}.{step}: faces={analysis.face_count}")
            problems.append("A photo during the steps did not show exactly one face.")
            continue
        score = similarity(analysis.vector, registered)
        note = f"{index}.{step} match={score:.3f}"
        if score < SAME_PERSON_MIN:
            problems.append("A photo during the steps showed a different face.")
        if step == "Blink":
            ratio = _ratio(analysis.eye_contrast, front.eye_contrast)
            note += f" eyes={_fmt(analysis.eye_contrast)} ratio={_fmt(ratio)}"
            if BLINK_DECIDES and ratio is not None and ratio > BLINK_MAX_RATIO:
                problems.append("The blink photo did not show closed eyes.")
        else:
            turn = turn_ratio(analysis.landmarks)
            moved = None if turn is None else turn - front_turn
            note += f" turn={_fmt(turn, signed=True)} moved={_fmt(moved, signed=True)}"
            wanted = 1 if step == "Left" else -1
            if moved is None or moved * wanted < TURN_MIN:
                problems.append(f"The head did not turn {step.lower()} as asked.")
        check.notes.append(note)

    if problems:
        check.result = "Not verified"
        check.problem = " ".join(dict.fromkeys(problems))
    return check


def _ratio(value: float | None, reference: float | None) -> float | None:
    if value is None or reference is None or reference <= 0:
        return None
    return value / reference


def _fmt(value: float | None, signed: bool = False) -> str:
    if value is None:
        return "-"
    return f"{value:+.3f}" if signed else f"{value:.3f}"
