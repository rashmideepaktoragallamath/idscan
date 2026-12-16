"""The scan pipeline: image(s) in, structured result out. Nothing is stored."""
import numpy as np

from . import imaging, ocr, qr
from .documents import aadhaar


def _detect_other(text: str) -> str | None:
    """Cheap hints for IDs we have not built readers for yet."""
    t = text.lower()
    if "income tax department" in t or "permanent account number" in t:
        return "pan"
    if "driving licence" in t or "driving license" in t or ("union of india" in t and "dl no" in t):
        return "driving_licence"
    return None


def scan_images(images: list[np.ndarray]) -> dict:
    # 1) QR first: signed data, no guessing.
    for img in images:
        for text in qr.read_qr_texts(img):
            fields = aadhaar.parse_qr_text(text)
            if fields:
                out = aadhaar.result_from_qr(fields)
                out.update(document_type="aadhaar", supported=True)
                return out

    # 2) Fall back to reading the printed text.
    lines: list[str] = []
    for img in images:
        lines += ocr.read_lines(imaging.for_ocr(img))
    text = "\n".join(lines)

    if aadhaar.looks_like_aadhaar(text):
        out = aadhaar.parse_text(lines)
        out.update(document_type="aadhaar", supported=True)
        return out

    other = _detect_other(text)
    if other:
        return {
            "document_type": other,
            "supported": False,
            "source": "ocr",
            "fields": {},
            "checks": {},
            "warnings": [f"{other.replace('_', ' ').title()} reading is not built yet."],
        }

    return {
        "document_type": "unknown",
        "supported": False,
        "source": "ocr",
        "fields": {},
        "checks": {},
        "warnings": ["Could not recognise this document. Try a clearer, well-lit photo of the whole card."],
    }
