"""PAN card reader (printed text -> fields).

PAN format: 5 letters + 4 digits + 1 letter, e.g. ABCDE1234F.
 - 4th letter = holder type (P = individual, C = company ...)
 - 5th letter = first letter of the surname (for individuals) or of the name (others)
"""
import re

from .common import DATE_RE, clean_name, find_date, find_labeled, looks_like_name

PAN_RE = re.compile(r"[A-Z]{5}\d{4}[A-Z]")

ENTITY = {
    "P": "Individual", "C": "Company", "H": "Hindu Undivided Family", "F": "Firm / LLP",
    "A": "Association of Persons", "T": "Trust", "B": "Body of Individuals",
    "L": "Local Authority", "J": "Artificial Juridical Person", "G": "Government",
}

# OCR often confuses these. Fix them by position (letters first, digits in the middle).
_TO_LETTER = {"0": "O", "1": "I", "5": "S", "8": "B", "2": "Z", "6": "G"}
_TO_DIGIT = {"O": "0", "I": "1", "L": "1", "S": "5", "B": "8", "Z": "2", "G": "6", "D": "0", "Q": "0"}

_NAME = re.compile(r"^\W*(?:\S*/\s*)?name\s*$|^\W*(?:\S*/\s*)?name\s*[:\-]\s*", re.I)
_FATHER = re.compile(r"father'?s?\s*name\s*[:\-]?", re.I)
_DOB = re.compile(r"date\s*of\s*birth|d\.?o\.?b\.?|जन्म", re.I)


def _fix(token: str) -> str | None:
    t = re.sub(r"[^A-Za-z0-9]", "", token).upper()
    if len(t) != 10:
        return None
    out = []
    for i, ch in enumerate(t):
        if i < 5 or i == 9:
            out.append(_TO_LETTER.get(ch, ch) if ch.isdigit() else ch)
        else:
            out.append(_TO_DIGIT.get(ch, ch) if ch.isalpha() else ch)
    s = "".join(out)
    return s if PAN_RE.fullmatch(s) else None


def find_pan(lines: list[str]) -> str:
    """Return the best PAN-looking value in the lines ('' if none)."""
    found: list[str] = []
    for line in lines:
        pieces = [line] + line.split()
        for piece in pieces:
            p = _fix(piece)
            if p and p not in found:
                found.append(p)
    for p in found:  # prefer one with a real holder-type letter
        if p[3] in ENTITY:
            return p
    return found[0] if found else ""


def parse_text(lines: list[str]) -> dict:
    warnings: list[str] = []
    text = "\n".join(lines)

    pan = find_pan(lines)
    if not pan:
        warnings.append("No PAN number (format ABCDE1234F) was found.")

    # Name / father's name: by label first, then by order of name-like lines.
    father, father_i = find_labeled(lines, _FATHER, looks_like_name)
    name = ""
    for i, line in enumerate(lines):
        if _FATHER.search(line):
            continue
        if _NAME.search(line):
            rest = _NAME.sub("", line).strip()
            cand = rest if rest and looks_like_name(rest) else ""
            if not cand:
                for j in range(i + 1, min(i + 3, len(lines))):
                    if looks_like_name(lines[j]) and not _FATHER.search(lines[j]):
                        cand = lines[j]
                        break
            if cand:
                name = cand
                break
    if not name or not father:
        # Fallback: the name-like lines, in order of appearance.
        pool = [l for l in lines if looks_like_name(l)]
        if not name and pool:
            name = pool[0]
        if not father and len(pool) > 1:
            father = next((l for l in pool if l != name), "")
    name, father = clean_name(name).upper(), clean_name(father).upper()

    # Date of birth
    dob, _ = find_labeled(lines, _DOB, lambda s: bool(DATE_RE.search(s)))
    dob = find_date(dob) if dob else find_date(text)

    # Checks
    checks: dict = {"pan_format": "valid" if pan and PAN_RE.fullmatch(pan) else "not_found"}
    entity = ENTITY.get(pan[3], "") if pan else ""
    if pan and not entity:
        checks["pan_format"] = "invalid"
        warnings.append("The 4th character of the PAN is not a valid holder type. A character may be misread.")
    if pan and pan[3] == "P" and name:
        initials = {w[0] for w in name.split() if w}
        checks["surname_initial"] = "match" if pan[4] in initials else "mismatch"
        if pan[4] not in initials:
            warnings.append("The 5th PAN character does not match the name. Please check both.")
    if not name:
        warnings.append("Name could not be located reliably. Please check it.")
    if not dob:
        warnings.append("Date of birth was not found.")

    return {
        "source": "ocr",
        "fields": {
            "pan_number": pan,
            "name": name,
            "father_name": father,
            "dob": dob,
            "holder_type": entity,
        },
        "checks": checks,
        "warnings": warnings,
    }
