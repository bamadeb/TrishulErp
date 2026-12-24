"""The step challenge, checked on the server from the photos (a defence against a replayed video).

The server picks a random sequence of steps (``Left``, ``Right``, ``Blink``; and ``Up``, ``Down`` for an app
that can do them), e.g. "Right, Blink, Down". The phone takes one photo facing the camera, then one photo at
each step: with the head turned or tilted, or mid-blink.
The server then checks each photo itself instead of trusting the phone's "Passed":

  * the photos are labelled in the order asked for (Front, then the steps);
  * every photo shows one face, and the same person (a lenient match: turned faces score lower);
  * a turn photo shows the nose moved to the asked side of the eyes, compared with the front photo.
    Ratio = nose offset from the eyes' midpoint along the eye line, / the eye distance; about 0.3 x tan(yaw):
    ~0.11 at a 20 degree turn. The photo is not mirrored: a turn to the person's left moves the nose to the
    right of the picture (a positive ratio);
  * a tilt photo (Up / Down) shows the nose moved towards the eyes (up) or the mouth (down), compared with the
    front photo. Ratio = nose distance below the eye line / mouth distance below the eye line (~0.5 facing the
    camera). Only recorded for now (``TILT_DECIDES``): the line is set from real punches before it counts;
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
# Head tilts, only for an app that asks for them (it can tell up from down).
TILT_STEPS = ("Up", "Down")
ALL_STEPS = (*STEPS, *TILT_STEPS)
FRONT = "Front"

# Front photo: the nose must sit within this ratio of the eyes' midpoint (about 25 degrees).
FRONT_MAX = 0.15
# A turn photo must move the nose at least this far towards the asked side, compared with the front photo.
TURN_MIN = 0.06
# Same person in every photo: a turned face matches the registered (frontal) face less well than a front one.
# On live, the same person turned Left matched only 0.16, so a Left / Right photo needs less.
SAME_PERSON_MIN = 0.20
SAME_PERSON_MIN_TURNED = 0.10
# Blink photo: eye contrast at most this share of the front photo's.
BLINK_MAX_RATIO = 0.80
BLINK_DECIDES = False
# Tilt photo: the nose must move at least this far (tilt ratio) towards the asked side, compared with the front.
TILT_MIN = 0.06
TILT_DECIDES = False
# Up / Down are not asked for any more (Dec 2026): looking up often hides the face from the detector (1 Up photo
# in 5 on live had no face found) and the phone's 15-degree tilt took people 6-17 seconds, while the tilt result
# decided nothing. Punches started with Up / Down before the change are still checked as before.
TILT_OFFERED = False
# Step timing (apps that send stepMillis): milliseconds from the step appearing on screen to its photo. A person
# does the asked move within a few seconds; a looping video waits for its part of the loop, and a clip already
# in position is caught at once, quicker than a head can move. A blink itself takes 100-250 ms, so the minimum is
# for head moves only (on live, every step under 250 ms up to Dec 2026 was a genuine blink).
STEP_MAX_MS = 10000
STEP_MIN_MS = 250


def new_steps(count: int, tilt: bool = False) -> list[str]:
    """``count`` (2 or 3) random steps: at least one blink and one head move, no step twice in a row.
    ``tilt``: Up and Down may be picked too."""
    choices = ALL_STEPS if tilt and TILT_OFFERED else STEPS
    while True:
        picked = [secrets.choice(choices) for _ in range(count)]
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
    return parts if len(parts) >= 2 and all(part in ALL_STEPS for part in parts) else None


def instruction(steps: Sequence[str]) -> str:
    words = {
        "Left": "turn your head to the left",
        "Right": "turn your head to the right",
        "Up": "look up",
        "Down": "look down",
        "Blink": "blink",
    }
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


def tilt_ratio(landmarks: tuple[Point, ...]) -> float | None:
    """Nose distance below the eye line over the mouth's distance below it (smaller = looking up)."""
    (rx, ry), (lx, ly), (nx, ny) = landmarks[0], landmarks[1], landmarks[2]
    (mrx, mry), (mlx, mly) = landmarks[3], landmarks[4]
    dx, dy = lx - rx, ly - ry
    distance = float(np.hypot(dx, dy))
    if distance <= 0:
        return None
    # Unit vector at right angles to the eye line, pointing down the face (eyes to mouth).
    px, py = -dy / distance, dx / distance
    ex, ey = (rx + lx) / 2, (ry + ly) / 2
    mouth = ((mrx + mlx) / 2 - ex) * px + ((mry + mly) / 2 - ey) * py
    if mouth <= 0:
        return None
    return ((nx - ex) * px + (ny - ey) * py) / mouth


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
    step_millis: Sequence[int] | None = None,
) -> StepCheck:
    """Check the photos against the asked steps. ``analyses`` are in the order the photos were sent.
    ``step_millis``: per step, how long the phone took from showing the step to taking its photo (newer apps)."""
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
    front_tilt = tilt_ratio(front.landmarks) if front.landmarks else None
    check.notes.append(f"Front turn={front_turn:+.3f} tilt={_fmt(front_tilt)} eyes={_fmt(front.eye_contrast)}")
    if abs(front_turn) > FRONT_MAX:
        problems.append("The first photo was not taken facing the camera.")

    for index, (step, analysis) in enumerate(zip(steps, analyses[1:], strict=True), start=1):
        if analysis.face_count != 1 or analysis.vector is None or not analysis.landmarks:
            check.notes.append(f"{index}.{step}: faces={analysis.face_count}")
            problems.append("A photo during the steps did not show exactly one face.")
            continue
        score = similarity(analysis.vector, registered)
        note = f"{index}.{step} match={score:.3f}"
        if score < (SAME_PERSON_MIN_TURNED if step in ("Left", "Right") else SAME_PERSON_MIN):
            problems.append("A photo during the steps showed a different face.")
        if step == "Blink":
            ratio = _ratio(analysis.eye_contrast, front.eye_contrast)
            note += f" eyes={_fmt(analysis.eye_contrast)} ratio={_fmt(ratio)}"
            if BLINK_DECIDES and ratio is not None and ratio > BLINK_MAX_RATIO:
                problems.append("The blink photo did not show closed eyes.")
        elif step in TILT_STEPS:
            tilt = tilt_ratio(analysis.landmarks)
            moved = None if tilt is None or front_tilt is None else tilt - front_tilt
            note += f" tilt={_fmt(tilt)} moved={_fmt(moved, signed=True)}"
            wanted = -1 if step == "Up" else 1
            if TILT_DECIDES and (moved is None or moved * wanted < TILT_MIN):
                problems.append(f"The head did not tilt {step.lower()} as asked.")
        else:
            turn = turn_ratio(analysis.landmarks)
            moved = None if turn is None else turn - front_turn
            note += f" turn={_fmt(turn, signed=True)} moved={_fmt(moved, signed=True)}"
            wanted = 1 if step == "Left" else -1
            if moved is None or moved * wanted < TURN_MIN:
                problems.append(f"The head did not turn {step.lower()} as asked.")
        check.notes.append(note)

    problems.extend(_timing_problems(steps, step_millis, check.notes))
    if problems:
        check.result = "Not verified"
        check.problem = " ".join(dict.fromkeys(problems))
    return check


def _timing_problems(steps: Sequence[str], step_millis: Sequence[int] | None, notes: list[str]) -> list[str]:
    """Each step done in a time a person takes; nothing to check for an app that sends no times."""
    if step_millis is None:
        return []
    notes.append("times=" + "/".join(str(ms) for ms in step_millis))
    if len(step_millis) != len(steps):
        return ["The step times did not match the steps."]
    problems: list[str] = []
    if any(ms > STEP_MAX_MS for ms in step_millis):
        problems.append(f"A step took longer than {STEP_MAX_MS // 1000} seconds.")
    if any(ms < STEP_MIN_MS for step, ms in zip(steps, step_millis, strict=True) if step != "Blink"):
        problems.append("A step was done quicker than a head can move.")
    return problems


def _ratio(value: float | None, reference: float | None) -> float | None:
    if value is None or reference is None or reference <= 0:
        return None
    return value / reference


def _fmt(value: float | None, signed: bool = False) -> str:
    if value is None:
        return "-"
    return f"{value:+.3f}" if signed else f"{value:.3f}"
