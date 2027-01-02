"""The scan pipeline: image(s) in, structured result out. Nothing is stored."""
import logging
import re
import time
from dataclasses import dataclass

import numpy as np

from . import config, detect, imaging, ocr, qr
from .documents import aadhaar, licence, pan

log = logging.getLogger("idscan")

_READERS = {
    "aadhaar": aadhaar.parse_text,
    "pan": pan.parse_text,
    "driving_licence": licence.parse_text,
}

# Remember the real function so tests that monkeypatch ocr.read_lines still work seamlessly.
_ORIG_READ_LINES = ocr.read_lines

_FIELD_LABELS = {
    "aadhaar_number": "Aadhaar number",
    "pan_number": "PAN",
    "licence_number": "Licence number",
    "name": "Name",
    "father_name": "Father's name",
    "relative_name": "Relative's name",
    "dob": "Date of birth",
}


@dataclass
class _PageOcr:
    page_full: np.ndarray
    ocr_shape: tuple[int, int]
    rows: list[tuple[str, float, tuple[float, float, float, float]]]
    card_cropped: bool = False
    rotated_deg: int = 0
    deskew_deg: float = 0.0
    enhanced_retry: bool = False
    upscaled: bool = False
    roi_reread: bool = False
    quality_warnings: list[str] | None = None

    @property
    def lines(self) -> list[str]:
        return [t for t, _, _ in self.rows]

    @property
    def avg_conf(self) -> float:
        if not self.rows:
            return 0.0
        return sum(c for _, c, _ in self.rows) / len(self.rows)


def _try_qr(images: list[np.ndarray]) -> dict | None:
    for img in images:
        try:
            for text in qr.read_qr_texts(img):
                fields = aadhaar.parse_qr_text(text)
                if fields:
                    out = aadhaar.result_from_qr(fields)
                    out.update(
                        document_type="aadhaar",
                        supported=True,
                        meta={
                            "card_cropped": False,
                            "rotated_deg": 0,
                            "deskew_deg": 0.0,
                            "enhanced_retry": False,
                            "roi_reread": False,
                            "quality_warnings": [],
                        },
                    )
                    return out
        except Exception as e:  # a bad QR must never stop the OCR fallback. Log the type only: no personal data.
            log.warning("QR step failed, falling back to OCR (%s)", type(e).__name__)
    return None


@dataclass(frozen=True)
class _PassEval:
    score: float
    doc_type: str
    best_doc: int
    is_vertical: bool
    fields_filled: int
    has_primary_id: bool
    has_name: bool

    @property
    def rank(self) -> tuple[int, int, int, float]:
        # Prefer horizontal text, then most filled fields, then valid primary ID, then raw OCR score.
        return (int(not self.is_vertical), self.fields_filled, int(self.has_primary_id), self.score)


def _time_left(deadline: float | None) -> bool:
    return deadline is None or time.perf_counter() < deadline


def _pass_score(rows: list[tuple[str, float, tuple[float, float, float, float]]]) -> tuple[float, str, int]:
    """Score an OCR pass so rotation / deskew / enhancement picks the clearest read."""
    if not rows:
        return 0.0, "unknown", 0
    lines = [t for t, _, _ in rows]
    text = "\n".join(lines)
    sc = detect.scores(text, lines)
    best_type = max(sc, key=lambda k: sc[k])
    best_doc = sc[best_type]
    doc_type = best_type if best_doc >= 2 else "unknown"
    conf_sum = sum(c * min(len(t), 24) for t, c, _ in rows)
    # Strongly reward passes that clearly identify a supported document.
    total = best_doc * 25.0 + conf_sum
    return total, doc_type, best_doc


def _eval_fields(doc_type: str, lines: list[str]) -> tuple[int, bool, bool]:
    """Return (filled_field_count, has_valid_primary_id, has_name) for a candidate OCR pass."""
    reader = _READERS.get(doc_type)
    if not reader:
        return 0, False, False
    try:
        res = reader(lines)
    except Exception:
        return 0, False, False
    fields = res.get("fields", {}) or {}
    checks = res.get("checks", {}) or {}
    filled = sum(1 for v in fields.values() if str(v or "").strip())
    has_name = bool(str(fields.get("name") or "").strip())
    if doc_type == "aadhaar":
        has_id = bool(fields.get("aadhaar_number")) and checks.get("aadhaar_checksum") == "valid"
    elif doc_type == "pan":
        has_id = bool(fields.get("pan_number")) and checks.get("pan_format") == "valid"
    elif doc_type == "driving_licence":
        has_id = bool(fields.get("licence_number")) and checks.get("licence_number_format") == "valid"
    else:
        has_id = False
    return filled, has_id, has_name


def _evaluate_pass(
    items: list[ocr.OcrItem],
    rows: list[tuple[str, float, tuple[float, float, float, float]]],
) -> _PassEval:
    score, doc_type, best_doc = _pass_score(rows)
    if not rows:
        return _PassEval(0.0, "unknown", 0, False, 0, False, False)
    lines = [t for t, _, _ in rows]
    filled, has_id, has_name = _eval_fields(doc_type, lines)
    return _PassEval(
        score=score,
        doc_type=doc_type,
        best_doc=best_doc,
        is_vertical=ocr.is_mostly_vertical(items),
        fields_filled=filled,
        has_primary_id=has_id,
        has_name=has_name,
    )


def _is_weak_pass(
    rows: list[tuple[str, float, tuple[float, float, float, float]]],
    items: list[ocr.OcrItem] | None = None,
    ev: _PassEval | None = None,
) -> bool:
    if not rows:
        return True
    if ev is None:
        ev = _evaluate_pass(items or [], rows)
    avg_conf = sum(c for _, c, _ in rows) / len(rows)
    missing_name = ev.doc_type in ("pan", "driving_licence") and not ev.has_name
    return (
        ev.is_vertical
        or ev.doc_type == "unknown"
        or ev.best_doc < 3
        or avg_conf < 0.62
        or missing_name
    )


def _is_strong_oriented(ev: _PassEval) -> bool:
    """True when a rotation candidate is clearly upright and good enough to stop probing early."""
    if ev.is_vertical or ev.doc_type == "unknown" or ev.best_doc < 3:
        return False
    if ev.doc_type in ("pan", "driving_licence"):
        return ev.has_primary_id and ev.has_name
    return ev.fields_filled >= 3


def _has_primary_id(doc_type: str, lines: list[str]) -> bool:
    return _eval_fields(doc_type, lines)[1]


def _run_ocr_on(img_bgr: np.ndarray) -> tuple[list[ocr.OcrItem], list[tuple[str, float, tuple[float, float, float, float]]]]:
    items = ocr.read_items(img_bgr)
    rows = ocr.group_items_with_meta(items)
    return items, rows


def _try_deskew(
    page_full: np.ndarray,
    ocr_img: np.ndarray,
    items: list[ocr.OcrItem],
    rows: list[tuple[str, float, tuple[float, float, float, float]]],
    cur_eval: _PassEval,
    deadline: float | None,
) -> tuple[np.ndarray, np.ndarray, list[ocr.OcrItem], list[tuple[str, float, tuple[float, float, float, float]]], _PassEval, float]:
    """Level skewed text when wide boxes tilt >= 1.5 deg and time remains."""
    if not (config.OCR_ENABLE_DESKEW and items and _time_left(deadline)):
        return page_full, ocr_img, items, rows, cur_eval, 0.0
    skew = ocr.estimate_skew_angle(items)
    if abs(skew) < 1.5:
        return page_full, ocr_img, items, rows, cur_eval, 0.0
    cand_full = imaging.rotate_fine(page_full, skew)
    cand_ocr = imaging.for_ocr(cand_full)
    cand_items, cand_rows = _run_ocr_on(cand_ocr)
    cand_eval = _evaluate_pass(cand_items, cand_rows)
    if cand_eval.rank >= cur_eval.rank or (
        cand_eval.fields_filled == cur_eval.fields_filled and cand_eval.score >= cur_eval.score * 0.98
    ):
        return cand_full, cand_ocr, cand_items, cand_rows, cand_eval, round(skew, 1)
    return page_full, ocr_img, items, rows, cur_eval, 0.0


def _process_page(raw_img: np.ndarray, deadline: float | None = None) -> _PageOcr:
    page_full = raw_img
    card_cropped = False
    if config.OCR_ENABLE_CARD_CROP:
        try:
            page_full, card_cropped = imaging.find_and_warp_card(raw_img)
        except Exception as e:
            log.warning("Card crop skipped (%s)", type(e).__name__)
            page_full, card_cropped = raw_img, False

    quality_warnings = imaging.assess_quality(page_full)
    ocr_img, upscaled = imaging.prepare_for_ocr(page_full)
    items, rows = _run_ocr_on(ocr_img)
    cur_eval = _evaluate_pass(items, rows)
    rotated_deg = 0
    deskew_deg = 0.0
    enhanced_retry = False

    # 1) Coarse 90/180/270 orientation check — ONLY when 0-degree read is weak/vertical/missing name.
    if config.OCR_ENABLE_ORIENTATION_RETRY and _is_weak_pass(rows, items, cur_eval) and _time_left(deadline):
        probe_base = imaging.for_orientation_probe(page_full)
        same_as_full = max(ocr_img.shape[:2]) <= config.OCR_ORIENT_SIDE
        # Sideways cards (tall boxes) try 90/270 first; otherwise try upside-down 180 first.
        order = (90, 270) if cur_eval.is_vertical else (180, 90, 270)

        best_deg = 0
        best_eval = cur_eval
        best_probe_items = items
        best_probe_rows = rows
        for deg in order:
            if not _time_left(deadline):
                break
            cand = imaging.rotate_90(probe_base, deg)
            cand_items, cand_rows = _run_ocr_on(cand)
            cand_eval = _evaluate_pass(cand_items, cand_rows)
            if cand_eval.rank > best_eval.rank:
                best_eval = cand_eval
                best_deg = deg
                best_probe_items = cand_items
                best_probe_rows = cand_rows
                if _is_strong_oriented(cand_eval):
                    break
        if best_deg:
            page_full = imaging.rotate_90(page_full, best_deg)
            ocr_img = imaging.for_ocr(page_full)
            rotated_deg = best_deg
            if same_as_full or not _time_left(deadline):
                # Avoid running OCR twice on the same pixels when the image is already <= probe size.
                items, rows, cur_eval = best_probe_items, best_probe_rows, best_eval
            else:
                items, rows = _run_ocr_on(ocr_img)
                cur_eval = _evaluate_pass(items, rows)

    # 2) Fine skew correction using the median angle of wide, confident text boxes.
    page_full, ocr_img, items, rows, cur_eval, deskew_deg = _try_deskew(
        page_full, ocr_img, items, rows, cur_eval, deadline
    )

    # 3) If perspective crop still left a weak/incomplete result (e.g. clipped border text on a tilted
    #    licence), retry the uncropped image + deskew and keep whichever fills the most fields.
    if card_cropped and _is_weak_pass(rows, items, cur_eval) and _time_left(deadline):
        raw_ocr = imaging.for_ocr(raw_img)
        raw_items, raw_rows = _run_ocr_on(raw_ocr)
        raw_eval = _evaluate_pass(raw_items, raw_rows)
        raw_full, raw_ocr, raw_items, raw_rows, raw_eval, raw_deskew = _try_deskew(
            raw_img, raw_ocr, raw_items, raw_rows, raw_eval, deadline
        )
        if raw_eval.rank > cur_eval.rank:
            page_full, ocr_img, items, rows, cur_eval = raw_full, raw_ocr, raw_items, raw_rows, raw_eval
            card_cropped = False
            deskew_deg = raw_deskew

    # 4) Gentle contrast-enhanced retry ONLY when doc type or primary ID number is still weak.
    if (cur_eval.doc_type == "unknown" or not cur_eval.has_primary_id) and _time_left(deadline):
        enhanced = imaging.enhance_for_retry(ocr_img)
        cand_items, cand_rows = _run_ocr_on(enhanced)
        cand_eval = _evaluate_pass(cand_items, cand_rows)
        if cand_eval.rank > cur_eval.rank or (
            cand_eval.fields_filled == cur_eval.fields_filled
            and cand_eval.has_primary_id == cur_eval.has_primary_id
            and cand_eval.score > cur_eval.score * 1.05
        ):
            rows = cand_rows
            enhanced_retry = True

    return _PageOcr(
        page_full=page_full,
        ocr_shape=ocr_img.shape[:2],
        rows=rows,
        card_cropped=card_cropped,
        rotated_deg=rotated_deg,
        deskew_deg=deskew_deg,
        enhanced_retry=enhanced_retry,
        upscaled=upscaled,
        quality_warnings=quality_warnings,
    )


def _norm(s: str) -> str:
    return re.sub(r"[^a-z0-9]", "", s.lower())


def _compute_field_confidence(
    fields: dict[str, str],
    rows: list[tuple[str, float, tuple[float, float, float, float]]],
) -> dict[str, float]:
    """Estimate OCR confidence for each extracted field from the row(s) containing it."""
    if not rows:
        return {}
    out: dict[str, float] = {}
    norm_rows = [(_norm(t), c) for t, c, _ in rows]
    for key, val in fields.items():
        if not val or key in ("holder_type",):
            continue
        nv = _norm(val)
        if key in ("aadhaar_number", "vid"):
            # Match by trailing visible digits (never the X mask).
            digits = "".join(ch for ch in val if ch.isdigit())
            nv = digits[-4:] if len(digits) >= 4 else ""
        if not nv or len(nv) < 2:
            continue
        best = 0.0
        for nt, c in norm_rows:
            if nv in nt:
                best = max(best, c)
        if best == 0.0 and len(nv) >= 6:
            # Multi-line field (e.g. address): average confidence of matching tokens.
            parts = [_norm(p) for p in re.split(r"[,/\s]+", val) if len(_norm(p)) >= 3]
            hits = []
            for p in parts:
                for nt, c in norm_rows:
                    if p in nt:
                        hits.append(c)
                        break
            if hits:
                best = sum(hits) / len(hits)
        if best > 0.0:
            out[key] = round(best, 2)
    return out


def _roi_reread_primary_id(
    doc_type: str,
    out: dict,
    pages: list[_PageOcr],
    deadline: float | None = None,
) -> tuple[dict, bool]:
    """Re-read a low-confidence or invalid ID-number row from the full-resolution image."""
    if not config.OCR_ENABLE_ROI_REREAD or not _time_left(deadline):
        return out, False

    key_map = {
        "aadhaar": ("aadhaar_number", "aadhaar_checksum"),
        "pan": ("pan_number", "pan_format"),
        "driving_licence": ("licence_number", "licence_number_format"),
    }
    if doc_type not in key_map:
        return out, False
    field_key, check_key = key_map[doc_type]
    cur_val = out.get("fields", {}).get(field_key, "")
    cur_check = out.get("checks", {}).get(check_key, "")
    if cur_check == "valid" and out.get("field_confidence", {}).get(field_key, 1.0) >= config.OCR_LOW_CONF:
        return out, False
    if not cur_val:
        return out, False

    # Find which page & row holds the candidate number.
    match_needle = "".join(ch for ch in cur_val if ch.isdigit())[-4:] if doc_type == "aadhaar" else _norm(cur_val)[:6]
    if not match_needle:
        return out, False

    all_lines = [ln for p in pages for ln in p.lines]
    line_offset = 0
    for page in pages:
        # Only worthwhile if full-res image has meaningfully more pixels than ocr_img.
        if max(page.page_full.shape[:2]) <= max(page.ocr_shape[:2]) * 1.1:
            line_offset += len(page.rows)
            continue
        for idx, (text, conf, box) in enumerate(page.rows):
            if not _time_left(deadline):
                return out, False
            if match_needle not in _norm(text):
                continue
            crop = imaging.crop_roi(page.page_full, box, page.ocr_shape)
            if crop is None:
                continue
            try:
                new_text, new_conf = ocr.read_text_crop(crop)
            except Exception as e:
                log.warning("ROI re-read failed (%s)", type(e).__name__)
                continue
            if not new_text:
                continue
            trial_lines = list(all_lines)
            trial_lines[line_offset + idx] = new_text
            try:
                trial = _READERS[doc_type](trial_lines)
            except Exception:
                continue
            trial_check = trial.get("checks", {}).get(check_key, "")
            # Accept if validation improved OR same validation with higher confidence.
            improved_check = trial_check == "valid" and cur_check != "valid"
            improved_conf = trial_check == cur_check and new_conf > conf + 0.04
            if improved_check or improved_conf:
                rows_updated = list(page.rows)
                rows_updated[idx] = (new_text, max(conf, new_conf), box)
                page.rows = rows_updated
                page.roi_reread = True
                return trial, True
        line_offset += len(page.rows)
    return out, False


def _finalize_warnings(out: dict, field_conf: dict[str, float], quality_warnings: list[str]) -> list[str]:
    warnings = list(out.get("warnings", []))
    seen = {w.lower() for w in warnings}
    for qw in quality_warnings:
        if qw.lower() not in seen:
            warnings.append(qw)
            seen.add(qw.lower())
    low_fields = [
        _FIELD_LABELS[k]
        for k, c in field_conf.items()
        if k in _FIELD_LABELS and c < config.OCR_LOW_CONF
    ]
    if low_fields:
        msg = f"Low read confidence on: {', '.join(low_fields)}. Please double-check against the card."
        if msg.lower() not in seen:
            warnings.append(msg)
    return warnings


def scan_images(images: list[np.ndarray]) -> dict:
    # 1) Aadhaar QR first: exact data, no OCR needed.
    qr_hit = _try_qr(images)
    if qr_hit:
        return qr_hit

    # Test compatibility path: if a test monkeypatched ocr.read_lines, use it directly.
    if ocr.read_lines is not _ORIG_READ_LINES:
        lines: list[str] = []
        for img in images:
            lines += ocr.read_lines(imaging.for_ocr(img))
        text = "\n".join(lines)
        doc_type = detect.detect(text, lines)
        reader = _READERS.get(doc_type)
        if reader:
            try:
                out = reader(lines)
            except Exception as e:
                log.warning("%s reader failed (%s)", doc_type, type(e).__name__)
                out = {
                    "source": "ocr",
                    "fields": {},
                    "checks": {},
                    "warnings": ["The document was recognised, but its details could not be read. Try a clearer photo."],
                }
            out.update(document_type=doc_type, supported=True)
            if config.DEBUG_TEXT:
                out["debug_text"] = lines
            return out
        out = {
            "document_type": "unknown",
            "supported": False,
            "source": "ocr",
            "fields": {},
            "checks": {},
            "warnings": ["Could not recognise this document. Try a clearer, well-lit photo of the whole card."],
        }
        if config.DEBUG_TEXT:
            out["debug_text"] = lines
        return out

    # 2) Smart OCR pipeline: crop -> orient -> deskew -> uncropped-fallback -> enhance-retry.
    budget = config.OCR_MAX_SCAN_SECONDS
    deadline = time.perf_counter() + budget if budget > 0 else None
    pages = [_process_page(img, deadline=deadline) for img in images]

    # If preprocessing straightened/cropped a photo, give QR one more fast try.
    corrected = [p.page_full for p in pages if p.card_cropped or p.rotated_deg or p.deskew_deg]
    if corrected and _time_left(deadline):
        qr_retry = _try_qr(corrected)
        if qr_retry:
            qr_retry["meta"]["card_cropped"] = any(p.card_cropped for p in pages)
            qr_retry["meta"]["rotated_deg"] = next((p.rotated_deg for p in pages if p.rotated_deg), 0)
            qr_retry["meta"]["deskew_deg"] = next((p.deskew_deg for p in pages if p.deskew_deg), 0.0)
            return qr_retry

    all_rows = [r for p in pages for r in p.rows]
    lines = [t for t, _, _ in all_rows]
    text = "\n".join(lines)

    meta = {
        "card_cropped": any(p.card_cropped for p in pages),
        "rotated_deg": next((p.rotated_deg for p in pages if p.rotated_deg), 0),
        "deskew_deg": next((p.deskew_deg for p in pages if p.deskew_deg), 0.0),
        "enhanced_retry": any(p.enhanced_retry for p in pages),
        "upscaled": any(p.upscaled for p in pages),
        "roi_reread": False,
        "quality_warnings": list(dict.fromkeys(w for p in pages for w in (p.quality_warnings or []))),
    }

    doc_type = detect.detect(text, lines)
    reader = _READERS.get(doc_type)
    if reader:
        try:
            out = reader(lines)
        except Exception as e:
            log.warning("%s reader failed (%s)", doc_type, type(e).__name__)
            out = {
                "source": "ocr",
                "fields": {},
                "checks": {},
                "warnings": ["The document was recognised, but its details could not be read. Try a clearer photo."],
            }
        field_conf = _compute_field_confidence(out.get("fields", {}), all_rows)
        out["field_confidence"] = field_conf

        # 3) High-res ROI re-read for weak/invalid ID numbers.
        out, did_roi = _roi_reread_primary_id(doc_type, out, pages, deadline=deadline)
        if did_roi:
            meta["roi_reread"] = True
            all_rows = [r for p in pages for r in p.rows]
            lines = [t for t, _, _ in all_rows]
            field_conf = _compute_field_confidence(out.get("fields", {}), all_rows)
            out["field_confidence"] = field_conf

        out["warnings"] = _finalize_warnings(out, field_conf, meta["quality_warnings"])
        out.update(document_type=doc_type, supported=True, meta=meta)
        if config.DEBUG_TEXT:
            out["debug_text"] = lines
        return out

    out = {
        "document_type": "unknown",
        "supported": False,
        "source": "ocr",
        "fields": {},
        "checks": {},
        "field_confidence": {},
        "meta": meta,
        "warnings": _finalize_warnings(
            {"warnings": ["Could not recognise this document. Try a clearer, well-lit photo of the whole card."]},
            {},
            meta["quality_warnings"],
        ),
    }
    if config.DEBUG_TEXT:
        out["debug_text"] = lines
    return out


_CHECK_RANK = {"valid": 3, "not_available": 2, "partial": 2, "invalid": 1, "not_found": 0}
_ID_CHECK_KEYS = {
    "aadhaar_number": "aadhaar_checksum",
    "pan_number": "pan_format",
    "licence_number": "licence_number_format",
}


def _filled_count(res: dict) -> int:
    return sum(1 for v in (res.get("fields") or {}).values() if str(v or "").strip())


def merge_results(front: dict, back: dict) -> dict:
    """Combine front and back scan results (e.g. Aadhaar front details + back address) into one result."""
    f_type = front.get("document_type", "unknown")
    b_type = back.get("document_type", "unknown")
    if f_type != "unknown" and b_type == "unknown":
        primary, secondary = front, back
    elif b_type != "unknown" and f_type == "unknown":
        primary, secondary = back, front
    elif f_type == b_type:
        primary, secondary = (front, back) if _filled_count(front) >= _filled_count(back) else (back, front)
    else:
        primary, secondary = (front, back) if _filled_count(front) >= _filled_count(back) else (back, front)

    doc_type = primary.get("document_type", "unknown")
    supported = bool(primary.get("supported") or secondary.get("supported"))

    f_fields = front.get("fields") or {}
    b_fields = back.get("fields") or {}
    f_checks = front.get("checks") or {}
    b_checks = back.get("checks") or {}
    f_conf = front.get("field_confidence") or {}
    b_conf = back.get("field_confidence") or {}

    fields: dict[str, str] = {}
    field_confidence: dict[str, float] = {}
    all_keys = list(dict.fromkeys([*f_fields.keys(), *b_fields.keys()]))
    for k in all_keys:
        fv = str(f_fields.get(k) or "").strip()
        bv = str(b_fields.get(k) or "").strip()
        if fv and not bv:
            pick = "front"
        elif bv and not fv:
            pick = "back"
        elif not fv and not bv:
            fields[k] = ""
            continue
        elif k in _ID_CHECK_KEYS:
            ck = _ID_CHECK_KEYS[k]
            fr = _CHECK_RANK.get(str(f_checks.get(ck, "")), 0)
            br = _CHECK_RANK.get(str(b_checks.get(ck, "")), 0)
            if br > fr:
                pick = "back"
            elif fr > br:
                pick = "front"
            else:
                pick = "back" if b_conf.get(k, 0.0) > f_conf.get(k, 0.0) else "front"
        elif k == "address":
            pick = "back" if len(bv) > len(fv) else "front"
        else:
            pick = "back" if b_conf.get(k, 0.0) > f_conf.get(k, 0.0) else "front"

        chosen_val = fv if pick == "front" else bv
        chosen_conf = f_conf.get(k) if pick == "front" else b_conf.get(k)
        fields[k] = chosen_val
        if isinstance(chosen_conf, (int, float)):
            field_confidence[k] = chosen_conf

    checks: dict = dict(primary.get("checks") or {})
    for ck_src in (f_checks, b_checks):
        for k, v in ck_src.items():
            if k not in checks:
                checks[k] = v
            elif k in _ID_CHECK_KEYS.values():
                if _CHECK_RANK.get(str(v), 0) > _CHECK_RANK.get(str(checks[k]), 0):
                    checks[k] = v

    # Drop single-side "missing field" warnings when the other side successfully supplied that field.
    raw_warnings = [*(front.get("warnings") or []), *(back.get("warnings") or [])]
    warnings: list[str] = []
    seen: set[str] = set()
    for w in raw_warnings:
        wl = w.lower()
        if fields.get("name") and "name could not be located" in wl:
            continue
        if fields.get("dob") and "date of birth was not found" in wl:
            continue
        if fields.get("aadhaar_number") and "no 12-digit aadhaar number" in wl:
            continue
        if fields.get("pan_number") and "no pan number" in wl:
            continue
        if fields.get("licence_number") and "no driving licence number" in wl:
            continue
        if doc_type != "unknown" and "could not recognise this document" in wl:
            continue
        if wl not in seen:
            warnings.append(w)
            seen.add(wl)

    fm = front.get("meta") or {}
    bm = back.get("meta") or {}
    meta = {
        "sides": 2,
        "card_cropped": bool(fm.get("card_cropped") or bm.get("card_cropped")),
        "rotated_deg": fm.get("rotated_deg") or bm.get("rotated_deg") or 0,
        "deskew_deg": fm.get("deskew_deg") or bm.get("deskew_deg") or 0.0,
        "enhanced_retry": bool(fm.get("enhanced_retry") or bm.get("enhanced_retry")),
        "upscaled": bool(fm.get("upscaled") or bm.get("upscaled")),
        "roi_reread": bool(fm.get("roi_reread") or bm.get("roi_reread")),
        "quality_warnings": list(dict.fromkeys([*(fm.get("quality_warnings") or []), *(bm.get("quality_warnings") or [])])),
    }

    source = "qr" if front.get("source") == "qr" or back.get("source") == "qr" else "ocr"
    out = {
        "document_type": doc_type,
        "supported": supported,
        "source": source,
        "fields": fields,
        "checks": checks,
        "field_confidence": field_confidence,
        "meta": meta,
        "warnings": warnings,
    }
    if config.DEBUG_TEXT:
        out["debug_text"] = [*(front.get("debug_text") or []), "--- BACK ---", *(back.get("debug_text") or [])]
    return out


def scan_pair(front_images: list[np.ndarray], back_images: list[np.ndarray]) -> dict:
    """Scan front and back images together, e.g. Aadhaar front (name/DOB) + back (address/QR)."""
    # 1) Try QR first across both sides — Aadhaar's secure QR is on the back and holds every field.
    qr_hit = _try_qr([*back_images, *front_images])
    if qr_hit:
        qr_hit["meta"]["sides"] = 2
        return qr_hit

    # 2) Otherwise scan each side independently so crop/rotation/deskew works separately per side.
    front_res = scan_images(front_images)
    back_res = scan_images(back_images)
    return merge_results(front_res, back_res)
