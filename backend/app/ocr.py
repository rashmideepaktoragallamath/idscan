"""PaddleOCR wrapper. The model is loaded ONCE and reused for every scan."""
from dataclasses import dataclass
import logging
import math
import threading

import numpy as np

from . import config

log = logging.getLogger("idscan")

_engine = None
_lock = threading.Lock()


@dataclass(frozen=True)
class OcrItem:
    """One detected text box with confidence score and geometry."""

    text: str
    conf: float
    box: tuple[float, float, float, float]  # (x1, y1, x2, y2)
    angle: float  # degrees, normalized to [-45, 45]
    height: float

    @property
    def y_center(self) -> float:
        return (self.box[1] + self.box[3]) / 2.0

    @property
    def x_min(self) -> float:
        return self.box[0]

    @property
    def width(self) -> float:
        return max(0.0, self.box[2] - self.box[0])


def _build_engine():
    from paddleocr import PaddleOCR  # imported lazily so tests run without Paddle

    base = dict(
        use_doc_orientation_classify=False,
        use_doc_unwarping=False,
        use_textline_orientation=False,
    )
    speed: dict = dict(text_det_limit_type="max", text_det_limit_side_len=config.OCR_DET_MAX_SIDE)
    custom_models = bool(config.OCR_DET_MODEL or config.OCR_REC_MODEL)
    if config.OCR_DET_MODEL:
        speed["text_detection_model_name"] = config.OCR_DET_MODEL
    if config.OCR_REC_MODEL:
        speed["text_recognition_model_name"] = config.OCR_REC_MODEL
    if config.OCR_CPU_THREADS:
        speed["cpu_threads"] = config.OCR_CPU_THREADS

    # PaddleOCR 3.x with the speed settings; then 3.x without them; then the old 2.x style.
    attempts = [
        {**base, **speed} if custom_models else {"lang": "en", **base, **speed},
        {"lang": "en", **base},
    ]
    for kwargs in attempts:
        try:
            return PaddleOCR(**kwargs)
        except Exception as e:  # unknown option or model name: try the next, simpler setup
            log.warning("PaddleOCR setup %s failed (%s: %s)", sorted(kwargs), type(e).__name__, e)
    return PaddleOCR(lang="en", use_angle_cls=True, show_log=False)


def get_engine():
    global _engine
    with _lock:
        if _engine is None:
            _engine = _build_engine()
        return _engine


def warm_up() -> None:
    """Load the model at server start so the first user does not wait."""
    get_engine()


def _poly_angle_and_dims(pts: np.ndarray) -> tuple[float, float, float]:
    """Return (baseline_angle_deg, edge_width, edge_height) from a 4-point polygon."""
    if pts.shape[0] < 4:
        return 0.0, 0.0, 0.0
    dx = float(pts[1, 0] - pts[0, 0])
    dy = float(pts[1, 1] - pts[0, 1])
    w = math.hypot(dx, dy)
    h = math.hypot(float(pts[3, 0] - pts[0, 0]), float(pts[3, 1] - pts[0, 1]))
    if abs(dx) < 1e-3 and abs(dy) < 1e-3:
        return 0.0, w, h
    angle = math.degrees(math.atan2(dy, dx))
    # Normalize to [-45, 45] so vertical boxes don't distort fine skew.
    while angle > 45.0:
        angle -= 90.0
    while angle < -45.0:
        angle += 90.0
    return angle, w, h


def _poly_angle(pts: np.ndarray) -> float:
    """Estimate text baseline angle in degrees from a polygon or rectangle."""
    return _poly_angle_and_dims(pts)[0]


def _make_item(box_raw, text: str, conf: float) -> OcrItem:
    arr = np.array(box_raw, dtype=np.float32) if box_raw is not None else np.zeros((0, 2), dtype=np.float32)
    if arr.size == 0:
        return OcrItem(text=text, conf=conf, box=(0.0, 0.0, 0.0, 0.0), angle=0.0, height=0.0)
    if arr.ndim == 1 and arr.size == 4:
        x1, y1, x2, y2 = float(arr[0]), float(arr[1]), float(arr[2]), float(arr[3])
        return OcrItem(text=text, conf=conf, box=(x1, y1, x2, y2), angle=0.0, height=max(0.0, y2 - y1))
    pts = arr.reshape(-1, 2)
    x1 = float(pts[:, 0].min())
    y1 = float(pts[:, 1].min())
    x2 = float(pts[:, 0].max())
    y2 = float(pts[:, 1].max())
    angle, _, _ = _poly_angle_and_dims(pts)
    return OcrItem(
        text=text,
        conf=conf,
        box=(x1, y1, x2, y2),
        angle=angle,
        height=max(0.0, y2 - y1),
    )


def read_items(img_bgr: np.ndarray, min_conf: float = 0.4) -> list[OcrItem]:
    """Return text boxes with confidence scores, coordinates, height and angle."""
    engine = get_engine()
    items: list[OcrItem] = []

    if hasattr(engine, "predict"):  # 3.x
        results = engine.predict(img_bgr)
        for res in results:
            data = res.json["res"] if hasattr(res, "json") else res
            texts = data.get("rec_texts", [])
            scores = data.get("rec_scores", [])
            # Prefer polygons when present so we can measure skew angle accurately.
            polys = data.get("dt_polys")
            boxes = polys if polys is not None and len(polys) else data.get("rec_boxes", [])
            for i, text in enumerate(texts):
                conf = float(scores[i]) if i < len(scores) else 1.0
                if conf < min_conf:
                    continue
                t = str(text).strip()
                if not t:
                    continue
                box = boxes[i] if i < len(boxes) else None
                items.append(_make_item(box, t, conf))
    else:  # 2.x
        raw = engine.ocr(img_bgr, cls=True) or [[]]
        for box, (text, score) in raw[0] or []:
            conf = float(score)
            if conf < min_conf:
                continue
            t = str(text).strip()
            if not t:
                continue
            items.append(_make_item(box, t, conf))
    return items


def read_text_crop(crop_bgr: np.ndarray, min_conf: float = 0.35) -> tuple[str, float]:
    """Re-read a small high-resolution ROI crop. Returns (joined_text, avg_confidence)."""
    items = read_items(crop_bgr, min_conf=min_conf)
    if not items:
        return "", 0.0
    lines = group_items_into_lines(items)
    text = " ".join(lines).strip()
    avg_conf = sum(it.conf for it in items) / len(items)
    return text, avg_conf


def is_mostly_vertical(items: list[OcrItem]) -> bool:
    """True when most detected text boxes are taller than wide (card is sideways: 90 or 270 deg)."""
    measured = [it for it in items if max(it.width, it.height) >= 6.0 and len(it.text.strip()) >= 2]
    if len(measured) < 2:
        return False
    tall = sum(1 for it in measured if it.height > it.width)
    return tall > len(measured) / 2.0


def estimate_skew_angle(items: list[OcrItem]) -> float:
    """Estimate fine skew angle (degrees) from wide, confident text boxes.

    Returns 0.0 when text is already level (< 1.5 deg) or too sparse to be trustworthy.
    """
    angles: list[float] = []
    for it in items:
        if it.conf < 0.5 or it.height < 6.0:
            continue
        # Estimate true unrotated thickness so 10-20 deg tilt does not inflate height out of range.
        rad = math.radians(abs(it.angle))
        approx_w = it.width / max(math.cos(rad), 0.5)
        approx_h = max(4.0, it.height - it.width * math.sin(rad))
        if approx_w >= 2.0 * approx_h or it.width >= 2.0 * it.height:
            angles.append(it.angle)
    if len(angles) < 3:
        return 0.0
    med = float(np.median(angles))
    if 1.5 <= abs(med) <= 25.0:
        return med
    return 0.0


def _row_tolerance(items: list[OcrItem]) -> float:
    # Small print on a card needs a tighter limit than 12 px,
    # otherwise two neighbouring lines (Name / S/DW of) are glued into one.
    heights = [it.height for it in items if it.height > 0]
    if not heights:
        return 12.0
    return min(12.0, max(4.0, 0.6 * float(np.median(heights))))


def group_items_with_meta(
    items: list[OcrItem], tol: float | None = None
) -> list[tuple[str, float, tuple[float, float, float, float]]]:
    """Group OcrItems into reading-order rows, keeping row confidence and union bounding box."""
    if not items:
        return []
    tol = _row_tolerance(items) if tol is None else tol
    ordered = sorted(items, key=lambda it: (it.y_center, it.x_min))
    rows: list[list[OcrItem]] = [[ordered[0]]]
    for it in ordered[1:]:
        if abs(it.y_center - rows[-1][-1].y_center) <= tol:
            rows[-1].append(it)
        else:
            rows.append([it])

    out: list[tuple[str, float, tuple[float, float, float, float]]] = []
    for row in rows:
        row.sort(key=lambda r: r.x_min)
        text = " ".join(r.text for r in row)
        weights = [max(1, len(r.text)) for r in row]
        conf = sum(r.conf * w for r, w in zip(row, weights)) / sum(weights)
        x1 = min(r.box[0] for r in row)
        y1 = min(r.box[1] for r in row)
        x2 = max(r.box[2] for r in row)
        y2 = max(r.box[3] for r in row)
        out.append((text, conf, (x1, y1, x2, y2)))
    return out


def group_items_into_lines(items: list[OcrItem], tol: float | None = None) -> list[str]:
    return [text for text, _, _ in group_items_with_meta(items, tol=tol)]


def read_lines(img_bgr: np.ndarray) -> list[str]:
    """Return the text lines found in the image, top to bottom."""
    return group_items_into_lines(read_items(img_bgr))


def _group_into_lines(items: list[tuple[float, float, str]], tol: float = 12.0) -> list[str]:
    """Join text pieces that sit on the same row, so 'DOB:' and '01/01/1990' stay together."""
    if not items:
        return []
    items.sort()
    rows: list[list[tuple[float, float, str]]] = [[items[0]]]
    for it in items[1:]:
        if abs(it[0] - rows[-1][-1][0]) <= tol:
            rows[-1].append(it)
        else:
            rows.append([it])
    return [" ".join(t for _, _, t in sorted(row, key=lambda r: r[1])) for row in rows]
