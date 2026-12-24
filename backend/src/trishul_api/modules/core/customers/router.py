from typing import Annotated

from fastapi import APIRouter, Depends, Path, Query, Response

from trishul_api.auth import CurrentUserDep, DbSession, require_permission
from trishul_api.common.concurrency import if_match_row_version
from trishul_api.common.errors import CONCURRENCY_RESPONSES, NOT_FOUND_RESPONSE
from trishul_api.common.schemas import Page
from trishul_api.modules.core.customers.repository import CustomerRepository
from trishul_api.modules.core.customers.schemas import (
    CustomerCreate,
    CustomerDetail,
    CustomerFormOptions,
    CustomerListItem,
    CustomerQuery,
    CustomerUpdate,
)
from trishul_api.modules.core.customers.service import CustomerService
from trishul_api.modules.core.customers.sites import (
    CustomerSiteCreate,
    CustomerSiteOut,
    CustomerSites,
    CustomerSiteUpdate,
)

router = APIRouter(prefix="/core", tags=["customers"])

CAN_VIEW = Depends(require_permission("core.customer.view", "core.customer.manage"))
CAN_MANAGE = Depends(require_permission("core.customer.manage"))

CustomerId = Annotated[int, Path(alias="customerId")]


def get_customer_service(db: DbSession) -> CustomerService:
    return CustomerService(db)


def get_customer_repository(db: DbSession) -> CustomerRepository:
    return CustomerRepository(db)


Customers = Annotated[CustomerService, Depends(get_customer_service)]
CustomerRepo = Annotated[CustomerRepository, Depends(get_customer_repository)]


@router.get("/customers", summary="Customers, filtered and paged", dependencies=[CAN_VIEW])
def list_customers(query: Annotated[CustomerQuery, Query()], repo: CustomerRepo) -> Page[CustomerListItem]:
    return repo.search(query)


# Declared before /customers/{customerId} so "form-options" is not parsed as a customer id.
@router.get("/customers/form-options", summary="Dropdown values for the customer form", dependencies=[CAN_MANAGE])
def get_customer_form_options(repo: CustomerRepo) -> CustomerFormOptions:
    return CustomerFormOptions(companies=repo.companies(), states=repo.states(), salespeople=repo.salespeople())


@router.get("/customers/{customerId}", summary="One customer", dependencies=[CAN_VIEW], responses=NOT_FOUND_RESPONSE)
def get_customer(customer_id: CustomerId, customers: Customers) -> CustomerDetail:
    return customers.get(customer_id)


@router.post("/customers", summary="Add a customer", status_code=201, dependencies=[CAN_MANAGE])
def create_customer(
    data: CustomerCreate, actor: CurrentUserDep, customers: Customers, response: Response
) -> CustomerDetail:
    created = customers.create(actor, data)
    response.headers["Location"] = f"customers/{created.id}"
    return created


@router.patch(
    "/customers/{customerId}",
    summary="Change a customer's details",
    dependencies=[CAN_MANAGE],
    responses={**NOT_FOUND_RESPONSE, **CONCURRENCY_RESPONSES},
)
def update_customer(
    customer_id: CustomerId,
    data: CustomerUpdate,
    actor: CurrentUserDep,
    customers: Customers,
    row_version: Annotated[bytes, Depends(if_match_row_version)],
) -> CustomerDetail:
    return customers.update(actor, customer_id, row_version, data)


@router.post(
    "/customers/{customerId}/deactivate",
    summary="Mark a customer inactive",
    dependencies=[CAN_MANAGE],
    responses=NOT_FOUND_RESPONSE,
)
def deactivate_customer(customer_id: CustomerId, actor: CurrentUserDep, customers: Customers) -> CustomerDetail:
    return customers.deactivate(actor, customer_id)


@router.post(
    "/customers/{customerId}/activate",
    summary="Mark a customer active again",
    dependencies=[CAN_MANAGE],
    responses=NOT_FOUND_RESPONSE,
)
def activate_customer(customer_id: CustomerId, actor: CurrentUserDep, customers: Customers) -> CustomerDetail:
    return customers.activate(actor, customer_id)


# ---------------------------------------------------------------------- sites (offices, operating sites, projects)
# Seen by everyone who looks at customers, machines or calls; changed by those who manage customers or machines
# and by the call desk, who learn of a new site when a call comes in.
CAN_VIEW_SITES = Depends(
    require_permission(
        "core.customer.view",
        "core.customer.manage",
        "core.machine.view",
        "core.machine.manage",
        "svc.call.create",
        "svc.call.assign",
    )
)
CAN_MANAGE_SITES = Depends(
    require_permission("core.customer.manage", "core.machine.manage", "svc.call.create", "svc.call.assign")
)
SiteId = Annotated[int, Path(alias="siteId", gt=0)]


@router.get(
    "/customers/{customerId}/sites",
    summary="A customer's offices, operating sites and projects, with their GPS location and machine count",
    dependencies=[CAN_VIEW_SITES],
    responses=NOT_FOUND_RESPONSE,
)
def list_customer_sites(
    customer_id: CustomerId,
    db: DbSession,
    actor: CurrentUserDep,
    include_inactive: Annotated[bool, Query(alias="includeInactive")] = False,
) -> list[CustomerSiteOut]:
    return CustomerSites(db, actor.id).for_customer(customer_id, include_inactive)


@router.post(
    "/customers/{customerId}/sites",
    summary="Add a site to a customer",
    dependencies=[CAN_MANAGE_SITES],
    responses=NOT_FOUND_RESPONSE,
)
def add_customer_site(
    customer_id: CustomerId, data: CustomerSiteCreate, db: DbSession, actor: CurrentUserDep
) -> CustomerSiteOut:
    sites = CustomerSites(db, actor.id)
    site = sites.create(customer_id, data)
    db.commit()
    return sites.one(site.id)


@router.patch(
    "/customer-sites/{siteId}",
    summary="Change or deactivate a customer site",
    dependencies=[CAN_MANAGE_SITES],
    responses={**NOT_FOUND_RESPONSE, **CONCURRENCY_RESPONSES},
)
def update_customer_site(
    site_id: SiteId,
    data: CustomerSiteUpdate,
    db: DbSession,
    actor: CurrentUserDep,
    row_version: Annotated[bytes, Depends(if_match_row_version)],
) -> CustomerSiteOut:
    sites = CustomerSites(db, actor.id)
    sites.update(site_id, row_version, data)
    db.commit()
    return sites.one(site_id)
