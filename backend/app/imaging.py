"""Turn an uploaded file (photo or PDF) into images. Everything stays in memory."""
import cv2
import numpy as np
import pymupdf

from . import config


class ScanError(Exception):
    """A problem the user can fix (bad file, wrong password...)."""

    def __init__(self, message: str, code: str = "bad_file"):
        super().__init__(message)
        self.message = message
        self.code = code


def _shrink(img: np.ndarray, max_side: int) -> np.ndarray:
    h, w = img.shape[:2]
    longest = max(h, w)
    if longest <= max_side:
        return img
    scale = max_side / longest
    return cv2.resize(img, (int(w * scale), int(h * scale)), interpolation=cv2.INTER_AREA)


def load_images(data: bytes, password: str | None = None) -> list[np.ndarray]:
    """Decode an image or PDF into a list of BGR images (one per page)."""
    if data[:5] == b"%PDF-":
        return _load_pdf(data, password)

    arr = np.frombuffer(data, dtype=np.uint8)
    # IMREAD_COLOR also applies the photo's EXIF rotation.
    img = cv2.imdecode(arr, cv2.IMREAD_COLOR)
    if img is None:
        raise ScanError("This file is not a readable image or PDF.", "unreadable")
    return [_shrink(img, config.QR_MAX_SIDE)]


def _load_pdf(data: bytes, password: str | None) -> list[np.ndarray]:
    try:
        doc = pymupdf.open(stream=data, filetype="pdf")
    except Exception:
        raise ScanError("This PDF could not be opened.", "unreadable")

    if doc.needs_pass:
        if not password:
            raise ScanError("This PDF is password protected.", "password_required")
        if not doc.authenticate(password):
            raise ScanError("The PDF password is wrong.", "password_wrong")

    images = []
    for page in list(doc)[: config.MAX_PDF_PAGES]:
        # zoom 3 ≈ 216 dpi: enough to read the small QR on e-Aadhaar.
        pix = page.get_pixmap(matrix=pymupdf.Matrix(3, 3), colorspace=pymupdf.csRGB, alpha=False)
        rgb = np.frombuffer(pix.samples, dtype=np.uint8).reshape(pix.height, pix.width, 3)
        images.append(_shrink(cv2.cvtColor(rgb, cv2.COLOR_RGB2BGR), config.QR_MAX_SIDE))
    if not images:
        raise ScanError("This PDF has no pages.", "unreadable")
    return images


def for_ocr(img: np.ndarray) -> np.ndarray:
    """Smaller copy for the OCR engine (faster, less memory)."""
    return _shrink(img, config.OCR_MAX_SIDE)
