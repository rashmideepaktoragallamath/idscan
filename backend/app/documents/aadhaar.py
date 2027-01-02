"""Aadhaar reader.

Two sources, best first:
  1. QR code  - the secure QR (new cards, e-Aadhaar) or the old XML QR.
  2. OCR text - printed text read by PaddleOCR.

Privacy: the full Aadhaar number is never returned. Only 'XXXX XXXX 1234'.
Note: this reads and sanity-checks the data. It does NOT prove the card is genuine
(that needs UIDAI's digital-signature check, a later step).
"""
import gzip
import re
import sys
import zlib
from datetime import date

import defusedxml.ElementTree as ET

from ..validators import is_valid_aadhaar, mask_aadhaar
from .common import has_unpronounceable_word, parse_date

# The secure QR text is one very long decimal number (about 5,000 to 7,000 digits). Python 3.10.7+ and
# 3.11+ refuse to turn a string of more than 4,300 digits into an int, which made every real secure QR
# fail and fall back to OCR. Raise the limit a little, and refuse anything longer than we expect.
MAX_QR_DIGITS = 12000
if hasattr(sys, "set_int_max_str_digits"):
    _cur = sys.get_int_max_str_digits()
    if _cur != 0 and _cur < MAX_QR_DIGITS + 1000:
        sys.set_int_max_str_digits(MAX_QR_DIGITS + 1000)

# Order of the text fields inside the secure QR, after the indicator byte.
_SECURE_FIELDS = [
    "reference_id", "name", "dob", "gender", "care_of", "district", "landmark",
    "house", "location", "pincode", "post_office", "state", "street",
    "sub_district", "vtc",
]


# ----------------------------------------------------------------- QR parsing
def parse_qr_text(text: str) -> dict | None:
    """Try both QR formats. Returns raw fields, or None if it is not an Aadhaar QR."""
    text = text.strip()
    if text.startswith("<") and "uid" in text.lower():
        return _parse_xml_qr(text)
    if text.isdigit() and 200 < len(text) <= MAX_QR_DIGITS:
        return _parse_secure_qr(text)
    return None


def _parse_secure_qr(text: str) -> dict | None:
    try:
        n = int(text)
        raw = n.to_bytes((n.bit_length() + 7) // 8, "big")
        data = zlib.decompress(raw, 16 + zlib.MAX_WBITS)  # gzip
    except (ValueError, OverflowError, zlib.error, EOFError, gzip.BadGzipFile):
        return None

    # The photo comes after the text fields, so only split the first part.
    parts = data.split(b"\xff", len(_SECURE_FIELDS) + 3)
    if len(parts) < 4:
        return None

    # Newer QR codes start with a version tag such as b"V2", then the indicator.
    start = 2 if parts[0][:1] in (b"V", b"v") else 1
    values = [p.decode("utf-8", errors="replace").strip() for p in parts[start:start + len(_SECURE_FIELDS)]]
    fields = dict(zip(_SECURE_FIELDS, values))
    if not fields.get("name") or not re.fullmatch(r"\d{2}-\d{2}-\d{4}|\d{4}", fields.get("dob", "")):
        return None

    last4 = fields["reference_id"][:4]
    fields["last4"] = last4 if last4.isdigit() else ""
    fields["_format"] = "secure_qr"
    return fields


def _parse_xml_qr(text: str) -> dict | None:
    try:
        root = ET.fromstring(text)
    except Exception:
        return None
    a = root.attrib
    uid = a.get("uid", "")
    if not uid:
        return None
    return {
        "name": a.get("name", ""),
        "dob": a.get("dob") or a.get("yob", ""),
        "gender": {"M": "Male", "F": "Female", "T": "Transgender"}.get(a.get("gender", "").upper()[:1], a.get("gender", "")),
        "care_of": a.get("co", ""),
        "house": a.get("house", ""),
        "street": a.get("street", ""),
        "landmark": a.get("lm", ""),
        "location": a.get("loc", ""),
        "vtc": a.get("vtc", ""),
        "post_office": a.get("po", ""),
        "sub_district": a.get("subdist", ""),
        "district": a.get("dist", ""),
        "state": a.get("state", ""),
        "pincode": a.get("pc", ""),
        "last4": uid[-4:],
        "_full_uid_valid": is_valid_aadhaar(uid),  # checked here, never returned
        "_format": "xml_qr",
    }


def _address(f: dict) -> str:
    keys = ["care_of", "house", "street", "landmark", "location", "vtc",
            "post_office", "sub_district", "district", "state"]
    parts = [f.get(k, "").strip() for k in keys]
    seen: list[str] = []
    for p in parts:
        if p and p.lower() not in (x.lower() for x in seen):
            seen.append(p)
    addr = ", ".join(seen)
    if f.get("pincode"):
        addr += f" - {f['pincode']}"
    return addr


def result_from_qr(fields: dict) -> dict:
    return {
        "source": "qr",
        "fields": {
            "name": fields.get("name", ""),
            "dob": fields.get("dob", "").replace("-", "/"),
            "gender": {"M": "Male", "F": "Female", "T": "Transgender"}.get(
                fields.get("gender", "").strip().upper()[:1], fields.get("gender", "")),
            "aadhaar_number": f"XXXX XXXX {fields['last4']}" if fields.get("last4") else "",
            "address": _address(fields),
            "pincode": fields.get("pincode", ""),
        },
        "checks": {
            "qr_format": fields["_format"],
            # The QR gives only the last 4 digits (secure QR), so the checksum can't run.
            "aadhaar_checksum": (
                "valid" if fields.get("_full_uid_valid") else
                "invalid" if "_full_uid_valid" in fields else "not_available"
            ),
            "signature_verified": False,
        },
        "warnings": [],
    }


# ------------------------------------------------------------------ OCR text
_NUMBER = re.compile(r"(?<!\d)(?<!\d )(\d{4}) ?(\d{4}) ?(\d{4})(?! ?\d)")
# Partial / masked Aadhaar patterns (e.g. a thumb covering part of the number, or 'XXXX XXXX 1234').
_PARTIAL_NUMBER = re.compile(
    r"(?<!\d)([0-9Xx*?_\-]{4})\s+([0-9Xx*?_\-]{4})(?:\s+([0-9Xx*?_\-]{2,4}))?(?!\d)"
)
_VID = re.compile(r"VID\s*[:\-]?\s*((?:\d{4}\s?){4})", re.I)
_DOB = re.compile(
    r"(?:DOB|D\.O\.B|Date\s*of\s*Birth|जन्म\s*तिथि)\s*[:\-]?\s*(\d{2}\s?[/\-]\s?\d{2}\s?[/\-]\s?\d{4})", re.I)
_ANY_DATE = re.compile(r"(?<!\d)(\d{2}[/\-]\d{2}[/\-]\d{4})(?!\d)")
_YOB = re.compile(r"(?:Year\s*of\s*Birth|YOB)\s*[:\-]?\s*(\d{4})", re.I)
# Not \b: the OCR often glues a stray symbol to the word ('可FEMALE'), and \b treats that as part of it.
_GENDER = re.compile(r"(?<![A-Za-z])(FEMALE|MALE|TRANSGENDER)(?![A-Za-z])", re.I)
_ADDR_LABEL = re.compile(r"\baddress\b\s*[:\-]?", re.I)
_ADDR_STOP = re.compile(r"\bvid\b|help@|www\.|uidai|\b1947\b|\d{4}\s?\d{4}\s?\d{4}", re.I)
_PIN6 = re.compile(r"(?<!\d)\d{6}(?!\d)")
_NOT_A_NAME = re.compile(
    r"government|india|authority|unique|identification|uidai|aadhaar|aadhar|address|"
    r"enrol|download|issue|vid|dob|birth|male|female|help|www|\.gov|\.in\b|mera|signature|"
    r"hutter|shutt|ersto|stock|alamy|getty|sample|specimen",
    re.I)


def _mostly_latin(s: str) -> bool:
    chars = [c for c in s if not c.isspace()]
    return bool(chars) and sum(c.isascii() for c in chars) >= 0.7 * len(chars)


def _ocr_address(lines: list[str]) -> str:
    """The English 'Address:' block on the back of the card (the Telugu/Hindi copy is skipped)."""
    for i, ln in enumerate(lines):
        m = _ADDR_LABEL.search(ln)
        if not m:
            continue
        parts: list[str] = []
        first = ln[m.end():].strip(" ,")
        if first and _mostly_latin(first):
            parts.append(first)
        for nxt in lines[i + 1: i + 9]:
            if _ADDR_STOP.search(nxt):
                break
            if not _mostly_latin(nxt):
                continue
            parts.append(nxt.strip(" ,"))
            if _PIN6.search(nxt):
                break
        addr = re.sub(r"\s+", " ", ", ".join(p for p in parts if p)).strip(" ,")
        if len(addr) >= 8:
            return addr
    return ""


def _looks_like_name(line: str) -> bool:
    letters = re.sub(r"[^A-Za-z ]", "", line).strip()
    if len(letters) < 3 or _NOT_A_NAME.search(line) or has_unpronounceable_word(line):
        return False
    # mostly letters, no digits
    return not re.search(r"\d", line) and len(letters) >= 0.8 * len(line.strip())


def parse_text(lines: list[str]) -> dict:
    """Pull Aadhaar fields out of OCR lines."""
    warnings: list[str] = []
    text = "\n".join(lines)

    # Aadhaar number: prefer one that passes the checksum.
    candidates = ["".join(m.groups()) for m in _NUMBER.finditer(text)]
    valid = [c for c in candidates if is_valid_aadhaar(c)]
    number = valid[0] if valid else (candidates[0] if candidates else "")
    masked_number = mask_aadhaar(number) if number else ""
    checksum = "valid" if valid else ("invalid" if candidates else "not_found")
    if not number:
        # Partial / obscured fallback: keep Aadhaar privacy masking strictly intact.
        for ln in lines:
            if _VID.search(ln) or "VID" in ln.upper():
                continue
            pm = _PARTIAL_NUMBER.search(ln)
            if not pm:
                continue
            groups = [g for g in pm.groups() if g]
            # Must look like an Aadhaar number (not two ordinary words of X's).
            digit_count = sum(ch.isdigit() for g in groups for ch in g)
            if digit_count < 4:
                continue
            last_grp = groups[-1]
            # Ensure we only reveal the trailing 4 digits when clearly present as the 3rd group.
            if len(groups) == 3 and len(last_grp) == 4 and last_grp.isdigit():
                masked_number = f"XXXX XXXX {last_grp}"
            else:
                masked_number = "XXXX XXXX ????"
            checksum = "partial"
            warnings.append("The Aadhaar number appears partially covered or cut off. Only readable trailing digits are shown.")
            break
    if checksum == "invalid":
        warnings.append("The Aadhaar number did not pass the checksum. A digit may be misread.")
    if checksum == "not_found":
        warnings.append("No 12-digit Aadhaar number was found.")

    # Date of birth
    dob = ""
    dob_line = -1
    m = _DOB.search(text)
    if m:
        dob = re.sub(r"\s", "", m.group(1)).replace("-", "/")
    else:
        m2 = _ANY_DATE.search(text)
        if m2:
            dob = m2.group(1).replace("-", "/")
        else:
            m3 = _YOB.search(text)
            if m3:
                dob = m3.group(1)
    if dob:
        for i, ln in enumerate(lines):
            if dob.replace("/", "") in re.sub(r"[\s/\-]", "", ln):
                dob_line = i
                break

    # Gender
    gender = ""
    g = _GENDER.search(text)
    if g:
        gender = g.group(1).capitalize()
    elif "महिला" in text:
        gender = "Female"
    elif "पुरुष" in text:
        gender = "Male"

    # Name: the English line just above the DOB line.
    name = ""
    if dob_line > 0:
        for ln in reversed(lines[max(0, dob_line - 3):dob_line]):
            if _looks_like_name(ln):
                name = re.sub(r"\s+", " ", ln).strip()
                break
    address = _ocr_address(lines)
    pin_m = _PIN6.search(address)
    pincode = pin_m.group(0) if pin_m else ""
    back_side = bool(address) and not dob and not name  # the back has the address, not name and date of birth
    if not name and not back_side:
        warnings.append("Name could not be located reliably. Please check it.")
    if not dob and not back_side:
        warnings.append("Date of birth was not found.")

    vid = _VID.search(text)
    checks: dict = {
        "aadhaar_checksum": checksum,
        "signature_verified": False,
    }
    if dob:
        dob_d = parse_date(dob)
        if dob_d and (dob_d > date.today() or dob_d.year < 1900):
            checks["dob_plausible"] = "implausible"
            warnings.append("The date of birth looks implausible. Please check it.")
        elif re.fullmatch(r"\d{4}", dob) and (int(dob) > date.today().year or int(dob) < 1900):
            checks["dob_plausible"] = "implausible"
            warnings.append("The year of birth looks implausible. Please check it.")

    return {
        "source": "ocr",
        "fields": {
            "name": name,
            "dob": dob,
            "gender": gender,
            "aadhaar_number": masked_number,
            "address": address,
            "pincode": pincode,
            "vid": ("XXXX XXXX XXXX " + re.sub(r"\D", "", vid.group(1))[-4:]) if vid else "",
        },
        "checks": checks,
        "warnings": warnings,
    }


def looks_like_aadhaar(text: str) -> bool:
    t = text.lower()
    return any(k in t for k in ("aadhaar", "aadhar", "uidai", "आधार", "unique identification")) or bool(
        _NUMBER.search(text) and ("government of india" in t or "भारत सरकार" in t)
    )
