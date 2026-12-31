"""The background jobs service: evaluates scheduled alert rules every minute, closes trips left running, and
runs the nightly pre-sales and service schedule jobs (APScheduler).

Runs as the locked 'system' account (migration 0010), which holds ADMIN so row-level security shows it every
branch and brand; its writes are audited with source 'System'. Run exactly one instance (the TrishulJobs
Windows service): the database's unique index still prevents duplicate alerts if two ever overlap.

    uv run trishul-jobs            run until stopped
    uv run trishul-jobs --once     one pass, then exit (diagnostics)
"""

import argparse
import logging

from apscheduler.schedulers.blocking import BlockingScheduler
from sqlalchemy import Engine, select
from sqlalchemy.orm import Session

from trishul_api.config import get_settings
from trishul_api.db import set_audit_context, user_session
from trishul_api.db.engine import create_db_engine
from trishul_api.db.models import AppUser
from trishul_api.modules.alerts.engine import AlertEngine, RunSummary
from trishul_api.modules.alerts.recipients import SYSTEM_USERNAME
from trishul_api.modules.presales.rating_service import RatingService
from trishul_api.modules.presales.snapshot_service import take_snapshot
from trishul_api.modules.service.scheduling.generator import refresh_all
from trishul_api.modules.trk.service import TripService
from trishul_api.secrets import create_secret_provider

log = logging.getLogger("trishul_api.jobs")


def system_user_id(engine: Engine) -> int:
    with Session(engine) as session:  # core.app_user is not filtered by row-level security
        user_id = session.scalar(select(AppUser.id).where(AppUser.username == SYSTEM_USERNAME))
    if user_id is None:
        raise RuntimeError("The 'system' user is missing: run the database migrations (alembic upgrade head).")
    return user_id


def process_alerts(engine: Engine, user_id: int) -> RunSummary:
    """One pass over every active alert rule."""
    with user_session(engine, user_id) as session:
        set_audit_context(session, user_id=user_id, source="System", ip_address=None)
        summary = AlertEngine(session).run_scheduled()
    failed = [r for r in summary.rules if r.error]
    log.info(
        "Alert pass: %d rules, %d raised, %d resolved, %d failed",
        len(summary.rules),
        summary.raised,
        summary.resolved,
        len(failed),
    )
    return summary


def auto_close_trips(engine: Engine, user_id: int, hours: int) -> int:
    """Close trips still running `hours` after they started (Auto closed), so the engineer is not blocked."""
    if hours <= 0:
        return 0
    with user_session(engine, user_id) as session:
        set_audit_context(session, user_id=user_id, source="System", ip_address=None)
        closed = TripService(session).auto_close_stale(user_id, hours)
    if closed:
        log.info("Auto-closed %d trips running over %d hours: %s", len(closed), hours, closed)
    return len(closed)


def pipeline_snapshot(engine: Engine, user_id: int) -> int:
    """Today's pre-sales pipeline snapshot (replaces the day's rows if it ran before)."""
    with user_session(engine, user_id) as session:
        set_audit_context(session, user_id=user_id, source="System", ip_address=None)
        rows = take_snapshot(session)
        session.commit()
    log.info("Pipeline snapshot: %d rows", rows)
    return rows


def pre_sales_ratings(engine: Engine, user_id: int) -> int:
    """Works the rating of every open lead and deal, and this month's activity performance, out again."""
    with user_session(engine, user_id) as session:
        set_audit_context(session, user_id=user_id, source="System", ip_address=None)
        count = RatingService(session).refresh_all()
    log.info("Pre-sales ratings: %d rated", count)
    return count


def service_schedule(engine: Engine, user_id: int) -> int:
    """Checks every machine's planned ASC visits. Does nothing until automatic updates are switched on."""
    with user_session(engine, user_id) as session:
        set_audit_context(session, user_id=user_id, source="System", ip_address=None)
        count = refresh_all(session, user_id)
    log.info("Service schedule: %d changes", count)
    return count


def main() -> None:
    parser = argparse.ArgumentParser(description="Trishul background jobs (alert processing).")
    parser.add_argument("--once", action="store_true", help="run one pass and exit")
    args = parser.parse_args()

    settings = get_settings()
    logging.basicConfig(level=settings.log_level, format="%(asctime)s %(levelname)s %(name)s %(message)s")
    engine = create_db_engine(settings, create_secret_provider(settings))
    user_id = system_user_id(engine)

    if args.once:
        process_alerts(engine, user_id)
        auto_close_trips(engine, user_id, settings.trip_auto_close_hours)
        pipeline_snapshot(engine, user_id)
        pre_sales_ratings(engine, user_id)
        service_schedule(engine, user_id)
        return

    scheduler = BlockingScheduler(timezone="UTC")
    scheduler.add_job(
        process_alerts,
        "interval",
        seconds=settings.alert_job_interval_seconds,
        args=[engine, user_id],
        id="alerts",
        max_instances=1,  # a slow pass is never overlapped by the next one
        coalesce=True,
        next_run_time=None,
    )
    scheduler.add_job(
        auto_close_trips,
        "interval",
        hours=1,
        args=[engine, user_id, settings.trip_auto_close_hours],
        id="trip-auto-close",
        max_instances=1,
        coalesce=True,
    )
    scheduler.add_job(
        pipeline_snapshot,
        "cron",
        hour=18,
        minute=45,  # 18:45 UTC = 00:15 IST: the day's closing pipeline
        args=[engine, user_id],
        id="pipeline-snapshot",
        max_instances=1,
        coalesce=True,
        misfire_grace_time=3600,
    )
    scheduler.add_job(
        pre_sales_ratings,
        "cron",
        hour=19,
        minute=0,  # 19:00 UTC = 00:30 IST, after the pipeline snapshot
        args=[engine, user_id],
        id="pre-sales-ratings",
        max_instances=1,
        coalesce=True,
        misfire_grace_time=3600,
    )
    scheduler.add_job(
        service_schedule,
        "cron",
        hour=19,
        minute=30,  # 19:30 UTC = 01:00 IST, after the ratings
        args=[engine, user_id],
        id="service-schedule",
        max_instances=1,
        coalesce=True,
        misfire_grace_time=3600,
    )
    log.info(
        "TrishulJobs started: alerts every %ss, trip auto-close hourly (%sh), snapshot, ratings and schedule daily",
        settings.alert_job_interval_seconds,
        settings.trip_auto_close_hours,
    )
    process_alerts(engine, user_id)  # first pass straight away
    try:
        scheduler.start()
    except (KeyboardInterrupt, SystemExit):
        log.info("TrishulJobs stopped")


if __name__ == "__main__":
    main()
