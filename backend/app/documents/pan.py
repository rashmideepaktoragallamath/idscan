"""PAN card reader (printed text -> fields).

PAN format: 5 letters + 4 digits + 1 letter, e.g. ABCDE1234F.
 - 4th letter = holder type (P = individual, C = company ...)
 - 5th letter = first letter of the surname (for individuals) or of the name (others)
"""
import re

from .common import DATE_RE, clean_name, find_date, find_labeled, name_from

PAN_RE = re.compile(r"[A-Z]{5}\d{4}[A-Z]")

ENTITY = {
    "P": "Individual", "C": "Company", "H": "Hindu Undivided Family", "F": "Firm / LLP",
    "A": "Association of Persons", "T": "Trust", "B": "Body of Individuals",
    "L": "Local Authority", "J": "Artificial Juridical Person", "G": "Government",
}

# OCR often confuses these. Fix them by position (letters first, digits in the middle).
_TO_LETTER = {"0": "O", "1": "I", "5": "S", "8": "B", "2": "Z", "6": "G"}
_TO_DIGIT = {"O": "0", "I": "1", "L": "1", "S": "5", "B": "8", "Z": "2", "G": "6", "D": "0", "Q": "0"}

_NAME_VAL = re.compile(r"(?:^|[/\s])name\s*[:\-]\s*(\S.*)$", re.I)
_FATHER_VAL = re.compile(r"father'?s?\s*name\s*[:\-]?\s*(\S.*)$", re.I)
_DOB = re.compile(r"date\s*of\s*birth|d\.?o\.?b\.?|जन्म", re.I)
# Partial PAN token when 1-2 characters are obscured/glared/cut off.
_PARTIAL_PAN = re.compile(r"\b([A-Z]{5})([0-9?*_\-]{2,4})([A-Z?*_\-])?\b")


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


def _is_label(line: str, *forms: str) -> bool:
    """True if the line is only a label, ignoring Hindi text next to it."""
    return re.sub(r"[^a-z]", "", line.lower()) in forms


def _is_father(line: str) -> bool:
    return _is_label(line, "fathersname", "fathername") or bool(_FATHER_VAL.search(line))


def _find(lines, forms, val_re, stop=None, exclude=None):
    """Find a labelled name. Returns (value, label line index); index is -1 if no label was found."""
    stop = len(lines) if stop is None else stop
    for i in range(stop):
        line = lines[i]
        if exclude and exclude(line):
            continue
        m = val_re.search(line)
        if m and name_from(m.group(1)):
            return name_from(m.group(1)), i
        if _is_label(line, *forms):
            for j in range(i + 1, min(i + 4, stop)):
                if _is_father(lines[j]):
                    break
                n = name_from(lines[j])
                if n:
                    return n, i
            return "", i
    return "", -1


def parse_text(lines: list[str]) -> dict:
    warnings: list[str] = []
    text = "\n".join(lines)

    pan = find_pan(lines)
    partial_pan = ""
    if not pan:
        for line in lines:
            u = line.upper()
            for pm in _PARTIAL_PAN.finditer(u):
                head, digits, tail = pm.group(1), pm.group(2), pm.group(3) or ""
                if sum(c.isdigit() for c in digits) >= 2 and head[3] in ENTITY:
                    partial_pan = f"{head}{digits}{tail}".ljust(10, "?")[:10]
                    break
            if partial_pan:
                break
        if partial_pan:
            warnings.append("The PAN looks partially covered or cut off. Missing characters are shown as '?'.")
        else:
            warnings.append("No PAN number (format ABCDE1234F) was found.")

    # Name / father's name. The card prints Hindi and English together ('नाम / Name'), so labels are
    # recognised by their Latin letters only, and names are read from the Latin part of a line.
    father, father_i = _find(lines, ("fathersname", "fathername"), _FATHER_VAL)
    before_father = father_i if father_i >= 0 else len(lines)
    name, name_i = _find(lines, ("name",), _NAME_VAL, stop=before_father, exclude=_is_father)
    if name_i >= 0 and 0 <= father_i and name_i < father_i:
        inline = _NAME_VAL.search(lines[name_i])
        if not (inline and name_from(inline.group(1))):
            # Cards print the Hindi name first and the English name last, right above the father's label.
            # OCR can turn the Hindi line into Latin-looking junk, so take the line nearest the label.
            near = [n for n in (name_from(l) for l in lines[name_i + 1: father_i]) if n]
            if near:
                name = near[-1]
    if not name and name_i < 0:
        # No 'Name' label found: take the first name-like line above the father's name.
        name = next((n for n in (name_from(l) for l in lines[:before_father]) if n), "")
    if not father and father_i < 0:
        father = next((n for n in (name_from(l) for l in lines) if n and n != name), "")
    name, father = clean_name(name).upper(), clean_name(father).upper()

    # Date of birth
    dob, _ = find_labeled(lines, _DOB, lambda s: bool(DATE_RE.search(s)))
    dob = find_date(dob) if dob else find_date(text)

    # Checks
    checks: dict = {
        "pan_format": (
            "valid" if pan and PAN_RE.fullmatch(pan)
            else "partial" if partial_pan
            else "not_found"
        )
    }
    entity = ENTITY.get(pan[3], "") if pan else (ENTITY.get(partial_pan[3], "") if partial_pan else "")
    if pan and not entity:
        checks["pan_format"] = "invalid"
        warnings.append(
            f"The 4th PAN character '{pan[3]}' is not a valid holder type (P, C, H, F, A, T, B, L, J or G). "
            "A character may be misread, or the number is not real."
        )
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
            "pan_number": pan or partial_pan,
            "name": name,
            "father_name": father,
            "dob": dob,
            "holder_type": entity,
        },
        "checks": checks,
        "warnings": warnings,
    }
