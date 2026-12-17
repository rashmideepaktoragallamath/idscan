"""Find and decode QR codes in an image."""
import cv2
import numpy as np
import zxingcpp


def read_qr_texts(img_bgr: np.ndarray) -> list[str]:
    """Return the text of every QR code found. Tries a few image variants."""
    gray = cv2.cvtColor(img_bgr, cv2.COLOR_BGR2GRAY)
    variants = [img_bgr, gray]
    # Sharpened / contrast-boosted copy helps with phone photos of cards.
    clahe = cv2.createCLAHE(clipLimit=2.0, tileGridSize=(8, 8)).apply(gray)
    variants.append(clahe)

    seen: list[str] = []
    for v in variants:
        for r in zxingcpp.read_barcodes(v, formats=zxingcpp.BarcodeFormat.QRCode):
            if r.text and r.text not in seen:
                seen.append(r.text)
        if seen:
            break
    return seen


def read_qr_raw_bytes(img_bgr: np.ndarray) -> bytes | None:
    """Return raw binary bytes from the first QR code found (for Secure QR)."""
    gray = cv2.cvtColor(img_bgr, cv2.COLOR_BGR2GRAY)
    variants = [img_bgr, gray]
    clahe = cv2.createCLAHE(clipLimit=2.0, tileGridSize=(8, 8)).apply(gray)
    variants.append(clahe)

    for v in variants:
        for r in zxingcpp.read_barcodes(v, formats=zxingcpp.BarcodeFormat.QRCode):
            if r.raw_bytes:
                return r.raw_bytes
    return None