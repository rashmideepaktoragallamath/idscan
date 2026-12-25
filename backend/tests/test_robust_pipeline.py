import cv2
import numpy as np

from app import config, imaging, ocr, scan
from app.documents import aadhaar, licence, pan


# ------------------------------------------------------------ imaging helpers
def test_card_crop_isolates_card_on_dark_background():
    # Cluttered dark canvas with a crisp ID-card-shaped white rectangle inside.
    canvas = np.full((800, 1200, 3), 35, dtype=np.uint8)
    # Add some background clutter outside the card.
    cv2.circle(canvas, (100, 120), 40, (90, 90, 90), -1)
    cv2.rectangle(canvas, (1030, 50), (1160, 170), (80, 60, 50), -1)
    src = np.array([[260, 210], [880, 190], [900, 580], [240, 600]], dtype=np.int32)
    cv2.fillConvexPoly(canvas, src, (245, 245, 245))
    cv2.putText(canvas, "INCOME TAX DEPARTMENT", (300, 300), cv2.FONT_HERSHEY_SIMPLEX, 1.0, (0, 0, 0), 2)

    warped, cropped = imaging.find_and_warp_card(canvas)
    assert cropped is True
    assert warped.shape[1] > warped.shape[0]
    assert warped.shape[1] < canvas.shape[1]


def test_card_crop_leaves_tightly_cropped_image_alone():
    tight = np.full((400, 640, 3), 255, dtype=np.uint8)
    cv2.putText(tight, "TEST", (50, 200), cv2.FONT_HERSHEY_SIMPLEX, 2.0, (0, 0, 0), 3)
    out, cropped = imaging.find_and_warp_card(tight)
    assert cropped is False
    assert out.shape == tight.shape


def test_quality_warnings_detect_blur_and_low_res():
    tiny = np.full((200, 300, 3), 200, dtype=np.uint8)
    warns = imaging.assess_quality(tiny)
    assert any("resolution" in w.lower() for w in warns)

    sharp = np.full((500, 800, 3), 255, dtype=np.uint8)
    cv2.putText(sharp, "INCOME TAX DEPARTMENT", (40, 250), cv2.FONT_HERSHEY_SIMPLEX, 1.5, (0, 0, 0), 3)
    assert imaging.assess_quality(sharp) == []

    blurry = cv2.GaussianBlur(sharp, (31, 31), 10)
    assert any("blur" in w.lower() for w in imaging.assess_quality(blurry))


def test_crop_roi_maps_and_upscales_small_box():
    orig = np.full((2000, 3000, 3), 255, dtype=np.uint8)
    crop = imaging.crop_roi(orig, (100, 100, 300, 120), ocr_shape=(800, 1200))
    assert crop is not None
    assert crop.shape[0] >= 56


# ------------------------------------------------------------ OCR geometry
def test_estimate_skew_angle_from_wide_boxes():
    items = [
        ocr.OcrItem("INCOME TAX", 0.95, (10, 10, 200, 35), 7.0, 25.0),
        ocr.OcrItem("ABCPK1234F", 0.97, (10, 50, 190, 75), 6.5, 25.0),
        ocr.OcrItem("RAHUL KUMAR", 0.96, (10, 90, 210, 115), 7.2, 25.0),
    ]
    ang = ocr.estimate_skew_angle(items)
    assert 6.5 <= ang <= 7.2

    # Level boxes return 0.0
    flat = [ocr.OcrItem(it.text, it.conf, it.box, 0.4, it.height) for it in items]
    assert ocr.estimate_skew_angle(flat) == 0.0


def test_group_items_with_meta_keeps_conf_and_union_box():
    items = [
        ocr.OcrItem("DOB:", 0.9, (10, 100, 60, 120), 0.0, 20.0),
        ocr.OcrItem("15/08/1994", 0.6, (70, 102, 200, 122), 0.0, 20.0),
    ]
    rows = ocr.group_items_with_meta(items, tol=10.0)
    assert len(rows) == 1
    text, conf, box = rows[0]
    assert text == "DOB: 15/08/1994"
    assert 0.6 <= conf <= 0.9
    assert box == (10, 100, 200, 122)


# ------------------------------------------------------------ partial numbers
def test_aadhaar_partial_number_is_masked_and_warned():
    out = aadhaar.parse_text(["Government of India", "Rahul Sharma", "DOB: 15/08/1995", "MALE", "2345 **** 9012"])
    assert out["fields"]["aadhaar_number"] == "XXXX XXXX 9012"
    assert "2345" not in out["fields"]["aadhaar_number"]
    assert out["checks"]["aadhaar_checksum"] == "partial"
    assert any("partially" in w.lower() for w in out["warnings"])


def test_pan_partial_number_captured():
    out = pan.parse_text(["INCOME TAX DEPARTMENT", "ABCPK12?4F", "Name", "RAHUL KUMAR", "DOB: 15/08/1994"])
    assert out["fields"]["pan_number"] == "ABCPK12?4F"
    assert out["checks"]["pan_format"] == "partial"
    assert any("partially" in w.lower() for w in out["warnings"])


def test_licence_partial_number_captured():
    out = licence.parse_text(["Driving Licence", "DL No: KA01 2011??34", "Name: RAHUL KUMAR"])
    assert out["fields"]["licence_number"] == "KA01 2011??34"
    assert out["checks"]["licence_number_format"] == "partial"
    assert any("partially" in w.lower() for w in out["warnings"])


# ---------------------------------------------------- smart scan orchestration
def test_scan_rotates_sideways_card_and_reports_meta(monkeypatch):
    # Create a distinctive image whose orientation we track by shape (portrait vs landscape).
    raw = np.full((800, 500, 3), 255, dtype=np.uint8)
    monkeypatch.setattr(config, "OCR_ENABLE_CARD_CROP", False)
    monkeypatch.setattr(config, "OCR_ENABLE_DESKEW", False)
    monkeypatch.setattr(config, "OCR_ENABLE_ROI_REREAD", False)
    monkeypatch.setattr(scan.qr, "read_qr_texts", lambda *_: [])

    def fake_read_items(img, min_conf=0.4):
        h, w = img.shape[:2]
        if w > h:  # rotated 90 or 270 -> readable landscape PAN
            return [
                ocr.OcrItem("INCOME TAX DEPARTMENT", 0.96, (10, 10, 300, 40), 0.0, 30.0),
                ocr.OcrItem("ABCPK1234F", 0.95, (10, 60, 200, 90), 0.0, 30.0),
                ocr.OcrItem("Name", 0.95, (10, 100, 80, 125), 0.0, 25.0),
                ocr.OcrItem("RAHUL KUMAR", 0.72, (10, 130, 220, 155), 0.0, 25.0),
                ocr.OcrItem("DOB: 15/08/1994", 0.94, (10, 170, 220, 195), 0.0, 25.0),
            ]
        return [ocr.OcrItem("xx", 0.42, (10, 10, 30, 30), 0.0, 20.0)]

    monkeypatch.setattr(ocr, "read_items", fake_read_items)
    res = scan.scan_images([raw])
    assert res["document_type"] == "pan"
    assert res["fields"]["pan_number"] == "ABCPK1234F"
    assert res["meta"]["rotated_deg"] in (90, 270)
    assert res["field_confidence"]["name"] == 0.72
    assert any("Low read confidence" in w and "Name" in w for w in res["warnings"])


def test_scan_roi_reread_upgrades_low_confidence_pan(monkeypatch):
    # Large high-res image so ROI re-read triggers.
    raw = np.full((1600, 2400, 3), 255, dtype=np.uint8)
    monkeypatch.setattr(config, "OCR_ENABLE_CARD_CROP", False)
    monkeypatch.setattr(config, "OCR_ENABLE_DESKEW", False)
    monkeypatch.setattr(config, "OCR_ENABLE_ORIENTATION_RETRY", False)
    monkeypatch.setattr(config, "OCR_ENABLE_ROI_REREAD", True)
    monkeypatch.setattr(scan.qr, "read_qr_texts", lambda *_: [])

    def fake_read_items(img, min_conf=0.4):
        return [
            ocr.OcrItem("INCOME TAX DEPARTMENT", 0.97, (10, 10, 350, 45), 0.0, 35.0),
            ocr.OcrItem("ABCPX1234F", 0.62, (10, 60, 220, 95), 0.0, 35.0),
            ocr.OcrItem("Name", 0.95, (10, 110, 80, 135), 0.0, 25.0),
            ocr.OcrItem("RAHUL KUMAR", 0.96, (10, 145, 250, 175), 0.0, 30.0),
            ocr.OcrItem("DOB: 15/08/1994", 0.95, (10, 190, 240, 220), 0.0, 30.0),
        ]

    monkeypatch.setattr(ocr, "read_items", fake_read_items)
    monkeypatch.setattr(ocr, "read_text_crop", lambda crop: ("ABCPK1234F", 0.98))

    res = scan.scan_images([raw])
    assert res["meta"]["roi_reread"] is True
    assert res["fields"]["pan_number"] == "ABCPK1234F"
    assert res["field_confidence"]["pan_number"] == 0.98
