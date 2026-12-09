"""The standard chart of accounts a company starts from (Indian, Tally-style groups from migration 0059).

Applying it creates the ledgers a company does not have yet (matched by code), then fills the posting roles and
GST ledgers that are still empty. It never changes or removes what a company already has, so it can be applied
again after edits. Bank ledgers are not in it: each bank account adds its own (step 1.6).
"""

from typing import NamedTuple

from trishul_api.db.models import AccountRole, GlAccountAccountType, TaxAccountComponent, TaxAccountDirection


class TemplateLedger(NamedTuple):
    code: str
    name: str
    group: str  # standard group code
    account_type: GlAccountAccountType
    role: AccountRole | None = None
    control: bool = False  # balance kept per customer / supplier; no manual journals
    manual: bool = True  # manual journals allowed


L = TemplateLedger

LEDGERS: tuple[TemplateLedger, ...] = (
    # ------------------------------------------------------------------ equity
    L("3010", "Share Capital", "CAP", "General"),
    L("3020", "Retained Earnings", "RES", "General", "RETAINED_EARNINGS", manual=False),
    L("3030", "Opening Balance Difference", "RES", "General", "OPENING_DIFFERENCE", manual=False),
    # ------------------------------------------------------------------ liabilities
    L("2010", "Secured Loans", "SECLN", "General"),
    L("2020", "Unsecured Loans", "UNSLN", "General"),
    L("2030", "Bank OD / Cash Credit", "BANKOD", "General"),
    L("2110", "Trade Creditors", "SCRED", "Payable", "CREDITORS", control=True, manual=False),
    L("2210", "Output CGST", "DUTIES", "Tax"),
    L("2220", "Output SGST", "DUTIES", "Tax"),
    L("2230", "Output IGST", "DUTIES", "Tax"),
    L("2240", "Output Cess", "DUTIES", "Tax"),
    L("2250", "CGST Payable (Reverse Charge)", "DUTIES", "Tax"),
    L("2260", "SGST Payable (Reverse Charge)", "DUTIES", "Tax"),
    L("2270", "IGST Payable (Reverse Charge)", "DUTIES", "Tax"),
    L("2280", "TDS Payable", "DUTIES", "Tax", "TDS_PAYABLE"),
    L("2290", "Professional Tax Payable", "DUTIES", "Tax"),
    L("2310", "Provision for Expenses", "PROV", "General"),
    L("2320", "Salary Payable", "PROV", "General"),
    L("2410", "Advances from Customers", "CUSTADV", "General", "CUSTOMER_ADVANCE", manual=False),
    L("2510", "Goods Received Not Invoiced", "CURLIA", "General", "GRNI", manual=False),
    L("2910", "Suspense Account", "SUSP", "General"),
    # ------------------------------------------------------------------ assets
    L("1010", "Land & Building", "FIXED", "General"),
    L("1020", "Plant & Machinery", "FIXED", "General"),
    L("1030", "Furniture & Fixtures", "FIXED", "General"),
    L("1040", "Vehicles", "FIXED", "General"),
    L("1050", "Computers & Office Equipment", "FIXED", "General"),
    L("1090", "Accumulated Depreciation", "FIXED", "General"),
    L("1110", "Investments", "INVEST", "General"),
    L("1210", "Stock-in-Hand", "STOCK", "Stock", "STOCK", manual=False),
    L("1220", "Goods in Transit", "STOCK", "Stock"),
    L("1310", "Trade Debtors", "SDEBT", "Receivable", "DEBTORS", control=True, manual=False),
    L("1410", "Cash-in-Hand", "CASH", "Cash"),
    L("1610", "Advances to Suppliers", "LOANADV", "General", "SUPPLIER_ADVANCE", manual=False),
    L("1620", "Staff Advances", "LOANADV", "General"),
    L("1630", "Prepaid Expenses", "LOANADV", "General"),
    L("1710", "Security Deposits", "DEPOSIT", "General"),
    L("1810", "Input CGST", "TAXCR", "Tax"),
    L("1820", "Input SGST", "TAXCR", "Tax"),
    L("1830", "Input IGST", "TAXCR", "Tax"),
    L("1840", "Input Cess", "TAXCR", "Tax"),
    L("1850", "TDS Receivable", "TAXCR", "Tax", "TDS_RECEIVABLE"),
    # ------------------------------------------------------------------ income
    L("4010", "Sales", "SALES", "Income", "SALES", manual=False),
    L("4020", "Sales - Machines", "SALES", "Income"),
    L("4030", "Sales - Spare Parts", "SALES", "Income"),
    L("4110", "Service Income", "DIRINC", "Income", "SERVICE_INCOME"),
    L("4120", "AMC / Contract Income", "DIRINC", "Income"),
    L("4130", "Freight & Other Charges Recovered", "DIRINC", "Income", "OTHER_CHARGES_INCOME"),
    L("4210", "Interest Income", "INDINC", "Income"),
    L("4220", "Discount Received", "INDINC", "Income"),
    L("4230", "Round Off", "INDINC", "General", "ROUND_OFF", manual=False),
    # ------------------------------------------------------------------ expenses
    L("5010", "Purchases", "PURCH", "Expense", "PURCHASES"),
    L("5110", "Cost of Goods Sold", "DIREXP", "Expense", "COGS", manual=False),
    L("5120", "Freight Inward", "DIREXP", "Expense", "FREIGHT_INWARD"),
    L("5130", "Stock Adjustment (Gain / Loss)", "DIREXP", "Expense", "STOCK_ADJUSTMENT", manual=False),
    L("5140", "Service Consumables", "DIREXP", "Expense"),
    L("6010", "Salaries & Wages", "INDEXP", "Expense"),
    L("6020", "Rent", "INDEXP", "Expense"),
    L("6030", "Electricity", "INDEXP", "Expense"),
    L("6040", "Telephone & Internet", "INDEXP", "Expense"),
    L("6050", "Travelling & Conveyance", "INDEXP", "Expense"),
    L("6060", "Vehicle Running & Fuel", "INDEXP", "Expense"),
    L("6070", "Printing & Stationery", "INDEXP", "Expense"),
    L("6080", "Repairs & Maintenance", "INDEXP", "Expense"),
    L("6090", "Professional & Legal Fees", "INDEXP", "Expense"),
    L("6100", "Bank Charges", "INDEXP", "Expense", "BANK_CHARGES"),
    L("6110", "Interest on Loans", "INDEXP", "Expense"),
    L("6120", "Insurance", "INDEXP", "Expense"),
    L("6130", "Depreciation", "INDEXP", "Expense"),
    L("6140", "Discount Allowed", "INDEXP", "Expense", "DISCOUNT"),
    L("6150", "Bad Debts Written Off", "INDEXP", "Expense"),
    L("6160", "Office Expenses", "INDEXP", "Expense"),
    L("6170", "Staff Welfare", "INDEXP", "Expense"),
    L("6180", "Advertisement & Promotion", "INDEXP", "Expense"),
    L("6190", "Freight Outward", "INDEXP", "Expense"),
    L("6900", "Miscellaneous Expenses", "INDEXP", "Expense"),
    L("6910", "Cash Short / Excess", "INDEXP", "General", "CASH_DIFFERENCE", manual=False),
)

# (component, direction) -> ledger code
TAX_LEDGERS: dict[tuple[TaxAccountComponent, TaxAccountDirection], str] = {
    ("CGST", "Output"): "2210",
    ("SGST", "Output"): "2220",
    ("IGST", "Output"): "2230",
    ("Cess", "Output"): "2240",
    ("CGST", "Input"): "1810",
    ("SGST", "Input"): "1820",
    ("IGST", "Input"): "1830",
    ("Cess", "Input"): "1840",
    ("CGST", "Reverse charge"): "2250",
    ("SGST", "Reverse charge"): "2260",
    ("IGST", "Reverse charge"): "2270",
}
