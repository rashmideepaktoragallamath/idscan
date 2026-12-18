"""PaddleOCR wrapper. The model is loaded ONCE and reused for every scan."""
import logging
import threading

import numpy as np

from . import config

log = logging.getLogger("idscan")

_engine = None
_lock = threading.Lock()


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


def read_lines(img_bgr: np.ndarray) -> list[str]:
    """Return the text lines found in the image, top to bottom."""
    engine = get_engine()

    if hasattr(engine, "predict"):  # 3.x
        results = engine.predict(img_bgr)
        items: list[tuple[float, float, str]] = []
        heights: list[float] = []
        for res in results:
            data = res.json["res"] if hasattr(res, "json") else res
            texts = data.get("rec_texts", [])
            scores = data.get("rec_scores", [])
            boxes = data.get("rec_boxes", data.get("dt_polys", []))
            for i, text in enumerate(texts):
                if scores and scores[i] < 0.4:
                    continue
                box = np.array(boxes[i]) if i < len(boxes) else np.zeros((1, 2))
                y = float(box.reshape(-1, 2)[:, 1].mean()) if box.size else 0.0
                x = float(box.reshape(-1, 2)[:, 0].min()) if box.size else 0.0
                if box.size:
                    pts = box.reshape(-1, 2)
                    heights.append(float(pts[:, 1].max() - pts[:, 1].min()))
                items.append((y, x, text))
    else:  # 2.x
        raw = engine.ocr(img_bgr, cls=True) or [[]]
        items = []
        heights = []
        for box, (text, score) in raw[0] or []:
            if score < 0.4:
                continue
            pts = np.array(box)
            heights.append(float(pts[:, 1].max() - pts[:, 1].min()))
            items.append((float(pts[:, 1].mean()), float(pts[:, 0].min()), text))

    # Rows are told apart by text height: small print on a card needs a tighter limit than 12 px,
    # otherwise two neighbouring lines (Name / S/DW of) are glued into one.
    tol = 12.0
    if heights:
        tol = min(12.0, max(4.0, 0.6 * float(np.median(heights))))
    return _group_into_lines(items, tol)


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
