"""Read text from an uploaded resume and return only values that are present."""

from __future__ import annotations

import io
import re
import zipfile
from datetime import datetime
from xml.etree.ElementTree import Element

from defusedxml.ElementTree import fromstring

_EMAIL = re.compile(r"[A-Za-z0-9._%+-]+@[A-Za-z0-9.-]+\.[A-Za-z]{2,}")
_MOBILE = re.compile(r"(?:\+91[\s-]?)?[6-9]\d{9}\b")
_LABELED = {
    "name": re.compile(r"(?:full\s*name|candidate\s*name|name)\s*[:\-]\s*([A-Za-z][A-Za-z .']{1,80})", re.I),
    "location": re.compile(
        r"(?:current\s*location|present\s*location|location|city)\s*[:\-]\s*([^\n]{2,80})",
        re.I,
    ),
    "employer": re.compile(
        r"(?:current\s*(?:employer|company)|present\s*company|company)\s*[:\-]\s*([^\n]{2,120})",
        re.I,
    ),
    "designation": re.compile(
        r"(?:current\s*(?:designation|role)|designation|job\s*title)\s*[:\-]\s*([^\n]{2,120})",
        re.I,
    ),
    "experience": re.compile(
        r"(?:total\s*)?experience\s*[:\-]?\s*(\d+(?:\.\d+)?\+?\s*years?(?:\s*\d+\s*months?)?)",
        re.I,
    ),
    "institution": re.compile(
        r"(?:university|college|institution|institute)\s*[:\-]?\s*([^\n]{2,160})",
        re.I,
    ),
    "qualification": re.compile(r"(?:qualification|degree|education)\s*[:\-]\s*([^\n]{2,120})", re.I),
}
_DOB = re.compile(
    r"(?:date\s*of\s*birth|d\.?o\.?b\.?)\s*[:\-]?\s*(\d{1,2}[/-]\d{1,2}[/-]\d{2,4}|\d{1,2}\s+[A-Za-z]{3,9}\s+\d{4})",
    re.I,
)
_GENDER = re.compile(r"\bgender\s*[:\-]?\s*(male|female|other)\b", re.I)
_SECTION_END = r"(?:\n\s*\n|\n[A-Z][A-Za-z ]{2,30}\s*\n|$)"
_SKILLS = re.compile(rf"(?:technical\s*skills|key\s*skills|skills)\s*[:\-]?\s*(.+?){_SECTION_END}", re.I | re.S)
_SUMMARY = re.compile(
    rf"(?:professional\s*summary|career\s*summary|summary|objective)\s*[:\-]?\s*(.+?){_SECTION_END}",
    re.I | re.S,
)
_QUALIFICATIONS = (
    ("B.Tech / B.E.", ("b.tech", "b.e.", "b.e", "bachelor of technology", "bachelor of engineering")),
    ("M.Tech / M.E.", ("m.tech", "m.e.", "master of technology", "master of engineering")),
    ("MBA", ("mba", "master of business")),
    ("MCA", ("mca",)),
    ("PhD", ("ph.d", "phd", "doctor of philosophy")),
    ("Diploma", ("diploma",)),
    ("ITI", ("iti",)),
    ("Post Graduation", ("post graduation", "postgraduate", "post-graduate", "m.sc", "m.com", "m.a")),
    ("Graduation", ("graduation", "graduate", "b.sc", "b.com", "b.a", "bachelor")),
    ("12th", ("12th", "xii", "higher secondary", "intermediate")),
    ("10th", ("10th", "matric", "sslc")),
)


def parse_resume_file(filename: str, raw: bytes) -> dict[str, str]:
    text = _text(filename, raw)
    if not text.strip():
        return {}
    fields: dict[str, str] = {}
    email = _EMAIL.search(text)
    if email:
        fields["email"] = email.group(0).lower()[:120]
    mobiles = []
    for match in _MOBILE.finditer(text):
        digits = re.sub(r"\D", "", match.group(0))
        if digits.startswith("91") and len(digits) == 12:
            digits = digits[2:]
        if len(digits) == 10 and digits not in mobiles:
            mobiles.append(digits)
    if mobiles:
        fields["mobile"] = mobiles[0]
    if len(mobiles) > 1:
        fields["alternateContact"] = mobiles[1]
    name = _labeled(text, "name") or _header_name(text)
    if name:
        fields["name"] = name[:120]
    location = _clean(_labeled(text, "location"))
    if location:
        fields["currentLocation"] = location[:120]
    employer = _clean(_labeled(text, "employer"))
    if employer:
        fields["currentEmployer"] = employer[:120]
    designation = _clean(_labeled(text, "designation"))
    if designation:
        fields["currentDesignation"] = designation[:120]
    experience = _labeled(text, "experience") or _years(text)
    if experience:
        fields["totalExperience"] = experience[:40]
    qualification = _qualification(_labeled(text, "qualification") or text)
    if qualification:
        fields["qualification"] = qualification[:200]
    institution = _clean(_labeled(text, "institution"))
    if institution:
        fields["institution"] = institution[:200]
    skills = _section(_SKILLS, text)
    if skills:
        fields["skills"] = skills[:500]
    summary = _section(_SUMMARY, text)
    if summary:
        fields["remarks"] = summary[:500]
    dob = _date(_DOB.search(text).group(1) if _DOB.search(text) else "")
    if dob:
        fields["dateOfBirth"] = dob
    gender = _GENDER.search(text)
    if gender:
        fields["gender"] = gender.group(1).capitalize()
    return {key: value for key, value in fields.items() if value}


def _text(filename: str, raw: bytes) -> str:
    lower = filename.lower()
    if lower.endswith(".docx"):
        return _docx(raw)
    if lower.endswith(".pdf"):
        return _pdf(raw)
    if lower.endswith(".doc"):
        return _doc(raw)
    return ""


def _docx(raw: bytes) -> str:
    try:
        with zipfile.ZipFile(io.BytesIO(raw)) as package:
            xml = package.read("word/document.xml")
    except (KeyError, zipfile.BadZipFile, OSError):
        return ""
    root = fromstring(xml)
    parts = [node.text or "" for node in root.iter() if isinstance(node, Element) and node.tag.endswith("}t")]
    return "\n".join(part for part in parts if part.strip())


def _pdf(raw: bytes) -> str:
    try:
        from pypdf import PdfReader
    except ImportError:
        return ""
    try:
        reader = PdfReader(io.BytesIO(raw))
        return "\n".join(page.extract_text() or "" for page in reader.pages)
    except (OSError, ValueError, TypeError):
        return ""


def _doc(raw: bytes) -> str:
    runs: list[str] = []
    current: list[str] = []
    index = 0
    while index + 1 < len(raw):
        code = raw[index] | (raw[index + 1] << 8)
        if code in {9, 10, 13} or 32 <= code <= 126:
            current.append(chr(code))
            index += 2
            continue
        if len(current) >= 4:
            runs.append("".join(current))
        current = []
        index += 2
    if len(current) >= 4:
        runs.append("".join(current))
    return "\n".join(runs)


def _labeled(text: str, key: str) -> str:
    match = _LABELED[key].search(text)
    return match.group(1).strip() if match else ""


def _header_name(text: str) -> str:
    for line in text.splitlines():
        cleaned = line.strip()
        if not cleaned or "@" in cleaned or any(char.isdigit() for char in cleaned):
            continue
        words = cleaned.split()
        if 2 <= len(words) <= 4 and all(re.fullmatch(r"[A-Za-z][A-Za-z.']*", word) for word in words):
            return cleaned
        break
    return ""


def _years(text: str) -> str:
    match = re.search(r"\b(\d+(?:\.\d+)?)\+?\s*years?\b", text, re.I)
    if not match:
        return ""
    return f"{match.group(1)} years"


def _qualification(value: str) -> str:
    lowered = value.lower()
    for label, needles in _QUALIFICATIONS:
        if any(needle in lowered for needle in needles):
            return label
    return ""


def _section(pattern: re.Pattern[str], text: str) -> str:
    match = pattern.search(text)
    if not match:
        return ""
    return _clean(match.group(1))


def _clean(value: str) -> str:
    return re.sub(r"\s+", " ", value).strip(" -:;,.")


def _date(value: str) -> str:
    value = value.strip()
    if not value:
        return ""
    for fmt in ("%d/%m/%Y", "%d-%m-%Y", "%d/%m/%y", "%d-%m-%y", "%d %b %Y", "%d %B %Y"):
        try:
            return datetime.strptime(value, fmt).date().isoformat()
        except ValueError:
            continue
    return ""
