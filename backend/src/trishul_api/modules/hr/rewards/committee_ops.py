"""Committees are configured by HR. A nomination keeps the members and rule it was given."""

from __future__ import annotations

from datetime import date, datetime, timedelta, UTC

from sqlalchemy import select
from sqlalchemy.orm import Session

from trishul_api.auth import CurrentUser
from trishul_api.common.errors import ApiError, Forbidden, NotFound
from trishul_api.db.models import (
    AppUser,
    AwardCategory,
    AwardCommittee,
    AwardCommitteeAssignment,
    AwardCommitteeCategory,
    AwardCommitteeMember,
    AwardCommitteeVote,
    AwardNomination,
    Department,
    Designation,
    Employee,
    Notification,
    StatusHistory,
)
from trishul_api.modules.hr.rewards.awards_schemas import (
    CommitteeMemberWrite,
    CommitteeRow,
    CommitteeWrite,
    VoteWrite,
)

ENTITY = "hr.award_committee"
NOMINATION = "hr.award_nomination"


def _now() -> datetime:
    return datetime.now(UTC).replace(tzinfo=None)


def _name(employee: Employee | None) -> str:
    if employee is None:
        return "—"
    return " ".join(part for part in (employee.first_name, employee.last_name) if part)


class CommitteeService:
    def __init__(self, db: Session) -> None:
        self._db = db

    def list_committees(self, actor: CurrentUser) -> list[CommitteeRow]:
        self._require_hr(actor)
        rows = list(self._db.scalars(select(AwardCommittee).where(AwardCommittee.is_active == True).order_by(AwardCommittee.name)))  # noqa: E712
        return [self._row(item) for item in rows]

    def save(self, actor: CurrentUser, data: CommitteeWrite, committee_id: int | None = None) -> CommitteeRow:
        self._require_hr(actor)
        self._validate_rule(data)
        if committee_id is None:
            code = data.code.strip().upper()
            if self._db.scalar(select(AwardCommittee.id).where(AwardCommittee.code == code, AwardCommittee.is_active == True)):  # noqa: E712
                raise ApiError("That committee code is already in use.")
            row = AwardCommittee(
                code=code, name=data.name.strip(), description=data.description.strip(), purpose=data.purpose.strip(),
                effective_from=data.effective_from, effective_to=data.effective_to, status="Inactive",
                decision_rule=data.decision_rule, outcome=data.outcome, quorum=data.quorum, min_approvals=data.min_approvals,
                deadline_days=data.deadline_days, allow_abstain=data.allow_abstain, tie_break=data.tie_break,
                reminder_days=data.reminder_days, escalate_days=data.escalate_days, is_active=True,
                created_at=_now(), created_by_user_id=actor.id,
            )
            self._db.add(row)
            self._db.flush()
            self._set_categories(row, data.category_ids, data.fiscal_year)
            self._log(row, "Created", actor, row.name)
        else:
            row = self._one(committee_id)
            row.name = data.name.strip()
            row.description = data.description.strip()
            row.purpose = data.purpose.strip()
            row.effective_from = data.effective_from
            row.effective_to = data.effective_to
            row.decision_rule = data.decision_rule
            row.outcome = data.outcome
            row.quorum = data.quorum
            row.min_approvals = data.min_approvals
            row.deadline_days = data.deadline_days
            row.allow_abstain = data.allow_abstain
            row.tie_break = data.tie_break
            row.reminder_days = data.reminder_days
            row.escalate_days = data.escalate_days
            row.updated_at = _now()
            row.updated_by_user_id = actor.id
            self._set_categories(row, data.category_ids, data.fiscal_year)
            self._log(row, "Updated", actor, "Committee details saved")
        self._db.commit()
        return self._row(row)

    def set_status(self, actor: CurrentUser, committee_id: int, active: bool) -> CommitteeRow:
        self._require_hr(actor)
        row = self._one(committee_id)
        if active:
            self._require_ready(row)
            self._conflicts(row)
        row.status = "Active" if active else "Inactive"
        row.updated_at = _now()
        row.updated_by_user_id = actor.id
        self._log(row, row.status, actor, "Status changed")
        self._db.commit()
        return self._row(row)

    def add_member(self, actor: CurrentUser, committee_id: int, data: CommitteeMemberWrite) -> CommitteeRow:
        self._require_hr(actor)
        row = self._one(committee_id)
        employee = self._db.get(Employee, data.employee_id)
        if employee is None or not employee.is_active or employee.status != "Active":
            raise ApiError("Choose an active employee.")
        if data.can_vote and employee.status != "Active":
            raise ApiError("An inactive employee cannot be an active voting member.")
        role = data.role
        can_vote = data.can_vote and role != "Non-voting Member"
        if role == "Chairperson":
            chairs = [item for item in self._members(row) if item.role == "Chairperson" and item.status == "Active"]
            if chairs:
                raise ApiError("This committee already has an active chairperson.")
            can_vote = True
        for item in self._members(row):
            if int(item.employee_id) == int(employee.id) and item.status == "Active":
                raise ApiError("This employee is already an active member.")
            if int(item.employee_id) == int(employee.id) and item.end_on and data.start_on <= item.end_on:
                raise ApiError("The membership dates overlap an earlier term.")
        self._db.add(AwardCommitteeMember(
            committee_id=int(row.id), employee_id=int(employee.id), role=role, can_vote=can_vote,
            start_on=data.start_on, end_on=data.end_on, status="Active", is_active=True,
            created_at=_now(), created_by_user_id=actor.id,
        ))
        self._log(row, "Member added", actor, f"{_name(employee)} as {role}")
        self._db.commit()
        return self._row(row)

    def end_member(self, actor: CurrentUser, committee_id: int, member_id: int, reason: str, replacement_id: int | None) -> CommitteeRow:
        self._require_hr(actor)
        row = self._one(committee_id)
        member = self._db.get(AwardCommitteeMember, member_id)
        if member is None or int(member.committee_id) != int(row.id) or member.status != "Active":
            raise NotFound("Member was not found.")
        pending = self._pending_votes(int(member.employee_id), int(row.id))
        if pending and replacement_id is None:
            raise ApiError("This member still has pending reviews. Choose a replacement before removing them.")
        member.status = "Ended"
        member.end_on = date.today()
        member.replace_reason = reason.strip()
        member.is_active = False
        if replacement_id is not None:
            self.add_member(actor, committee_id, CommitteeMemberWrite(
                employee_id=replacement_id, role=member.role, can_vote=bool(member.can_vote), start_on=date.today(),
            ))
            self._reassign(member, replacement_id, actor, reason)
        self._log(row, "Member ended", actor, reason.strip())
        self._db.commit()
        return self._row(row)

    def assign(self, actor: CurrentUser, nomination: AwardNomination) -> None:
        """Called when HR forwards a nomination. Does not commit."""
        committee = self._match(nomination)
        if committee is None:
            raise ApiError("No active committee covers this award and period. Configure one under Committee Management before sending it on.")
        members = [item for item in self._members(committee) if item.status == "Active" and item.can_vote and self._current(item)]
        if not members:
            raise ApiError(f"{committee.name} has no active voting member.")
        due = date.today() + timedelta(days=committee.deadline_days or 0) if committee.deadline_days else None
        snapshot = "|".join((
            committee.decision_rule, committee.outcome, str(committee.quorum or ""),
            str(committee.min_approvals or ""), committee.tie_break, "1" if committee.allow_abstain else "0",
        ))
        assignment = AwardCommitteeAssignment(
            nomination_id=int(nomination.id), committee_id=int(committee.id), rule_snapshot=snapshot,
            due_on=due, status="Pending", created_at=_now(), created_by_user_id=actor.id,
        )
        self._db.add(assignment)
        self._db.flush()
        for member in members:
            self._db.add(AwardCommitteeVote(
                assignment_id=int(assignment.id), employee_id=int(member.employee_id),
                role_snapshot=member.role, decision="Pending",
            ))
            self._notify_employee(nomination, int(member.employee_id), f"{nomination.nomination_no} is assigned to you on {committee.name}.")
        nomination.current_step = "committee"
        nomination.status = "Pending committee"

    def vote(self, actor: CurrentUser, nomination: AwardNomination, data: VoteWrite) -> None:
        if actor.employee_id is None:
            raise Forbidden("Your login is not linked to an employee.")
        assignment = self._assignment(int(nomination.id))
        if assignment is None or assignment.result:
            raise ApiError("This nomination is not waiting on a committee vote.")
        ballot = self._db.scalar(select(AwardCommitteeVote).where(
            AwardCommitteeVote.assignment_id == assignment.id,
            AwardCommitteeVote.employee_id == actor.employee_id,
        ))
        if ballot is None:
            raise Forbidden("This nomination is not assigned to you.")
        if ballot.role_snapshot == "Chairperson" and assignment.rule_snapshot.startswith("Chairperson"):
            raise ApiError("The chairperson records the final decision after the members have recommended.")
        if ballot.decision != "Pending":
            raise ApiError("You have already recorded a decision.")
        if data.decision == "Abstain" and not assignment.rule_snapshot.endswith("|1"):
            raise ApiError("This committee does not allow abstention.")
        if data.decision in {"Not recommended", "Clarification"} and len(data.remarks.strip()) < 2:
            raise ApiError("Remarks are required.")
        ballot.decision = data.decision
        ballot.remarks = data.remarks.strip() or None
        ballot.decided_at = _now()
        self._finish(actor, nomination, assignment)

    def chair_decide(self, actor: CurrentUser, nomination: AwardNomination, selected: bool, remarks: str) -> None:
        assignment = self._assignment(int(nomination.id))
        if assignment is None:
            raise ApiError("This nomination has no committee assignment.")
        rule = assignment.rule_snapshot.split("|")[0]
        if rule != "Chairperson":
            raise ApiError("This committee does not give the chairperson the final decision.")
        if actor.employee_id is None or not self._is_chair_vote(assignment, actor.employee_id):
            raise Forbidden("Only the snapshotted chairperson can record the committee decision.")
        ballot = self._db.scalar(select(AwardCommitteeVote).where(
            AwardCommitteeVote.assignment_id == assignment.id,
            AwardCommitteeVote.employee_id == actor.employee_id,
        ))
        if ballot is not None and ballot.decision == "Pending":
            ballot.decision = "Recommended" if selected else "Not recommended"
            ballot.remarks = remarks or None
            ballot.decided_at = _now()
        self._close(actor, nomination, assignment, "Selected" if selected else "Not selected", remarks or ("Selected" if selected else "Not selected"))

    def progress(self, nomination_id: int) -> tuple[str, str, str, list[AwardCommitteeVote]]:
        assignment = self._assignment(nomination_id)
        if assignment is None:
            return "", "", "", []
        votes = list(self._db.scalars(select(AwardCommitteeVote).where(AwardCommitteeVote.assignment_id == assignment.id)))
        committee = self._db.get(AwardCommittee, assignment.committee_id)
        return self._label(assignment), self._pending_with(assignment, votes), committee.name if committee else "", votes

    def _finish(self, actor: CurrentUser, nomination: AwardNomination, assignment: AwardCommitteeAssignment) -> None:
        parts = assignment.rule_snapshot.split("|")
        rule, outcome = parts[0], parts[1] if len(parts) > 1 else ""
        quorum = int(parts[2]) if len(parts) > 2 and parts[2].isdigit() else 0
        minimum = int(parts[3]) if len(parts) > 3 and parts[3].isdigit() else 0
        votes = list(self._db.scalars(select(AwardCommitteeVote).where(AwardCommitteeVote.assignment_id == assignment.id)))
        done = [item for item in votes if item.decision != "Pending"]
        recommended = [item for item in done if item.decision == "Recommended"]
        if rule == "Chairperson":
            nomination.status = self._store(assignment, votes)
            return
        if len(done) < len(votes) and (rule == "All" or len(done) < quorum):
            nomination.status = self._store(assignment, votes)
            return
        if rule == "All" and outcome == "Unanimous":
            result = "Selected" if len(recommended) == len(votes) else "Not selected"
        elif len(recommended) >= (minimum or 1):
            result = "Selected"
        else:
            result = "Not selected" if len(done) == len(votes) else ""
        if result:
            self._close(actor, nomination, assignment, result, f"{len(recommended)} of {len(votes)} recommended")
        else:
            nomination.status = self._store(assignment, votes)

    def _close(self, actor: CurrentUser, nomination: AwardNomination, assignment: AwardCommitteeAssignment, result: str, remarks: str) -> None:
        assignment.result = result
        assignment.status = "Completed"
        nomination.status = result
        nomination.current_step = "done"
        nomination.decision_note = remarks[:500]
        nomination.decided_by_user_id = actor.id
        nomination.decided_at = _now()
        if result == "Selected" and not nomination.certificate_no:
            nomination.certificate_no = f"AR-{date.today().year}-{int(nomination.id):04d}"
            nomination.certificate_issued_on = date.today()
        self._db.add(StatusHistory(
            entity_type=NOMINATION, entity_id=int(nomination.id), from_status="Pending committee",
            to_status=result, changed_by_user_id=actor.id, changed_at=_now(), remarks=remarks[:500],
        ))
        message = f"{nomination.nomination_no} is {result}."
        if result == "Selected":
            message = f"{nomination.nomination_no} was selected. Certificate {nomination.certificate_no} is ready."
        employee_user = self._db.scalar(select(AppUser).where(AppUser.employee_id == nomination.employee_id, AppUser.is_active == True))  # noqa: E712
        if employee_user is not None:
            self._db.add(Notification(
                channel="Email", recipient_user_id=int(employee_user.id), recipient_address=employee_user.username,
                entity_type=NOMINATION, entity_id=int(nomination.id), payload=message, status="Queued",
            ))

    def _store(self, assignment: AwardCommitteeAssignment, votes: list[AwardCommitteeVote] | None = None) -> str:
        if assignment.result:
            return assignment.result
        votes = votes if votes is not None else list(self._db.scalars(select(AwardCommitteeVote).where(AwardCommitteeVote.assignment_id == assignment.id)))
        rule = assignment.rule_snapshot.split("|")[0]
        chair_pending = any(item.role_snapshot == "Chairperson" and item.decision == "Pending" for item in votes)
        others_done = all(item.decision != "Pending" or item.role_snapshot == "Chairperson" for item in votes)
        if rule == "Chairperson" and others_done and chair_pending:
            return "Awaiting chair"
        return "Pending committee"

    def _label(self, assignment: AwardCommitteeAssignment) -> str:
        if assignment.result == "Selected":
            return "Selected"
        if assignment.result == "Not selected":
            return "Not selected"
        votes = list(self._db.scalars(select(AwardCommitteeVote).where(AwardCommitteeVote.assignment_id == assignment.id)))
        done = sum(1 for item in votes if item.decision != "Pending")
        if self._store(assignment, votes) == "Awaiting chair":
            return "Awaiting chairperson decision"
        return f"Pending committee review ({done}/{len(votes) or 0})"

    def _pending_with(self, assignment: AwardCommitteeAssignment, votes: list[AwardCommitteeVote]) -> str:
        committee = self._db.get(AwardCommittee, assignment.committee_id)
        waiting = [item for item in votes if item.decision == "Pending"]
        if assignment.rule_snapshot.startswith("Chairperson") and any(item.role_snapshot == "Chairperson" and item.decision == "Pending" for item in votes):
            chair = next(item for item in votes if item.role_snapshot == "Chairperson")
            person = self._db.get(Employee, chair.employee_id)
            return f"Chairperson – {_name(person)}"
        if waiting:
            return f"Pending with {len(waiting)} member" + ("s" if len(waiting) != 1 else "")
        return committee.name if committee else "Committee"

    def _match(self, nomination: AwardNomination) -> AwardCommittee | None:
        today = date.today()
        found: list[AwardCommittee] = []
        links = list(self._db.scalars(select(AwardCommitteeCategory).where(AwardCommitteeCategory.category_id == nomination.category_id)))
        for link in links:
            if link.fiscal_year and link.fiscal_year != nomination.fiscal_year:
                continue
            if link.period_label and link.period_label != nomination.period_label:
                continue
            committee = self._db.get(AwardCommittee, link.committee_id)
            if committee is None or committee.status != "Active" or not committee.is_active:
                continue
            if committee.effective_from > today or (committee.effective_to and committee.effective_to < today):
                continue
            found.append(committee)
        if len(found) > 1:
            raise ApiError("More than one active committee covers this award and period. Keep a single active assignment.")
        return found[0] if found else None

    def _set_categories(self, row: AwardCommittee, category_ids: list[int], fiscal_year: str) -> None:
        existing = list(self._db.scalars(select(AwardCommitteeCategory).where(AwardCommitteeCategory.committee_id == row.id)))
        for item in existing:
            self._db.delete(item)
        self._db.flush()
        for category_id in category_ids:
            if self._db.get(AwardCategory, category_id) is None:
                raise ApiError("Choose a handbook award category.")
            self._db.add(AwardCommitteeCategory(
                committee_id=int(row.id), category_id=category_id, fiscal_year=fiscal_year or None, period_label=None,
            ))

    def _conflicts(self, row: AwardCommittee) -> None:
        links = list(self._db.scalars(select(AwardCommitteeCategory).where(AwardCommitteeCategory.committee_id == row.id)))
        for link in links:
            others = list(self._db.scalars(select(AwardCommitteeCategory).where(
                AwardCommitteeCategory.category_id == link.category_id,
                AwardCommitteeCategory.committee_id != row.id,
            )))
            for other in others:
                committee = self._db.get(AwardCommittee, other.committee_id)
                if committee is None or committee.status != "Active":
                    continue
                same_year = not link.fiscal_year or not other.fiscal_year or link.fiscal_year == other.fiscal_year
                same_period = not link.period_label or not other.period_label or link.period_label == other.period_label
                if same_year and same_period:
                    raise ApiError(f"{committee.name} is already active for this award and period.")

    def _require_ready(self, row: AwardCommittee) -> None:
        members = [item for item in self._members(row) if item.status == "Active"]
        voters = [item for item in members if item.can_vote]
        chairs = [item for item in members if item.role == "Chairperson"]
        if len(chairs) != 1:
            raise ApiError("Activate the committee after it has one chairperson.")
        if not voters:
            raise ApiError("Activate the committee after it has one voting member.")
        if not list(self._db.scalars(select(AwardCommitteeCategory).where(AwardCommitteeCategory.committee_id == row.id))):
            raise ApiError("Map the committee to at least one award category.")
        self._validate_numbers(row.decision_rule, row.outcome, row.quorum, row.min_approvals, len(voters))

    def _validate_rule(self, data: CommitteeWrite) -> None:
        self._validate_numbers(data.decision_rule, data.outcome, data.quorum, data.min_approvals, max(data.quorum or 0, 1))

    def _validate_numbers(self, rule: str, outcome: str, quorum: int | None, minimum: int | None, voters: int) -> None:
        if rule == "Majority" and (not quorum or not minimum):
            raise ApiError("Majority needs a quorum and a minimum number of recommendations. The handbook does not set these.")
        if rule == "All" and outcome not in {"Unanimous", "Majority"}:
            raise ApiError("Say whether all members must agree, or a majority of their votes is enough.")
        if rule == "Chairperson" and outcome != "Chair":
            raise ApiError("Chairperson decision keeps the final result with the chairperson.")
        if quorum and quorum > voters and voters:
            raise ApiError("Quorum cannot be higher than the number of voting members.")

    def _members(self, row: AwardCommittee) -> list[AwardCommitteeMember]:
        return list(self._db.scalars(select(AwardCommitteeMember).where(AwardCommitteeMember.committee_id == row.id)))

    def _current(self, member: AwardCommitteeMember) -> bool:
        today = date.today()
        return member.start_on <= today and (member.end_on is None or member.end_on >= today)

    def _one(self, committee_id: int) -> AwardCommittee:
        row = self._db.get(AwardCommittee, committee_id)
        if row is None or not row.is_active:
            raise NotFound("Committee was not found.")
        return row

    def _assignment(self, nomination_id: int) -> AwardCommitteeAssignment | None:
        return self._db.scalar(select(AwardCommitteeAssignment).where(AwardCommitteeAssignment.nomination_id == nomination_id).order_by(AwardCommitteeAssignment.id.desc()))

    def _row(self, row: AwardCommittee) -> CommitteeRow:
        members = [item for item in self._members(row) if item.status == "Active"]
        chair = next((item for item in members if item.role == "Chairperson"), None)
        categories = []
        for link in self._db.scalars(select(AwardCommitteeCategory).where(AwardCommitteeCategory.committee_id == row.id)):
            category = self._db.get(AwardCategory, link.category_id)
            if category is not None:
                categories.append(category.name)
        person = self._db.get(Employee, chair.employee_id) if chair else None
        return CommitteeRow(
            id=int(row.id), code=row.code, name=row.name, description=row.description, purpose=row.purpose,
            effective_from=row.effective_from, effective_to=row.effective_to, status=row.status,
            decision_rule=row.decision_rule, outcome=row.outcome, quorum=row.quorum, min_approvals=row.min_approvals,
            deadline_days=row.deadline_days, allow_abstain=bool(row.allow_abstain), tie_break=row.tie_break,
            reminder_days=row.reminder_days, escalate_days=row.escalate_days,
            members=len(members), chairperson=_name(person) if person else "—", categories=categories,
            member_rows=[self._member_row(item) for item in members],
        )

    def _member_row(self, member: AwardCommitteeMember):
        from trishul_api.modules.hr.rewards.awards_schemas import CommitteeMemberRow
        employee = self._db.get(Employee, member.employee_id)
        department = self._db.get(Department, employee.department_id) if employee and employee.department_id else None
        designation = self._db.get(Designation, employee.designation_id) if employee and employee.designation_id else None
        return CommitteeMemberRow(
            id=int(member.id), employee_id=int(member.employee_id), employee_code=employee.employee_code if employee else "—",
            employee_name=_name(employee), department=department.name if department else "—",
            designation=designation.name if designation else "—", email=employee.email if employee and employee.email else "—",
            role=member.role, can_vote=bool(member.can_vote), start_on=member.start_on, end_on=member.end_on, status=member.status,
        )

    def _pending_votes(self, employee_id: int, committee_id: int) -> list[AwardCommitteeVote]:
        votes = []
        assignments = list(self._db.scalars(select(AwardCommitteeAssignment).where(
            AwardCommitteeAssignment.committee_id == committee_id, AwardCommitteeAssignment.result.is_(None),
        )))
        for assignment in assignments:
            ballot = self._db.scalar(select(AwardCommitteeVote).where(
                AwardCommitteeVote.assignment_id == assignment.id,
                AwardCommitteeVote.employee_id == employee_id,
                AwardCommitteeVote.decision == "Pending",
            ))
            if ballot is not None:
                votes.append(ballot)
        return votes

    def _reassign(self, member: AwardCommitteeMember, replacement_id: int, actor: CurrentUser, reason: str) -> None:
        for ballot in self._pending_votes(int(member.employee_id), int(member.committee_id)):
            ballot.employee_id = replacement_id
            assignment = self._db.get(AwardCommitteeAssignment, ballot.assignment_id)
            if assignment is not None:
                nomination = self._db.get(AwardNomination, assignment.nomination_id)
                if nomination is not None:
                    self._notify_employee(nomination, replacement_id, f"{nomination.nomination_no} was reassigned to you. {reason}")

    def _abstain_allowed(self, assignment: AwardCommitteeAssignment) -> bool:
        return assignment.rule_snapshot.endswith("|1")

    def _is_chair_vote(self, assignment: AwardCommitteeAssignment, employee_id: int) -> bool:
        ballot = self._db.scalar(select(AwardCommitteeVote).where(
            AwardCommitteeVote.assignment_id == assignment.id,
            AwardCommitteeVote.employee_id == employee_id,
            AwardCommitteeVote.role_snapshot == "Chairperson",
        ))
        return ballot is not None

    def _notify_employee(self, nomination: AwardNomination, employee_id: int, message: str) -> None:
        user = self._db.scalar(select(AppUser).where(AppUser.employee_id == employee_id, AppUser.is_active == True))  # noqa: E712
        if user is None:
            return
        exists = self._db.scalar(select(Notification.id).where(
            Notification.entity_type == NOMINATION, Notification.entity_id == nomination.id,
            Notification.recipient_user_id == user.id, Notification.payload == message,
        ))
        if exists is None:
            self._db.add(Notification(
                channel="Email", recipient_user_id=int(user.id), recipient_address=user.username,
                entity_type=NOMINATION, entity_id=int(nomination.id), payload=message, status="Queued",
            ))

    def _log(self, row: AwardCommittee, status: str, actor: CurrentUser, remarks: str) -> None:
        self._db.add(StatusHistory(
            entity_type=ENTITY, entity_id=int(row.id), from_status=None, to_status=status,
            changed_by_user_id=actor.id, changed_at=_now(), remarks=remarks[:500],
        ))

    def remind(self, actor: CurrentUser) -> None:
        if actor.employee_id is None:
            return
        pending = list(self._db.scalars(select(AwardCommitteeVote).where(
            AwardCommitteeVote.employee_id == actor.employee_id,
            AwardCommitteeVote.decision == "Pending",
        )))
        today = date.today()
        for ballot in pending:
            assignment = self._db.get(AwardCommitteeAssignment, ballot.assignment_id)
            if assignment is None or assignment.result:
                continue
            nomination = self._db.get(AwardNomination, assignment.nomination_id)
            committee = self._db.get(AwardCommittee, assignment.committee_id) if assignment else None
            if nomination is None or committee is None:
                continue
            if committee.reminder_days and assignment.created_at.date() + timedelta(days=committee.reminder_days) <= today:
                self._notify_employee(nomination, int(actor.employee_id), f"Reminder: {nomination.nomination_no} is still waiting for your review.")
            if assignment.due_on and assignment.due_on <= today + timedelta(days=1):
                self._notify_employee(nomination, int(actor.employee_id), f"{nomination.nomination_no} review deadline is {assignment.due_on.isoformat()}.")
            if committee.escalate_days and assignment.created_at.date() + timedelta(days=committee.escalate_days) <= today and ballot.role_snapshot != "Chairperson":
                chair = self._db.scalar(select(AwardCommitteeVote).where(
                    AwardCommitteeVote.assignment_id == assignment.id,
                    AwardCommitteeVote.role_snapshot == "Chairperson",
                ))
                if chair is not None:
                    self._notify_employee(nomination, int(chair.employee_id), f"{nomination.nomination_no} is still pending and has been escalated to the chairperson.")
        self._db.commit()

    def _require_hr(self, actor: CurrentUser) -> None:
        if not actor.can("hr.management.view", "core.employee.manage"):
            raise Forbidden("You do not have permission for this action.")
