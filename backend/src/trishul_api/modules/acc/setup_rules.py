"""What each posting role and GST ledger means, and which ledgers may fill it.

A ledger fits a role when its class is one of the role's classes and, where the role names one, its type matches
(debtors must be a Receivable ledger so balances are kept per customer, stock a Stock ledger, and so on).
"""

from typing import NamedTuple

from trishul_api.db.models import AccountRole, TaxAccountComponent, TaxAccountDirection


class RoleRule(NamedTuple):
    label: str
    description: str
    classes: frozenset[str]
    account_type: str | None = None


def _c(*classes: str) -> frozenset[str]:
    return frozenset(classes)


ROLE_RULES: dict[AccountRole, RoleRule] = {
    "DEBTORS": RoleRule("Debtors", "Customer balances (sales invoices, receipts)", _c("Asset"), "Receivable"),
    "CREDITORS": RoleRule("Creditors", "Supplier balances (supplier invoices, payments)", _c("Liability"), "Payable"),
    "SALES": RoleRule("Sales", "Sales of goods, unless the item category has its own ledger", _c("Income")),
    "SERVICE_INCOME": RoleRule("Service income", "Service and labour charges invoiced", _c("Income")),
    "OTHER_CHARGES_INCOME": RoleRule(
        "Other charges recovered", "Freight and other charges added to sales invoices", _c("Income")
    ),
    "PURCHASES": RoleRule("Purchases", "Direct purchases not received as stock", _c("Expense")),
    "FREIGHT_INWARD": RoleRule("Freight inward", "Freight and other charges on supplier invoices", _c("Expense")),
    "STOCK": RoleRule("Stock", "Value of stock in hand (perpetual)", _c("Asset"), "Stock"),
    "GRNI": RoleRule(
        "Goods received not invoiced", "Goods received (GRN) until the supplier invoice arrives", _c("Liability")
    ),
    "COGS": RoleRule("Cost of goods sold", "Cost of stock delivered or sold", _c("Expense")),
    "STOCK_ADJUSTMENT": RoleRule("Stock adjustment", "Stock count differences and write-offs", _c("Expense", "Income")),
    "ROUND_OFF": RoleRule("Round off", "Rupee rounding on invoices", _c("Expense", "Income")),
    "DISCOUNT": RoleRule("Discount allowed", "Discounts given on receipts", _c("Expense")),
    "CUSTOMER_ADVANCE": RoleRule("Customer advance", "Order advances until set against an invoice", _c("Liability")),
    "SUPPLIER_ADVANCE": RoleRule("Supplier advance", "Advances paid before the supplier invoice", _c("Asset")),
    "BANK_CHARGES": RoleRule("Bank charges", "Charges the bank deducts", _c("Expense")),
    "TDS_PAYABLE": RoleRule("TDS payable", "TDS deducted from supplier payments", _c("Liability")),
    "TDS_RECEIVABLE": RoleRule("TDS receivable", "TDS customers deduct from their payments", _c("Asset")),
    "RETAINED_EARNINGS": RoleRule("Retained earnings", "Profit carried forward at year end", _c("Equity")),
    "OPENING_DIFFERENCE": RoleRule(
        "Opening balance difference", "Balances the opening trial balance at go-live", _c("Equity", "Liability")
    ),
    "CASH_DIFFERENCE": RoleRule(
        "Cash short / excess", "Approved differences in a branch's daily cash count", _c("Expense", "Income")
    ),
}

TAX_DIRECTION_CLASSES: dict[TaxAccountDirection, frozenset[str]] = {
    "Output": _c("Liability"),
    "Input": _c("Asset"),
    "Reverse charge": _c("Liability"),
}
TAX_COMPONENTS: tuple[TaxAccountComponent, ...] = ("CGST", "SGST", "IGST", "Cess")
TAX_DIRECTIONS: tuple[TaxAccountDirection, ...] = ("Output", "Input", "Reverse charge")
#: GST ledgers that must be set before posting (Cess and reverse-charge Cess are only needed if used).
REQUIRED_TAX: frozenset[tuple[str, str]] = frozenset(
    (component, direction) for component in ("CGST", "SGST", "IGST") for direction in TAX_DIRECTIONS
)

# Item category ledgers: field -> allowed classes and type.
CATEGORY_FIELDS: dict[str, tuple[frozenset[str], str | None]] = {
    "sales": (_c("Income"), None),
    "purchase": (_c("Expense"), None),
    "stock": (_c("Asset"), "Stock"),
    "cogs": (_c("Expense"), None),
}
