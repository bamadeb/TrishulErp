"""Access reviews: logins whose job title or branch changed, or whose role differs from the suggestion.

Nothing here changes a role. A login needs a review when
- its employee's job title or branch is not the one in core.access_review (the last review), or
- its roles are not exactly the role suggested for the job title, or the title needs no login.
A difference can be marked as intended. That holds only while the suggestion and the roles stay the same.
"""

from datetime import UTC, datetime

from sqlalchemy import and_, select
from sqlalchemy.exc import IntegrityError
from sqlalchemy.orm import Session, aliased

from trishul_api.auth import CurrentUser
from trishul_api.common.errors import AlreadyExists, ApiError, NotFound
from trishul_api.db.models import AccessReview, AppUser, Branch, Designation, DesignationAccess, Employee, Role
from trishul_api.modules.core.roles.repository import suggested_access
from trishul_api.modules.core.users.repository import DISPLAY_NAME, UserRepository
from trishul_api.modules.core.users.schemas import AccessReviewItem, AccessReviewQuery, AccessReviewReason, RoleGrant


class AccessReviewService:
    def __init__(self, db: Session) -> None:
        self._db = db

    def search(self, query: AccessReviewQuery) -> list[AccessReviewItem]:
        """Active logins of active employees that need a review, or whose difference is marked as intended."""
        items = self._items(query.user_id)
        return [item for item in items if item.kept == (query.status == "kept")]

    def keep(self, actor: CurrentUser, user_id: int, review_key: str) -> None:
        """Mark the login's present roles as intended for its present job title and branch."""
        if user_id == actor.id:
            raise ApiError("You can't review your own access. Ask another administrator.")
        item = next(iter(self._items(user_id)), None)
        if item is None:
            raise NotFound("This login doesn't need an access review.")
        if item.review_key != review_key:
            raise AlreadyExists("This person's job title, branch or role has just changed. Reload and check again.")
        differs = bool({"RoleDiffers", "NoLoginNeeded"} & set(item.reasons))
        record_review(self._db, actor, user_id, item.employee_id, kept_key=_kept_key(item) if differs else None)
        try:
            self._db.commit()
        except IntegrityError as error:  # two people reviewed the same login at the same moment
            self._db.rollback()
            raise AlreadyExists("This login was just reviewed by someone else. Reload the list.") from error

    def _items(self, user_id: int | None) -> list[AccessReviewItem]:
        old_title, old_branch = aliased(Designation), aliased(Branch)
        reviewer, reviewer_employee = aliased(AppUser), aliased(Employee)
        statement = (
            select(
                AppUser.id.label("user_id"),
                AppUser.username,
                DISPLAY_NAME.label("display_name"),
                Employee.id.label("employee_id"),
                Employee.employee_code,
                Employee.designation_id,
                Designation.name.label("designation"),
                Employee.branch_id,
                Branch.name.label("branch_name"),
                suggested_access().label("suggested_access"),
                Role.id.label("suggested_role_id"),
                Role.name.label("suggested_role_name"),
                AccessReview.id.label("review_id"),
                AccessReview.designation_id.label("old_designation_id"),
                AccessReview.branch_id.label("old_branch_id"),
                AccessReview.kept_key,
                AccessReview.reviewed_at,
                old_title.name.label("old_designation"),
                old_branch.name.label("old_branch_name"),
                reviewer.username.label("reviewer_username"),
                reviewer_employee.first_name.label("reviewer_first_name"),
                reviewer_employee.last_name.label("reviewer_last_name"),
            )
            .join(Employee, Employee.id == AppUser.employee_id)
            .outerjoin(Designation, Designation.id == Employee.designation_id)
            .outerjoin(Branch, Branch.id == Employee.branch_id)
            .outerjoin(DesignationAccess, DesignationAccess.designation_id == Employee.designation_id)
            .outerjoin(Role, and_(Role.id == DesignationAccess.role_id, Role.is_active))
            .outerjoin(AccessReview, AccessReview.app_user_id == AppUser.id)
            .outerjoin(old_title, old_title.id == AccessReview.designation_id)
            .outerjoin(old_branch, old_branch.id == AccessReview.branch_id)
            .outerjoin(reviewer, reviewer.id == AccessReview.reviewed_by_user_id)
            .outerjoin(reviewer_employee, reviewer_employee.id == reviewer.employee_id)
            .where(AppUser.is_active, Employee.is_active)
            .order_by(DISPLAY_NAME, AppUser.id)
        )
        if user_id is not None:
            statement = statement.where(AppUser.id == user_id)
        rows = self._db.execute(statement).mappings().all()
        grants = UserRepository(self._db).grants_by_user([row["user_id"] for row in rows])

        items: list[AccessReviewItem] = []
        for row in rows:
            roles: list[RoleGrant] = grants.get(row["user_id"], [])
            role_ids = {grant.role_id for grant in roles}
            reviewed = row["review_id"] is not None
            title_changed = reviewed and row["old_designation_id"] != row["designation_id"]
            branch_changed = reviewed and row["old_branch_id"] != row["branch_id"]
            reasons: list[AccessReviewReason] = []
            if title_changed:
                reasons.append("JobTitleChanged")
            if branch_changed:
                reasons.append("BranchChanged")
            if row["suggested_access"] == "NoLogin":
                reasons.append("NoLoginNeeded")
            elif row["suggested_access"] == "Role" and role_ids != {row["suggested_role_id"]}:
                reasons.append("RoleDiffers")
            if not reasons:
                continue
            item = AccessReviewItem(
                user_id=row["user_id"],
                username=row["username"],
                display_name=row["display_name"],
                employee_id=row["employee_id"],
                employee_code=row["employee_code"],
                designation=row["designation"],
                previous_designation=row["old_designation"] if title_changed else None,
                branch_name=row["branch_name"],
                previous_branch_name=row["old_branch_name"] if branch_changed else None,
                roles=roles,
                suggested_access=row["suggested_access"],
                suggested_role_id=row["suggested_role_id"],
                suggested_role_name=row["suggested_role_name"],
                reasons=reasons,
                kept=False,
                reviewed_at=row["reviewed_at"],
                reviewed_by=" ".join(filter(None, (row["reviewer_first_name"], row["reviewer_last_name"])))
                or row["reviewer_username"],
                review_key="",
            )
            item.kept = not title_changed and not branch_changed and row["kept_key"] == _kept_key(item)
            grants_key = ",".join(sorted(f"{grant.role_id}@{grant.branch_id or ''}" for grant in roles))
            item.review_key = f"{row['designation_id']}/{row['branch_id']}/{_suggestion(item)}/{grants_key}"
            items.append(item)
        return items


def record_review(
    db: Session, actor: CurrentUser, user_id: int, employee_id: int | None, *, kept_key: str | None = None
) -> None:
    """The login's roles were just decided for the employee's present job title and branch. Not committed."""
    employee = db.get(Employee, employee_id) if employee_id is not None else None
    row = db.scalar(select(AccessReview).where(AccessReview.app_user_id == user_id))
    if employee is None:  # no job title to compare with
        if row is not None:
            db.delete(row)
        return
    if row is None:
        row = AccessReview(app_user_id=user_id)
        db.add(row)
    row.designation_id = employee.designation_id
    row.branch_id = employee.branch_id
    row.kept_key = kept_key
    row.reviewed_at = datetime.now(UTC).replace(tzinfo=None)
    row.reviewed_by_user_id = actor.id


def _suggestion(item: AccessReviewItem) -> str:
    return f"{item.suggested_access}:{item.suggested_role_id or ''}"


def _kept_key(item: AccessReviewItem) -> str:
    role_ids = sorted({grant.role_id for grant in item.roles})
    return f"{_suggestion(item)}|{','.join(map(str, role_ids))}"[:400]
