"""Rewards and recognition routes."""

from typing import Annotated

from fastapi import APIRouter, Depends, File, Form, Path, Query, Response, UploadFile

from trishul_api.auth import CurrentUserDep, DbSession
from trishul_api.common.schemas import Page
from trishul_api.modules.hr.rewards.awards_ops import AwardService
from trishul_api.modules.hr.rewards.committee_ops import CommitteeService
from trishul_api.modules.hr.rewards.awards_schemas import (
    AwardCategoryRow,
    AwardCategoryWrite,
    AwardDashboard,
    AwardDetail,
    AwardListQuery,
    AwardNewsletterRow,
    AwardNewsletterWrite,
    AwardNominationWrite,
    AwardNoticeRow,
    AwardPerson,
    AwardPolicyRow,
    AwardPolicyWrite,
    AwardPublish,
    AwardReport,
    AwardReview,
    AwardRow,
    CommitteeMemberEnd,
    CommitteeMemberWrite,
    CommitteeRow,
    CommitteeWrite,
    VoteWrite,
)

router = APIRouter(prefix="/hr/awards", tags=["rewards"])


def get_awards(db: DbSession) -> AwardService:
    return AwardService(db)


Awards = Annotated[AwardService, Depends(get_awards)]
AwardQuery = Annotated[AwardListQuery, Query()]


@router.get("/dashboard", summary="Rewards dashboard for the signed-in view")
def award_dashboard(
    actor: CurrentUserDep,
    awards: Awards,
    audience: Annotated[str, Query(pattern="^(hr|team|hod|committee|mine)$")] = "hr",
    fiscal_year: Annotated[str | None, Query(alias="fiscalYear")] = None,
) -> AwardDashboard:
    return awards.dashboard(actor, audience, fiscal_year)


@router.get("/people", summary="Employees the signed-in user may nominate")
def award_people(
    actor: CurrentUserDep,
    awards: Awards,
    audience: Annotated[str, Query(pattern="^(hr|team|hod|committee|mine)$")] = "team",
) -> list[AwardPerson]:
    return awards.people(actor, audience)


@router.get("/notices", summary="Published award notices")
def award_notices(
    actor: CurrentUserDep,
    awards: Awards,
    audience: Annotated[str, Query(pattern="^(hr|team|hod|committee|mine)$")] = "hr",
) -> list[AwardNoticeRow]:
    return awards.notices(actor, audience)


@router.get("/newsletters", summary="Award newsletter announcements")
def award_newsletters(actor: CurrentUserDep, awards: Awards) -> list[AwardNewsletterRow]:
    return awards.newsletters(actor)


def get_committees(db: DbSession) -> CommitteeService:
    return CommitteeService(db)


Committees = Annotated[CommitteeService, Depends(get_committees)]


@router.get("/committees", summary="Recognition committees")
def list_committees(actor: CurrentUserDep, committees: Committees) -> list[CommitteeRow]:
    return committees.list_committees(actor)


@router.post("/committees", summary="Create a recognition committee")
def create_committee(data: CommitteeWrite, actor: CurrentUserDep, committees: Committees) -> CommitteeRow:
    return committees.save(actor, data)


@router.put("/committees/{committeeId}", summary="Update a recognition committee")
def update_committee(
    committee_id: Annotated[int, Path(alias="committeeId", gt=0)],
    data: CommitteeWrite,
    actor: CurrentUserDep,
    committees: Committees,
) -> CommitteeRow:
    return committees.save(actor, data, committee_id)


@router.post("/committees/{committeeId}/status", summary="Activate or deactivate a committee")
def committee_status(
    committee_id: Annotated[int, Path(alias="committeeId", gt=0)],
    actor: CurrentUserDep,
    committees: Committees,
    active: Annotated[bool, Query()],
) -> CommitteeRow:
    return committees.set_status(actor, committee_id, active)


@router.post("/committees/{committeeId}/members", summary="Add a committee member")
def add_committee_member(
    committee_id: Annotated[int, Path(alias="committeeId", gt=0)],
    data: CommitteeMemberWrite,
    actor: CurrentUserDep,
    committees: Committees,
) -> CommitteeRow:
    return committees.add_member(actor, committee_id, data)


@router.post("/committees/{committeeId}/members/{memberId}/end", summary="End a committee membership")
def end_committee_member(
    committee_id: Annotated[int, Path(alias="committeeId", gt=0)],
    member_id: Annotated[int, Path(alias="memberId", gt=0)],
    data: CommitteeMemberEnd,
    actor: CurrentUserDep,
    committees: Committees,
) -> CommitteeRow:
    return committees.end_member(actor, committee_id, member_id, data.reason, data.replacement_id)


@router.get("/reports", summary="Award reports")
def award_report(
    actor: CurrentUserDep,
    awards: Awards,
    kind: Annotated[str, Query(pattern="^(category|department|year|monthly|quarterly|annual|status|history)$")] = "category",
    fiscal_year: Annotated[str | None, Query(alias="fiscalYear")] = None,
) -> AwardReport:
    return awards.report(actor, kind, fiscal_year)


@router.put("/policy", summary="Save the next award-policy version")
def save_award_policy(data: AwardPolicyWrite, actor: CurrentUserDep, awards: Awards) -> AwardPolicyRow:
    return awards.save_policy(actor, data)


@router.put("/categories/{categoryId}", summary="Change a handbook category frequency or active flag")
def save_award_category(
    category_id: Annotated[int, Path(alias="categoryId", gt=0)],
    data: AwardCategoryWrite,
    actor: CurrentUserDep,
    awards: Awards,
) -> AwardCategoryRow:
    return awards.save_category(actor, category_id, data)


@router.get("", summary="Award nominations")
def list_awards(query: AwardQuery, actor: CurrentUserDep, awards: Awards) -> Page[AwardRow]:
    return awards.list_nominations(actor, query)


@router.get("/{nominationId}", summary="One nomination")
def award_detail(
    nomination_id: Annotated[int, Path(alias="nominationId", gt=0)], actor: CurrentUserDep, awards: Awards
) -> AwardDetail:
    return awards.detail(actor, nomination_id)


@router.post("", summary="Submit a nomination")
async def create_award(
    actor: CurrentUserDep,
    awards: Awards,
    employee_id: Annotated[int, Form(alias="employeeId")],
    category_id: Annotated[int, Form(alias="categoryId")],
    period_label: Annotated[str, Form(alias="periodLabel")],
    achievement_title: Annotated[str, Form(alias="achievementTitle")],
    achievement: Annotated[str, Form()],
    source: Annotated[str, Form()],
    impact: Annotated[str, Form()] = "",
    evidence_note: Annotated[str, Form(alias="evidenceNote")] = "",
    file: Annotated[UploadFile | None, File()] = None,
) -> AwardDetail:
    raw = await file.read() if file is not None else None
    data = AwardNominationWrite(
        employee_id=employee_id, category_id=category_id, period_label=period_label,
        achievement_title=achievement_title, achievement=achievement, impact=impact,
        evidence_note=evidence_note, source=source,
    )
    return awards.create(actor, data, file.filename if file else None, raw)


@router.post("/{nominationId}/review", summary="Recommend, return, reject or select")
def review_award(
    nomination_id: Annotated[int, Path(alias="nominationId", gt=0)],
    data: AwardReview,
    actor: CurrentUserDep,
    awards: Awards,
) -> AwardDetail:
    return awards.review(actor, nomination_id, data)


@router.post("/{nominationId}/vote", summary="Record one committee member's decision")
def vote_award(
    nomination_id: Annotated[int, Path(alias="nominationId", gt=0)],
    data: VoteWrite,
    actor: CurrentUserDep,
    awards: Awards,
) -> AwardDetail:
    return awards.cast_vote(actor, nomination_id, data)


@router.post("/{nominationId}/notices", summary="Publish a notice for a selected winner")
def publish_award_notice(
    nomination_id: Annotated[int, Path(alias="nominationId", gt=0)],
    data: AwardPublish,
    actor: CurrentUserDep,
    awards: Awards,
) -> AwardNoticeRow:
    return awards.publish_notice(actor, nomination_id, data)


@router.post("/notices/{noticeId}/remove", summary="Remove a published notice")
def remove_award_notice(
    notice_id: Annotated[int, Path(alias="noticeId", gt=0)], actor: CurrentUserDep, awards: Awards
) -> dict[str, bool]:
    awards.remove_notice(actor, notice_id)
    return {"removed": True}


@router.post("/{nominationId}/newsletters", summary="Publish a newsletter announcement")
def publish_award_newsletter(
    nomination_id: Annotated[int, Path(alias="nominationId", gt=0)],
    data: AwardNewsletterWrite,
    actor: CurrentUserDep,
    awards: Awards,
) -> AwardNewsletterRow:
    return awards.publish_newsletter(actor, nomination_id, data)


@router.get("/{nominationId}/certificate", summary="Download the winner certificate")
def award_certificate(
    nomination_id: Annotated[int, Path(alias="nominationId", gt=0)], actor: CurrentUserDep, awards: Awards
) -> Response:
    name, raw = awards.certificate(actor, nomination_id)
    return Response(content=raw, media_type="application/pdf", headers={"Content-Disposition": f'inline; filename="{name}"'})


@router.get("/{nominationId}/document", summary="Download supporting evidence")
def award_document(
    nomination_id: Annotated[int, Path(alias="nominationId", gt=0)], actor: CurrentUserDep, awards: Awards
) -> Response:
    name, content_type, raw = awards.document(actor, nomination_id)
    return Response(content=raw, media_type=content_type, headers={"Content-Disposition": f'inline; filename="{name}"'})
