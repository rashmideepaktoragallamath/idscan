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


def upscale_and_sharpen(img: np.ndarray, min_side: int | None = None) -> tuple[np.ndarray, bool]:
    """Enlarge small/low-res card images with cubic interpolation and gentle unsharp masking.

    Returns (processed_image, True) if upscaled, else (original_image, False).
    """
    target = config.OCR_MIN_SIDE if min_side is None else min_side
    h, w = img.shape[:2]
    longest = max(h, w)
    if target <= 0 or longest <= 0 or longest >= target:
        return img, False
    scale = min(3.0, float(target) / float(longest))
    if scale <= 1.05:
        return img, False
    up = cv2.resize(img, (max(1, int(round(w * scale))), max(1, int(round(h * scale)))), interpolation=cv2.INTER_CUBIC)
    blur = cv2.GaussianBlur(up, (0, 0), 1.0)
    sharp = cv2.addWeighted(up, 1.35, blur, -0.35, 0)
    return sharp, True


def prepare_for_ocr(img: np.ndarray) -> tuple[np.ndarray, bool]:
    """Shrink huge images or upscale & sharpen small ones for OCR. Returns (img, upscaled)."""
    h, w = img.shape[:2]
    if max(h, w) > config.OCR_MAX_SIDE:
        return _shrink(img, config.OCR_MAX_SIDE), False
    if config.OCR_ENABLE_UPSCALE:
        return upscale_and_sharpen(img)
    return img, False


def for_ocr(img: np.ndarray) -> np.ndarray:
    """Sized copy for the OCR engine (shrunk if huge, upscaled & sharpened if small)."""
    return prepare_for_ocr(img)[0]


def for_orientation_probe(img: np.ndarray) -> np.ndarray:
    """Tiny copy used only to detect 90/180/270 degree rotation quickly."""
    return _shrink(img, config.OCR_ORIENT_SIDE)


def rotate_90(img: np.ndarray, deg: int) -> np.ndarray:
    """Rotate clockwise by 0, 90, 180 or 270 degrees."""
    deg = deg % 360
    if deg == 90:
        return cv2.rotate(img, cv2.ROTATE_90_CLOCKWISE)
    if deg == 180:
        return cv2.rotate(img, cv2.ROTATE_180)
    if deg == 270:
        return cv2.rotate(img, cv2.ROTATE_90_COUNTERCLOCKWISE)
    return img


def rotate_fine(img: np.ndarray, angle_deg: float) -> np.ndarray:
    """Rotate counter-clockwise by `angle_deg` to level skewed text, preserving the full frame."""
    if abs(angle_deg) < 0.1:
        return img
    h, w = img.shape[:2]
    center = (w / 2.0, h / 2.0)
    mat = cv2.getRotationMatrix2D(center, angle_deg, 1.0)
    cos = abs(mat[0, 0])
    sin = abs(mat[0, 1])
    new_w = int(h * sin + w * cos)
    new_h = int(h * cos + w * sin)
    mat[0, 2] += (new_w / 2.0) - center[0]
    mat[1, 2] += (new_h / 2.0) - center[1]
    return cv2.warpAffine(
        img,
        mat,
        (new_w, new_h),
        flags=cv2.INTER_LINEAR,
        borderMode=cv2.BORDER_REPLICATE,
    )


def _order_quad(pts: np.ndarray) -> np.ndarray:
    """Order 4 points as top-left, top-right, bottom-right, bottom-left."""
    rect = np.zeros((4, 2), dtype=np.float32)
    s = pts.sum(axis=1)
    diff = np.diff(pts, axis=1).reshape(-1)
    rect[0] = pts[np.argmin(s)]
    rect[2] = pts[np.argmax(s)]
    rect[1] = pts[np.argmin(diff)]
    rect[3] = pts[np.argmax(diff)]
    return rect


def _corners_look_rectangular(quad: np.ndarray) -> bool:
    """Reject wild skew/triangles: all interior angles must be between 60 and 120 degrees."""
    for i in range(4):
        p0 = quad[i]
        v1 = quad[(i - 1) % 4] - p0
        v2 = quad[(i + 1) % 4] - p0
        denom = float(np.linalg.norm(v1) * np.linalg.norm(v2))
        if denom < 1e-6:
            return False
        cos_a = float(np.clip(np.dot(v1, v2) / denom, -1.0, 1.0))
        angle = float(np.degrees(np.arccos(cos_a)))
        if not (60.0 <= angle <= 120.0):
            return False
    return True


def find_and_warp_card(img_bgr: np.ndarray) -> tuple[np.ndarray, bool]:
    """Isolate an ID card from a cluttered background and flatten its perspective.

    Returns (warped_image, True) only when a clear card-shaped quadrilateral is found;
    otherwise returns (original_image, False) so tightly cropped photos are never clipped.
    """
    h, w = img_bgr.shape[:2]
    frame_area = float(h * w)
    if frame_area < 200 * 200:
        return img_bgr, False

    scale = 1.0
    work = img_bgr
    if max(h, w) > 800:
        scale = 800.0 / max(h, w)
        work = cv2.resize(img_bgr, (int(w * scale), int(h * scale)), interpolation=cv2.INTER_AREA)

    gray = cv2.cvtColor(work, cv2.COLOR_BGR2GRAY)
    blur = cv2.GaussianBlur(gray, (5, 5), 0)
    work_area = float(work.shape[0] * work.shape[1])
    kernel = cv2.getStructuringElement(cv2.MORPH_RECT, (5, 5))

    best_quad: np.ndarray | None = None
    best_area = 0.0

    for low, high in ((50, 150), (30, 100)):
        edges = cv2.Canny(blur, low, high)
        edges = cv2.morphologyEx(edges, cv2.MORPH_CLOSE, kernel, iterations=2)
        contours, _ = cv2.findContours(edges, cv2.RETR_EXTERNAL, cv2.CHAIN_APPROX_SIMPLE)
        for cnt in sorted(contours, key=cv2.contourArea, reverse=True)[:10]:
            area = float(cv2.contourArea(cnt))
            frac = area / work_area
            if not (0.12 <= frac <= 0.92):
                continue
            peri = cv2.arcLength(cnt, True)
            approx = cv2.approxPolyDP(cnt, 0.025 * peri, True)
            if len(approx) != 4 or not cv2.isContourConvex(approx):
                continue
            quad = _order_quad(approx.reshape(4, 2).astype(np.float32))
            if not _corners_look_rectangular(quad):
                continue
            top_w = float(np.linalg.norm(quad[1] - quad[0]))
            bot_w = float(np.linalg.norm(quad[2] - quad[3]))
            left_h = float(np.linalg.norm(quad[3] - quad[0]))
            right_h = float(np.linalg.norm(quad[2] - quad[1]))
            est_w = max(top_w, bot_w)
            est_h = max(left_h, right_h)
            if min(est_w, est_h) < 60:
                continue
            ratio = max(est_w, est_h) / min(est_w, est_h)
            # CR80 ID cards are ~1.586:1; allow generous tolerance for slight tilt.
            if not (1.25 <= ratio <= 2.05):
                continue
            if area > best_area:
                best_area = area
                best_quad = quad
        if best_quad is not None:
            break

    if best_quad is None:
        return img_bgr, False

    src = best_quad / scale
    # Expand outward slightly (~2% per side) so text close to the card border is never clipped.
    center = src.mean(axis=0, keepdims=True)
    src = center + (src - center) * 1.04
    src[:, 0] = np.clip(src[:, 0], 0, w - 1)
    src[:, 1] = np.clip(src[:, 1], 0, h - 1)

    dst_w = int(max(np.linalg.norm(src[1] - src[0]), np.linalg.norm(src[2] - src[3])))
    dst_h = int(max(np.linalg.norm(src[3] - src[0]), np.linalg.norm(src[2] - src[1])))
    if dst_w < 200 or dst_h < 200:
        return img_bgr, False

    dst = np.array([[0, 0], [dst_w - 1, 0], [dst_w - 1, dst_h - 1], [0, dst_h - 1]], dtype=np.float32)
    mat = cv2.getPerspectiveTransform(src, dst)
    warped = cv2.warpPerspective(img_bgr, mat, (dst_w, dst_h), flags=cv2.INTER_CUBIC, borderMode=cv2.BORDER_REPLICATE)
    return warped, True


def enhance_for_retry(img_bgr: np.ndarray) -> np.ndarray:
    """Gentle shadow/contrast cleanup (LAB CLAHE + light sharpen) for difficult photos."""
    lab = cv2.cvtColor(img_bgr, cv2.COLOR_BGR2LAB)
    l_ch, a_ch, b_ch = cv2.split(lab)
    clahe = cv2.createCLAHE(clipLimit=2.0, tileGridSize=(8, 8))
    l_eq = clahe.apply(l_ch)
    merged = cv2.cvtColor(cv2.merge((l_eq, a_ch, b_ch)), cv2.COLOR_LAB2BGR)
    blur = cv2.GaussianBlur(merged, (0, 0), 1.5)
    return cv2.addWeighted(merged, 1.35, blur, -0.35, 0)


def assess_quality(img_bgr: np.ndarray) -> list[str]:
    """Quick (<10 ms) check for obvious photo problems that lower OCR accuracy."""
    warnings: list[str] = []
    h, w = img_bgr.shape[:2]
    if max(h, w) < 450:
        warnings.append("Image resolution is very low. Move closer or upload a sharper photo for better accuracy.")

    probe = _shrink(img_bgr, 640)
    gray = cv2.cvtColor(probe, cv2.COLOR_BGR2GRAY)
    blur_score = float(cv2.Laplacian(gray, cv2.CV_64F).var())
    if blur_score < 40.0:
        warnings.append("The photo looks blurry. Try holding the camera steady in better light.")

    median_lum = float(np.median(gray))
    # Skip glare check on mostly-white digital PDFs/screenshots.
    if median_lum < 225.0:
        clipped_frac = float(np.mean(gray >= 250))
        if clipped_frac > 0.14:
            warnings.append("Bright glare detected on the image. Retake without flash if any details are missing.")
    return warnings


def crop_roi(
    orig_bgr: np.ndarray,
    box: tuple[float, float, float, float],
    ocr_shape: tuple[int, int],
    pad_ratio: float = 0.22,
    min_height: int = 56,
) -> np.ndarray | None:
    """Map a text box from the shrunk OCR image back to full resolution, pad, and upscale if small."""
    oh, ow = orig_bgr.shape[:2]
    sh, sw = ocr_shape[:2]
    if sh <= 0 or sw <= 0:
        return None
    sx = ow / float(sw)
    sy = oh / float(sh)
    x1, y1, x2, y2 = box
    bw = max(1.0, (x2 - x1) * sx)
    bh = max(1.0, (y2 - y1) * sy)
    pad_x = max(8.0, bw * 0.08)
    pad_y = max(6.0, bh * pad_ratio)
    cx1 = max(0, int(x1 * sx - pad_x))
    cy1 = max(0, int(y1 * sy - pad_y))
    cx2 = min(ow, int(x2 * sx + pad_x))
    cy2 = min(oh, int(y2 * sy + pad_y))
    if cx2 - cx1 < 12 or cy2 - cy1 < 8:
        return None
    crop = orig_bgr[cy1:cy2, cx1:cx2]
    if crop.shape[0] < min_height:
        scale = min(3.0, float(min_height) / float(crop.shape[0]))
        crop = cv2.resize(crop, None, fx=scale, fy=scale, interpolation=cv2.INTER_CUBIC)
    return crop
