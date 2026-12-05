"""The pre-sale SOP: ordered stages, each with the tasks that must be done before a deal moves on.

A brand with its own stages uses them; every other brand uses the default set (principal empty).
"""

from sqlalchemy import select
from sqlalchemy.exc import IntegrityError
from sqlalchemy.orm import Session

from trishul_api.auth import CurrentUser
from trishul_api.common.concurrency import check_row_version
from trishul_api.common.errors import Conflict, NotFound
from trishul_api.db.models import Principal, SopChecklistItem, SopStage
from trishul_api.modules.presales.common import SOP_MANAGE, err, now, require
from trishul_api.modules.presales.sop_schemas import SopItemIn, SopItemOut, SopStageIn, SopStageOut


def stages_for_brand(db: Session, principal_id: int | None, *, active_only: bool = True) -> list[SopStage]:
    """The SOP a deal of this brand follows: the brand's own stages, else the default set."""
    for brand in ([principal_id] if principal_id is not None else []) + [None]:
        statement = select(SopStage).where(
            SopStage.principal_id == brand if brand is not None else SopStage.principal_id.is_(None)
        )
        if active_only:
            statement = statement.where(SopStage.is_active)
        rows = list(db.scalars(statement.order_by(SopStage.sequence)))
        if rows:
            return rows
    return []


def items_for_stage(db: Session, stage_id: int, *, active_only: bool = True) -> list[SopChecklistItem]:
    statement = select(SopChecklistItem).where(SopChecklistItem.sop_stage_id == stage_id)
    if active_only:
        statement = statement.where(SopChecklistItem.is_active)
    return list(db.scalars(statement.order_by(SopChecklistItem.sequence, SopChecklistItem.id)))


class SopService:
    def __init__(self, db: Session, actor: CurrentUser) -> None:
        self._db = db
        self._actor = actor

    def list(self, principal_id: int | None, include_inactive: bool = False) -> list[SopStageOut]:
        statement = select(SopStage).order_by(SopStage.principal_id, SopStage.sequence)
        if principal_id is not None:
            statement = statement.where(SopStage.principal_id == principal_id)
        if not include_inactive:
            statement = statement.where(SopStage.is_active)
        names = dict(self._db.execute(select(Principal.id, Principal.name)).all())
        return [self._out(stage, names, include_inactive) for stage in self._db.scalars(statement)]

    def create_stage(self, data: SopStageIn) -> SopStageOut:
        require(self._actor, SOP_MANAGE, "Changing the SOP needs the SOP permission.")
        self._check_stage(data, None)
        stage = SopStage(created_by_user_id=self._actor.id)
        self._fill_stage(stage, data)
        self._db.add(stage)
        return self._commit_stage(stage)

    def update_stage(self, stage_id: int, expected: bytes, data: SopStageIn) -> SopStageOut:
        require(self._actor, SOP_MANAGE, "Changing the SOP needs the SOP permission.")
        stage = self._stage(stage_id, expected)
        self._check_stage(data, stage.id)
        self._fill_stage(stage, data)
        return self._commit_stage(stage)

    def create_item(self, data: SopItemIn) -> SopItemOut:
        require(self._actor, SOP_MANAGE, "Changing the SOP needs the SOP permission.")
        if self._db.get(SopStage, data.sop_stage_id) is None:
            raise err("sopStageId", "That stage does not exist.")
        item = SopChecklistItem(created_by_user_id=self._actor.id)
        self._fill_item(item, data)
        self._db.add(item)
        return self._commit_item(item)

    def update_item(self, item_id: int, expected: bytes, data: SopItemIn) -> SopItemOut:
        require(self._actor, SOP_MANAGE, "Changing the SOP needs the SOP permission.")
        item = self._db.get(SopChecklistItem, item_id)
        if item is None:
            raise NotFound("No such task.")
        check_row_version(item.row_version, expected)
        if data.sop_stage_id != item.sop_stage_id:
            raise err("sopStageId", "A task can't move to another stage; add it there instead.")
        self._fill_item(item, data)
        item.updated_at, item.updated_by_user_id = now(), self._actor.id
        return self._commit_item(item)

    # ------------------------------------------------------------------ helpers

    def _stage(self, stage_id: int, expected: bytes) -> SopStage:
        stage = self._db.get(SopStage, stage_id)
        if stage is None:
            raise NotFound("No such stage.")
        check_row_version(stage.row_version, expected)
        stage.updated_at, stage.updated_by_user_id = now(), self._actor.id
        return stage

    def _check_stage(self, data: SopStageIn, own_id: int | None) -> None:
        if data.principal_id is not None and self._db.get(Principal, data.principal_id) is None:
            raise err("principalId", "That brand does not exist.")
        same_brand = (
            SopStage.principal_id == data.principal_id
            if data.principal_id is not None
            else SopStage.principal_id.is_(None)
        )
        for column, value, field, label in (
            (SopStage.sequence, data.sequence, "sequence", "position"),
            (SopStage.code, data.code.upper(), "code", "code"),
        ):
            clash = self._db.scalar(
                select(SopStage.id).where(same_brand, column == value, SopStage.id != (own_id or 0))
            )
            if clash is not None:
                raise err(field, f"Another stage of this SOP already has that {label}.")

    @staticmethod
    def _fill_stage(stage: SopStage, data: SopStageIn) -> None:
        stage.principal_id, stage.sequence, stage.code = data.principal_id, data.sequence, data.code.upper()
        stage.name, stage.expected_days = data.name, data.expected_days
        stage.is_mandatory, stage.is_active = data.is_mandatory, data.is_active

    @staticmethod
    def _fill_item(item: SopChecklistItem, data: SopItemIn) -> None:
        item.sop_stage_id, item.sequence, item.item_text = data.sop_stage_id, data.sequence, data.item_text
        item.requires_attachment, item.is_mandatory, item.is_active = (
            data.requires_attachment,
            data.is_mandatory,
            data.is_active,
        )

    def _out(self, stage: SopStage, names: dict[int, str], include_inactive: bool) -> SopStageOut:
        return SopStageOut(
            id=stage.id,
            principal_id=stage.principal_id,
            principal_name=names.get(stage.principal_id) if stage.principal_id else None,
            sequence=stage.sequence,
            code=stage.code,
            name=stage.name,
            expected_days=stage.expected_days,
            is_mandatory=stage.is_mandatory,
            is_active=stage.is_active,
            items=[
                SopItemOut.model_validate(i)
                for i in items_for_stage(self._db, stage.id, active_only=not include_inactive)
            ],
            row_version=stage.row_version,
        )

    def _commit_stage(self, stage: SopStage) -> SopStageOut:
        self._flush()
        names = dict(self._db.execute(select(Principal.id, Principal.name)).all())
        self._db.refresh(stage)
        return self._out(stage, names, True)

    def _commit_item(self, item: SopChecklistItem) -> SopItemOut:
        self._flush()
        self._db.refresh(item)
        return SopItemOut.model_validate(item)

    def _flush(self) -> None:
        try:
            self._db.flush()
            self._db.commit()
        except IntegrityError as error:
            self._db.rollback()
            raise Conflict("That clashes with an existing stage or task.") from error
