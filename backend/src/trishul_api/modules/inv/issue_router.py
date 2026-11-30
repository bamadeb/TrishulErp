"""Stock issues (/inv/stock-issues) and defective returns (/inv/defective-returns)."""

from typing import Annotated

from fastapi import APIRouter, Depends, Path, Query

from trishul_api.auth import CurrentUserDep, DbSession, require_permission
from trishul_api.common.errors import NOT_FOUND_RESPONSE
from trishul_api.common.schemas import Page
from trishul_api.modules.inv.common import ANY_INVENTORY, DEFECTIVE_MANAGE, STOCK_ISSUE
from trishul_api.modules.inv.issue_schemas import (
    DefectiveCreate,
    DefectiveDecision,
    DefectiveOut,
    DefectiveQuery,
    IssueCancel,
    IssueContext,
    IssueCreate,
    IssueDeliver,
    IssueDetail,
    IssueDispatch,
    IssueListItem,
    IssueQuery,
)
from trishul_api.modules.inv.issue_service import IssueService

router = APIRouter(prefix="/inv", tags=["stock-issues"])

CAN_READ = Depends(require_permission(*ANY_INVENTORY))
CAN_ISSUE = Depends(require_permission(STOCK_ISSUE))
CAN_DEFECTIVE = Depends(require_permission(DEFECTIVE_MANAGE))
IssueId = Annotated[int, Path(alias="issueId", gt=0)]
ReturnId = Annotated[int, Path(alias="returnId", gt=0)]


def _service(db: DbSession, actor: CurrentUserDep) -> IssueService:
    return IssueService(db, actor)


Issues = Annotated[IssueService, Depends(_service)]


@router.get("/stock-issues", summary="Stock issues, newest first", dependencies=[CAN_READ])
def list_stock_issues(query: Annotated[IssueQuery, Query()], issues: Issues) -> Page[IssueListItem]:
    return issues.search(query)


@router.post(
    "/stock-issues",
    summary="Issue parts to an engineer, service call or internal use; the stock goes out at once",
    status_code=201,
    dependencies=[CAN_ISSUE],
)
def create_stock_issue(data: IssueCreate, issues: Issues) -> IssueDetail:
    return issues.create(data)


@router.get("/stock-issues/{issueId}", summary="One stock issue", dependencies=[CAN_READ], responses=NOT_FOUND_RESPONSE)
def get_stock_issue(issue_id: IssueId, issues: Issues) -> IssueDetail:
    return issues.get(issue_id)


@router.post(
    "/stock-issues/{issueId}/dispatch",
    summary="Record how the parts left (engineer carry, courier, transport)",
    dependencies=[CAN_ISSUE],
    responses=NOT_FOUND_RESPONSE,
)
def dispatch_stock_issue(issue_id: IssueId, data: IssueDispatch, issues: Issues) -> IssueDetail:
    return issues.dispatch(issue_id, data)


@router.post(
    "/stock-issues/{issueId}/deliver",
    summary="Record that the parts reached the site (proof of delivery)",
    dependencies=[CAN_ISSUE],
    responses=NOT_FOUND_RESPONSE,
)
def deliver_stock_issue(issue_id: IssueId, data: IssueDeliver, issues: Issues) -> IssueDetail:
    return issues.deliver(issue_id, data)


@router.post(
    "/stock-issues/{issueId}/cancel",
    summary="Cancel an issue: the same batches and serial numbers go back where they came from",
    dependencies=[CAN_ISSUE],
    responses=NOT_FOUND_RESPONSE,
)
def cancel_stock_issue(issue_id: IssueId, data: IssueCancel, issues: Issues) -> IssueDetail:
    return issues.cancel(issue_id, data)


@router.get(
    "/service-calls/{serviceCallId}/issue-context",
    summary="A service call's engineers, customer sites and open part requests, for the issue form",
    dependencies=[CAN_READ],
    responses=NOT_FOUND_RESPONSE,
)
def get_issue_context(
    service_call_id: Annotated[int, Path(alias="serviceCallId", gt=0)], issues: Issues
) -> IssueContext:
    return issues.context(service_call_id)


@router.get("/defective-returns", summary="Defective parts received back, newest first", dependencies=[CAN_READ])
def list_defective_returns(query: Annotated[DefectiveQuery, Query()], issues: Issues) -> Page[DefectiveOut]:
    return issues.defectives(query)


@router.post(
    "/defective-returns",
    summary="Receive a defective part from the field (kept apart from saleable stock)",
    status_code=201,
    dependencies=[CAN_DEFECTIVE],
)
def create_defective_return(data: DefectiveCreate, issues: Issues) -> DefectiveOut:
    return issues.receive_defective(data)


@router.get(
    "/defective-returns/{returnId}",
    summary="One defective return",
    dependencies=[CAN_READ],
    responses=NOT_FOUND_RESPONSE,
)
def get_defective_return(return_id: ReturnId, issues: Issues) -> DefectiveOut:
    return issues.defective(return_id)


@router.post(
    "/defective-returns/{returnId}/decide",
    summary="Decide what happens to a defective part: return to OEM, scrap or repair",
    dependencies=[CAN_DEFECTIVE],
    responses=NOT_FOUND_RESPONSE,
)
def decide_defective_return(return_id: ReturnId, data: DefectiveDecision, issues: Issues) -> DefectiveOut:
    return issues.decide_defective(return_id, data)
