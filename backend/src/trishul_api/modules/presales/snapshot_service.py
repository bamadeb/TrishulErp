"""The daily pipeline snapshot: open deals counted and valued per brand, branch, salesperson and SOP stage.

pre.pipeline_snapshot keeps one set of rows per day so the pipeline report can draw a trend. Taking a day's snapshot
again replaces that day's rows, so the job and a manual run never double count.
"""

from collections import defaultdict
from datetime import date
from decimal import Decimal

from sqlalchemy import delete, select
from sqlalchemy.orm import Session

from trishul_api.db.models import Opportunity, PipelineSnapshot
from trishul_api.modules.presales.common import now

ZERO = Decimal(0)


def take_snapshot(db: Session, day: date | None = None) -> int:
    """Writes the day's rows and returns how many. The caller commits."""
    day = day or date.today()
    stamp = now()
    groups: dict[tuple[int, int, int, int], dict[str, object]] = defaultdict(
        lambda: {"count": 0, "value": ZERO, "weighted": ZERO, "ages": []}
    )
    for opp in db.scalars(
        select(Opportunity).where(
            Opportunity.is_active, Opportunity.status == "Open", Opportunity.current_sop_stage_id.is_not(None)
        )
    ):
        bucket = groups[(opp.principal_id, opp.branch_id, opp.salesperson_employee_id, opp.current_sop_stage_id)]
        value = opp.estimated_value or ZERO
        bucket["count"] += 1  # type: ignore[operator]
        bucket["value"] += value  # type: ignore[operator]
        bucket["weighted"] += value * (opp.probability_pct or ZERO) / 100  # type: ignore[operator]
        if opp.stage_entered_at is not None:
            bucket["ages"].append(max((stamp - opp.stage_entered_at).days, 0))  # type: ignore[attr-defined]
    db.execute(delete(PipelineSnapshot).where(PipelineSnapshot.snapshot_date == day))
    for (principal_id, branch_id, employee_id, stage_id), b in groups.items():
        ages: list[int] = b["ages"]  # type: ignore[assignment]
        db.add(
            PipelineSnapshot(
                snapshot_date=day,
                principal_id=principal_id,
                branch_id=branch_id,
                salesperson_employee_id=employee_id,
                sop_stage_id=stage_id,
                opportunity_count=b["count"],
                pipeline_value=b["value"],
                weighted_value=Decimal(b["weighted"]).quantize(Decimal("0.01")),  # type: ignore[arg-type]
                avg_age_days=(Decimal(sum(ages)) / len(ages)).quantize(Decimal("0.1")) if ages else None,
            )
        )
    db.flush()
    return len(groups)
