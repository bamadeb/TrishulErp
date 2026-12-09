"""Step 1.1 of the accounting module: the per-company set-up tables and the migration that creates them."""

import importlib.util
from pathlib import Path
from types import ModuleType

from sqlalchemy import select
from sqlalchemy.orm import Session

from trishul_api.db.models import (
    ACCOUNT_ROLES,
    AccountGroup,
    BankAccount,
    CompanyAccount,
    CostCentre,
    GlAccount,
    ItemCategoryAccount,
    TaxAccount,
)

from .sqlite_db import insert_row, sqlite_engine

MIGRATION = Path(__file__).parents[1] / "migrations" / "versions" / "20261201_0059_acc_foundations.py"
ROLES_MIGRATION = Path(__file__).parents[1] / "migrations" / "versions" / "20261209_0078_acc_cash_reconciliation.py"

TABLES = [
    "core.company",
    "core.branch",
    "core.currency",
    "core.item_category",
    "acc.account_class",
    "acc.account_group",
    "acc.gl_account",
    "acc.cost_centre",
    "acc.bank_account",
    "acc.company_account",
    "acc.tax_account",
    "acc.item_category_account",
]


def _migration(path: Path = MIGRATION) -> ModuleType:
    spec = importlib.util.spec_from_file_location(path.stem, path)
    assert spec is not None and spec.loader is not None
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


def test_migration_roles_match_the_model() -> None:
    # 0059 created the role check; 0078 (cash short / excess) is the latest migration to widen it.
    assert _migration(ROLES_MIGRATION).ACCOUNT_ROLES == ACCOUNT_ROLES
    assert ACCOUNT_ROLES[: len(_migration().ACCOUNT_ROLES)] == _migration().ACCOUNT_ROLES


def test_standard_groups_hang_under_known_classes_and_parents() -> None:
    module = _migration()
    classes = {code for code, _, _ in module._CLASSES}
    seen: set[str] = set()
    for code, name, class_code, parent, _sort in module._GROUPS:
        assert len(code) <= 10 and name
        assert class_code in classes
        assert parent is None or parent in seen, f"{code}: parent {parent} must come first"
        seen.add(code)
    assert {"SDEBT", "SCRED", "DUTIES", "TAXCR", "STOCK", "BANK", "CASH", "SALES", "PURCH"} <= seen


def test_company_set_up_rows_save_and_load() -> None:
    engine = sqlite_engine(TABLES)
    insert_row(engine, "core.company", id=1, code="TREAD", legal_name="Trishul Tread Pvt Ltd")
    insert_row(engine, "core.branch", id=1, company_id=1, code="HO", name="Head office")
    insert_row(engine, "core.currency", id=1, code="INR", name="Indian Rupee")
    insert_row(engine, "core.item_category", id=1, code="PARTS", name="Parts")
    insert_row(engine, "acc.account_class", id=1, code="AST", name="Assets", class_type="Asset")
    insert_row(engine, "acc.account_group", id=1, code="BANK", name="Bank Accounts", account_class_id=1)
    insert_row(engine, "acc.account_group", id=2, code="TREAD01", name="Branch Cash", account_class_id=1, company_id=1)
    insert_row(
        engine,
        "acc.gl_account",
        id=1,
        company_id=1,
        account_code="1100",
        account_name="SBI current account",
        account_group_id=1,
        account_type="Bank",
    )
    with Session(engine) as session:
        session.add_all(
            [
                CompanyAccount(company_id=1, account_role="BANK_CHARGES", gl_account_id=1),
                TaxAccount(company_id=1, tax_component="IGST", direction="Input", gl_account_id=1),
                ItemCategoryAccount(company_id=1, item_category_id=1, stock_gl_account_id=1),
                CostCentre(company_id=1, code="HO-SVC", name="Head office service", cost_centre_type="Service"),
                BankAccount(
                    company_id=1,
                    branch_id=1,
                    gl_account_id=1,
                    bank_name="SBI",
                    account_type="Current",
                    currency_id=1,
                ),
            ]
        )
        session.commit()

        assert session.scalar(select(CompanyAccount.account_role)) == "BANK_CHARGES"
        assert session.scalar(select(TaxAccount.direction)) == "Input"
        assert session.scalar(select(ItemCategoryAccount.stock_gl_account_id)) == 1
        assert session.scalar(select(CostCentre.company_id)) == 1
        assert session.scalar(select(BankAccount.branch_id)) == 1
        standard = session.scalars(select(AccountGroup.code).where(AccountGroup.company_id.is_(None))).all()
        assert standard == ["BANK"]
        assert session.scalar(select(GlAccount.account_name)) == "SBI current account"
