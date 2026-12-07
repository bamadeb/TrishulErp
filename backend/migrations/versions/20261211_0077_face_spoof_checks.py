"""Face attendance: checks against replayed videos and photos.

  * hr.attendance_challenge.challenge / hr.attendance_punch.challenge   NVARCHAR(20) -> NVARCHAR(40). The new
        challenge is a random sequence of steps ("Left, Blink, Right"); the old "Blink, then turn right" (22
        characters) did not fit either.
  * hr.attendance_punch.step_check      Verified | Not verified | Not checked: did the server see, in the photos
        taken at each step, the head turns the challenge asked for.
  * hr.attendance_punch.step_detail     what the server measured per photo (head-turn ratio, eye contrast, match
        score), kept so the thresholds can be tuned from real punches.
  * hr.attendance_punch.frame_phashes   a 64-bit perceptual hash per photo (hex, comma separated): a photo very
        like one from an earlier punch (a frame of the same video, a re-encoded copy) is sent for review.

hr.attendance_punch.integrity_verdict already exists (Google Play Integrity result). Re-runnable.

Revision ID: 0077_face_spoof_checks
Revises: 0046_face_attendance
Created: 2026-12-07
"""

from alembic import op

revision = "0077_face_spoof_checks"
down_revision = "0046_face_attendance"
branch_labels = None
depends_on = None

# The hr.attendance_* tables have hand-written models (db/models/face_attendance.py), so, as in 0046, the SQL
# is built with f-strings: scripts/generate_models.py reads only plain-string SQL and must not see these.
CHALLENGE = "[hr].[attendance_challenge]"
PUNCH = "[hr].[attendance_punch]"


def upgrade() -> None:
    op.execute(
        f"""
        IF COL_LENGTH('hr.attendance_challenge', 'challenge') < 80
            ALTER TABLE {CHALLENGE} ALTER COLUMN [challenge] NVARCHAR(40) NOT NULL;
        IF COL_LENGTH('hr.attendance_punch', 'challenge') < 80
            ALTER TABLE {PUNCH} ALTER COLUMN [challenge] NVARCHAR(40) NULL;
        IF COL_LENGTH('hr.attendance_punch', 'step_check') IS NULL
            ALTER TABLE {PUNCH} ADD [step_check] NVARCHAR(20) NULL;
        IF COL_LENGTH('hr.attendance_punch', 'step_detail') IS NULL
            ALTER TABLE {PUNCH} ADD [step_detail] NVARCHAR(700) NULL;
        IF COL_LENGTH('hr.attendance_punch', 'frame_phashes') IS NULL
            ALTER TABLE {PUNCH} ADD [frame_phashes] NVARCHAR(200) NULL;
        """
    )


def downgrade() -> None:
    op.execute(
        f"""
        IF COL_LENGTH('hr.attendance_punch', 'frame_phashes') IS NOT NULL
            ALTER TABLE {PUNCH} DROP COLUMN [frame_phashes];
        IF COL_LENGTH('hr.attendance_punch', 'step_detail') IS NOT NULL
            ALTER TABLE {PUNCH} DROP COLUMN [step_detail];
        IF COL_LENGTH('hr.attendance_punch', 'step_check') IS NOT NULL
            ALTER TABLE {PUNCH} DROP COLUMN [step_check];
        """
    )
