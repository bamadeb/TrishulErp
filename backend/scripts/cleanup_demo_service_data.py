"""Remove the seeded demo data that would confuse the client's testers of the Service Module.

What it removes (all marked by the scripts that created them):
  * TA/DA test trips from scripts/seed_tada_other_engineers.sql: trk.trackable_activity rows with
    source_table = 'tada_seed', their trk.trip rows (route_polyline = 'TADA-SEED'), the trips' GPS points,
    GPS diagnostics and distance adjustments, and the core.status_history rows remarked 'TADA-SEED'.
  * The placeholder mobile numbers and e-mail addresses that database/20_demo_engineer_data.sql gave the
    three engineers (90000000xx and @trishul.demo), on those three only. Dates of joining are left alone: they
    may have been confirmed.

Take an RDS snapshot first. Without --apply nothing is changed; the script only lists what it would remove.

    uv run --no-sync python -m scripts.cleanup_demo_service_data           list only
    uv run --no-sync python -m scripts.cleanup_demo_service_data --apply   delete, in one transaction
"""

# ruff: noqa: S608  (the SQL is put together from the constants below only; nothing comes from input)

import argparse

from sqlalchemy import Connection, text

from trishul_api.config import get_settings
from trishul_api.db.engine import create_db_engine
from trishul_api.secrets import create_secret_provider

_SEED_TRIPS = """
    SELECT t.id FROM trk.trip t
    JOIN trk.trackable_activity a ON a.id = t.trackable_activity_id
    WHERE a.source_table = N'tada_seed' OR t.route_polyline = N'TADA-SEED'
"""
# Only the engineers database/20_demo_engineer_data.sql filled in (their e-mail is @trishul.demo). Others whose
# mobile happens to be a placeholder too are real staff and are left for HR to correct.
_DEMO_EMPLOYEES = "core.employee WHERE email LIKE N'%@trishul.demo'"

# (label, count query, delete statement), in the order the deletes must run (children first).
_STEPS: list[tuple[str, str, str]] = [
    (
        "GPS points of seeded trips",
        f"SELECT COUNT(*) FROM trk.trip_gps_point WHERE trip_id IN ({_SEED_TRIPS})",
        f"DELETE FROM trk.trip_gps_point WHERE trip_id IN ({_SEED_TRIPS})",
    ),
    (
        "GPS diagnostics of seeded trips",
        f"SELECT COUNT(*) FROM trk.trip_gps_diagnostic WHERE trip_id IN ({_SEED_TRIPS})",
        f"DELETE FROM trk.trip_gps_diagnostic WHERE trip_id IN ({_SEED_TRIPS})",
    ),
    (
        "Distance adjustments of seeded trips",
        f"SELECT COUNT(*) FROM trk.trip_distance_adjustment WHERE trip_id IN ({_SEED_TRIPS})",
        f"DELETE FROM trk.trip_distance_adjustment WHERE trip_id IN ({_SEED_TRIPS})",
    ),
    (
        "Seeded trips",
        f"SELECT COUNT(*) FROM trk.trip WHERE id IN ({_SEED_TRIPS})",
        f"DELETE FROM trk.trip WHERE id IN ({_SEED_TRIPS})",
    ),
    (
        "Seeded trackable activities",
        "SELECT COUNT(*) FROM trk.trackable_activity WHERE source_table = N'tada_seed'",
        "DELETE FROM trk.trackable_activity WHERE source_table = N'tada_seed'",
    ),
    (
        "Seeded TA/DA status history",
        "SELECT COUNT(*) FROM core.status_history WHERE remarks = N'TADA-SEED'",
        "DELETE FROM core.status_history WHERE remarks = N'TADA-SEED'",
    ),
    (
        "Engineers with demo contact details (mobile / e-mail cleared)",
        f"SELECT COUNT(*) FROM {_DEMO_EMPLOYEES}",
        """
        UPDATE core.employee
        SET mobile = CASE WHEN mobile LIKE N'90000000__' THEN NULL ELSE mobile END,
            email = CASE WHEN email LIKE N'%@trishul.demo' THEN NULL ELSE email END,
            updated_at = SYSUTCDATETIME()
        WHERE email LIKE N'%@trishul.demo'
        """,
    ),
]


def _report(conn: Connection) -> None:
    for label, count, _ in _STEPS:
        print(f"  {conn.execute(text(count)).scalar_one():>7}  {label}")
    rows = conn.execute(text(f"SELECT employee_code, first_name, mobile, email FROM {_DEMO_EMPLOYEES}")).all()
    for row in rows:
        print(f"           {row.employee_code} {row.first_name}: {row.mobile} / {row.email}")


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    parser.add_argument("--apply", action="store_true", help="delete (default: only list)")
    args = parser.parse_args()

    settings = get_settings()
    engine = create_db_engine(settings, create_secret_provider(settings))
    print(f"Database {settings.db_name} - seeded demo data found:")
    with engine.connect() as conn:
        _report(conn)
    if not args.apply:
        print("Nothing changed. Run again with --apply (after an RDS snapshot) to remove it.")
        return
    with engine.begin() as conn:  # one transaction: all or nothing
        for label, _, statement in _STEPS:
            print(f"  removed {conn.execute(text(statement)).rowcount:>7}  {label}")
    print("Done.")


if __name__ == "__main__":
    main()
