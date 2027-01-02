"""Indian driving licence reader (printed text -> fields).

Layouts differ by state and by year, so this reads by LABELS (Name, DOB, Valid Till...)
and by patterns (licence number, dates, blood group), never by position.
"""
import re
from datetime import date
from difflib import SequenceMatcher

from .common import DATE_RE, clean_name, find_date, find_labeled, name_from, parse_date

STATE_CODES = {
    "AN", "AP", "AR", "AS", "BR", "CG", "CH", "DD", "DL", "DN", "GA", "GJ", "HP", "HR", "JH", "JK",
    "KA", "KL", "LA", "LD", "MH", "ML", "MN", "MP", "MZ", "NL", "OD", "OR", "PB", "PY", "RJ", "SK",
    "TG", "TN", "TR", "TS", "UA", "UK", "UP", "WB",
}

# e.g. KA01 20110012345, KA-0120110012345, DL-0420110149646
DL_RE = re.compile(r"(?<![A-Z0-9])([A-Z]{2})[\s\-/]?(\d{2})[\s\-/]?((?:19|20)\d{2})[\s\-/]?(\d{7})(?!\d)")
DL_LABEL = re.compile(r"(?:d\.?\s?l\.?\s*(?:no|number)|licen[cs]e\s*(?:no|number)|dl\s*no)\s*[.:\-]*", re.I)
_PARTIAL_DL = re.compile(r"([A-Z]{2})[\s\-/]?(\d{2})[\s\-/]?([0-9?*_\-]{4,11})")

_NAME = re.compile(r"^\W*name\b\s*[:\-]?\s*", re.I)
_REL = re.compile(
    r"(?:s\s*/\s*d\s*/?\s*w|\bs\s*[/i1l|]?\s*[dw]\s*[/i1l|]?\s*[wd]\b|son\s*/\s*daughter\s*/\s*wife|father\s*/\s*husband|s/o|d/o|w/o|son\s+of|daughter\s+of|wife\s+of)"
    r"(?:\s*of|\s*name)?\s*[:\-]?", re.I)
_DOB = re.compile(r"date\s*of\s*birth|\bd\.?[o0]\.?b(?![A-Za-z])", re.I)
_ISSUE = re.compile(r"date\s*of\s*(?:first\s*)?issue|\bd\.?o\.?[i1l/|](?![A-Za-z0-9])|issue\s*date|issued\s*on", re.I)
_VALID_TR = re.compile(r"valid\w*\s*(?:till|upto|up\s*to)?\s*\(\s*(?:t\.?r\.?|transport)\s*\)", re.I)
_ADDRESS = re.compile(r"^\W*add(?:ress)?\b\s*[:\-.]?\s*", re.I)
_BLOOD_LABEL = re.compile(r"blood\s*group|\bb\.?g\.?\b", re.I)
_BLOOD = re.compile(r"(?<![A-Za-z])(AB|A|B|O)\s*(\+|-|POS(?:ITIVE)?|NEG(?:ATIVE)?)(?:\s*VE)?(?![A-Za-z])", re.I)
_COV_LABEL = re.compile(r"class\s*of\s*vehicles?|\bc\.?o\.?v\.?\b", re.I)
_COV_TOKENS = re.compile(
    r"\b(MCWOG|MCWG|MCEX50CC|MC\s?EX50CC|LMV(?:[-\s]?(?:NT|TR))?|HMV|HGMV|HPMV|HTV|MGV|TRANS|FVG|ADPV|"
    r"M\.?\s?CYCL(?:E)?|MCYCL|LMVNT|TRACTOR|E-?RICKSHAW|E-?CART)\b", re.I)
_PIN = re.compile(r"(?<!\d)[1-9][\dOo]{5}(?!\d)")
_PIN_LABEL_TAIL = re.compile(r"\b(?:PIN(?:\s*CODE)?|FIN|P1N|PIM|PN)\s*[:\-]?\s*$", re.I)
_VALID_LABEL = re.compile(r"valid|^\W*v[a-z]{3,6}ty\b", re.I)


def _pin_in(s: str):
    """First six-digit PIN in s (a letter O read for a zero is accepted). Returns (match, digits)."""
    for m in _PIN.finditer(s):
        if sum(c.isdigit() for c in m.group(0)) >= 4:
            return m, m.group(0).upper().replace("O", "0")
    return None, ""


def _name_label_end(line: str) -> int:
    """End of a name label, even a misread one ('Nae', 'Nme'). 0 if the line has no such label."""
    m = _NAME.search(line)
    if m:
        return m.end()
    m = re.match(r"^\W*([A-Za-z]{2,4})\b[\s:.\-]*", line)
    if m and SequenceMatcher(None, m.group(1).upper(), "NAME").ratio() >= 0.7:
        return m.end()
    return 0
_ANY_LABEL = re.compile(
    r"^\W*(?:name\b|address\b|blood\b|date\b|valid|d\.?[o0]\.?[bi]\b|cov\b|class\s*of|s\s*/\s*d\s*/\s*w|son\s*(?:/|of)|daughter\s*(?:/|of)|wife\s+of|father\b|issued|licen|dl\b)",
    re.I)


_JUNK = re.compile(r"signat|authori|issuing|holder|\bdemo\b|specimen|\bsample\b", re.I)
_SPLIT_BEFORE = re.compile(
    r"(?<=\S)\s+(?=(?:s\s*/\s*d\s*/?\s*w|address\b|add\s*:|valid\s*til|dob\s*:|doi\s*:|blood\s*group|name\s*:))", re.I)


def split_joined(lines: list[str]) -> list[str]:
    """Small print can come back as one long row ('Name: A S/DW of: B Address: ...'). Cut it at each label."""
    out: list[str] = []
    for line in lines:
        out.extend(p.strip() for p in _SPLIT_BEFORE.split(line) if p.strip())
    return out


def normalise_number(m: re.Match) -> str:
    return f"{m.group(1)}{m.group(2)} {m.group(3)}{m.group(4)}"


def find_dl_number(text: str) -> tuple[str, bool]:
    """Return (number, state_code_is_valid). Prefers a number next to a 'DL No' label."""
    upper = text.upper()
    for m in DL_LABEL.finditer(upper):
        seg = upper[m.end(): m.end() + 30]
        mm = DL_RE.search(seg)
        if mm:
            return normalise_number(mm), mm.group(1) in STATE_CODES
    candidates = [m for m in DL_RE.finditer(upper)]
    for mm in candidates:
        if mm.group(1) in STATE_CODES:
            return normalise_number(mm), True
    if candidates:
        return normalise_number(candidates[0]), False
    return "", False


def _validity(lines: list[str]) -> tuple[str, str]:
    """Return (non_transport, transport) validity dates."""
    nt = tr = ""
    for i, line in enumerate(lines):
        if not _VALID_LABEL.search(line):
            continue
        d = find_date(line)
        if not d and i + 1 < len(lines) and not _ANY_LABEL.search(lines[i + 1]):
            d = find_date(lines[i + 1])
        if not d:
            continue
        if _VALID_TR.search(line):
            tr = tr or d
        else:
            nt = nt or d
    # '14-08-2044 (NT)' / '09-03-2011 (TR)': the tag in brackets is the most reliable hint
    seen: set[str] = set()
    for line in lines:
        for m in re.finditer(r"(\d{1,2}[-/.]\d{1,2}[-/.]\d{4})\s*\(\s*(nt|tr)\b", line, re.I):
            tag, d = m.group(2).lower(), find_date(m.group(1))
            if tag in seen or not d:
                continue
            seen.add(tag)
            if tag == "tr":
                tr = d
            else:
                nt = d
    return nt, tr


def _ok(s: str) -> bool:
    return bool(name_from(s)) and not _JUNK.search(s)


def _is_date(s: str) -> bool:
    return bool(DATE_RE.search(s))


def _address(lines: list[str]) -> str:
    for i, line in enumerate(lines):
        m = _ADDRESS.search(line)
        if not m:
            continue
        parts = []
        first = line[m.end():].strip()
        first = _JUNK.split(first)[0].strip() if _JUNK.search(first) else first
        if first:
            parts.append(first.strip(" ,"))
        for nxt in lines[i + 1: i + 5]:
            if _JUNK.search(nxt) or (parts and _ANY_LABEL.search(nxt)):
                break
            m2, tok = _pin_in(nxt)
            if m2:  # the address ends at the PIN; anything after it is stray print
                head = _PIN_LABEL_TAIL.sub("", nxt[: m2.start()]).strip(" ,-:")
                parts.append(f"{head} {tok}".strip(" ,"))
                break
            parts.append(nxt.strip(" ,"))
        addr = re.sub(r"\s+", " ", ", ".join(p for p in parts if p)).strip(" ,")
        m3, tok3 = _pin_in(addr)
        if m3:
            addr = addr[: m3.start()] + tok3 + addr[m3.end():]
        return addr
    return ""


def parse_text(lines: list[str]) -> dict:
    warnings: list[str] = []
    lines = split_joined(lines)
    text = "\n".join(lines)

    number, state_ok = find_dl_number(text)
    partial_number = ""
    if not number:
        upper = text.upper()
        for lm in DL_LABEL.finditer(upper):
            seg = upper[lm.end(): lm.end() + 28]
            pm = _PARTIAL_DL.search(seg)
            if pm and pm.group(1) in STATE_CODES:
                partial_number = f"{pm.group(1)}{pm.group(2)} {pm.group(3)}"
                break
        if partial_number:
            warnings.append("The driving licence number appears partially covered or cut off. Please check it.")
        else:
            warnings.append("No driving licence number was found.")
    elif not state_ok:
        warnings.append("The state code in the licence number is not recognised. A character may be misread.")

    # Name and relative's name (labels first)
    rel, rel_i = find_labeled(lines, _REL, _ok)
    name = ""
    for i, line in enumerate(lines):
        if _REL.search(line):
            continue
        end = _name_label_end(line)
        if not end:
            continue
        rest = line[end:].strip()
        if rest and _ok(rest):
            name = rest
            break
        for j in range(i + 1, min(i + 3, len(lines))):
            if _ok(lines[j]) and not _REL.search(lines[j]):
                name = lines[j]
                break
        if name:
            break
    name, rel = clean_name(name).upper(), clean_name(rel).upper()
    if not name:
        warnings.append("Name could not be located reliably. Please check it.")

    # Dates by label
    dob, _ = find_labeled(lines, _DOB, _is_date)
    issue, _ = find_labeled(lines, _ISSUE, _is_date)
    dob, issue = find_date(dob), find_date(issue)
    valid_nt, valid_tr = _validity(lines)
    if not dob:
        warnings.append("Date of birth was not found.")

    # Blood group
    blood = ""
    bval, _ = find_labeled(lines, _BLOOD_LABEL, lambda s: bool(_BLOOD.search(s)), lookahead=1)
    mb = _BLOOD.search(bval)
    if mb:
        sign = "+" if mb.group(2)[0] in "+Pp" else "-"
        blood = mb.group(1).upper() + sign

    # Class of vehicle
    # The classes are listed on the lines after the 'COV' label, one per line on many cards.
    cov_raw = ""
    for i, line in enumerate(lines):
        if _COV_LABEL.search(line):
            cov_raw = " ".join(lines[i: i + 6])
            break
    tokens = _COV_TOKENS.findall(cov_raw or text)
    cov = ", ".join(dict.fromkeys(t.upper().replace(" ", "") for t in tokens))

    address = _address(lines)
    _pin_m, pin_digits = _pin_in(address)

    checks: dict = {
        "licence_number_format": (
            "valid" if number and state_ok
            else "invalid" if number
            else "partial" if partial_number
            else "not_found"
        ),
    }
    if number:
        year = int(number.split()[1][:4])
        checks["issue_year_in_number"] = "ok" if 1950 <= year <= date.today().year else "implausible"
        if checks["issue_year_in_number"] == "implausible":
            warnings.append("The year inside the licence number looks wrong. A digit may be misread.")
    expiry = parse_date(valid_nt) or parse_date(valid_tr)
    if expiry:
        checks["expired"] = expiry < date.today()
        if checks["expired"]:
            warnings.append("The licence validity date has passed.")

    # Cross-field date checks (catch misread dates with zero extra OCR).
    dob_d = parse_date(dob)
    issue_d = parse_date(issue)
    if dob_d and dob_d > date.today():
        checks["dob_plausible"] = "implausible"
        warnings.append("The date of birth is in the future. Please check it.")
    if dob_d and issue_d:
        if issue_d < dob_d:
            checks["issue_after_birth"] = False
            warnings.append("The licence issue date is before the date of birth. A date may be misread.")
        else:
            checks["issue_after_birth"] = True
            age = issue_d.year - dob_d.year - ((issue_d.month, issue_d.day) < (dob_d.month, dob_d.day))
            checks["age_at_issue"] = age
            if age < 18:
                checks["underage_at_issue"] = True
                warnings.append(
                    f"Age at licence issue looks like {age} (under 18). "
                    "In India, under 18 is only allowed for gearless scooters under 50cc; please check both dates."
                )
    if issue_d and expiry:
        checks["expiry_after_issue"] = expiry >= issue_d
        if not checks["expiry_after_issue"]:
            warnings.append("The licence validity date is before the issue date. A date may be misread.")

    return {
        "source": "ocr",
        "fields": {
            "licence_number": number or partial_number,
            "name": name,
            "relative_name": rel,
            "dob": dob,
            "address": address,
            "pincode": pin_digits,
            "blood_group": blood,
            "issue_date": issue,
            "valid_till_non_transport": valid_nt,
            "valid_till_transport": valid_tr,
            "vehicle_classes": cov,
        },
        "checks": checks,
        "warnings": warnings,
    }
