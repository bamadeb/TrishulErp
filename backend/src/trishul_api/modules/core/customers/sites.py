"""Customer sites (core.customer_site) for service: offices, operating sites and projects of a customer, with
their GPS location, and where each machine works (core.machine_unit.customer_site_id + core.machine_site_history).

The same table holds sales' customer branches (billing and delivery addresses, see modules/sal); those are
Office sites. Service adds operating sites and projects and their locations. GSTIN, billing address and
branch code stay with the sales screen and are not touched here.

A machine's site changes only through move_machine(), which closes the open history row and opens a new
one, so the machine's past locations are kept. Trip arrival (modules/trk) already uses the site's location
to tell when an engineer has reached it.
"""

import datetime as dt
from decimal import Decimal
from typing import Any

from pydantic import Field
from sqlalchemy import ColumnElement, case, func, select
from sqlalchemy.orm import Session, aliased

from trishul_api.common.concurrency import check_row_version
from trishul_api.common.errors import ApiError, NotFound
from trishul_api.common.schemas import ApiModel, InputModel, RowVersion, UtcDateTime
from trishul_api.db.models import (
    AppUser,
    Customer,
    CustomerSite,
    Employee,
    MachineSiteHistory,
    MachineUnit,
    ServiceCall,
    State,
)
from trishul_api.db.models.customer_site import SiteMoveSource, SiteType

PHONE_PATTERN = r"^[0-9+\-() ]{6,15}$"
# A phone reading worse than this is not good enough to mark a site: the engineer is asked to wait for a fix.
MAX_LOCATION_ACCURACY_M = 100


class CustomerSiteOut(ApiModel):
    id: int
    customer_id: int
    site_name: str
    site_type: SiteType
    address: str
    state_id: int | None
    state_name: str | None
    latitude: float | None
    longitude: float | None
    location_set_at: UtcDateTime | None = Field(description="When the GPS location was saved; null if never.")
    location_set_by_name: str | None
    location_accuracy_m: float | None
    site_contact_name: str | None
    site_contact_phone: str | None
    is_default: bool
    is_active: bool
    machine_count: int = Field(0, description="Active machines placed at this site.")
    row_version: RowVersion


class CustomerSiteCreate(InputModel):
    site_name: str = Field(min_length=1, max_length=120, description="Site, project or office name.")
    site_type: SiteType = "Site"
    address: str = Field(min_length=1, max_length=500, description="Village / town, district: enough to find it.")
    state_id: int | None = None
    latitude: float | None = Field(None, ge=-90, le=90)
    longitude: float | None = Field(None, ge=-180, le=180)
    site_contact_name: str | None = Field(None, max_length=100)
    site_contact_phone: str | None = Field(None, pattern=PHONE_PATTERN, max_length=15)


class CustomerSiteUpdate(InputModel):
    """Only the fields sent are changed. Send latitude and longitude together; null both to clear them."""

    site_name: str | None = Field(None, min_length=1, max_length=120)
    site_type: SiteType | None = None
    address: str | None = Field(None, min_length=1, max_length=500)
    state_id: int | None = None
    latitude: float | None = Field(None, ge=-90, le=90)
    longitude: float | None = Field(None, ge=-180, le=180)
    site_contact_name: str | None = Field(None, max_length=100)
    site_contact_phone: str | None = Field(None, pattern=PHONE_PATTERN, max_length=15)
    is_active: bool | None = None


class SiteLocation(InputModel):
    """The phone's position while standing at the site."""

    latitude: float = Field(ge=-90, le=90)
    longitude: float = Field(ge=-180, le=180)
    accuracy_m: float | None = Field(None, ge=0, description="The phone's reported accuracy in metres.")


class MachineSiteHistoryItem(ApiModel):
    id: int
    customer_site_id: int | None
    site_name: str | None = Field(description="Null: the machine was not at any site (taken off its site).")
    site_type: SiteType | None
    from_at: UtcDateTime
    to_at: UtcDateTime | None = Field(description="Null: where the machine is now.")
    source: SiteMoveSource
    reason: str | None
    service_call_id: int | None
    call_no: str | None
    moved_by_name: str | None


def _now() -> dt.datetime:
    return dt.datetime.now(dt.UTC).replace(tzinfo=None)


def _user_name(user: Any, employee: Any) -> ColumnElement[str]:
    """The employee's name, or else the login name."""
    return func.coalesce(func.nullif(func.concat_ws(" ", employee.first_name, employee.last_name), ""), user.username)


def _machine_count() -> ColumnElement[int]:
    return (
        select(func.count(MachineUnit.id))
        .where(MachineUnit.customer_site_id == CustomerSite.id, MachineUnit.is_active)
        .correlate(CustomerSite)
        .scalar_subquery()
    )


class CustomerSites:
    def __init__(self, db: Session, actor_id: int | None) -> None:
        self._db = db
        self._actor_id = actor_id

    # ------------------------------------------------------------------ reads

    def for_customer(self, customer_id: int, include_inactive: bool = False) -> list[CustomerSiteOut]:
        self._require_customer(customer_id)
        setter, setter_employee = aliased(AppUser), aliased(Employee)
        statement = (
            select(
                CustomerSite.id,
                CustomerSite.customer_id,
                CustomerSite.site_name,
                CustomerSite.site_type,  # type: ignore[attr-defined]
                CustomerSite.address,
                CustomerSite.state_id,
                State.name.label("state_name"),
                CustomerSite.latitude,
                CustomerSite.longitude,
                CustomerSite.location_set_at,  # type: ignore[attr-defined]
                _user_name(setter, setter_employee).label("location_set_by_name"),
                CustomerSite.location_accuracy_m,  # type: ignore[attr-defined]
                CustomerSite.site_contact_name,
                CustomerSite.site_contact_phone,
                CustomerSite.is_default,
                CustomerSite.is_active,
                _machine_count().label("machine_count"),
                CustomerSite.row_version,
            )
            .outerjoin(State, State.id == CustomerSite.state_id)
            .outerjoin(setter, setter.id == CustomerSite.location_set_by_user_id)  # type: ignore[attr-defined]
            .outerjoin(setter_employee, setter_employee.id == setter.employee_id)
            .where(CustomerSite.customer_id == customer_id)
        )
        if not include_inactive:
            statement = statement.where(CustomerSite.is_active)
        # Operating sites first (where engineers go), then projects, then offices; by name within each.
        order = case((CustomerSite.site_type == "Site", 0), (CustomerSite.site_type == "Project", 1), else_=2)  # type: ignore[attr-defined]
        statement = statement.order_by(CustomerSite.is_active.desc(), order, CustomerSite.site_name, CustomerSite.id)
        return [CustomerSiteOut.model_validate(row) for row in self._db.execute(statement).mappings()]

    def one(self, site_id: int) -> CustomerSiteOut:
        site = self.require(site_id)
        return next(s for s in self.for_customer(site.customer_id, include_inactive=True) if s.id == site_id)

    def require(self, site_id: int) -> CustomerSite:
        site = self._db.get(CustomerSite, site_id)
        if site is None:
            raise NotFound("Customer site not found.")
        return site

    def site_of_customer(self, site_id: int, customer_id: int, field: str = "customerSiteId") -> CustomerSite:
        """An active site of this customer, or a validation error on `field`."""
        site = self._db.get(CustomerSite, site_id)
        if site is None or not site.is_active:
            raise ApiError("That site doesn't exist.", errors={field: [f"Unknown or inactive site {site_id}"]})
        if site.customer_id != customer_id:
            raise ApiError("That site belongs to another customer.", errors={field: ["Not this customer's site."]})
        return site

    # ------------------------------------------------------------------ writes (the caller commits)

    def create(self, customer_id: int, data: CustomerSiteCreate) -> CustomerSite:
        self._require_customer(customer_id, active=True)
        self._check_state(data.state_id)
        self._check_pair(data.latitude, data.longitude, sent=True)
        self._check_unique_name(customer_id, data.site_name.strip(), None)
        now = _now()
        site = CustomerSite(
            customer_id=customer_id,
            site_name=data.site_name.strip(),
            address=data.address.strip(),
            state_id=data.state_id,
            latitude=_dec(data.latitude),
            longitude=_dec(data.longitude),
            site_contact_name=data.site_contact_name,
            site_contact_phone=data.site_contact_phone,
            # The first address of a customer is the default one sales documents use, as in sales.
            is_default=self._db.scalar(
                select(CustomerSite.id).where(CustomerSite.customer_id == customer_id, CustomerSite.is_active).limit(1)
            )
            is None,
            created_by_user_id=self._actor_id,
        )
        site.site_type = data.site_type  # type: ignore[attr-defined]
        if data.latitude is not None:
            site.location_set_at = now  # type: ignore[attr-defined]
            site.location_set_by_user_id = self._actor_id  # type: ignore[attr-defined]
        self._db.add(site)
        self._db.flush()
        return site

    def update(self, site_id: int, expected: bytes, data: CustomerSiteUpdate) -> CustomerSite:
        site = self.require(site_id)
        check_row_version(site.row_version, expected)
        changed = data.model_fields_set
        for field in ("site_name", "site_type", "address", "is_active"):
            if field in changed and getattr(data, field) is None:
                raise ApiError("This field can't be empty.", errors={_camel(field): ["Required."]})
        if "site_name" in changed and data.site_name:
            self._check_unique_name(site.customer_id, data.site_name.strip(), site.id)
            site.site_name = data.site_name.strip()
        if "address" in changed and data.address:
            site.address = data.address.strip()
        if "site_type" in changed:
            site.site_type = data.site_type  # type: ignore[attr-defined]
        if "state_id" in changed:
            self._check_state(data.state_id)
            site.state_id = data.state_id
        if "latitude" in changed or "longitude" in changed:
            self._check_pair(data.latitude, data.longitude, sent="latitude" in changed and "longitude" in changed)
            site.latitude, site.longitude = _dec(data.latitude), _dec(data.longitude)
            site.location_set_at = _now() if data.latitude is not None else None  # type: ignore[attr-defined]
            site.location_set_by_user_id = self._actor_id if data.latitude is not None else None  # type: ignore[attr-defined]
            site.location_accuracy_m = None  # type: ignore[attr-defined]  # typed in at the office
        for field in ("site_contact_name", "site_contact_phone"):
            if field in changed:
                setattr(site, field, getattr(data, field))
        if "is_active" in changed and data.is_active is False and site.is_active:
            in_use = self._db.scalar(
                select(func.count(MachineUnit.id)).where(MachineUnit.customer_site_id == site.id, MachineUnit.is_active)
            )
            if in_use:
                raise ApiError(
                    f"{in_use} machine(s) are still at this site. Move them first.",
                    errors={"isActive": ["Machines are at this site."]},
                )
            site.is_active = False
        elif "is_active" in changed and data.is_active:
            site.is_active = True
        site.updated_at = _now()
        site.updated_by_user_id = self._actor_id
        self._db.flush()
        return site

    def set_location(self, site: CustomerSite, location: SiteLocation, *, replace: bool) -> bool:
        """Save the phone's position as the site's location. Returns False (and changes nothing) when the site
        already has one and `replace` is not asked for."""
        if location.accuracy_m is not None and location.accuracy_m > MAX_LOCATION_ACCURACY_M:
            raise ApiError(
                f"GPS accuracy is {location.accuracy_m:.0f} m. Wait for a better fix (under "
                f"{MAX_LOCATION_ACCURACY_M} m) before saving the site's location.",
                errors={"accuracyM": [f"Over {MAX_LOCATION_ACCURACY_M} m."]},
            )
        if site.latitude is not None and not replace:
            return False
        site.latitude, site.longitude = _dec(location.latitude), _dec(location.longitude)
        site.location_set_at = _now()  # type: ignore[attr-defined]
        site.location_set_by_user_id = self._actor_id  # type: ignore[attr-defined]
        site.location_accuracy_m = (  # type: ignore[attr-defined]
            Decimal(str(round(location.accuracy_m, 1))) if location.accuracy_m is not None else None
        )
        site.updated_at = _now()
        site.updated_by_user_id = self._actor_id
        return True

    def move_machine(
        self,
        machine: MachineUnit,
        site_id: int | None,
        source: SiteMoveSource,
        *,
        reason: str | None = None,
        call_id: int | None = None,
    ) -> bool:
        """Put the machine at a site of its owner (or take it off any site), keeping the history. Returns
        whether anything changed."""
        if site_id is not None and machine.customer_id is not None:
            self.site_of_customer(site_id, machine.customer_id)
        if site_id == machine.customer_site_id:
            return False
        now = _now()
        open_rows = self._db.scalars(
            select(MachineSiteHistory).where(
                MachineSiteHistory.machine_unit_id == machine.id, MachineSiteHistory.to_at.is_(None)
            )
        ).all()
        if not open_rows and machine.customer_site_id is not None:
            # Placed before history was kept: record that stay so the move below has something to follow.
            self._db.add(
                MachineSiteHistory(
                    machine_unit_id=machine.id,
                    customer_site_id=machine.customer_site_id,
                    from_at=machine.updated_at or machine.created_at or now,
                    to_at=now,
                    source="Office",
                    reason="Site before history was kept",
                    created_by_user_id=self._actor_id,
                )
            )
        for row in open_rows:
            row.to_at = now
            row.updated_at = now
            row.updated_by_user_id = self._actor_id
        self._db.add(
            MachineSiteHistory(
                machine_unit_id=machine.id,
                customer_site_id=site_id,
                from_at=now,
                source=source,
                reason=(reason or "").strip() or None,
                service_call_id=call_id,
                created_by_user_id=self._actor_id,
            )
        )
        machine.customer_site_id = site_id
        machine.updated_at = now
        machine.updated_by_user_id = self._actor_id
        return True

    def machine_history(self, machine_id: int) -> list[MachineSiteHistoryItem]:
        mover, mover_employee = aliased(AppUser), aliased(Employee)
        rows = self._db.execute(
            select(
                MachineSiteHistory.id,
                MachineSiteHistory.customer_site_id,
                CustomerSite.site_name,
                CustomerSite.site_type,  # type: ignore[attr-defined]
                MachineSiteHistory.from_at,
                MachineSiteHistory.to_at,
                MachineSiteHistory.source,
                MachineSiteHistory.reason,
                MachineSiteHistory.service_call_id,
                ServiceCall.call_no,
                _user_name(mover, mover_employee).label("moved_by_name"),
            )
            .outerjoin(CustomerSite, CustomerSite.id == MachineSiteHistory.customer_site_id)
            .outerjoin(ServiceCall, ServiceCall.id == MachineSiteHistory.service_call_id)
            .outerjoin(mover, mover.id == MachineSiteHistory.created_by_user_id)
            .outerjoin(mover_employee, mover_employee.id == mover.employee_id)
            .where(MachineSiteHistory.machine_unit_id == machine_id)
            .order_by(MachineSiteHistory.from_at.desc(), MachineSiteHistory.id.desc())
        ).mappings()
        return [MachineSiteHistoryItem.model_validate(row) for row in rows]

    # ------------------------------------------------------------------ checks

    def _require_customer(self, customer_id: int, active: bool = False) -> None:
        statement = select(Customer.id).where(Customer.id == customer_id)
        if active:
            statement = statement.where(Customer.is_active)
        if self._db.scalar(statement.limit(1)) is None:
            raise NotFound("Customer not found.")

    def _check_state(self, state_id: int | None) -> None:
        if state_id is not None and self._db.get(State, state_id) is None:
            raise ApiError("That state doesn't exist.", errors={"stateId": [f"Unknown state {state_id}"]})

    def _check_unique_name(self, customer_id: int, name: str, site_id: int | None) -> None:
        clash = self._db.scalar(
            select(CustomerSite.id)
            .where(
                CustomerSite.customer_id == customer_id,
                CustomerSite.site_name == name,
                CustomerSite.id != (site_id or 0),
            )
            .limit(1)
        )
        if clash is not None:
            raise ApiError(
                f"This customer already has a site named '{name}'.", errors={"siteName": ["Name already used."]}
            )

    @staticmethod
    def _check_pair(latitude: float | None, longitude: float | None, *, sent: bool) -> None:
        """Latitude and longitude come together: both set, or both null to clear."""
        if not sent or (latitude is None) != (longitude is None):
            raise ApiError("Send latitude and longitude together.", errors={"latitude": ["Needs longitude too."]})


def _dec(value: float | None) -> Decimal | None:
    return Decimal(str(round(value, 6))) if value is not None else None


def _camel(name: str) -> str:
    head, *rest = name.split("_")
    return head + "".join(part.title() for part in rest)
