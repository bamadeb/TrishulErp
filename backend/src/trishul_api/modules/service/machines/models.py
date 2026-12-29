"""Machine models master (core.machine_model): the list behind the Model dropdown on Add machine.

Models were only ever added by the initial load, the ASC Excel import (an unknown model is added) and the generic
Pre-Sales entries. This screen lets a service admin add, correct and retire them.

Rules:
- The model code is unique across all brands (database key), compared without case.
- A model's brand can't change once machines use it: each machine copies its brand from the model.
- A retired (inactive) model drops out of the dropdowns; machines already of that model keep it.
- 'UNMAPPED' (Model not yet identified) is what the ASC import uses when a row has no model: it can't be retired
  and its code can't change.
"""

from datetime import UTC, datetime
from decimal import Decimal
from typing import Literal, get_args

from pydantic import Field
from sqlalchemy import func, or_, select
from sqlalchemy.exc import IntegrityError
from sqlalchemy.orm import Session

from trishul_api.auth import CurrentUser, RequestScope
from trishul_api.common.concurrency import check_row_version
from trishul_api.common.errors import AlreadyExists, ApiError, NotFound
from trishul_api.common.schemas import ApiModel, InputModel, RowVersion
from trishul_api.db.models import MachineModel, MachineUnit, Principal
from trishul_api.db.models.generated.core import MachineModelProductLine

UNMAPPED_CODE = "UNMAPPED"
PRODUCT_LINES: tuple[str, ...] = get_args(MachineModelProductLine)


class MachineModelQuery(ApiModel):
    status: Literal["active", "inactive", "all"] = "active"
    q: str | None = Field(None, max_length=100, description="Part of the code or name.")


class MachineModelItem(ApiModel):
    id: int
    model_code: str
    model_name: str
    product_line: MachineModelProductLine
    principal_id: int
    brand_name: str | None
    operating_weight_kg: Decimal | None
    engine_model: str | None
    default_warranty_months: int | None
    default_warranty_hours: int | None
    machine_count: int = Field(description="Machines of this model (any status).")
    is_active: bool
    row_version: RowVersion


class MachineModelIn(InputModel):
    model_code: str = Field(min_length=1, max_length=20, description="Unique code, e.g. EX-200 INFRA.")
    model_name: str = Field(min_length=1, max_length=100)
    product_line: MachineModelProductLine
    principal_id: int = Field(gt=0, description="Brand.")
    operating_weight_kg: Decimal | None = Field(None, gt=0, max_digits=10, decimal_places=2)
    engine_model: str | None = Field(None, max_length=40)
    default_warranty_months: int | None = Field(None, ge=0, le=600)
    default_warranty_hours: int | None = Field(None, ge=0, le=1_000_000)


class MachineModelBrandOption(ApiModel):
    id: int
    name: str


class MachineModelFormOptions(ApiModel):
    brands: list[MachineModelBrandOption]
    product_lines: list[str]


def _now() -> datetime:
    return datetime.now(UTC).replace(tzinfo=None)


class MachineModels:
    def __init__(self, db: Session, actor: CurrentUser) -> None:
        self._db = db
        self._actor = actor

    # ------------------------------------------------------------------ reads

    def search(self, scope: RequestScope, query: MachineModelQuery) -> list[MachineModelItem]:
        statement = select(MachineModel)
        if query.status != "all":
            statement = statement.where(MachineModel.is_active == (query.status == "active"))
        if scope.principal_id is not None:
            statement = statement.where(MachineModel.principal_id == scope.principal_id)
        if query.q:
            like = f"%{query.q.strip()}%"
            statement = statement.where(or_(MachineModel.model_code.like(like), MachineModel.model_name.like(like)))
        models = [
            m
            for m in self._db.scalars(statement.order_by(MachineModel.product_line, MachineModel.model_code))
            if self._actor.can_see_principal(m.principal_id)
        ]
        counts = self._machine_counts([m.id for m in models])
        brands = self._brand_names()
        return [_item(m, brands, counts.get(m.id, 0)) for m in models]

    def form_options(self) -> MachineModelFormOptions:
        return MachineModelFormOptions(
            brands=[
                MachineModelBrandOption(id=i, name=n)
                for i, n in sorted(self._brand_names(active_only=True).items(), key=lambda kv: kv[1])
                if self._actor.can_see_principal(i)
            ],
            product_lines=list(PRODUCT_LINES),
        )

    # ------------------------------------------------------------------ writes

    def create(self, data: MachineModelIn) -> MachineModelItem:
        self._check_brand(data.principal_id)
        code = data.model_code.upper()
        self._check_code_free(code, None)
        model = MachineModel(created_by_user_id=self._actor.id)
        self._apply(model, data, code)
        self._db.add(model)
        self._save(code)
        return self._item(model)

    def update(self, model_id: int, expected_row_version: bytes, data: MachineModelIn) -> MachineModelItem:
        model = self._require(model_id)
        check_row_version(model.row_version, expected_row_version)
        code = data.model_code.upper()
        if model.model_code == UNMAPPED_CODE and code != UNMAPPED_CODE:
            raise ApiError(
                "The code of 'Model not yet identified' can't change: the ASC import looks it up by this code.",
                errors={"modelCode": ["Keep UNMAPPED."]},
            )
        if data.principal_id != model.principal_id:
            self._check_brand(data.principal_id)
            used = self._machine_counts([model.id]).get(model.id, 0)
            if used:
                raise ApiError(
                    f"{used} machine(s) are of this model, so its brand can't change. Add a new model instead.",
                    errors={"principalId": ["Machines use this model."]},
                )
        if code != model.model_code.upper():
            self._check_code_free(code, model.id)
        self._apply(model, data, code)
        model.updated_at = _now()
        model.updated_by_user_id = self._actor.id
        self._save(code)
        return self._item(model)

    def set_active(self, model_id: int, active: bool) -> MachineModelItem:
        model = self._require(model_id)
        if model.is_active != active:
            if not active and model.model_code == UNMAPPED_CODE:
                raise ApiError("'Model not yet identified' is used by the ASC import and can't be retired.")
            if active:
                self._check_brand(model.principal_id)
            model.is_active = active
            model.updated_at = _now()
            model.updated_by_user_id = self._actor.id
            self._db.commit()
        return self._item(model)

    # ------------------------------------------------------------------ helpers

    def _apply(self, model: MachineModel, data: MachineModelIn, code: str) -> None:
        model.model_code = code
        model.model_name = data.model_name
        model.product_line = data.product_line
        model.principal_id = data.principal_id
        model.operating_weight_kg = data.operating_weight_kg
        model.engine_model = data.engine_model or None
        model.default_warranty_months = data.default_warranty_months
        model.default_warranty_hours = data.default_warranty_hours

    def _save(self, code: str) -> None:
        try:
            self._db.commit()
        except IntegrityError as error:  # two people adding the same code at once
            self._db.rollback()
            raise AlreadyExists(f"Model code '{code}' is already in use.") from error

    def _require(self, model_id: int) -> MachineModel:
        model = self._db.get(MachineModel, model_id)
        if model is None or not self._actor.can_see_principal(model.principal_id):
            raise NotFound("Machine model not found.")
        return model

    def _check_brand(self, principal_id: int) -> None:
        brand = self._db.get(Principal, principal_id)
        if brand is None or not brand.is_active or not self._actor.can_see_principal(principal_id):
            raise ApiError("Choose one of your brands.", errors={"principalId": ["Unknown or not one of your brands."]})

    def _check_code_free(self, code: str, model_id: int | None) -> None:
        statement = select(MachineModel.id).where(func.upper(MachineModel.model_code) == code)
        if model_id is not None:
            statement = statement.where(MachineModel.id != model_id)
        if self._db.scalars(statement.limit(1)).first() is not None:
            raise AlreadyExists(f"Model code '{code}' is already in use (codes are unique across brands).")

    def _machine_counts(self, model_ids: list[int]) -> dict[int, int]:
        if not model_ids:
            return {}
        rows = self._db.execute(
            select(MachineUnit.model_id, func.count())
            .where(MachineUnit.model_id.in_(model_ids))
            .group_by(MachineUnit.model_id)
        ).all()
        return {model_id: count for model_id, count in rows}

    def _brand_names(self, *, active_only: bool = False) -> dict[int, str]:
        statement = select(Principal.id, Principal.name)
        if active_only:
            statement = statement.where(Principal.is_active)
        return {i: n for i, n in self._db.execute(statement).all()}

    def _item(self, model: MachineModel) -> MachineModelItem:
        self._db.refresh(model)
        return _item(model, self._brand_names(), self._machine_counts([model.id]).get(model.id, 0))


def _item(model: MachineModel, brands: dict[int, str], machine_count: int) -> MachineModelItem:
    return MachineModelItem(
        id=model.id,
        model_code=model.model_code,
        model_name=model.model_name,
        product_line=model.product_line,
        principal_id=model.principal_id,
        brand_name=brands.get(model.principal_id),
        operating_weight_kg=model.operating_weight_kg,
        engine_model=model.engine_model,
        default_warranty_months=model.default_warranty_months,
        default_warranty_hours=model.default_warranty_hours,
        machine_count=machine_count,
        is_active=model.is_active,
        row_version=model.row_version,
    )
