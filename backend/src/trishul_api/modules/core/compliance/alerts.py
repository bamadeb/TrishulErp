"""The conditions behind the document alerts (alert types DOC_EXPIRY and DOC_MISSING).

DOC_EXPIRY   a live company document has reached its renewal-due date, or expired, and nothing has replaced it.
             One alert per document and stage: due, then expired (so an expiry is told even if the renewal reminder
             was acknowledged). Renewing the document resolves it.
DOC_MISSING  a document a rule requires is missing, held only expired, or not yet valid. One alert per rule, target
             and state; adding the document, or an approved exemption, resolves it.

Both go to the "Responsible person": the employee named on the document, else on the rule. A confidential document
is not named in the alert: the text says only that a confidential document needs attention.
"""

import datetime as dt
from typing import Any

from sqlalchemy import select
from sqlalchemy.orm import Session

from trishul_api.db.models import CompanyDocument, DocumentType
from trishul_api.modules.alerts.conditions import Candidate, Scope
from trishul_api.modules.core.company_documents.service import document_status, renewal_due
from trishul_api.modules.core.compliance.gaps import ComplianceCheck

GAP_STATES = ("Missing", "Expired", "Not yet valid")


def _in_scope(scope: Scope, company_id: int | None, branch_id: int | None, principal_id: int | None) -> bool:
    # Region and brand-wide targets of a rule without a company carry no company: every company's rule sees them.
    if company_id is not None and company_id != scope.company_id:
        return False
    if scope.branch_id is not None and branch_id != scope.branch_id:
        return False
    return scope.principal_id is None or principal_id == scope.principal_id


def document_expiry(db: Session, scope: Scope, params: dict[str, Any], now: dt.datetime) -> list[Candidate]:
    today = now.date()
    stages = {"Due for renewal"} | ({"Expired"} if params.get("includeExpired", True) else set())
    renewed = {
        i
        for i in db.scalars(
            select(CompanyDocument.supersedes_document_id).where(
                CompanyDocument.is_active, CompanyDocument.supersedes_document_id.is_not(None)
            )
        ).all()
        if i is not None
    }
    rows = db.execute(
        select(CompanyDocument, DocumentType.name, DocumentType.reminder_days)
        .join(DocumentType, DocumentType.id == CompanyDocument.document_type_id)
        .where(
            CompanyDocument.is_active,
            CompanyDocument.expiry_date.is_not(None),
            CompanyDocument.company_id == scope.company_id,
        )
        .order_by(CompanyDocument.id)
    ).all()
    out: list[Candidate] = []
    for doc, type_name, reminder in rows:
        if doc.id in renewed or not _in_scope(scope, doc.company_id, doc.branch_id, doc.principal_id):
            continue
        due = renewal_due(doc.expiry_date, doc.renewal_due_date, reminder)
        status = document_status(doc.valid_from, doc.expiry_date, due, False, today)
        if status not in stages:
            continue
        expiry: dt.date = doc.expiry_date  # type: ignore[assignment]
        expired = status == "Expired"
        what = "A confidential document" if doc.is_confidential else f"{type_name} '{doc.title}'"
        when = (
            f"expired on {expiry:%d %b %Y}"
            if expired
            else f"expires on {expiry:%d %b %Y} ({(expiry - today).days} days)"
        )
        out.append(
            Candidate(
                entity_type="core.company_document",
                entity_id=doc.id,
                dedupe_key=f"core.company_document:{doc.id}:{'expired' if expired else 'due'}:{expiry.isoformat()}",
                company_id=doc.company_id,
                principal_id=doc.principal_id,
                branch_id=doc.branch_id,
                title=("Document expired: " if expired else "Renew document: ")
                + ("confidential document" if doc.is_confidential else doc.title),
                message=f"{what} {when}. Renew it and upload the new copy.",
                responsible_employee_id=doc.responsible_employee_id,
            )
        )
    return out


def document_missing(db: Session, scope: Scope, params: dict[str, Any], now: dt.datetime) -> list[Candidate]:
    states = set(params.get("states") or GAP_STATES)
    out: list[Candidate] = []
    for r in ComplianceCheck(db, now.date()).results():
        if not r.is_gap or r.state not in states:
            continue
        t = r.target
        if not _in_scope(scope, t.company_id or scope.company_id, t.branch_id, t.principal_id):
            continue
        name = r.document_type.name
        message = {
            "Missing": f"{t.label} has no {name}. Upload it, or ask for an exemption if it does not apply.",
            "Expired": f"The {name} of {t.label} has expired and nothing has replaced it. Upload the renewed one.",
            "Not yet valid": f"The {name} of {t.label} only starts later; there is none in force today.",
        }[r.state]
        out.append(
            Candidate(
                entity_type="core.document_requirement",
                entity_id=r.requirement.id,
                dedupe_key=f"core.document_requirement:{r.requirement.id}:{t.key}:{r.state}",
                company_id=t.company_id or scope.company_id,
                principal_id=t.principal_id,
                branch_id=t.branch_id,
                title=f"{name} {r.state.lower()}: {t.label}",
                message=message,
                responsible_employee_id=r.requirement.responsible_employee_id,
            )
        )
    return out
