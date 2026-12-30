"""Helpers shared by the PAN and driving licence readers (label-based parsing)."""
import re
from datetime import date
from typing import Callable

DATE_RE = re.compile(r"(?<!\d)(\d{1,2})\s?[/\-.]\s?(\d{1,2})\s?[/\-.]\s?(\d{4})(?!\d)")

_NOISE = re.compile(
    r"income\s*tax|govt|government|india|permanent|account|number|card|signature|department|"
    r"licen[cs]e|driving|union|transport|valid|issue|address|blood|authority|"
    r"date|birth|father|name|dob|cov|class|vehicle|\bno\b|dl\b|http|www|\.gov|\.in\b|"
    r"\bdd\b|\bmm\b|\byyyy\b|inform|\breturn\b|floor|survey|plot\s*no",
    re.I,
)
_TITLES = {"MRS", "SMT", "MST", "MSS", "DRS"}


def has_unpronounceable_word(s: str) -> bool:
    """True if a word of 3+ letters has no vowel (HRT, RPR, HRC). Real names have vowels; Hindi text
    that the OCR turned into Latin letters usually does not."""
    return any(
        len(w) >= 3 and w.upper() not in _TITLES and not re.search(r"[AEIOUYaeiouy]", w)
        for w in re.findall(r"[A-Za-z]+", s)
    )


def fmt_date(m: re.Match) -> str:
    d, mo, y = m.groups()
    return f"{int(d):02d}/{int(mo):02d}/{y}"


def find_date(text: str) -> str:
    m = DATE_RE.search(text)
    return fmt_date(m) if m else ""


def parse_date(s: str) -> date | None:
    m = DATE_RE.search(s or "")
    if not m:
        return None
    try:
        return date(int(m.group(3)), int(m.group(2)), int(m.group(1)))
    except ValueError:
        return None


def looks_like_name(line: str) -> bool:
    """Mostly letters, no digits, and not a label/heading."""
    s = line.strip()
    letters = re.sub(r"[^A-Za-z ]", "", s).strip()
    if len(letters) < 3 or re.search(r"\d", s) or _NOISE.search(s) or has_unpronounceable_word(s):
        return False
    return len(letters) >= 0.8 * len(s)


def name_from(line: str) -> str:
    """The Latin-letter name in a line that may also hold Hindi text ('' if it is not a name).

    'राहुल कुमार RAHUL KUMAR' -> 'RAHUL KUMAR';  'नाम / Name' -> ''  (a label, not a name).
    """
    if len(re.findall(r"\d", line)) >= 3:  # numbers, dates and ID codes are not names
        return ""
    latin = re.sub(r"[^A-Za-z .'\-]", " ", line)
    latin = re.sub(r"\s+", " ", latin).strip(" .-'")
    return latin if looks_like_name(latin) else ""


def clean_name(s: str) -> str:
    s = re.sub(r"[^A-Za-z .'\-]", " ", s)
    return re.sub(r"\s+", " ", s).strip(" .-'")


def find_labeled(
    lines: list[str],
    label: re.Pattern,
    ok: Callable[[str], bool] = lambda s: bool(s.strip()),
    lookahead: int = 2,
) -> tuple[str, int]:
    """Find `label` in a line. The value is the rest of that line, or the next acceptable line.

    Returns (value, line_index) or ("", -1).
    """
    for i, line in enumerate(lines):
        m = label.search(line)
        if not m:
            continue
        rest = line[m.end():].strip(" :-.\t|")
        if rest and ok(rest):
            return rest, i
        for j in range(i + 1, min(i + 1 + lookahead, len(lines))):
            if ok(lines[j]):
                return lines[j].strip(), j
    return "", -1
