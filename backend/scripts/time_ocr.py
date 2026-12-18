"""Compare OCR speed on your own machine.

Usage (from the backend folder, virtual environment active):
    python scripts/time_ocr.py path\\to\\card.png

For each setting it loads the engine, runs the image twice and prints the seconds.
The first run includes warm-up. The second run is what a user feels after the server has started.
"Lines" is how many text lines were read: if it drops a lot, the setting is losing text.
Nothing from the card is printed.
"""
import sys
import time

import cv2

BASE = dict(use_doc_orientation_classify=False, use_doc_unwarping=False, use_textline_orientation=False)
MOBILE = dict(text_detection_model_name="PP-OCRv5_mobile_det", text_recognition_model_name="PP-OCRv5_mobile_rec")

# (label, longest side of the image we give OCR, extra PaddleOCR options, pass lang="en")
VARIANTS = [
    ("current default, image 1800", 1800, {}, True),
    ("detection max 1280, image 1800", 1800, dict(text_det_limit_type="max", text_det_limit_side_len=1280), True),
    ("detection max 960, image 1800", 1800, dict(text_det_limit_type="max", text_det_limit_side_len=960), True),
    ("detection max 960, image 1200", 1200, dict(text_det_limit_type="max", text_det_limit_side_len=960), True),
    ("mobile models, detection max 1280", 1800, {**MOBILE, "text_det_limit_type": "max", "text_det_limit_side_len": 1280}, False),
    ("mobile models, detection max 960", 1800, {**MOBILE, "text_det_limit_type": "max", "text_det_limit_side_len": 960}, False),
]


def shrink(img, side):
    h, w = img.shape[:2]
    if max(h, w) <= side:
        return img
    k = side / max(h, w)
    return cv2.resize(img, (int(w * k), int(h * k)), interpolation=cv2.INTER_AREA)


def count_lines(engine, img):
    res = engine.predict(img)
    return sum(len(r.json["res"].get("rec_texts", [])) for r in res)


def main(path):
    from paddleocr import PaddleOCR

    img = cv2.imread(path)
    if img is None:
        sys.exit(f"Could not read {path}")
    print(f"{'setting':38} {'first run':>10} {'second run':>11} {'lines':>6}")
    for label, side, extra, with_lang in VARIANTS:
        small = shrink(img, side)
        try:
            engine = PaddleOCR(**({"lang": "en"} if with_lang else {}), **BASE, **extra)
            t = time.perf_counter(); n = count_lines(engine, small); first = time.perf_counter() - t
            t = time.perf_counter(); count_lines(engine, small); second = time.perf_counter() - t
            print(f"{label:38} {first:9.1f}s {second:10.1f}s {n:6d}")
        except Exception as e:
            print(f"{label:38} failed: {type(e).__name__}: {str(e)[:70]}")


if __name__ == "__main__":
    if len(sys.argv) != 2:
        sys.exit(__doc__)
    main(sys.argv[1])
