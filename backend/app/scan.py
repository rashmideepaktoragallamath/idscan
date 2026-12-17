"""The scan pipeline: image(s) in, structured result out. Nothing is stored."""
import logging

import numpy as np

from . import detect, imaging, ocr, qr
from .documents import aadhaar, licence, pan

logger = logging.getLogger("idscan.scan")

_READERS = {
    "aadhaar": aadhaar.parse_text,
    "pan": pan.parse_text,
    "driving_licence": licence.parse_text,
}


def scan_images(images: list[np.ndarray]) -> dict:
  
        # 1) Aadhaar QR first. Try text QR, then Secure QR binary.
    for img in images:
        # Try standard text/XML QR first
        for text in qr.read_qr_texts(img):
            try:
                fields = aadhaar.parse_qr_text(text)
                if fields:
                    out = aadhaar.result_from_qr(fields)
                    out.update(document_type="aadhaar", supported=True)
                    return out
            except Exception as e:
                logger.warning("Text QR parse failed: %s", type(e).__name__)

        # Try Secure QR v2/v3 (binary format)
        try:
            raw = qr.read_qr_raw_bytes(img)
            if raw:
                secure_fields = aadhaar.parse_secure_qr(raw)
                if secure_fields:
                    out = aadhaar.result_from_qr(secure_fields)
                    out.update(document_type="aadhaar", supported=True)
                    return out
        except Exception as e:
            logger.warning("Secure QR failed: %s", type(e).__name__)

    # 2) Read the printed text, work out which ID it is, and use that ID's reader.
    lines: list[str] = []
    for img in images:
        lines += ocr.read_lines(imaging.for_ocr(img))
    text = "\n".join(lines)
    print("FIRST 150 CHARS OF OCR TEXT:", text[:150]) 

    doc_type = detect.detect(text, lines)
    reader = _READERS.get(doc_type)
    if reader:
        try:
            out = reader(lines)
        except Exception as e:
            logger.warning("Reader for %s failed: %s", doc_type, type(e).__name__)
            return {
                "document_type": doc_type,
                "supported": False,
                "source": "ocr",
                "fields": {},
                "checks": {},
                "warnings": [
                    "I read the text on this document but could not turn it into "
                    "fields yet. The reader for this card type still needs tuning."
                ],
            }
        out.update(document_type=doc_type, supported=True)
        return out

    return {
        "document_type": "unknown",
        "supported": False,
        "source": "ocr",
        "fields": {},
        "checks": {},
        "warnings": ["Could not recognise this document. Try a clearer, well-lit photo of the whole card."],
    }