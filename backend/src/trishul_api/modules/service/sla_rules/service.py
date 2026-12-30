"""SLA rules (svc.sla_rule): the screen where an admin sets how fast calls must be closed.

The rule a call gets is decided in modules/service/sla.py (most specific active rule of the call's company);
this module only maintains the rules. A changed rule applies to calls logged from then on: calls already
logged keep their due time, and calls imported from an OEM keep the OEM's.
"""

from datetime import UTC, datetime

from sqlalchemy import select
from sqlalchemy.orm import Session

from trishul_api.auth import CurrentUser, RequestScope
from trishul_api.common.concurrency import check_row_version
from trishul_api.common.errors import ApiError, NotFound
from trishul_api.db.models import Branch, LookupType, LookupValue, Principal, SlaRule
from trishul_api.modules.service import sla
from trishul_api.modules.service.sla_rules.schemas import (
    SlaOption,
    SlaRuleCreate,
    SlaRuleFormOptions,
    SlaRuleItem,
    SlaRulePreview,
    SlaRulePreviewQuery,
    SlaRuleQuery,
    SlaRuleUpdate,
)

CALL_TYPE = "CALL_TYPE"
_PRIORITY_ORDER = {"Critical": 0, "High": 1, "Normal": 2, "Low": 3, None: 4}


class SlaRuleService:
    def __init__(self, db: Session, actor: CurrentUser) -> None:
        self._db = db
        self._actor = actor

    # ------------------------------------------------------------------ reads

    def list(self, scope: RequestScope, query: SlaRuleQuery) -> list[SlaRuleItem]:
        company_id = self._company(scope)
        statement = select(SlaRule).where(SlaRule.company_id == company_id)
        if query.status != "all":
            statement = statement.where(SlaRule.is_active == (query.status == "active"))
        rules = list(self._db.scalars(statement))
        brands, call_types = self._names()
        items = [_item(rule, brands, call_types) for rule in rules]
        # Most specific first, then as the matching picks them (lowest id wins a tie).
        items.sort(
            key=lambda r: (
                -r.specificity,
                r.brand_name or "~",
                r.call_type_name or "~",
                _PRIORITY_ORDER.get(r.priority, 4),
                r.id,
            )
        )
        return items

    def form_options(self) -> SlaRuleFormOptions:
        brands, call_types = self._names()
        return SlaRuleFormOptions(
            brands=[
                SlaOption(id=i, name=n)
                for i, n in sorted(brands.items(), key=lambda kv: kv[1])
                if self._actor.can_see_principal(i)
            ],
            call_types=[SlaOption(id=i, name=n) for i, n in call_types.items()],
        )

    def preview(self, scope: RequestScope, query: SlaRulePreviewQuery) -> SlaRulePreview:
        company_id = self._company(scope)
        target = sla.match_rule(
            sla.active_rules(self._db, company_id),
            company_id=company_id,
            principal_id=query.principal_id,
            call_type_lookup_id=query.call_type_lookup_id,
            priority=query.priority,
        )
        if target is None:
            return SlaRulePreview(rule_id=None, resolution_hours=None, warn_before_minutes=None)
        rule = self._db.get(SlaRule, target.rule_id)
        return SlaRulePreview(
            rule_id=target.rule_id,
            resolution_hours=rule.resolution_hours if rule is not None else None,
            warn_before_minutes=target.warn_before_minutes,
        )

    # ------------------------------------------------------------------ writes

    def create(self, scope: RequestScope, data: SlaRuleCreate) -> SlaRuleItem:
        company_id = self._company(scope)
        self._check(company_id, data, None)
        rule = SlaRule(
            company_id=company_id,
            principal_id=data.principal_id,
            call_type_lookup_id=data.call_type_lookup_id,
            priority=data.priority,
            resolution_hours=data.resolution_hours,
            alert_before_minutes=data.alert_before_minutes,
            clock_type="Calendar",
            created_by_user_id=self._actor.id,
        )
        self._db.add(rule)
        self._db.commit()
        return self._item(rule)

    def update(self, rule_id: int, expected_row_version: bytes, data: SlaRuleUpdate) -> SlaRuleItem:
        rule = self._require(rule_id)
        check_row_version(rule.row_version, expected_row_version)
        if rule.is_active:
            self._check(rule.company_id, data, rule.id)
        else:
            self._check_references(data)
        rule.principal_id = data.principal_id
        rule.call_type_lookup_id = data.call_type_lookup_id
        rule.priority = data.priority
        rule.resolution_hours = data.resolution_hours
        rule.alert_before_minutes = data.alert_before_minutes
        rule.updated_at = _now()
        rule.updated_by_user_id = self._actor.id
        self._db.commit()
        return self._item(rule)

    def set_active(self, rule_id: int, active: bool) -> SlaRuleItem:
        rule = self._require(rule_id)
        if rule.is_active != active:
            if active:
                self._check_duplicate(
                    rule.company_id, rule.principal_id, rule.call_type_lookup_id, rule.priority, rule.id
                )
            rule.is_active = active
            rule.updated_at = _now()
            rule.updated_by_user_id = self._actor.id
            self._db.commit()
        return self._item(rule)

    # ------------------------------------------------------------------ helpers

    def _company(self, scope: RequestScope) -> int:
        """Rules belong to the company of the branch the user is working in."""
        branch = self._db.get(Branch, scope.branch_id) if scope.branch_id is not None else None
        if branch is None:
            raise ApiError("Choose a branch first: SLA rules belong to the branch's company.")
        return branch.company_id

    def _require(self, rule_id: int) -> SlaRule:
        """A rule of one of the user's companies, for one of their brands or for every brand."""
        rule = self._db.get(SlaRule, rule_id)
        if (
            rule is None
            or not (rule.principal_id is None or self._actor.can_see_principal(rule.principal_id))
            or not self._sees_company(rule.company_id)
        ):
            raise NotFound("SLA rule not found.")
        return rule

    def _sees_company(self, company_id: int) -> bool:
        """The company has a branch the user may work in."""
        branches = self._actor.branch_ids
        if branches is None:
            return True
        found = select(Branch.id).where(Branch.company_id == company_id, Branch.id.in_(sorted(branches))).limit(1)
        return self._db.scalar(found) is not None

    def _check(self, company_id: int, data: SlaRuleCreate, rule_id: int | None) -> None:
        self._check_references(data)
        self._check_duplicate(company_id, data.principal_id, data.call_type_lookup_id, data.priority, rule_id)

    def _check_references(self, data: SlaRuleCreate) -> None:
        errors: dict[str, list[str]] = {}
        if data.principal_id is not None:
            brand = self._db.get(Principal, data.principal_id)
            if brand is None or not brand.is_active:
                errors["principalId"] = ["Unknown brand."]
            elif not self._actor.can_see_principal(brand.id):
                errors["principalId"] = ["Not one of your brands."]
        if data.call_type_lookup_id is not None and not self._is_call_type(data.call_type_lookup_id):
            errors["callTypeLookupId"] = ["Unknown call type."]
        if data.alert_before_minutes is not None and data.alert_before_minutes >= data.resolution_hours * 60:
            errors["alertBeforeMinutes"] = ["The warning must come before the due time: less than the hours to close."]
        if errors:
            raise ApiError("Check the rule.", errors=errors)

    def _check_duplicate(
        self,
        company_id: int,
        principal_id: int | None,
        call_type_id: int | None,
        priority: str | None,
        rule_id: int | None,
    ) -> None:
        """Two active rules for the same brand, call type and priority would make one of them dead."""
        statement = select(SlaRule.id).where(
            SlaRule.company_id == company_id,
            SlaRule.is_active,
            SlaRule.principal_id == principal_id if principal_id is not None else SlaRule.principal_id.is_(None),
            SlaRule.call_type_lookup_id == call_type_id
            if call_type_id is not None
            else SlaRule.call_type_lookup_id.is_(None),
            SlaRule.priority == priority if priority is not None else SlaRule.priority.is_(None),
        )
        if rule_id is not None:
            statement = statement.where(SlaRule.id != rule_id)
        if self._db.scalars(statement.limit(1)).first() is not None:
            raise ApiError(
                "An active rule for this brand, call type and priority already exists: change that rule instead."
            )

    def _is_call_type(self, value_id: int) -> bool:
        return (
            self._db.scalars(
                select(LookupValue.id)
                .join(LookupType, LookupType.id == LookupValue.lookup_type_id)
                .where(LookupValue.id == value_id, LookupType.code == CALL_TYPE, LookupValue.is_active)
                .limit(1)
            ).first()
            is not None
        )

    def _names(self) -> tuple[dict[int, str], dict[int, str]]:
        brands = {
            row.id: row.name
            for row in self._db.execute(select(Principal.id, Principal.name).where(Principal.is_active))
        }
        call_types = {
            row.id: row.label
            for row in self._db.execute(
                select(LookupValue.id, LookupValue.label)
                .join(LookupType, LookupType.id == LookupValue.lookup_type_id)
                .where(LookupType.code == CALL_TYPE, LookupValue.is_active)
                .order_by(LookupValue.sort_order, LookupValue.label)
            )
        }
        return brands, call_types

    def _item(self, rule: SlaRule) -> SlaRuleItem:
        self._db.refresh(rule)
        brands, call_types = self._names()
        return _item(rule, brands, call_types)


def _item(rule: SlaRule, brands: dict[int, str], call_types: dict[int, str]) -> SlaRuleItem:
    return SlaRuleItem(
        id=rule.id,
        principal_id=rule.principal_id,
        brand_name=brands.get(rule.principal_id) if rule.principal_id is not None else None,
        call_type_lookup_id=rule.call_type_lookup_id,
        call_type_name=call_types.get(rule.call_type_lookup_id) if rule.call_type_lookup_id is not None else None,
        priority=rule.priority,
        resolution_hours=rule.resolution_hours,
        alert_before_minutes=rule.alert_before_minutes,
        specificity=sum(f is not None for f in (rule.principal_id, rule.call_type_lookup_id, rule.priority)),
        is_active=rule.is_active,
        row_version=rule.row_version,
    )


def _now() -> datetime:
    return datetime.now(UTC).replace(tzinfo=None)
