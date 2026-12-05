"""The task master: categories (lead generation, opportunity development) and the editable task types under them."""

from sqlalchemy import select
from sqlalchemy.exc import IntegrityError
from sqlalchemy.orm import Session, aliased

from trishul_api.auth import CurrentUser
from trishul_api.common.concurrency import check_row_version
from trishul_api.common.errors import ApiError, NotFound
from trishul_api.db.models import AppUser, StatusHistory, TaskCategory, TaskType
from trishul_api.modules.presales.common import MASTER_MANAGE, err, now, require
from trishul_api.modules.presales.task_schemas import TaskCategoryOut, TaskHistoryItem, TaskTypeIn, TaskTypeOut


class TaskMasterService:
    def __init__(self, db: Session, actor: CurrentUser) -> None:
        self._db = db
        self._actor = actor

    def categories(self) -> list[TaskCategoryOut]:
        rows = self._db.scalars(select(TaskCategory).where(TaskCategory.is_active).order_by(TaskCategory.sort_order))
        return [TaskCategoryOut(id=c.id, code=c.code, name=c.name) for c in rows]

    def types(self, include_inactive: bool = False) -> list[TaskTypeOut]:
        statement = (
            select(TaskType, TaskCategory.name)
            .join(TaskCategory, TaskCategory.id == TaskType.task_category_id)
            .order_by(TaskCategory.sort_order, TaskType.sort_order, TaskType.id)
        )
        if not include_inactive:
            statement = statement.where(TaskType.is_active)
        return [self._out(t, name) for t, name in self._db.execute(statement)]

    def create(self, data: TaskTypeIn) -> TaskTypeOut:
        require(self._actor, MASTER_MANAGE, "Managing task types needs the pre-sales master permission.")
        code = data.code.upper()
        category = self._category(data.task_category_id)
        if self._db.scalar(select(TaskType.id).where(TaskType.code == code)) is not None:
            raise err("code", "A task type with this code already exists.")
        row = TaskType(created_by_user_id=self._actor.id)
        self._fill(row, data, code)
        self._db.add(row)
        self._flush()
        self._db.refresh(row)
        return self._out(row, category.name)

    def update(self, type_id: int, expected: bytes, data: TaskTypeIn) -> TaskTypeOut:
        require(self._actor, MASTER_MANAGE, "Managing task types needs the pre-sales master permission.")
        row = self._db.get(TaskType, type_id)
        if row is None:
            raise NotFound("No such task type.")
        check_row_version(row.row_version, expected)
        category = self._category(data.task_category_id)
        code = data.code.upper()
        if self._db.scalar(select(TaskType.id).where(TaskType.code == code, TaskType.id != row.id)) is not None:
            raise err("code", "A task type with this code already exists.")
        self._fill(row, data, code)
        row.updated_at, row.updated_by_user_id = now(), self._actor.id
        self._flush()
        self._db.refresh(row)
        return self._out(row, category.name)

    def history(self, activity_id: int) -> list[TaskHistoryItem]:
        who = aliased(AppUser)
        rows = self._db.execute(
            select(StatusHistory, who.username)
            .outerjoin(who, who.id == StatusHistory.changed_by_user_id)
            .where(StatusHistory.entity_type == "pre.sales_activity", StatusHistory.entity_id == activity_id)
            .order_by(StatusHistory.changed_at, StatusHistory.id)
        ).all()
        return [
            TaskHistoryItem(
                from_status=h.from_status, to_status=h.to_status, changed_at=h.changed_at, changed_by=name,
                remarks=h.remarks,
            )
            for h, name in rows
        ]  # fmt: skip

    def _category(self, category_id: int) -> TaskCategory:
        category = self._db.get(TaskCategory, category_id)
        if category is None or not category.is_active:
            raise err("taskCategoryId", "Choose a task category.")
        return category

    @staticmethod
    def _fill(row: TaskType, data: TaskTypeIn, code: str) -> None:
        row.task_category_id, row.code, row.name = data.task_category_id, code, data.name
        row.is_customer_contact, row.sort_order, row.is_active = (
            data.is_customer_contact,
            data.sort_order,
            data.is_active,
        )

    @staticmethod
    def _out(row: TaskType, category_name: str) -> TaskTypeOut:
        return TaskTypeOut(
            id=row.id, task_category_id=row.task_category_id, category_name=category_name, code=row.code, name=row.name,
            is_customer_contact=row.is_customer_contact, sort_order=row.sort_order, is_active=row.is_active,
            row_version=row.row_version,
        )  # fmt: skip

    def _flush(self) -> None:
        try:
            self._db.flush()
            self._db.commit()
        except IntegrityError as error:
            self._db.rollback()
            raise ApiError("The task type could not be saved.") from error
