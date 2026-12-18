"""The scan pipeline: image(s) in, structured result out. Nothing is stored."""
import logging

import numpy as np

from . import config, detect, imaging, ocr, qr
from .documents import aadhaar, licence, pan

log = logging.getLogger("idscan")

_READERS = {
    "aadhaar": aadhaar.parse_text,
    "pan": pan.parse_text,
    "driving_licence": licence.parse_text,
}


def scan_images(images: list[np.ndarray]) -> dict:
    # 1) Aadhaar QR first: signed data, no guessing.
    for img in images:
        try:
            for text in qr.read_qr_texts(img):
                fields = aadhaar.parse_qr_text(text)
                if fields:
                    out = aadhaar.result_from_qr(fields)
                    out.update(document_type="aadhaar", supported=True)
                    return out
        except Exception as e:  # a bad QR must never stop the OCR fallback. Log the type only: no personal data.
            log.warning("QR step failed, falling back to OCR (%s)", type(e).__name__)

    # 2) Read the printed text, work out which ID it is, and use that ID's reader.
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
