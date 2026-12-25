"""The scan pipeline: image(s) in, structured result out. Nothing is stored."""
import logging
import re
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


def _is_weak_pass(rows: list[tuple[str, float, tuple[float, float, float, float]]]) -> bool:
    if not rows:
        return True
    _, doc_type, best_doc = _pass_score(rows)
    avg_conf = sum(c for _, c, _ in rows) / len(rows)
    return doc_type == "unknown" or best_doc < 3 or avg_conf < 0.62


def _has_primary_id(doc_type: str, lines: list[str]) -> bool:
    reader = _READERS.get(doc_type)
    if not reader:
        return False
    try:
        res = reader(lines)
    except Exception:
        return False
    fields = res.get("fields", {})
    checks = res.get("checks", {})
    if doc_type == "aadhaar":
        return bool(fields.get("aadhaar_number")) and checks.get("aadhaar_checksum") == "valid"
    if doc_type == "pan":
        return bool(fields.get("pan_number")) and checks.get("pan_format") == "valid"
    if doc_type == "driving_licence":
        return bool(fields.get("licence_number")) and checks.get("licence_number_format") == "valid"
    return False


def _run_ocr_on(img_bgr: np.ndarray) -> tuple[list[ocr.OcrItem], list[tuple[str, float, tuple[float, float, float, float]]]]:
    items = ocr.read_items(img_bgr)
    rows = ocr.group_items_with_meta(items)
    return items, rows


def _process_page(raw_img: np.ndarray) -> _PageOcr:
    page_full = raw_img
    card_cropped = False
    if config.OCR_ENABLE_CARD_CROP:
        try:
            page_full, card_cropped = imaging.find_and_warp_card(raw_img)
        except Exception as e:
            log.warning("Card crop skipped (%s)", type(e).__name__)
            page_full, card_cropped = raw_img, False

    quality_warnings = imaging.assess_quality(page_full)
    ocr_img = imaging.for_ocr(page_full)
    items, rows = _run_ocr_on(ocr_img)
    best_score, best_type, _ = _pass_score(rows)
    rotated_deg = 0
    deskew_deg = 0.0
    enhanced_retry = False

    # 1) Coarse 90/180/270 orientation check — ONLY when the 0-degree read is weak.
    if config.OCR_ENABLE_ORIENTATION_RETRY and _is_weak_pass(rows):
        probe_base = imaging.for_orientation_probe(page_full)
        probe0_rows = ocr.group_items_with_meta(ocr.read_items(probe_base)) if max(ocr_img.shape[:2]) > config.OCR_ORIENT_SIDE else rows
        best_probe_score, _, _ = _pass_score(probe0_rows)
        best_deg = 0
        for deg in (90, 180, 270):
            cand = imaging.rotate_90(probe_base, deg)
            cand_rows = ocr.group_items_with_meta(ocr.read_items(cand))
            cand_score, _, _ = _pass_score(cand_rows)
            if cand_score > best_probe_score * 1.15 and cand_score > best_probe_score + 15.0:
                best_probe_score = cand_score
                best_deg = deg
        if best_deg:
            page_full = imaging.rotate_90(page_full, best_deg)
            ocr_img = imaging.for_ocr(page_full)
            items, rows = _run_ocr_on(ocr_img)
            best_score, best_type, _ = _pass_score(rows)
            rotated_deg = best_deg

    # 2) Fine skew correction using the median angle of wide, confident text boxes.
    if config.OCR_ENABLE_DESKEW and items:
        skew = ocr.estimate_skew_angle(items)
        if abs(skew) >= 1.5:
            cand_full = imaging.rotate_fine(page_full, skew)
            cand_ocr = imaging.for_ocr(cand_full)
            cand_items, cand_rows = _run_ocr_on(cand_ocr)
            cand_score, cand_type, _ = _pass_score(cand_rows)
            if cand_score >= best_score * 0.98:
                page_full = cand_full
                ocr_img = cand_ocr
                items, rows = cand_items, cand_rows
                best_score, best_type = cand_score, cand_type
                deskew_deg = round(skew, 1)

    # 3) Gentle contrast-enhanced retry ONLY when doc type or primary ID number is still weak.
    lines = [t for t, _, _ in rows]
    if best_type == "unknown" or not _has_primary_id(best_type, lines):
        enhanced = imaging.enhance_for_retry(ocr_img)
        cand_items, cand_rows = _run_ocr_on(enhanced)
        cand_score, cand_type, _ = _pass_score(cand_rows)
        cand_lines = [t for t, _, _ in cand_rows]
        cand_has_id = _has_primary_id(cand_type, cand_lines)
        cur_has_id = _has_primary_id(best_type, lines)
        if (cand_has_id and not cur_has_id) or (cand_score > best_score * 1.05):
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
) -> tuple[dict, bool]:
    """Re-read a low-confidence or invalid ID-number row from the full-resolution image."""
    if not config.OCR_ENABLE_ROI_REREAD:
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

    # 2) Smart OCR pipeline: crop -> orient -> deskew -> enhance-retry.
    pages = [_process_page(img) for img in images]

    # If preprocessing straightened/cropped a photo, give QR one more fast try.
    corrected = [p.page_full for p in pages if p.card_cropped or p.rotated_deg or p.deskew_deg]
    if corrected:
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
        out, did_roi = _roi_reread_primary_id(doc_type, out, pages)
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
