"""Lead sources, campaigns and competitors: the pre-sales lists a salesperson picks from."""

from typing import Any, TypeVar

from sqlalchemy import or_, select, union
from sqlalchemy.exc import IntegrityError
from sqlalchemy.orm import Session

from trishul_api.auth import CurrentUser
from trishul_api.common.concurrency import check_row_version
from trishul_api.common.errors import Conflict, NotFound
from trishul_api.db.models import (
    Branch,
    Campaign,
    Competitor,
    District,
    Employee,
    Lead,
    LeadSource,
    LookupType,
    LookupValue,
    MachineModel,
    Opportunity,
    Principal,
    Region,
    SopStage,
)
from trishul_api.modules.inv.common import visible_branch
from trishul_api.modules.presales.common import MASTER_MANAGE, err, now, require, sales_team_employee_ids
from trishul_api.modules.presales.master_schemas import (
    CampaignIn,
    CampaignOut,
    CompetitorIn,
    CompetitorOut,
    LeadSourceIn,
    LeadSourceOut,
    LookupOption,
    ModelOption,
    PresalesFormOptions,
    PresalesOption,
    SourceOption,
)

T = TypeVar("T")


class MasterService:
    def __init__(self, db: Session, actor: CurrentUser) -> None:
        self._db = db
        self._actor = actor

    # ------------------------------------------------------------------ lead sources

    def list_sources(self, include_inactive: bool = False) -> list[LeadSourceOut]:
        statement = select(LeadSource).order_by(LeadSource.name)
        if not include_inactive:
            statement = statement.where(LeadSource.is_active)
        return [LeadSourceOut.model_validate(r) for r in self._db.scalars(statement)]

    def create_source(self, data: LeadSourceIn) -> LeadSourceOut:
        require(self._actor, MASTER_MANAGE, "Managing lead sources needs the pre-sales master permission.")
        code = data.code.upper()
        if self._db.scalar(select(LeadSource.id).where(LeadSource.code == code)) is not None:
            raise err("code", "A lead source with this code already exists.")
        row = LeadSource(
            code=code,
            name=data.name,
            source_type=data.source_type,
            is_active=data.is_active,
            created_by_user_id=self._actor.id,
        )
        return self._save_new(row, LeadSourceOut)

    def update_source(self, source_id: int, expected: bytes, data: LeadSourceIn) -> LeadSourceOut:
        require(self._actor, MASTER_MANAGE, "Managing lead sources needs the pre-sales master permission.")
        row = self._one(LeadSource, source_id, expected)
        code = data.code.upper()
        clash = self._db.scalar(select(LeadSource.id).where(LeadSource.code == code, LeadSource.id != row.id))
        if clash is not None:
            raise err("code", "A lead source with this code already exists.")
        row.code, row.name, row.source_type, row.is_active = code, data.name, data.source_type, data.is_active
        return self._save_changed(row, LeadSourceOut)

    # ------------------------------------------------------------------ campaigns

    def list_campaigns(self, include_inactive: bool = False) -> list[CampaignOut]:
        statement = select(Campaign).order_by(Campaign.start_date.desc(), Campaign.name)
        if not include_inactive:
            statement = statement.where(Campaign.is_active)
        return [CampaignOut.model_validate(r) for r in self._db.scalars(statement)]

    def create_campaign(self, data: CampaignIn) -> CampaignOut:
        require(self._actor, MASTER_MANAGE, "Managing campaigns needs the pre-sales master permission.")
        self._check_campaign(data)
        row = Campaign(created_by_user_id=self._actor.id)
        self._fill_campaign(row, data)
        return self._save_new(row, CampaignOut)

    def update_campaign(self, campaign_id: int, expected: bytes, data: CampaignIn) -> CampaignOut:
        require(self._actor, MASTER_MANAGE, "Managing campaigns needs the pre-sales master permission.")
        row = self._one(Campaign, campaign_id, expected)
        self._check_campaign(data)
        self._fill_campaign(row, data)
        return self._save_changed(row, CampaignOut)

    def _check_campaign(self, data: CampaignIn) -> None:
        if data.start_date and data.end_date and data.end_date < data.start_date:
            raise err("endDate", "The end date can't be before the start date.")
        if data.branch_id is not None and self._db.get(Branch, data.branch_id) is None:
            raise err("branchId", "That branch does not exist.")

    @staticmethod
    def _fill_campaign(row: Campaign, data: CampaignIn) -> None:
        row.name, row.campaign_type, row.branch_id = data.name, data.campaign_type, data.branch_id
        row.start_date, row.end_date, row.budget = data.start_date, data.end_date, data.budget
        row.notes, row.is_active = data.notes, data.is_active

    # ------------------------------------------------------------------ competitors

    def list_competitors(self, include_inactive: bool = False) -> list[CompetitorOut]:
        statement = select(Competitor).order_by(Competitor.name)
        if not include_inactive:
            statement = statement.where(Competitor.is_active)
        return [CompetitorOut.model_validate(r) for r in self._db.scalars(statement)]

    def create_competitor(self, data: CompetitorIn) -> CompetitorOut:
        require(self._actor, MASTER_MANAGE, "Managing competitors needs the pre-sales master permission.")
        if self._db.scalar(select(Competitor.id).where(Competitor.name == data.name)) is not None:
            raise err("name", "A competitor with this name already exists.")
        row = Competitor(name=data.name, notes=data.notes, is_active=data.is_active, created_by_user_id=self._actor.id)
        return self._save_new(row, CompetitorOut)

    def update_competitor(self, competitor_id: int, expected: bytes, data: CompetitorIn) -> CompetitorOut:
        require(self._actor, MASTER_MANAGE, "Managing competitors needs the pre-sales master permission.")
        row = self._one(Competitor, competitor_id, expected)
        clash = self._db.scalar(select(Competitor.id).where(Competitor.name == data.name, Competitor.id != row.id))
        if clash is not None:
            raise err("name", "A competitor with this name already exists.")
        row.name, row.notes, row.is_active = data.name, data.notes, data.is_active
        return self._save_changed(row, CompetitorOut)

    # ------------------------------------------------------------------ form options

    def form_options(self) -> PresalesFormOptions:
        db = self._db
        branch_rows = db.execute(
            select(Branch.id, Branch.name).where(visible_branch(self._actor), Branch.is_active).order_by(Branch.name)
        ).all()
        brand_statement = select(Principal.id, Principal.name).where(Principal.is_active).order_by(Principal.name)
        if self._actor.principal_ids is not None:
            brand_statement = brand_statement.where(Principal.id.in_(self._actor.principal_ids))
        employee_statement = (
            select(Employee.id, Employee.first_name, Employee.last_name)
            .where(Employee.is_active, Employee.status == "Active")
            .order_by(Employee.first_name)
        )
        if self._actor.branch_ids is not None:
            employee_statement = employee_statement.where(Employee.branch_id.in_(self._actor.branch_ids))
        # Leads and deals are given to the sales team; the filters also list whoever owns something already.
        owning = union(
            select(Lead.assigned_to_employee_id.label("employee_id")).where(Lead.assigned_to_employee_id.is_not(None)),
            select(Opportunity.salesperson_employee_id.label("employee_id")),
        ).subquery()
        team = employee_statement.where(Employee.id.in_(sales_team_employee_ids()))
        owners = employee_statement.where(
            or_(Employee.id.in_(sales_team_employee_ids()), Employee.id.in_(select(owning.c.employee_id)))
        )
        return PresalesFormOptions(
            sources=[SourceOption(id=s.id, name=s.name, source_type=s.source_type) for s in self.list_sources()],
            campaigns=[PresalesOption(id=c.id, name=c.name) for c in self.list_campaigns()],
            competitors=[PresalesOption(id=c.id, name=c.name) for c in self.list_competitors()],
            branches=[PresalesOption(id=i, name=n) for i, n in branch_rows],
            brands=[PresalesOption(id=i, name=n) for i, n in db.execute(brand_statement)],
            models=[
                ModelOption(id=i, name=_model_label(code, name), principal_id=p)
                for i, code, name, p in db.execute(
                    select(MachineModel.id, MachineModel.model_code, MachineModel.model_name, MachineModel.principal_id)
                    .where(MachineModel.is_active)
                    .order_by(MachineModel.model_code)
                )
            ],
            districts=[
                PresalesOption(id=i, name=n)
                for i, n in db.execute(
                    select(District.id, District.name).where(District.is_active).order_by(District.name)
                )
            ],
            employees=[
                PresalesOption(id=i, name=f"{first} {last or ''}".strip()) for i, first, last in db.execute(team)
            ],
            owners=[
                PresalesOption(id=i, name=f"{first} {last or ''}".strip()) for i, first, last in db.execute(owners)
            ],
            regions=[
                PresalesOption(id=i, name=n)
                for i, n in db.execute(select(Region.id, Region.name).where(Region.is_active).order_by(Region.name))
            ],
            stages=[
                PresalesOption(id=i, name=f"{seq}. {n}")
                for i, seq, n in db.execute(
                    select(SopStage.id, SopStage.sequence, SopStage.name)
                    .where(SopStage.is_active, SopStage.principal_id.is_(None))
                    .order_by(SopStage.sequence)
                )
            ],
            lost_reasons=self._lookup("LOST_REASON"),
            applications=self._lookup("LEAD_APPLICATION"),
            outcomes=self._lookup("ACTIVITY_OUTCOME"),
        )

    def _lookup(self, type_code: str) -> list[LookupOption]:
        rows = self._db.execute(
            select(LookupValue.id, LookupValue.code, LookupValue.label)
            .join(LookupType, LookupType.id == LookupValue.lookup_type_id)
            .where(LookupType.code == type_code, LookupValue.is_active)
            .order_by(LookupValue.sort_order, LookupValue.label)
        )
        return [LookupOption(id=i, code=c, label=label) for i, c, label in rows]

    # ------------------------------------------------------------------ helpers

    def _one(self, model: Any, row_id: int, expected: bytes) -> Any:
        row = self._db.get(model, row_id)
        if row is None:
            raise NotFound("No such record.")
        check_row_version(row.row_version, expected)
        row.updated_at = now()
        row.updated_by_user_id = self._actor.id
        return row

    def _save_new(self, row: Any, out: type[T]) -> T:
        self._db.add(row)
        return self._commit(row, out)

    def _save_changed(self, row: Any, out: type[T]) -> T:
        return self._commit(row, out)

    def _commit(self, row: Any, out: type[T]) -> T:
        try:
            self._db.flush()
            self._db.commit()
        except IntegrityError as error:
            self._db.rollback()
            raise Conflict("The record could not be saved; it clashes with an existing one.") from error
        self._db.refresh(row)
        return out.model_validate(row)  # type: ignore[attr-defined,no-any-return]


def _model_label(code: str, name: str) -> str:
    """"EX-210 Excavator 210"; just the name when it already says the code (EX-200 PRIME) or the code is a stand-in."""
    name = (name or "").strip()
    if not name or code.upper().startswith("ANY-"):
        return name or code
    return name if code.lower() in name.lower() else f"{code} {name}".strip()
