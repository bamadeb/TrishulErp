"""Bulk import of the client's lead list: columns by heading, dry run, duplicates, feedback pairs, outcomes."""

import io
from datetime import date

import pytest
from sqlalchemy import Engine, func, select
from sqlalchemy.orm import Session

from trishul_api.common.errors import ApiError, Forbidden
from trishul_api.db.models import Lead, LeadFeedback
from trishul_api.modules.presales.lead_import_service import LeadImportService
from trishul_api.modules.presales.lead_schemas import LeadQuery
from trishul_api.modules.presales.lead_service import LeadService

from .sqlite_db import insert_row
from .test_presales import BOSS, SALES_PERMS, boss_user, sales_user
from .test_presales import db as db
from .test_presales import engine as engine

HEADER = (
    "CAMPAIGN,Current Status,SOURCE,MODEL,MONTH,DATE,CUSTOMER NAME,CONTACT NUMBER,LOCATION,SALES PERSON,Billed/Loss,"
    "Month Expected,TELE CALLING,SO FEEDBACK DATE,SO FEEDBACK 1,ACTIVITY DONE,SO FEEDBACK DATE,SO FEEDBACK 2"
)


@pytest.fixture(autouse=True)
def sources(engine: Engine) -> None:
    insert_row(engine, "pre.lead_source", id=2, code="INDIAMART", name="Indiamart", source_type="Indiamart")
    insert_row(engine, "pre.lead_source", id=3, code="TELE_CALLING", name="Tele calling", source_type="Tele calling")


def csv_file(*rows: str) -> bytes:
    return ("\n".join([HEADER, *rows]) + "\n").encode()


def run(db: Session, raw: bytes, dry_run: bool = False, user=None):  # type: ignore[no-untyped-def]
    return LeadImportService(db, user or boss_user()).run("leads.csv", raw, dry_run, None)


def count_leads(db: Session) -> int:
    return db.scalar(select(func.count()).select_from(Lead)) or 0


def test_a_dry_run_checks_the_file_and_saves_nothing(db: Session) -> None:
    raw = csv_file(
        "Digital Lead,open,Indiamart,EX210,APRIL,17.04.2026,Ranjan Ransingh,9861087222,Bhubaneswar,,,OCT,"
        "Requirement of EX210,,,,,"
    )
    result = run(db, raw, dry_run=True)
    assert (result.dry_run, result.ready, result.errors) == (True, 1, 0)
    assert result.rows[0].status == "Ready" and result.rows[0].lead_no is None
    assert count_leads(db) == 0


def test_import_saves_the_lead_with_its_fields_and_feedback_pairs(db: Session) -> None:
    raw = csv_file(
        "Digital Lead,open,India Mart,BHL,APRIL,17.04.2026,Ranjan Ransingh,9861087222,Patia,,,Jan-27,"
        "Requirement of BHL,18.06.2026,After rain.,no,24.08.2026,Planning in Oct."
    )
    result = run(db, raw)
    assert result.ready == 1 and result.feedback_remarks == 2
    row = result.rows[0]
    assert row.status == "Imported" and row.lead_no
    lead = db.scalar(select(Lead))
    assert lead.lead_date == date(2026, 4, 17) and lead.location_text == "Patia"
    assert lead.lead_source_id == 2 and lead.status == "New"
    assert lead.expected_purchase_month == date(2027, 1, 1) and lead.expected_purchase_note == "Jan-27"
    # BHL is not in the model list: kept as text, and said so
    assert lead.interested_model_id is None and lead.requirement_note == "Requirement of BHL | Model: BHL"
    assert any("BHL" in w for w in row.warnings)
    feedback = db.scalars(select(LeadFeedback).order_by(LeadFeedback.sequence_no)).all()
    assert [(f.sequence_no, f.feedback_date, f.feedback_text) for f in feedback] == [
        (1, date(2026, 6, 18), "After rain."),
        (2, date(2026, 8, 24), "Planning in Oct."),
    ]


def test_a_month_without_a_year_is_the_next_one_after_the_lead_date() -> None:
    month = LeadImportService._month
    assert month("OCT", date(2026, 4, 17)) == date(2026, 10, 1)
    assert month("JAN", date(2026, 8, 1)) == date(2027, 1, 1)
    assert month("OCT/NOV", date(2026, 8, 1)) == date(2026, 10, 1)
    assert month("Sep-27", date(2026, 8, 1)) == date(2027, 9, 1)
    assert month("SEPT", date(2026, 8, 1)) == date(2026, 9, 1)
    assert month("soon", date(2026, 8, 1)) is None


def test_rows_with_problems_are_reported_and_the_good_ones_still_import(db: Session) -> None:
    raw = csv_file(
        ",,Indiamart,,,01.05.2026,Good One,9861000001,,,,,,,,,,",
        ",,Facebook,,,01.05.2026,Bad Source,9861000002,,,,,,,,,,",
        ",,Indiamart,,,01.05.2026,Bad Phone,12345,,,,,,,,,,",
        ",,Indiamart,,,01.05.2026,,9861000003,,,,,,,,,,",
    )
    result = run(db, raw)
    assert [r.status for r in result.rows] == ["Imported", "Error", "Error", "Error"]
    assert "Facebook" in result.rows[1].messages[0]
    assert count_leads(db) == 1


def test_a_phone_on_an_open_lead_is_skipped_so_a_second_upload_adds_nothing(db: Session) -> None:
    raw = csv_file(",,Tele Calling,,,01.05.2026,Ranjan,9861000001,,,,,,,,,,")
    assert run(db, raw).ready == 1
    again = run(db, raw)
    assert (again.ready, again.skipped) == (0, 1) and "already has" in again.rows[0].messages[0]
    assert count_leads(db) == 1


def test_a_future_lead_date_becomes_today_and_a_missing_one_is_flagged(db: Session) -> None:
    raw = csv_file(
        ",,Indiamart,,,01.01.2099,Future,9861000001,,,,,,,,,,",
        ",,Indiamart,,,,Undated,9861000002,,,,,,,,,,",
    )
    result = run(db, raw)
    assert [lead.lead_date for lead in db.scalars(select(Lead).order_by(Lead.id))] == [date.today(), date.today()]
    assert all(r.warnings for r in result.rows)


def test_loss_imports_a_lost_lead_and_billed_is_noted_not_converted(db: Session, engine: Engine) -> None:
    raw = csv_file(
        ",,Indiamart,,,01.05.2026,Lost One,9861000001,,,Loss,,,,,,,",
        ",,Indiamart,,,01.05.2026,Billed One,9861000002,,,Billed,,,,,,,",
    )
    refused = run(db, raw, dry_run=True)
    assert refused.rows[0].status == "Error" and "Not recorded" in refused.rows[0].messages[0]
    reasons = db.execute(select(func.count())).scalar()  # keeps the session open
    assert reasons is not None
    from trishul_api.db.models import LookupType, LookupValue

    type_id = db.scalar(select(LookupType.id).where(LookupType.code == "LOST_REASON"))
    insert_row(engine, "core.lookup_value", lookup_type_id=type_id, code="NOT_RECORDED", label="Not recorded")
    result = run(db, raw)
    assert [r.status for r in result.rows] == ["Imported", "Imported"]
    lost, billed = db.scalars(select(Lead).order_by(Lead.id)).all()
    assert lost.status == "Lost" and lost.lost_reason_lookup_id is not None
    assert billed.status == "New" and billed.converted_customer_id is None
    assert any("Billed" in w for w in result.rows[1].warnings)
    assert db.scalar(select(LookupValue.id).where(LookupValue.code == "NOT_RECORDED")) is not None


def test_the_salesperson_is_matched_by_name_and_otherwise_left_unassigned(db: Session) -> None:
    raw = csv_file(
        ",,Indiamart,,,01.05.2026,Has Owner,9861000001,,Chitra Das,,,,,,,,",
        ",,Indiamart,,,01.05.2026,No Owner,9861000002,,Nobody Known,,,,,,,,",
    )
    result = run(db, raw)
    assert result.ready == 2
    owner, nobody = db.scalars(select(Lead).order_by(Lead.id)).all()
    assert nobody.assigned_to_employee_id is None and any("Nobody Known" in w for w in result.rows[1].warnings)
    assert owner.assigned_to_employee_id == BOSS


def test_imported_leads_show_in_the_list_with_their_latest_feedback(db: Session) -> None:
    raw = csv_file(
        ",,Indiamart,,,01.05.2026,Listed,9861000001,Puri,,,,,18.06.2026,After Rain.,,,",
    )
    run(db, raw)
    item = LeadService(db, boss_user()).search(LeadQuery()).items[0]
    assert (item.location_text, item.last_feedback_text, item.feedback_count) == ("Puri", "After Rain.", 1)


def test_it_needs_the_lead_and_assign_permissions_and_a_usable_file(db: Session) -> None:
    raw = csv_file(",,Indiamart,,,01.05.2026,X,9861000001,,,,,,,,,,")
    with pytest.raises(Forbidden):
        run(db, raw, user=sales_user(permissions=SALES_PERMS))
    for bad in (b"", b"name,phone\n"):
        with pytest.raises(ApiError):
            run(db, bad)
    with pytest.raises(ApiError, match=r"Upload an .xlsx or .csv"):
        LeadImportService(db, boss_user()).run("leads.pdf", b"%PDF", True, None)


def test_the_template_is_a_workbook_the_import_can_read(db: Session) -> None:
    from openpyxl import load_workbook

    raw = LeadImportService.template()
    assert load_workbook(io.BytesIO(raw)).sheetnames == ["Leads", "Help"]
    result = LeadImportService(db, boss_user()).run("template.xlsx", raw, True, None)
    assert (result.total_rows, result.errors) == (1, 0)


def test_a_lead_imported_as_lost_is_not_imported_again_from_the_same_file(db: Session, engine: Engine) -> None:
    from trishul_api.db.models import LookupType

    type_id = db.scalar(select(LookupType.id).where(LookupType.code == "LOST_REASON"))
    insert_row(engine, "core.lookup_value", lookup_type_id=type_id, code="NOT_RECORDED", label="Not recorded")
    raw = csv_file(",,Indiamart,,,01.05.2026,Lost One,9861000001,,,Loss,,,,,,,")
    assert run(db, raw).ready == 1
    again = run(db, raw)
    assert (again.ready, again.skipped) == (0, 1)
    assert count_leads(db) == 1


def add_models(engine: Engine) -> None:
    for code, line in (("ANY-BHL", "Backhoe loader"), ("ANY-WL", "Wheel loader"), ("ANY-EXC", "Excavator")):
        insert_row(
            engine,
            "core.machine_model",
            model_code=code,
            model_name=f"{line} (any)",
            product_line=line,
            principal_id=20,
        )
    for code in ("EX-230 PRIME", "EX-230 SUPER", "EX-70"):
        insert_row(
            engine, "core.machine_model", model_code=code, model_name=code, product_line="Excavator", principal_id=20
        )


def test_a_kind_of_machine_takes_its_any_model_and_a_model_family_takes_the_line_generic(
    db: Session, engine: Engine
) -> None:
    add_models(engine)
    raw = csv_file(
        ",,Indiamart,BHL,,01.05.2026,Backhoe Buyer,9861000001,,,,,,,,,,",
        ",,Indiamart,WHEEL LOADER,,01.05.2026,Loader Buyer,9861000002,,,,,,,,,,",
        ",,Indiamart,EX230,,01.05.2026,Family Buyer,9861000003,,,,,,,,,,",
        ",,Indiamart,EX70,,01.05.2026,Exact Buyer,9861000004,,,,,,,,,,",
    )
    result = run(db, raw)
    assert result.ready == 4
    leads = {lead.prospect_name: lead for lead in db.scalars(select(Lead))}
    from trishul_api.db.models import MachineModel

    code = {m.id: m.model_code for m in db.scalars(select(MachineModel))}
    assert code[leads["Backhoe Buyer"].interested_model_id] == "ANY-BHL"
    assert code[leads["Loader Buyer"].interested_model_id] == "ANY-WL"
    assert code[leads["Family Buyer"].interested_model_id] == "ANY-EXC"
    assert code[leads["Exact Buyer"].interested_model_id] == "EX-70"
    # a kind of machine needs no note; a family keeps what the client wrote
    assert leads["Backhoe Buyer"].requirement_note is None
    assert leads["Family Buyer"].requirement_note == "Model: EX230"
    assert leads["Backhoe Buyer"].principal_id == 20
