"""core.machine_unit.warranty_type (migration 0113). Hand-written until the model generator is re-run; the generated
MachineUnit class stays untouched.

Deferred: only read where it is asked for, so the many other screens that load machines don't depend on it.
"""

from typing import Literal

import sqlalchemy as sa
from sqlalchemy.orm import deferred

from trishul_api.db.models.generated.core import MachineUnit

WarrantyType = Literal["Standard", "Extended"]

if "warranty_type" not in MachineUnit.__table__.c:
    MachineUnit.warranty_type = deferred(sa.Column("warranty_type", sa.NVARCHAR(20), nullable=True))

__all__ = ["WarrantyType"]
