"""Decide which kind of ID the OCR text belongs to, by scoring clues."""
from .documents import licence, pan
from .validators import is_valid_aadhaar
import re

_WEAK_AADHAAR = re.compile(r"year of birth|\bdob\b|\bmale\b|\bfemale\b|पुरुष|महिला")
_AADHAAR_NUM = re.compile(r"(?<!\d)(?<!\d )(\d{4}) ?(\d{4}) ?(\d{4})(?! ?\d)")


def scores(text: str, lines: list[str]) -> dict[str, int]:
    t = text.lower()
    s = {"aadhaar": 0, "pan": 0, "driving_licence": 0}

    # Aadhaar
    if any(k in t for k in ("aadhaar", "aadhar", "uidai", "आधार")):
        s["aadhaar"] += 3
    if "unique identification authority" in t:
        s["aadhaar"] += 3
    if any(is_valid_aadhaar("".join(m.groups())) for m in _AADHAAR_NUM.finditer(text)):
        s["aadhaar"] += 2
    if "government of india" in t or "भारत सरकार" in t:
        s["aadhaar"] += 1

    # PAN
    if "income tax" in t or "आयकर" in t:
        s["pan"] += 3
    if "permanent account number" in t:
        s["pan"] += 3
    if pan.find_pan(lines):
        s["pan"] += 2

    # Driving licence
    if "driving licen" in t:
        s["driving_licence"] += 3
    if re.search(r"d\.?\s?l\.?\s*(no|number)|licen[cs]e\s*(no|number)", t):
        s["driving_licence"] += 3
    number, state_ok = licence.find_dl_number(text)
    if number and state_ok:
        s["driving_licence"] += 2
    if ("cov" in t or "class of vehicle" in t) and "valid" in t:
        s["driving_licence"] += 1
    if "transport" in t or "union of india" in t:
        s["driving_licence"] += 1
    # Weaker Aadhaar clues, for photos where OCR missed the 'Government of India' header. They count only if
    # a 12-digit number is present and no other document type is already clearly identified, so a licence
    # (which also prints DOB) or a PAN card cannot be pulled over to Aadhaar.
    weak = _WEAK_AADHAAR.search(t) is not None
    if weak and _AADHAAR_NUM.search(text) and max(s["pan"], s["driving_licence"]) < 3:
        s["aadhaar"] += 2
    return s


def detect(text: str, lines: list[str]) -> str:
    sc = scores(text, lines)
    best = max(sc, key=lambda k: sc[k])  # ties keep dict order: aadhaar, pan, licence
    return best if sc[best] >= 2 else "unknown"
