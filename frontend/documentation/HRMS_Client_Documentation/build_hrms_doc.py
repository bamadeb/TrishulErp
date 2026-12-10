"""Client functional documentation for Trishul HRMS. Source-reviewed 8 December 2026.

Statuses describe what the Angular application and FastAPI services contain.
They are not a live user-acceptance test of every screen.
"""

from __future__ import annotations

from collections import Counter
from pathlib import Path

from docx import Document
from docx.enum.text import WD_ALIGN_PARAGRAPH, WD_LINE_SPACING
from docx.oxml import OxmlElement
from docx.oxml.ns import qn
from docx.shared import Cm, Pt, RGBColor

OUT = Path(__file__).with_name("Trishul_HRMS_Complete_Functional_Documentation.docx")
NAVY = RGBColor(0x0B, 0x3A, 0x6A)
BLUE = RGBColor(0x1D, 0x4E, 0x89)
GREY = RGBColor(0x47, 0x55, 0x69)
BLACK = RGBColor(0x1E, 0x29, 0x3B)

# feature, module, status, evidence
FEATURES: list[tuple[str, str, str, str]] = [
    ("HR home with live employee, attendance, leave and payroll figures", "HR Dashboard", "Implemented and Verified", "hr-dashboard.page.ts loads Employees, Attendance, Leave and Payroll APIs"),
    ("Approval queue on the HR dashboard", "HR Dashboard", "Implemented and Verified", "Approval dialogs on the dashboard"),
    ("Employee directory with lifecycle filters", "Employee Management", "Implemented and Verified", "Employee list: active, probation, notice, exited, archived"),
    ("Employee create and edit form", "Employee Management", "Implemented and Verified", "employee-form.page and core employee APIs"),
    ("Guided onboarding checklist separate from the employee form", "Employee Onboarding", "Not Implemented", "No dedicated onboarding workflow module"),
    ("Employment status Active, Notice and Exited", "Employee Lifecycle", "Partially Implemented", "Status is stored; a clearance workflow was not found"),
    ("Resignation and exit clearance", "Employee Lifecycle", "Not Implemented", "No exit-clearance module in HR routes"),
    ("Organization, department and designation maintenance", "Organization", "Implemented and Verified", "organization.page and hr organization service"),
    ("Reporting manager assignment with effective date and reason", "Reporting Structure", "Implemented and Verified", "reporting assignment API and screens"),
    ("Administration teams", "Team Management", "Implemented and Verified", "Teams live under Administration, not a separate HR team engine"),
    ("Attendance dashboard, daily board and monthly muster", "Attendance", "Implemented and Verified", "Attendance routes and attendance service"),
    ("Shift assignment and organization attendance rules", "Shift Management", "Implemented and Verified", "Shift and rules screens; rules stored as hr.attendance.rules"),
    ("Biometric device, mapping and punch import", "Biometric", "Implemented and Verified", "Biometric module and screens"),
    ("Face attendance, face approval and work locations", "Face Attendance", "Implemented and Verified", "Face attendance routes"),
    ("Automatic geo-fence rejection of every outside punch", "Geo-fencing", "Requires Client Confirmation", "Work locations exist; a universal reject-outside-fence rule was not confirmed as the only punch gate"),
    ("Missing-punch and correction requests", "Attendance Regularization", "Implemented and Verified", "Employee request and approver screens"),
    ("Exception queue with an explicit resolved status", "Attendance Exceptions", "Implemented and Verified", "Missing Punch and Absent cannot be closed without a chosen status"),
    ("Leave types AL, CL and CO and the TTPL policy", "Leave", "Implemented and Verified", "configure_ttpl_leave_policy.py and leave services"),
    ("Leave dashboard, requests, balances, calendar, holidays and policies", "Leave", "Implemented and Verified", "leave.routes.ts marks these screens live"),
    ("Leave reports screen", "Leave", "UI Available – Backend Pending", "Route leave/reports is a placeholder that loads no records"),
    ("Comp Off authorization, credit and 90-day lapse", "Comp Off", "Implemented and Verified", "comp_off_ops.py"),
    ("Holiday calendar", "Holiday Management", "Implemented and Verified", "Holiday screen and national holiday seed"),
    ("Standalone on-duty application", "On-Duty", "Not Implemented", "On duty is an attendance outcome and trip time, not its own request module"),
    ("Official visit time from an approved correction or an app trip", "On-Duty", "Implemented and Verified", "attendance policy.py counts those intervals as work"),
    ("Attendance cycle lock after 25th", "Attendance Finalization", "Implemented and Verified", "payroll cycle.py and finalization service"),
    ("Salary components, templates and employee structures", "Payroll", "Implemented and Verified", "Payroll routes and services"),
    ("Payroll run, validation and payslip", "Payroll", "Implemented and Verified", "Payroll processing and payslip document"),
    ("Payroll approval and bank payment file", "Payroll Approval", "Implemented and Verified", "Approval and payment screens"),
    ("Employee bank-detail collection and review", "Payroll", "Implemented and Verified", "Bank details workflow"),
    ("TA/DA from completed own-vehicle trips", "TA/DA", "Implemented and Verified", "tada service; trip rows are not rewritten"),
    ("TA/DA import screen", "TA/DA", "Requires Client Confirmation", "A menu entry exists; import behaviour must be confirmed against the screen the client uses"),
    ("Statutory contribution view", "Payroll", "Partially Implemented", "Statutory screen exists; filing to government portals is not a product function"),
    ("Expense claims and reimbursement payment", "Payroll", "Implemented and Verified", "Claims service under payroll"),
    ("Loan and salary-advance applications", "Payroll", "Implemented and Verified", "Loan service; accounts role can disburse"),
    ("Rewards nomination, committee review, certificate, notice and newsletter", "Rewards", "Implemented and Verified", "Awards and committee services"),
    ("Handbook acknowledgement", "Rewards", "Not Implemented", "Not built; committee rules are configured, not copied from a handbook"),
    ("Separate HR policy library outside leave and attendance rules", "HR Policy", "Not Implemented", "No general policy-document module"),
    ("In-app notifications for leave, attendance, payroll and awards", "Notifications", "Partially Implemented", "Notifications are queued for specific events; there is no universal alert designer inside HR"),
    ("Attendance, payroll and rewards reports", "Reports", "Implemented and Verified", "Report screens in those modules"),
    ("Single cross-HR analytics warehouse", "Reports", "Not Implemented", "Each module reports its own data"),
    ("My attendance, leave, awards, reimbursements, loans and bank details", "Employee Self-Service", "Implemented and Verified", "My ESS menu"),
    ("Team rewards, team reimbursements and leave approval", "Manager Self-Service", "Partially Implemented", "Manager screens exist for those queues; there is no single MSS shell"),
]

WORKFLOWS: list[tuple[str, list[tuple[str, str, str, str]]]] = [
    ("Employee creation", [
        ("Initiator", "HR", "Opens Employee Management and enters identity, job and contact details", "Record is saved"),
        ("Reviewer", "HR", "Checks department, designation and reporting manager", "Incomplete records stay editable"),
        ("System", "Trishul", "Stores the employee and makes the person available to attendance, leave and payroll", "Active employee"),
        ("Exception", "HR", "A duplicate code or a login that is not linked cannot be used", "Save is refused with a message"),
    ]),
    ("Department or designation change", [
        ("Initiator", "HR", "Edits the employee organization fields", "New department or designation"),
        ("System", "Trishul", "Later attendance, leave and payroll screens read the current assignment", "History of the person remains"),
        ("Exception", "HR", "A closed or missing department cannot be selected", "Change is not saved"),
    ]),
    ("Reporting manager change", [
        ("Initiator", "HR", "Assigns a manager with an effective date and a reason", "New reporting line"),
        ("Approver", "HR", "The assignment screen is the controlled change; it is not a silent overwrite", "Effective from the chosen date"),
        ("System", "Trishul", "Team leave, attendance and rewards queues follow the new manager", "Previous line is closed"),
    ]),
    ("Team assignment", [
        ("Initiator", "Administrator", "Maintains teams under Administration", "Team membership"),
        ("System", "Trishul", "Team membership is separate from the reporting manager", "Both can exist"),
    ]),
    ("Punch in and punch out", [
        ("Initiator", "Employee", "Punches through the mobile, face or biometric channel that is enabled", "IN and OUT are stored"),
        ("System", "Trishul", "Pairs IN with OUT, deducts lunch only while the employee is still punched in, and compares net time with 7 hours 30 minutes", "Present, Half Day, Absent, Missing Punch or In Progress"),
        ("Exception", "System", "A rejected or pending mobile punch is kept but is not attendance", "Day is not credited"),
    ]),
    ("Missing punch regularization", [
        ("Initiator", "Employee", "Submits a correction with a reason", "Request waits for review"),
        ("Reviewer", "Reporting manager or HR", "Approves or rejects with remarks", "Approved time counts as work"),
        ("Exception", "Reviewer", "Rejection leaves the original punches unchanged", "Employee can see the decision"),
    ]),
    ("Attendance exception resolution", [
        ("Initiator", "HR", "Opens Attendance Exceptions", "Missing punch or absence is listed"),
        ("Approver", "HR", "Must choose Present, Half day, Absent or On duty. The system does not invent a loss-of-pay result", "Day is classified"),
        ("Exception", "System", "Saving without a status is refused", "Queue stays open"),
    ]),
    ("Attendance finalization and lock", [
        ("Initiator", "HR", "Reviews the 26th-to-25th cycle", "Cycle stays open through the 25th"),
        ("Approver", "HR with finalize permission", "Locks from the day after the 25th when every day has a valid calculation", "Month is locked for payroll"),
        ("Exception", "System", "An already locked cycle, a future cycle, or unclassified days block the lock", "Payroll cannot treat the month as closed"),
    ]),
    ("Leave application and approval", [
        ("Initiator", "Employee", "Applies from My Leave for AL, CL or CO", "Request is submitted"),
        ("Reviewer", "Reporting manager", "Approves or rejects team requests", "Balance moves only after approval"),
        ("Approver", "HR", "Can view and act where leave manage or approve permission is granted", "Final status"),
        ("Exception", "System", "Insufficient balance, overlap, or a back-dated casual leave beyond one day is refused", "No balance change"),
    ]),
    ("Comp Off earning and approval", [
        ("Initiator", "Employee", "Asks for credit only after a weekly off, holiday or declared non-working day was worked", "Request waits"),
        ("Approver", "Reporting manager or HR", "Authorizes the day. An employee cannot authorize their own day", "Credit is posted to CO balance"),
        ("System", "Trishul", "Unused credit lapses after 90 days", "Balance is reduced and a notice is queued"),
        ("Exception", "System", "A working day, a short day below the half-day minimum, or a second credit for the same day is refused", "No credit"),
    ]),
    ("Holiday and weekly-off attendance", [
        ("Initiator", "HR", "Publishes the holiday calendar. Weekly off defaults to Sunday", "Those dates are non-working"),
        ("System", "Trishul", "Work on those dates does not become Comp Off until a manager authorizes it", "Ordinary absence rules do not invent holiday pay"),
        ("Exception", "Manager", "Holiday work without authorization does not credit leave", "Day stays unauthorized"),
    ]),
    ("On-duty time", [
        ("Initiator", "Employee or manager", "An approved attendance correction or a recorded app trip supplies out-of-office time", "Those minutes count as work"),
        ("System", "Trishul", "There is no separate on-duty request form", "The day is still classified by the attendance rules"),
    ]),
    ("TA/DA calculation and approval", [
        ("Initiator", "Service trip", "A completed or auto-closed own-bike or own-car trip is eligible", "Kilometres are read, not edited"),
        ("System", "Trishul", "Uses adjusted distance, otherwise map distance, otherwise GPS distance, then the bike or car rate", "A payable amount"),
        ("Approver", "HR", "Approves the employee for the payroll month before the amount is settled", "Decision is stored apart from the trip"),
        ("Exception", "HR", "A rejected trip is not paid. Other vehicles are not in the own-bike and own-car rule", "No TA"),
    ]),
    ("Monthly payroll processing", [
        ("Initiator", "Payroll user", "Opens the named month. Attendance is 26th of the previous month through 25th", "Preview and validation"),
        ("System", "Trishul", "Builds pay from the approved structure, attendance result and approved TA/DA", "Draft payslips"),
        ("Exception", "System", "An unlocked or incomplete attendance cycle blocks a trustworthy run", "Processing stops with the reason"),
    ]),
    ("Payroll approval and bank payment", [
        ("Reviewer", "Payroll approver", "Reviews the run and records a decision", "Approved or returned"),
        ("Approver", "Payroll user with manage permission", "Creates the bank payment from approved payslips whose bank details are accepted", "Payment batch"),
        ("Exception", "System", "Missing or unapproved bank details keep the employee out of the file", "Exception list"),
    ]),
    ("Payslip generation", [
        ("Initiator", "Payroll user", "Generates slips after the run is accepted", "PDF payslip"),
        ("Employee", "Employee", "Opens My payslip where that menu is granted", "Read-only slip"),
    ]),
    ("Rewards nomination and committee decision", [
        ("Initiator", "Manager, HOD or HR", "Nominates an employee for one of the six handbook awards", "Nomination starts at the next step"),
        ("Reviewer", "Reporting manager, then HOD, then HR", "Each step recommends, returns or rejects. HR does not select the winner", "Handed to the committee when one is active"),
        ("Approver", "Committee", "Members vote. The saved rule decides: all members, a majority, or the chairperson", "Selected or not selected"),
        ("System", "Trishul", "A selected winner receives a certificate. A notice and a newsletter can be published. No cash amount is stored", "Recognition record"),
        ("Exception", "HR", "If no active committee covers that award and period, the nomination stays with HR", "It is not auto-selected"),
    ]),
    ("Employee exit", [
        ("Initiator", "HR", "Can set employment status to Notice or Exited on the employee record", "Person leaves active lists"),
        ("Gap", "Client", "No resignation form, asset clearance or full-and-final workflow was found", "Not a completed exit process"),
    ]),
]


def shade(cell, hex_color: str) -> None:
    tc = cell._tc
    tc_pr = tc.get_or_add_tcPr()
    shd = OxmlElement("w:shd")
    shd.set(qn("w:fill"), hex_color)
    shd.set(qn("w:val"), "clear")
    tc_pr.append(shd)


def set_run_font(run, name: str = "Calibri", size: int = 11, bold: bool = False, color: RGBColor = BLACK) -> None:
    run.font.name = name
    run._element.rPr.rFonts.set(qn("w:eastAsia"), name)
    run.font.size = Pt(size)
    run.bold = bold
    run.font.color.rgb = color


def add_page_number(paragraph) -> None:
    run = paragraph.add_run()
    set_run_font(run, size=9, color=GREY)
    fld_begin = OxmlElement("w:fldChar")
    fld_begin.set(qn("w:fldCharType"), "begin")
    instr = OxmlElement("w:instrText")
    instr.set(qn("xml:space"), "preserve")
    instr.text = " PAGE "
    fld_end = OxmlElement("w:fldChar")
    fld_end.set(qn("w:fldCharType"), "end")
    run._r.append(fld_begin)
    run._r.append(instr)
    run._r.append(fld_end)


def add_toc(paragraph) -> None:
    run = paragraph.add_run()
    fld_begin = OxmlElement("w:fldChar")
    fld_begin.set(qn("w:fldCharType"), "begin")
    instr = OxmlElement("w:instrText")
    instr.set(qn("xml:space"), "preserve")
    instr.text = r' TOC \o "1-3" \h \z \u '
    fld_separate = OxmlElement("w:fldChar")
    fld_separate.set(qn("w:fldCharType"), "separate")
    text = OxmlElement("w:t")
    text.text = "Right-click and choose Update Field to refresh the table of contents."
    fld_end = OxmlElement("w:fldChar")
    fld_end.set(qn("w:fldCharType"), "end")
    run._r.append(fld_begin)
    run._r.append(instr)
    run._r.append(fld_separate)
    run._r.append(text)
    run._r.append(fld_end)


def style_heading(style, size: int, color: RGBColor, before: int, after: int) -> None:
    style.font.name = "Calibri"
    style.font.size = Pt(size)
    style.font.bold = True
    style.font.color.rgb = color
    style.paragraph_format.space_before = Pt(before)
    style.paragraph_format.space_after = Pt(after)
    style.paragraph_format.line_spacing = 1.08


def para(doc: Document, text: str, *, size: int = 11, bold: bool = False, color: RGBColor = BLACK, center: bool = False, space_after: int = 8) -> None:
    p = doc.add_paragraph()
    p.paragraph_format.space_after = Pt(space_after)
    p.paragraph_format.space_before = Pt(0)
    p.paragraph_format.line_spacing_rule = WD_LINE_SPACING.MULTIPLE
    p.paragraph_format.line_spacing = 1.12
    if center:
        p.alignment = WD_ALIGN_PARAGRAPH.CENTER
    run = p.add_run(text)
    set_run_font(run, size=size, bold=bold, color=color)


def bullets(doc: Document, items: list[str]) -> None:
    for item in items:
        p = doc.add_paragraph(style="List Bullet")
        p.clear()
        p.paragraph_format.space_after = Pt(2)
        run = p.add_run(item)
        set_run_font(run, size=11)


def table(doc: Document, headers: list[str], rows: list[list[str]]) -> None:
    grid = doc.add_table(rows=1 + len(rows), cols=len(headers))
    grid.style = "Table Grid"
    grid.autofit = True
    for index, header in enumerate(headers):
        cell = grid.rows[0].cells[index]
        cell.text = ""
        shade(cell, "0B3A6A")
        run = cell.paragraphs[0].add_run(header)
        set_run_font(run, size=10, bold=True, color=RGBColor(255, 255, 255))
    for r_index, row in enumerate(rows):
        for c_index, value in enumerate(row):
            cell = grid.rows[r_index + 1].cells[c_index]
            cell.text = ""
            if r_index % 2 == 1:
                shade(cell, "F4F7FB")
            run = cell.paragraphs[0].add_run(value)
            set_run_font(run, size=9)
    doc.add_paragraph().paragraph_format.space_after = Pt(6)


def h1(doc: Document, text: str) -> None:
    doc.add_heading(text, level=1)


def h2(doc: Document, text: str) -> None:
    doc.add_heading(text, level=2)


def h3(doc: Document, text: str) -> None:
    doc.add_heading(text, level=3)


def module(doc: Document, title: str, intro: str, purpose: str, functions: list[str], screens: list[str], actions: list[str], fields: list[str], flow: str, approval: str, roles: str, rules: list[str], notices: str, reports: str, technical: str, benefits: str, status: str) -> None:
    h1(doc, title)
    h2(doc, "Introduction")
    para(doc, intro)
    h2(doc, "Business purpose")
    para(doc, purpose)
    h2(doc, "Key functionalities")
    bullets(doc, functions)
    h2(doc, "Screens and tabs")
    bullets(doc, screens)
    h2(doc, "User actions")
    bullets(doc, actions)
    h2(doc, "Inputs and validations")
    bullets(doc, fields)
    h2(doc, "Process flow")
    para(doc, flow)
    h2(doc, "Approval hierarchy")
    para(doc, approval)
    h2(doc, "Roles and responsibilities")
    para(doc, roles)
    h2(doc, "Business rules")
    bullets(doc, rules)
    h2(doc, "Notifications")
    para(doc, notices)
    h2(doc, "Reports and outputs")
    para(doc, reports)
    h2(doc, "Database and API references")
    para(doc, technical)
    h2(doc, "Business benefits")
    para(doc, benefits)
    h2(doc, "Implementation status")
    para(doc, status, bold=True, color=NAVY)


def build() -> Counter:
    doc = Document()
    section = doc.sections[0]
    section.page_width = Cm(21.0)
    section.page_height = Cm(29.7)
    section.left_margin = Cm(1.8)
    section.right_margin = Cm(1.8)
    section.top_margin = Cm(1.8)
    section.bottom_margin = Cm(1.8)
    section.header_distance = Cm(0.6)
    section.footer_distance = Cm(0.6)
    section.different_first_page_header_footer = True

    normal = doc.styles["Normal"]
    normal.font.name = "Calibri"
    normal.font.size = Pt(11)
    normal.font.color.rgb = BLACK
    style_heading(doc.styles["Heading 1"], 18, NAVY, 16, 8)
    style_heading(doc.styles["Heading 2"], 14, BLUE, 12, 4)
    style_heading(doc.styles["Heading 3"], 12, RGBColor(0x33, 0x41, 0x55), 8, 3)

    header = section.header.paragraphs[0]
    header.alignment = WD_ALIGN_PARAGRAPH.RIGHT
    run = header.add_run("Trishul HRMS  ·  Functional documentation  ·  Version 1.0")
    set_run_font(run, size=9, color=NAVY)
    footer = section.footer.paragraphs[0]
    footer.alignment = WD_ALIGN_PARAGRAPH.CENTER
    run = footer.add_run("Confidential  ·  Prepared for client review  ·  Page ")
    set_run_font(run, size=9, color=GREY)
    add_page_number(footer)

    # Cover
    for _ in range(3):
        para(doc, "")
    para(doc, "TRISHUL ERP", size=14, bold=True, color=BLUE, center=True, space_after=4)
    para(doc, "Trishul HRMS", size=32, bold=True, color=NAVY, center=True, space_after=6)
    para(doc, "Complete Functional Documentation", size=18, color=BLUE, center=True)
    para(doc, "Human resources processes, approvals, roles and business rules", size=12, color=GREY, center=True, space_after=18)
    para(doc, "Document number  HRMS-FUNC-001", center=True, color=GREY)
    para(doc, "Version  1.0     ·     8 December 2026", center=True, color=GREY)
    para(doc, "Status  Issued for client review", center=True, color=GREY)
    para(doc, "Classification  Confidential", center=True, color=GREY, space_after=18)
    para(doc, "This document describes the HR functions present in the Trishul application on 8 December 2026. A screen or menu name is not treated as a completed process unless the corresponding service exists.", size=11, center=True, color=GREY)
    doc.add_page_break()

    h1(doc, "Document control")
    table(doc, ["Item", "Detail"], [
        ["Title", "Trishul HRMS Complete Functional Documentation"],
        ["Version", "1.0"],
        ["Date", "8 December 2026"],
        ["Prepared from", "Angular HR application, FastAPI HR services and SQL Server models"],
        ["Audience", "Client management, HR and business stakeholders"],
        ["Method", "Source review. Application code and database rows were not changed."],
    ])
    h2(doc, "Version history")
    table(doc, ["Version", "Date", "Description"], [
        ["1.0", "8 December 2026", "First client issue, based on the current HR menus and services."],
    ])
    h2(doc, "How to read the status labels")
    bullets(doc, [
        "Implemented and Verified — a screen and a matching service were found in the source.",
        "Partially Implemented — the main path exists, but a related step is missing or limited.",
        "UI Available – Backend Pending — a route or page is present and does not load or save records.",
        "Backend Available – UI Pending — a service exists without a matching HR screen.",
        "Not Implemented — the process was not found.",
        "Requires Client Confirmation — the product can be configured more than one way, or the business rule in the request does not match the code.",
    ])

    h1(doc, "Contents")
    add_toc(doc.add_paragraph())
    para(doc, "Open the document in Microsoft Word and update the table of contents so page numbers appear.", size=10, color=GREY)
    doc.add_page_break()

    h1(doc, "Executive summary")
    para(doc, "Trishul HRMS is the human-resources part of Trishul ERP. Employees are signed in with Amazon Cognito. What each person can open is decided by permission codes on their role, not by a fixed job title inside the program.")
    para(doc, "The working product covers the employee record, organization and reporting lines, attendance with shifts and corrections, leave for Annual Leave, Casual Leave and Comp Off, payroll from the 26th to the 25th, TA/DA for own-vehicle service trips, and rewards that end in a certificate rather than a cash award.")
    para(doc, "Several items that a client pack often expects are not separate modules. There is no guided onboarding checklist, no resignation clearance, no standalone on-duty application, no general policy library, and the Leave Reports page is still a placeholder. Early-exit grace is configurable and its stored default is zero minutes, not fifteen.")
    counts = Counter(item[2] for item in FEATURES)
    table(doc, ["Implementation status", "Features in this review"], [[name, str(counts[name])] for name in [
        "Implemented and Verified", "Partially Implemented", "UI Available – Backend Pending", "Backend Available – UI Pending", "Not Implemented", "Requires Client Confirmation",
    ]])

    h1(doc, "Introduction")
    para(doc, "Trishul is used by HR, reporting managers and employees. The HR menu groups dashboard, rewards, employees, organization, face attendance, attendance, leave and payroll. Employees reach their own attendance, leave, awards, reimbursements, loans and bank details through My ESS. Managers reach team rewards and team reimbursements from their own menu entries.")
    para(doc, "The application is Angular with Angular Material on the screen and Python FastAPI behind it. Records are stored in Microsoft SQL Server. This environment uses SQL Server; it is not limited to the Express edition. Sign-in is AWS Cognito with a bearer token. The selected branch and brand are sent with each call so data is limited to the user's scope.")

    h1(doc, "Overall HRMS architecture")
    bullets(doc, [
        "Screen: Angular application, route /hr, permission checks before a page opens.",
        "Service: FastAPI modules under hr for employees, organization, reporting, attendance, face attendance, biometric, leave, payroll, TA/DA and rewards.",
        "Data: SQL Server schemas, principally hr and core, plus service trips in trk for TA/DA.",
        "Identity: Cognito access token. Roles and permission codes decide menus.",
        "Notifications: selected events queue an in-app or email-style notification. There is no general HR alert designer.",
    ])
    para(doc, "Payroll never treats a calendar month as the attendance period. The named payroll month uses the 26th of the previous month through the 25th. November 2026 is 26 October 2026 to 25 November 2026. December 2026 is 26 November 2026 to 25 December 2026. January 2027 is 26 December 2026 to 25 January 2027. The lock can start on the day after the 25th.")

    module(
        doc, "HR Dashboard",
        "The HR Dashboard is the landing page for people who can view employees. It brings together headcount, attendance, leave and payroll signals and a list of items waiting for a decision.",
        "Give HR one place to see who is waiting and to open the module that owns the work.",
        ["Employee counts by lifecycle.", "Attendance summary for the current view.", "Leave requests that need attention.", "Payroll runs that are in progress.", "An approval list with a detail dialog."],
        ["HR Dashboard at /hr/dashboard."],
        ["Filter the approval list.", "Open an item and record a decision where the underlying module allows it.", "Follow a link into attendance, leave or payroll."],
        ["Filters are the status values the approval list already knows. The page does not invent counts."],
        "The page asks the employee, attendance, leave and payroll services together. A service that fails does not invent a zero that looks like a real result; the error is shown.",
        "The dashboard does not replace the approver of each module. Leave still follows the leave approver, attendance corrections follow their reviewer, and payroll follows the payroll decision.",
        "A user needs employee view or employee manage permission to open the HR area. Finer actions still depend on the module permission.",
        ["Figures come from live services, not from a fixed sample pack.", "The older mock dashboard file is not the page that is routed."],
        "The dashboard surfaces pending work. Each module sends its own notification when a request is created or decided.",
        "The dashboard is an operational view. Formal registers are in the module report screens.",
        "Screen: hr-dashboard.page. Services: employee counts, attendance dashboard, leave requests, payroll runs.",
        "Managers and HR see outstanding work without opening every menu.",
        "Implemented and Verified for the live dashboard. It is not a separate analytics warehouse.",
    )

    module(
        doc, "Employee Management",
        "Employee Management is the record of the person: identity, job, department, designation, manager and employment status.",
        "Keep one employee master that attendance, leave, payroll and rewards all use.",
        ["Search the directory.", "Create and edit an employee.", "Filter by lifecycle: active, probation, notice, exited and archived.", "Link a person to a login where a user account exists."],
        ["Employee Management.", "Employee form.", "My Profile for the signed-in employee."],
        ["HR creates or updates a record.", "An employee views the profile that is exposed to them."],
        ["Name, code, contact, department, designation, manager and status are validated by the employee service.", "A login that is not linked to an employee cannot act as that employee in leave, rewards or attendance self-service."],
        "HR saves the employee. Downstream modules read that row. They do not keep a second employee master.",
        "There is no separate employee-approval chain in this module. Changes are made by a user who has core.employee.manage.",
        "HR maintains the master. Employees see their own profile. Managers see people through team and reporting permissions, not by editing the master.",
        ["Employment status includes Active, Notice and Exited.", "Probation and archived are directory views of lifecycle, not extra payroll engines."],
        "No dedicated 'employee created' campaign was found beyond the normal audit of the save.",
        "The directory itself is the register. Payroll and attendance reports use the same people.",
        "API: core employees. Tables: core.employee, hr.department, hr.designation.",
        "One master avoids duplicate people in payroll and attendance.",
        "Implemented and Verified for create, edit and directory. Onboarding checklists and exit clearance are not part of this screen.",
    )

    module(
        doc, "Organization and reporting structure",
        "Organization Management holds departments and designations. Reporting Structure holds who reports to whom, with an effective date.",
        "Make the hierarchy that leave, attendance and rewards use an explicit, dated assignment.",
        ["Maintain departments and designations.", "Assign or change a reporting manager.", "See unassigned employees.", "Search the tree."],
        ["Organization.", "Reporting Structure.", "Teams under Administration."],
        ["Add or edit a department or designation.", "Assign a manager with a reason and an effective date.", "Maintain a team separately from the reporting line."],
        ["A manager change requires a person, a date and a reason.", "The effective date stops the old line from being overwritten in silence."],
        "HR updates the organization. A reporting change closes the previous assignment and opens the new one on the effective date. Team membership is a different record.",
        "HR performs the change. The reporting manager does not reassign their own tree from this screen unless they also hold the HR permission.",
        "HR owns organization data. Managers consume it when they approve leave or view a team.",
        ["Sunday is the default weekly off referenced by leave. That setting lives with attendance rules, not on the department card.", "Teams in Administration are not a second reporting hierarchy."],
        "A manager change does not by itself email every employee. Queues read the new line on the next request.",
        "Reporting screens can list the tree. There is no separate organization analytics pack.",
        "Services: hr organization and hr reporting. Tables include hr.department, hr.designation and the reporting assignment.",
        "Approvals land with the current manager, and historical changes stay explainable.",
        "Implemented and Verified.",
    )

    module(
        doc, "Attendance Management",
        "Attendance records the working day from punches, shift rules and approved corrections. The office day used by the company policy is 9:30 AM to 5:30 PM with lunch from 1:30 PM to 2:00 PM. Net expected time is 7 hours 30 minutes.",
        "Produce a fair daily result that payroll can lock, without treating a missing punch as a silent deduction.",
        ["Dashboard, daily attendance and monthly muster.", "Exceptions and regularization.", "Shifts and organization rules.", "Finalization of the payroll cycle.", "Attendance reports.", "Biometric devices and face attendance, including work locations."],
        ["Attendance Dashboard.", "Daily Attendance.", "Monthly Muster.", "Attendance Exceptions.", "Attendance Regularization.", "Shift and Attendance Rules.", "Attendance Finalization.", "Attendance Reports.", "Face Attendance: employees, face approvals, punches and review, work locations, policies.", "Biometric devices, mapping and punches.", "My Attendance Calendar, My Punch Logs and My Regularization."],
        ["Employee punches IN and OUT.", "Employee submits a correction.", "Manager or HR approves the correction.", "HR resolves an exception by choosing a status.", "HR locks the finished cycle."],
        ["Arrival grace is 15 minutes on up to 3 days per employee per calendar month.", "A fourth late arrival, or a late arrival beyond the grace, is Late and carries a half-day salary deduction.", "Early-exit grace is a setting. The stored default is 0 minutes, not 15.", "Working days per week default to 6. Weekly off defaults to Sunday.", "Rejected and pending mobile punches are stored and ignored for attendance."],
        "Punches are paired. Breaks between OUT and the next IN are not work. Lunch is deducted only for the part of 1:30 PM to 2:00 PM during which the employee stayed punched in. Net minutes are compared with 7 hours 30 minutes. An open IN is In Progress. A day without a usable pair can be Missing Punch.",
        "Regularization is requested by the employee and decided by the reporting manager or HR. Exception resolution is an HR action and must name the outcome. Finalization requires hr.attendance.finalize.",
        "Employees punch and request corrections. Managers review team requests where hr.attendance.view.team is granted. HR configures shifts and locks the cycle.",
        ["Statuses used on the board include Present, Half Day, Absent, Missing Punch and In Progress.", "Payroll reads Absent and Half day. Missing Punch is not silently converted to loss of pay.", "Official out-of-office time from an approved correction or an app trip counts as work.", "The cycle cannot be locked before the day after the 25th, or while any day has an invalid calculation."],
        "Decision screens record remarks. A general SMS rule for every late mark was not found.",
        "Daily board, muster and attendance reports. The muster is the operational month view; payroll still uses the 26th-to-25th cycle.",
        "Service: hr attendance. Policy constants live in attendance/policy.py. Rules default lives in attendance/rules_ops.py. Tables include attendance days, punches, shifts and finalization.",
        "HR can explain a day and lock a finished cycle before pay is run.",
        "Implemented and Verified. A fixed 15-minute early-exit grace is not the current default and is marked Requires Client Confirmation if the client expects that grace.",
    )

    module(
        doc, "Leave Management",
        "Leave covers Annual Leave, Casual Leave and Comp Off. Older type codes such as EL, SL, ML, PL, WR and LWP are treated as obsolete by the TTPL policy script and are not the live types.",
        "Let employees request paid time off against a known balance, and let the reporting manager decide.",
        ["Leave dashboard.", "Employee leave records.", "Request queue.", "Balances.", "Calendar.", "Holiday calendar.", "Leave types and the policy.", "My Leave."],
        ["Leave Dashboard, Employee Leaves, Leave Requests, Leave Balance, Leave Calendar, Leave Policies, Leave Types, Holiday Calendar, My Leave.", "Leave Reports is on the menu and is still a placeholder."],
        ["Employee applies.", "Manager approves or rejects.", "HR maintains types, policy, holidays and balances."],
        ["AL: 15 days, paid, not pro-rata, carry forward up to 15, accumulation cap 30, encashment off, no back date.", "CL: 6 days, paid, pro-rata, no carry forward, encashment off, boundary holidays excluded, back date limited to 1 day.", "CO: no annual quota; balance comes only from approved credits; encashment off.", "Half day is allowed on all three.", "The leave year basis on the TTPL policy is financial, April to March."],
        "A request is checked for balance, overlap and back-date rules. Approval posts the deduction. Rejection leaves the balance unchanged.",
        "The employee submits. The reporting manager is the normal approver. HR can act where hr.leave.approve or hr.leave.manage is granted. An employee cannot approve their own Comp Off.",
        "Employees apply. Managers approve the team. HR configures policy and can supervise the queue.",
        ["Encashment is disabled for AL, CL and CO.", "Casual leave does not count the boundary holiday the way annual leave can.", "Annual leave is not accrued month by month; casual leave is pro-rata."],
        "The request and the decision are visible on My Leave and on the HR queue. A separate email for every leave type was not confirmed.",
        "Dashboard, calendar and balance screens. The Leave Reports page does not yet produce a report.",
        "Services under hr/leave. Tables include leave type, leave policy, policy line, request, balance and holiday.",
        "Balances and approvals follow one policy instead of local spreadsheets.",
        "Implemented and Verified except Leave Reports, which is UI Available – Backend Pending.",
    )

    module(
        doc, "Comp Off Management",
        "Comp Off is paid time earned by authorized work on a weekly off, a company holiday or a declared non-working day. It is not earned by staying late on a normal working day.",
        "Credit extra rest only when a manager has agreed that the day was worked, and remove the credit if it is not used.",
        ["Authorize a non-working day.", "Credit a full day or half day from hours worked.", "Consume credit when CO leave is approved.", "Lapse unused credit."],
        ["Holiday work and Comp Off actions are reached from attendance and leave, not from a separate top-level Comp Off menu."],
        ["Manager authorizes the day.", "Approval posts the credit.", "HR can lapse expired credits."],
        ["The manager must authorize the day before credit.", "Self-authorization is refused.", "A second credit for the same day is refused.", "Hours below the half-day minimum produce no credit.", "Expiry is 90 days, matching the three-month compensatory setting."],
        "Work on a non-working day does nothing to the balance until the reporting manager or HR authorizes it. Approval writes the credit. Using CO leave consumes it. The lapse job marks unused credit expired.",
        "Reporting manager or HR authorizes. The employee requests. Payroll does not pay the holiday in cash.",
        "Managers certify the day. HR can supervise and lapse. Employees see the CO balance on My Leave.",
        ["Holiday pay is not a cash alternative in this flow.", "Expired, pending or short credits cannot be used to cover a leave request."],
        "A lapse writes a short notification that the days expired because they were unused for 90 days.",
        "The CO balance and its transactions are the output. There is no separate Comp Off payroll earning.",
        "Service: leave/comp_off_ops.py. Leave type code CO.",
        "Managers control when extra leave is created, and unused credit does not sit forever.",
        "Implemented and Verified.",
    )

    module(
        doc, "On-duty time",
        "The attendance result can be On duty, and time away from the office can count as work. That time comes from an approved regularization or from an application trip with a departure and a return. There is no separate on-duty request screen.",
        "Count genuine outside work without opening a second attendance book.",
        ["Approved correction intervals count as work.", "App trip departure and return count as work.", "HR may resolve an exception as On duty."],
        ["Attendance Regularization.", "Attendance Exceptions.", "No On-Duty menu."],
        ["Employee or manager records the correction or the trip.", "HR may classify a day as On duty when resolving an exception."],
        ["Only approved corrections count. A pending correction does not.", "A trip needs both ends of the interval to add closed time."],
        "Outside time is added to the day's work account. The same present, half-day and absent rules then apply.",
        "The correction approver is the gate. There is no extra on-duty approver.",
        "Employees and managers supply the evidence. HR classifies exceptions.",
        ["On duty is an outcome status, not an application type.", "A client who expects a dedicated on-duty form will not find one."],
        "The regularization decision is the alert. Trips notify through the service process, not through an HR on-duty mail.",
        "The daily board shows the resulting status.",
        "Attendance policy, OfficialVisit, and exception status On duty.",
        "Field work is visible on the same attendance day as office work.",
        "Partially Implemented: the time rule exists; a standalone on-duty module does not.",
    )

    module(
        doc, "Attendance finalization",
        "Finalization locks a finished payroll attendance cycle so later payroll reads a stable set of days.",
        "Stop payroll from using a month that is still being corrected.",
        ["See whether the cycle can be locked.", "Lock after the cycle has ended.", "Refuse a lock while days are unclassified."],
        ["Attendance Finalization."],
        ["HR reviews exceptions first.", "A user with hr.attendance.finalize locks the month."],
        ["Lock opens on the day after the 25th. The 25th itself stays open.", "Zero employees or an invalid calculation blocks the lock.", "An already locked cycle cannot be locked again.", "Pending reminders are not a lock gate."],
        "HR clears exceptions, then locks. Payroll treats a locked, completed cycle as the attendance source for that named month.",
        "HR finalize permission is the approver. There is no second payroll signature inside the lock itself.",
        "HR attendance owns the lock. Payroll consumes it.",
        ["The named month is still stored as the first of that month. Only the attendance window is 26th to 25th."],
        "The lock is the control. A separate broadcast was not found.",
        "The finalization screen is the output, together with the payroll run that follows.",
        "attendance/finalization_ops.py and payroll/cycle.py.",
        "Pay is not calculated on a moving attendance book.",
        "Implemented and Verified.",
    )

    module(
        doc, "Payroll Management",
        "Payroll turns the locked attendance cycle, the salary structure and approved additions such as TA/DA into a payslip. The menu also holds components, templates, structure approval, statutory view, claims, loans, the register and closure.",
        "Pay people from approved inputs for a defined 26th-to-25th attendance window.",
        ["Salary components and templates.", "Employee salary structure and its approval.", "Payroll processing and validation.", "Payslips.", "Register and closure.", "Statutory contribution view.", "Claims, reimbursements, loans and bank details."],
        ["Payroll Dashboard, Employee Salary Structure, Salary Components, Salary Templates, Salary Structure Approvals, Payroll Processing, Payslips, Statutory Compliance, Payroll Register, Payroll Closure, Payroll Reports, Payroll Settings.", "Claim Approvals, Reimbursement Payments, Loan Committee, Loan Disbursement, Employee Bank Details."],
        ["Payroll user maintains components and assigns a structure.", "A structure can require approval before it is used.", "Processing builds the run.", "Payslips are generated from the run."],
        ["Attendance outside a locked, completed cycle is not a safe source.", "Component amounts use the structure rules, not a hand-typed net pay.", "Loan disbursement is limited to an approved application and an accounts or payroll-manage role."],
        "Structure approval, then attendance lock, then process, then payslip. Claims and loans join as their own approved documents. They are not typed into the slip as free text.",
        "Structure approval has its own step. The payroll run approval is the next chapter. Loan committee recommends; accounts or payroll manage disburses.",
        "Payroll administrators maintain masters. HR may share employee manage permission. Employees see their own bank details and, where granted, their slip.",
        ["TA/DA is a salary component code TADA, taken from the approved settlement, not retyped.", "Statutory screens show contributions. They do not file returns.", "Claims keep their own approval path and are not forced back under a single HR-then-admin chain."],
        "Structure and run decisions store remarks. Employees are asked for bank details through that workflow.",
        "Payroll register, payroll reports and the payslip PDF.",
        "Services under hr/payroll. Payslip lines, runs, structures, components, claims and loans are separate tables.",
        "Pay is repeatable and tied to an attendance period the business can explain.",
        "Implemented and Verified for processing, structures, claims and loans. Statutory filing and a full settings catalogue are partial.",
    )

    module(
        doc, "Payroll approval and bank payment",
        "After a run exists, an approver reviews employees and records a decision. Bank payment uses approved slips and accepted bank details.",
        "Separate calculation from the decision to pay, and from the file that goes to the bank.",
        ["Review a run.", "Approve or return.", "Collect and review bank details.", "Create a payment batch and a bank file."],
        ["Payroll Approvals.", "Bank Payment.", "Employee Bank Details.", "My Profile bank details for the employee."],
        ["Approver opens the run and decides.", "Employee submits bank details.", "HR or payroll reviews them.", "Payroll creates the payment for employees who are ready."],
        ["A slip without an accepted bank account is not put on the file.", "The payment reference is captured for the batch.", "TA/DA is visible as its own amount on the approval row and is not mixed silently into gross."],
        "Process produces drafts. Approval accepts them. Bank review clears the destination. Payment creates the batch.",
        "The payroll approver decides the run. Bank-detail review is a prior gate, not a second copy of the payroll approval.",
        "Payroll users approve and pay. Employees submit their own account details. HR can chase missing details.",
        ["Returning a run does not delete the employee.", "Disbursement rights for loans are not the same as the bank-file action."],
        "Employees are reminded for missing bank details from that workflow.",
        "Payment batch and bank file. The payslip remains the employee document.",
        "payroll approval_ops, payment_ops and bank_service.",
        "The bank file contains only people who were approved and whose account was accepted.",
        "Implemented and Verified.",
    )

    module(
        doc, "TA/DA Management",
        "TA/DA pays completed or auto-closed service trips made on the employee's own bike or own car. The trip itself is not edited by the payroll screen.",
        "Reimburse field travel with a visible distance rule and a monthly approval before the amount reaches payroll.",
        ["Monthly trip report.", "Employee summary.", "Trip decision.", "Employee-level approval for the payroll month.", "Bike and car rates.", "Settlement reference."],
        ["TA/DA Management.", "A TA/DA Import menu entry is present and was not treated as a second calculation engine."],
        ["HR reviews trips.", "HR approves or rejects a trip with a remark.", "HR approves the employee for the month.", "Rates are saved by a user with employee manage permission."],
        ["Distance order is adjusted distance when a distance adjustment exists, otherwise map distance, otherwise GPS distance.", "Only own bike and own car are rated.", "Payable kilometres are completed and auto-closed trips.", "The payroll month filter is the named month, whose attendance window is still 26th to 25th."],
        "Trips are listed. Decisions are stored beside them. The approved employee total can be settled onto the TADA component of the payslip.",
        "HR approves trips and then the employee month. There is no employee self-approval of their own TA.",
        "HR operates the report. Service engineers create the trips in the service process. Payroll consumes the settlement.",
        ["Rejecting a trip removes it from the payable set.", "Changing a rate does not rewrite historical trip rows; the report applies the configured rate."],
        "Approval remarks are kept on the decision history.",
        "The monthly employee report and the TADA line on the payroll register.",
        "API prefix /hr/tada. Trip source trk.trip. Component code TADA.",
        "Field travel is paid from the same trips the service team already recorded.",
        "Implemented and Verified for the report and approval. The import menu is Requires Client Confirmation.",
    )

    module(
        doc, "Rewards and Recognition",
        "Rewards follow the six handbook categories only: TTPL Champion, Excellence, Great, Good, Swachhata and Kriyasheel. A nomination is not an award. A configured committee decides. The outcome is a certificate, a notice and an optional newsletter. No cash amount is stored.",
        "Recognize people through a visible approval path and a committee rule that HR configures.",
        ["Nominate.", "Manager, HOD and HR review.", "Committee vote under All members, Majority or Chairperson.", "Certificate PDF.", "Notice board and newsletter.", "Committee, workflow text, categories and policy screens under Configuration."],
        ["Rewards Dashboard, Award Categories, Nominations, Pending Reviews, My Committee Reviews, Award Winners, Certificates, Notice Board, Employee Newsletter, Reports, Award History, Configuration.", "My Awards for the employee.", "Team nominations for the manager."],
        ["A manager, HOD or HR nominates.", "Each step recommends or rejects.", "Voting members record Recommended or Not recommended.", "The chair selects only when the rule is Chairperson.", "HR publishes a notice or newsletter after selection."],
        ["Creating a nomination counts as that source's recommendation, so the request starts at the next step.", "HR cannot select the winner by a blanket approve action.", "One active chairperson, at least one voting member, at least one award and no overlapping active committee for the same award and period are required before activation.", "Employees do not see committee remarks or vote notes on their own nomination.", "If no committee is active for the award and period, the nomination stays with HR."],
        "Manager to HOD to HR to committee, unless the policy workflow text is changed. The committee snapshot is taken when HR finishes verification, so a later change to the committee does not rewrite an open nomination.",
        "The reporting manager and the HOD recommend. HR verifies. The committee, under its saved rule, selects or does not select. The chairperson decides alone only when that rule was configured.",
        "HR configures committees and publishes recognition. Managers nominate and review their step. Committee members vote. Employees see their own result, certificate and public notices.",
        ["Majority needs a quorum and a minimum number of recommendations before the committee can be saved as that rule.", "All-members requires a unanimous or majority outcome setting.", "A single vote closes the nomination only when the numbers in the snapshot say so.", "Frequencies of the six awards are not redefined by the committee screen."],
        "The nominee is told when selected. Committee members are reminded from the committee's own day counts when they open their queue. There is no separate scheduler.",
        "On-screen reports by category, department, period and status. Certificate PDF. Notice and newsletter.",
        "API /hr/awards. Tables hr.award_nomination, hr.award_category, hr.award_committee and the member, assignment and vote tables.",
        "Recognition is explainable and does not become a hidden cash payment.",
        "Implemented and Verified. Handbook acknowledgement is Not Implemented. Winner photographs are initials, not uploaded portraits.",
    )

    module(
        doc, "Employee self-service and manager self-service",
        "Employees and managers do not share one shell. My ESS collects the employee's own pages. Manager work is a set of team menus: team rewards, team reimbursements, team attendance and leave approval.",
        "Let people raise and see their own requests, and let managers decide only the queues they are responsible for.",
        ["My attendance, punches and regularization.", "My leave.", "My awards, certificates and the public notice board.", "My reimbursements.", "My loans and salary advances.", "My bank details.", "Team rewards and team reimbursements.", "Leave and attendance approval for the team."],
        ["My ESS menu.", "Team Rewards and Team Reimbursements.", "My Approvals where the menu is shown."],
        ["Employee submits.", "Manager approves only the people who report to them or who sit in their permitted team.", "HR retains the configuration and the company-wide queues."],
        ["A manager cannot open HR configuration for rewards.", "An employee cannot see committee remarks.", "A user with no linked employee record is stopped when a self-service action needs that link."],
        "The employee submits. The manager decides the team step. HR decides company-wide steps such as payroll, committee setup and attendance lock.",
        "There is no extra MSS approver above the reporting manager unless the module already names HR or a committee.",
        "Employees own their requests. Managers own team decisions. HR owns policy and masters.",
        ["Self-service does not bypass the module rules.", "Manager menus are permission-based. A job title alone does not open them."],
        "The same module notifications apply. ESS does not add a second inbox product.",
        "Employees see their own slips, leave balances and certificates. They do not get the HR report pack.",
        "Same hr APIs, with the audience limited to mine or team.",
        "Routine requests start with the employee instead of a paper form.",
        "Implemented and Verified as a set of menus. A single named MSS portal is Partially Implemented because the manager work is spread across team menus.",
    )

    module(
        doc, "Notifications, approvals and reports",
        "Approvals live inside each module. Notifications are queued for selected events such as Comp Off expiry, award results and bank-detail reminders. Reports are the registers and summaries inside attendance, leave, payroll and rewards.",
        "Keep the decision next to the work, and give HR a register they can export or read on screen.",
        ["Module approval queues.", "Queued notifications for specific events.", "Attendance, payroll and rewards reports.", "Muster and payroll register."],
        ["Each module's review screen.", "Leave Reports is the known placeholder.", "Alert rules under Administration are a platform feature, not an HR policy library."],
        ["Open the queue, decide, and the status history stores the actor and the remark."],
        ["A decision needs the permission of that module.", "Empty remarks are rejected where the action demands a reason, such as ending a committee membership."],
        "There is no universal inbox that approves every HR document. The user opens the module queue.",
        "The approver is the role named in that module's chapter.",
        "HR and managers see the queues their permissions allow. Employees see outcomes on their own pages.",
        ["Notifications are not proof that a scheduler is running. Award reminders, for example, are created when a committee member opens the queue.", "Administration alert rules are outside the HR policy document."],
        "In-app notification records for the events the services write. Email delivery depends on the core notification channel.",
        "Attendance reports, payroll reports, rewards reports, muster and register. There is no cross-module analytics product.",
        "core.notification and each module's status history. Report endpoints sit on the module routers.",
        "Decisions stay with the business object, so an auditor can see who acted.",
        "Partially Implemented. Queues and several reports are live. A unified HR analytics module and Leave Reports are not.",
    )

    h1(doc, "Role-based access")
    para(doc, "The application does not contain seven fixed seats named Super Admin, HR Admin, HR Executive, Department Head, Reporting Manager, Employee and Payroll Administrator. Those names can be created as roles under Administration, and each role is given permission codes. The matrix below is the codes the HR screens actually check. Mapping a company job title onto those codes requires client confirmation.")
    table(doc, ["Permission", "What it allows", "Typical holder"], [
        ["core.employee.view", "Open employee and many HR view screens", "HR reader, and some approver queues"],
        ["core.employee.manage", "Create and edit employees, manage TA/DA rates, open rewards configuration", "HR administrator"],
        ["hr.attendance.view.team", "See team attendance and related team menus", "Reporting manager"],
        ["hr.attendance.mark", "Mark or submit attendance actions exposed to the employee", "Employee"],
        ["hr.attendance.shift.manage", "Maintain shifts", "HR attendance administrator"],
        ["hr.attendance.rules.manage", "Maintain organization attendance rules", "HR attendance administrator"],
        ["hr.attendance.finalize", "Lock a finished attendance cycle", "HR attendance administrator"],
        ["hr.leave.view", "Open leave screens", "Employee and HR"],
        ["hr.leave.manage", "Maintain types, policy and HR leave actions", "HR"],
        ["hr.leave.approve", "Open the leave request queue as an approver", "Reporting manager or HR"],
        ["hr.salary_component.view", "View payroll components and related screens", "Payroll reader"],
        ["hr.salary_component.manage", "Maintain payroll components and run privileged payroll actions", "Payroll administrator"],
    ])
    para(doc, "Delete, export and lock are not separate universal buttons. Lock is the finalize permission. Export appears on the screens that build a file, such as the bank payment and the certificate. A role without the permission does not see the menu.")
    para(doc, "The seven job titles in the request are therefore Requires Client Confirmation until the client's role setup is reviewed. The codes above are the implemented control.")

    h1(doc, "End-to-end workflows")
    para(doc, "Each workflow lists the person who starts it, the person who reviews or approves it, what the system does, and how a rejection is handled. These are the paths found in the services.")
    for title, steps in WORKFLOWS:
        h2(doc, title)
        table(doc, ["Step", "Who", "What happens", "Outcome"], [[a, b, c, d] for a, b, c, d in steps])

    h1(doc, "Business rules and policies")
    h2(doc, "Attendance")
    bullets(doc, [
        "Office window 9:30 AM to 5:30 PM.",
        "Lunch 1:30 PM to 2:00 PM, deducted only while the employee remains punched in. A punch out that already covers lunch is not deducted a second time.",
        "Required net time 7 hours 30 minutes.",
        "Late arrival grace 15 minutes, on 3 days per employee per calendar month. The fourth late day, or a later arrival, is Late and a half-day salary deduction.",
        "Early-exit grace default is 0 minutes. The rules screen can store another value. A blanket 15-minute early-exit grace is not what the code ships with.",
        "Default working week is 6 days. Default weekly off is Sunday. Saturday can be configured on a shift.",
        "Displayed statuses include Present, Half Day, Absent, Missing Punch and In Progress.",
        "Example: an employee punches in at 9:40 AM and this is their first late day of the month. The day uses grace and is not a half-day deduction. The same 9:40 AM on the fourth late day is Late and a half-day deduction.",
        "Example: punches 9:30 AM to 1:30 PM and 2:00 PM to 5:30 PM give 7 hours 30 minutes after the lunch gap. That meets the net requirement.",
    ])
    h2(doc, "Payroll cycle")
    para(doc, "Attendance for payroll is not a calendar month. The cycle is the 26th through the 25th. The payroll month name is the month of the 25th. A day on or after the 26th belongs to the next named month.")
    table(doc, ["Payroll month", "Attendance period", "Lock available from"], [
        ["November 2026", "26 October 2026 – 25 November 2026", "26 November 2026"],
        ["December 2026", "26 November 2026 – 25 December 2026", "26 December 2026"],
        ["January 2027", "26 December 2026 – 25 January 2027", "26 January 2027"],
    ])
    h2(doc, "Leave")
    bullets(doc, [
        "Annual Leave: 15 days, paid, yearly fixed amount, carry forward up to 15, cap 30, not pro-rata, not encashable.",
        "Casual Leave: 6 days, paid, pro-rata, not carried forward, not encashable, back date of one day.",
        "Comp Off: paid, no annual grant, not encashable, expires 90 days after credit.",
        "Leave encashment is off for all three live types.",
    ])
    h2(doc, "Comp Off")
    bullets(doc, [
        "Only an authorized weekly off, company holiday or declared non-working day can earn it.",
        "The reporting manager or HR must authorize it. Self-approval is refused.",
        "The credit updates the CO balance.",
        "Unused credit lapses after 90 days.",
        "There is no holiday-pay cash alternative in this flow.",
    ])
    h2(doc, "TA/DA")
    bullets(doc, [
        "Eligible trips are completed or auto-closed.",
        "Distance priority: adjusted distance, then map distance, then GPS distance.",
        "Own bike and own car only, at the rates HR saved.",
        "The employee month is approved before the amount is settled to payroll.",
        "The trip row is not rewritten by the TA/DA screen.",
    ])

    h1(doc, "Implementation status matrix")
    para(doc, "The same list is summarised on the executive summary. Statuses come from the source reviewed on 8 December 2026.")
    table(doc, ["Feature", "Module", "Status", "Evidence"], [[a, b, c, d] for a, b, c, d in FEATURES])

    h1(doc, "Future enhancements and gaps")
    bullets(doc, [
        "Guided onboarding after the employee is created.",
        "Resignation, asset clearance and full-and-final settlement.",
        "A dedicated on-duty application, if the business does not want to use regularization and trips.",
        "Leave Reports, which is still a placeholder page.",
        "A general HR policy library and handbook acknowledgement for rewards.",
        "A single manager self-service home, if the separate team menus are not enough.",
        "Confirm whether early-exit grace should be 15 minutes. The product default is 0.",
        "Confirm how the seven company job titles map onto the permission codes.",
        "Winner photographs on rewards are initials, not photographs.",
        "Award reminders are sent when a committee member opens the queue, not by a clock.",
    ])

    h1(doc, "Technical architecture and API reference")
    para(doc, "The browser calls /api/v1. HR routes sit under that prefix. Sign-in is a Cognito bearer token. This appendix names the areas a technical reader can open. It is not a full field dictionary.")
    table(doc, ["Area", "API prefix or module", "Main records"], [
        ["Employees", "core employees", "core.employee"],
        ["Organization", "hr organization", "hr.department, hr.designation"],
        ["Reporting", "hr reporting", "reporting assignment"],
        ["Attendance", "hr attendance", "punches, shifts, attendance day, finalization"],
        ["Face and biometric", "hr face attendance, hr biometric", "faces, locations, devices, punches"],
        ["Leave and Comp Off", "hr leave", "leave type, policy, request, balance, holiday, comp-off credit"],
        ["Payroll", "hr payroll", "component, template, structure, run, payslip, payment, claim, loan"],
        ["TA/DA", "/hr/tada", "trk.trip plus TA/DA decisions; payslip component TADA"],
        ["Rewards", "/hr/awards", "nomination, category, committee, member, assignment, vote, notice"],
        ["Notifications", "core notification", "queued notification"],
    ])
    para(doc, "Database changes for new tables are applied as scripts. The application login used by the API is not assumed to be allowed to create tables.")

    h1(doc, "Conclusion")
    para(doc, "Trishul HRMS already runs the employee master, the reporting line, a ruled attendance day, a 26th-to-25th payroll lock, Annual Leave, Casual Leave, Comp Off, own-vehicle TA/DA, and a committee-based rewards path that ends in a certificate. The gaps that matter for a client conversation are onboarding, exit clearance, a standalone on-duty form, leave reports, and the confirmation of early-exit grace and role names.")
    para(doc, "Nothing in this document should be read as a promise to build the gaps. They are listed so the client can see the difference between the working product and a future change.")

    h1(doc, "Glossary")
    table(doc, ["Term", "Meaning"], [
        ["AL", "Annual Leave, 15 paid days under the TTPL policy."],
        ["CL", "Casual Leave, 6 paid days, pro-rata."],
        ["CO", "Comp Off, credited only after authorized non-working-day work."],
        ["HOD", "Head of department. In rewards, the reporting manager of the employee's manager."],
        ["ESS", "Employee self-service, the My ESS menu."],
        ["MSS", "Manager self-service, the team queues rather than one portal."],
        ["Muster", "The monthly attendance grid."],
        ["Payroll month", "The named month whose attendance runs from the 26th to the 25th."],
        ["Quorum", "How many committee members must vote."],
        ["Minimum recommendations", "How many of those votes must recommend the employee."],
        ["TA/DA", "Travel allowance from own-bike and own-car service trips."],
        ["Cognito", "The Amazon service that signs the user in."],
    ])

    h1(doc, "Appendix — review notes")
    bullets(doc, [
        "Frontend stack is Angular with Angular Material, not AngularJS.",
        "Database access is Microsoft SQL Server. This review did not assume the Express edition is the only server.",
        "Authentication is AWS Cognito. Tokens are sent as bearer tokens.",
        "Menu names were taken from the HR navigation. Placeholder routes were not described as working reports.",
        "Business rules for attendance, leave, Comp Off, payroll dates and TA/DA distance were taken from the services named in each chapter.",
        "No application code and no database row was changed to produce this document.",
    ])

    settings = doc.settings.element
    update = OxmlElement("w:updateFields")
    update.set(qn("w:val"), "true")
    settings.append(update)

    OUT.parent.mkdir(parents=True, exist_ok=True)
    doc.save(OUT)
    return counts


if __name__ == "__main__":
    counts = build()
    print(OUT)
    print("features", len(FEATURES))
    print("workflows", len(WORKFLOWS))
    for key in [
        "Implemented and Verified",
        "Partially Implemented",
        "UI Available – Backend Pending",
        "Backend Available – UI Pending",
        "Not Implemented",
        "Requires Client Confirmation",
    ]:
        print(f"{key}: {counts[key]}")
