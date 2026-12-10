"""Insert Mermaid workflow diagrams into the existing HRMS functional document.

Does not rewrite chapter text. Renders each diagram with the Mermaid CLI when available.
"""

from __future__ import annotations

from pathlib import Path

from docx import Document
from docx.oxml import OxmlElement
from docx.shared import Cm, Pt, RGBColor
from docx.text.paragraph import Paragraph

ROOT = Path(__file__).parent
DOC = ROOT / "Trishul_HRMS_Complete_Functional_Documentation.docx"
DIAGRAMS = ROOT / "diagrams"
GREY = RGBColor(0x47, 0x55, 0x69)

# Heading 2 text in the document -> mermaid source
FLOWS: dict[str, str] = {
    "Employee creation": """flowchart LR
    HR[HR creates employee] --> Check{Valid master data?}
    Check -->|Yes| Save[Employee saved]
    Check -->|No| Stop[Save refused]
    Save --> Use[Available to attendance, leave and payroll]""",
    "Department or designation change": """flowchart LR
    HR[HR edits job] --> Org{Department and designation exist?}
    Org -->|Yes| Save[Assignment updated]
    Org -->|No| Stop[Change refused]
    Save --> Next[Later modules read the current job]""",
    "Reporting manager change": """flowchart LR
    HR[HR assigns manager] --> Date[Effective date and reason]
    Date --> Close[Previous line closed]
    Close --> Open[New line opens]
    Open --> Queues[Leave, attendance and rewards follow the new manager]""",
    "Team assignment": """flowchart LR
    Admin[Administrator maintains team] --> Team[Team membership saved]
    Team --> Separate[Separate from the reporting manager]""",
    "Punch in and punch out": """flowchart LR
    Emp[Employee punches] --> Pair{IN and OUT pair?}
    Pair -->|Open IN| Progress[In Progress]
    Pair -->|Closed| Net[Net time after lunch rule]
    Net --> Status[Present, Half Day, Absent or Missing Punch]
    Reject[Rejected or pending punch] --> Ignore[Kept but not attendance]""",
    "Missing punch regularization": """flowchart LR
    Emp[Employee submits correction] --> Reviewer[Manager or HR]
    Reviewer -->|Approve| Work[Approved time counts as work]
    Reviewer -->|Reject| Keep[Original punches unchanged]""",
    "Attendance exception resolution": """flowchart LR
    HR[HR opens exception] --> Choose{Status chosen?}
    Choose -->|Present, Half day, Absent or On duty| Done[Day classified]
    Choose -->|No status| Stay[Queue stays open]""",
    "Attendance finalization and lock": """flowchart LR
    HR[HR reviews 26th to 25th] --> Ready{Cycle ended and days valid?}
    Ready -->|Yes| Lock[Month locked]
    Ready -->|No| Block[Lock refused]
    Lock --> Pay[Payroll can use the cycle]""",
    "Leave application and approval": """flowchart LR
    Emp[Employee applies AL, CL or CO] --> Rules{Balance, overlap and back-date ok?}
    Rules -->|No| Refuse[No balance change]
    Rules -->|Yes| Manager[Reporting manager]
    Manager -->|Approve| Post[Balance updated]
    Manager -->|Reject| Keep[Balance unchanged]""",
    "Comp Off earning and approval": """flowchart LR
    Work[Work on weekly off or holiday] --> Auth{Manager or HR authorizes?}
    Auth -->|No| None[No credit]
    Auth -->|Self| None
    Auth -->|Yes| Credit[CO balance updated]
    Credit --> Use{Used within 90 days?}
    Use -->|No| Lapse[Credit lapses]""",
    "Holiday and weekly-off attendance": """flowchart LR
    HR[Holiday calendar and Sunday off] --> Day[Non-working day]
    Day --> Work{Worked and authorized?}
    Work -->|Yes| CO[Eligible for Comp Off]
    Work -->|No| NoPay[No holiday pay and no credit]""",
    "On-duty time": """flowchart LR
    Source[Approved correction or app trip] --> Time[Minutes count as work]
    Time --> Day[Same attendance rules classify the day]
    Note[No separate on-duty form] --> Source""",
    "TA/DA calculation and approval": """flowchart LR
    Trip[Completed own bike or car trip] --> Km[Adjusted, else map, else GPS]
    Km --> Rate[Bike or car rate]
    Rate --> HR{HR approves the month?}
    HR -->|Yes| Pay[Settled as TADA]
    HR -->|No| Zero[Not paid]""",
    "Monthly payroll processing": """flowchart LR
    User[Payroll user opens named month] --> Cycle[Attendance 26th to 25th]
    Cycle --> Valid{Cycle locked and complete?}
    Valid -->|Yes| Draft[Draft payslips]
    Valid -->|No| Stop[Processing stops]""",
    "Payroll approval and bank payment": """flowchart LR
    Draft[Draft run] --> Approver{Payroll approver}
    Approver -->|Return| Back[Run returned]
    Approver -->|Approve| Bank{Bank details accepted?}
    Bank -->|Yes| File[Payment batch]
    Bank -->|No| Hold[Employee left off the file]""",
    "Payslip generation": """flowchart LR
    Accepted[Accepted run] --> PDF[Payslip PDF]
    PDF --> Employee[Employee can read the slip]""",
    "Rewards nomination and committee decision": """flowchart LR
    Nom[Manager, HOD or HR nominates] --> Steps[Manager, HOD, then HR]
    Steps --> Committee{Active committee for the award?}
    Committee -->|No| Hold[Stays with HR]
    Committee -->|Yes| Vote[Members vote under the saved rule]
    Vote -->|Selected| Cert[Certificate, notice, newsletter]
    Vote -->|Not selected| Close[Closed without cash]""",
    "Employee exit": """flowchart LR
    HR[HR sets Notice or Exited] --> Lists[Person leaves active lists]
    Gap[No clearance workflow] --> HR""",
}


def insert_after(paragraph: Paragraph, text: str | None = None, image: Path | None = None) -> Paragraph:
    new_p = OxmlElement("w:p")
    paragraph._p.addnext(new_p)
    created = Paragraph(new_p, paragraph._parent)
    created.paragraph_format.space_before = Pt(4)
    created.paragraph_format.space_after = Pt(8)
    if image is not None and image.exists():
        run = created.add_run()
        run.add_picture(str(image), width=Cm(15.5))
    elif text:
        run = created.add_run(text)
        run.italic = True
        run.font.size = Pt(9)
        run.font.color.rgb = GREY
    return created


def render() -> list[str]:
    """Draw the Mermaid flowcharts with Pillow. No extra download."""
    from PIL import Image, ImageDraw, ImageFont

    DIAGRAMS.mkdir(exist_ok=True)
    font = ImageFont.truetype(r"C:\Windows\Fonts\calibri.ttf", 22)
    missing: list[str] = []
    for title, source in FLOWS.items():
        slug = "".join(ch.lower() if ch.isalnum() else "-" for ch in title).strip("-")
        mmd = DIAGRAMS / f"{slug}.mmd"
        png = DIAGRAMS / f"{slug}.png"
        mmd.write_text(source.strip() + "\n", encoding="utf-8")
        nodes: dict[str, str] = {}
        edges: list[tuple[str, str, str]] = []
        for raw in source.splitlines():
            line = raw.strip()
            if not line or line.startswith("flowchart"):
                continue
            if "-->" not in line:
                continue
            left, right = line.split("-->", 1)
            label = ""
            if "| " in right or right.startswith("|"):
                parts = right.split("|")
                if len(parts) >= 3:
                    label = parts[1].strip()
                    right = parts[2]
            def take(token: str) -> str:
                token = token.strip()
                for opener, closer in (("[", "]"), ("{", "}")):
                    if opener in token:
                        ident, text = token.split(opener, 1)
                        nodes[ident.strip()] = text.rstrip(closer).strip()
                        return ident.strip()
                return token
            edges.append((take(left), take(right), label))
        order: list[str] = []
        for src, dst, _label in edges:
            for ident in (src, dst):
                if ident not in order:
                    order.append(ident)
        width = 920
        top = 24
        boxes = []
        for ident in order:
            text = nodes.get(ident, ident)
            boxes.append((ident, text, top))
            top += 78
        image = Image.new("RGB", (width, top + 16), "white")
        draw = ImageDraw.Draw(image)
        positions = {}
        for ident, text, y in boxes:
            box_w = min(860, max(420, int(font.getlength(text)) + 48))
            left = (width - box_w) // 2
            draw.rounded_rectangle((left, y, left + box_w, y + 52), radius=12, fill="#E8F1FB", outline="#0B3A6A", width=2)
            draw.text((left + 20, y + 14), text, fill="#0B3A6A", font=font)
            positions[ident] = (left + box_w // 2, y, y + 52)
        for src, dst, label in edges:
            if src not in positions or dst not in positions:
                continue
            x, _y1, bottom = positions[src]
            _x2, top_dst, _y2 = positions[dst]
            draw.line((x, bottom, x, top_dst - 8), fill="#1D4E89", width=2)
            draw.polygon([(x - 6, top_dst - 12), (x + 6, top_dst - 12), (x, top_dst)], fill="#1D4E89")
            if label:
                draw.text((x + 12, (bottom + top_dst) // 2 - 12), label, fill="#475569", font=font)
        image.save(png, "PNG")
        if not png.exists():
            missing.append(title)
    return missing


def main() -> None:
    missing = render()
    doc = Document(DOC)
    inserted = 0
    for paragraph in list(doc.paragraphs):
        if paragraph.style.name == "Heading 1" and paragraph.text == "End-to-end workflows":
            insert_after(paragraph, text="Live application screenshots were not inserted. The review browser was on the sign-in page, and no module screen was captured without a signed-in session.")
            continue
        if paragraph.style.name != "Heading 2" or paragraph.text not in FLOWS:
            continue
        slug = "".join(ch.lower() if ch.isalnum() else "-" for ch in paragraph.text).strip("-")
        png = DIAGRAMS / f"{slug}.png"
        caption = insert_after(paragraph, image=png if png.exists() else None, text=None if png.exists() else "Diagram source is saved beside this document. The picture could not be rendered in this run.")
        if png.exists():
            note = insert_after(caption, text="Workflow diagram. The chapter text above is unchanged.")
            _ = note
            inserted += 1
    target = DOC
    try:
        doc.save(target)
    except PermissionError:
        target = DOC.with_name("Trishul_HRMS_Complete_Functional_Documentation_Visual.docx")
        doc.save(target)
    print(target)
    print(f"inserted {inserted} of {len(FLOWS)}")
    print(f"unrendered {len(missing)}")
    for title in missing:
        print("missing", title)


if __name__ == "__main__":
    main()
