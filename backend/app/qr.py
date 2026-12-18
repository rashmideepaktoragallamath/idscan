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
    # Small or blurry QR (screenshots, far-away photos): enlarge, sharpen and binarise.
    h, w = gray.shape[:2]
    for scale in (2, 3):
        if max(h, w) * scale <= 6000:
            big = cv2.resize(gray, None, fx=scale, fy=scale, interpolation=cv2.INTER_CUBIC)
            blur = cv2.GaussianBlur(big, (0, 0), 3)
            sharp = cv2.addWeighted(big, 1.8, blur, -0.8, 0)
            variants.append(sharp)
            variants.append(cv2.threshold(sharp, 0, 255, cv2.THRESH_BINARY + cv2.THRESH_OTSU)[1])

    seen: list[str] = []
    for v in variants:
        for r in zxingcpp.read_barcodes(v, formats=zxingcpp.BarcodeFormat.QRCode):
            if r.text and r.text not in seen:
                seen.append(r.text)
        if seen:
            break
    return seen
