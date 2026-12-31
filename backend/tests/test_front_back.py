import cv2
import numpy as np
from fastapi.testclient import TestClient

from app import main, ocr, scan


def _blank_png() -> bytes:
    return cv2.imencode(".png", np.full((240, 380, 3), 255, np.uint8))[1].tobytes()


def test_merge_aadhaar_front_and_back_combines_fields_and_drops_stale_warnings():
    front = {
        "document_type": "aadhaar",
        "supported": True,
        "source": "ocr",
        "fields": {
            "name": "Rahul Sharma",
            "dob": "15/08/1995",
            "gender": "Male",
            "aadhaar_number": "XXXX XXXX 1950",
            "address": "",
            "pincode": "",
            "vid": "",
        },
        "checks": {"aadhaar_checksum": "valid", "signature_verified": False},
        "field_confidence": {"name": 0.96, "dob": 0.95, "aadhaar_number": 0.98},
        "meta": {"card_cropped": True, "rotated_deg": 0, "deskew_deg": 0.0, "enhanced_retry": False, "roi_reread": False, "quality_warnings": []},
        "warnings": [],
    }
    back = {
        "document_type": "aadhaar",
        "supported": True,
        "source": "ocr",
        "fields": {
            "name": "",
            "dob": "",
            "gender": "",
            "aadhaar_number": "XXXX XXXX 1950",
            "address": "C/O: Mohan Sharma, Indiranagar, Bengaluru, Karnataka - 560038",
            "pincode": "560038",
            "vid": "XXXX XXXX XXXX 5910",
        },
        "checks": {"aadhaar_checksum": "valid", "signature_verified": False},
        "field_confidence": {"address": 0.92, "pincode": 0.94, "aadhaar_number": 0.90},
        "meta": {"card_cropped": False, "rotated_deg": 180, "deskew_deg": 0.0, "enhanced_retry": False, "roi_reread": False, "quality_warnings": []},
        "warnings": ["Name could not be located reliably. Please check it.", "Date of birth was not found."],
    }

    merged = scan.merge_results(front, back)
    assert merged["document_type"] == "aadhaar"
    assert merged["fields"]["name"] == "Rahul Sharma"
    assert merged["fields"]["dob"] == "15/08/1995"
    assert merged["fields"]["gender"] == "Male"
    assert merged["fields"]["aadhaar_number"] == "XXXX XXXX 1950"
    assert merged["fields"]["address"].endswith("560038")
    assert merged["fields"]["pincode"] == "560038"
    assert merged["fields"]["vid"].endswith("5910")
    assert merged["meta"]["sides"] == 2
    assert merged["meta"]["card_cropped"] is True
    assert merged["meta"]["rotated_deg"] == 180
    assert merged["warnings"] == []


def test_api_accepts_front_and_back_files_together(monkeypatch):
    monkeypatch.setattr(ocr, "warm_up", lambda: None)
    monkeypatch.setattr(scan, "_try_qr", lambda imgs: None)

    def fake_scan_images(images):
        # First call = front, second call = back.
        if fake_scan_images.calls == 0:
            fake_scan_images.calls += 1
            return {
                "document_type": "aadhaar",
                "supported": True,
                "source": "ocr",
                "fields": {"name": "Asha Rao", "dob": "02/03/1992", "gender": "Female", "aadhaar_number": "XXXX XXXX 1950", "address": "", "pincode": ""},
                "checks": {"aadhaar_checksum": "valid"},
                "field_confidence": {"name": 0.95},
                "meta": {"card_cropped": False, "rotated_deg": 0, "deskew_deg": 0.0, "enhanced_retry": False, "roi_reread": False, "quality_warnings": []},
                "warnings": [],
            }
        return {
            "document_type": "aadhaar",
            "supported": True,
            "source": "ocr",
            "fields": {"name": "", "dob": "", "gender": "", "aadhaar_number": "XXXX XXXX 1950", "address": "12 Main Road, Bengaluru - 560038", "pincode": "560038"},
            "checks": {"aadhaar_checksum": "valid"},
            "field_confidence": {"address": 0.93},
            "meta": {"card_cropped": False, "rotated_deg": 0, "deskew_deg": 0.0, "enhanced_retry": False, "roi_reread": False, "quality_warnings": []},
            "warnings": ["Name could not be located reliably. Please check it."],
        }

    fake_scan_images.calls = 0
    monkeypatch.setattr(scan, "scan_images", fake_scan_images)

    png = _blank_png()
    with TestClient(main.app) as client:
        r = client.post(
            "/api/scan",
            files={
                "file": ("front.png", png, "image/png"),
                "back_file": ("back.png", png, "image/png"),
            },
        )
    assert r.status_code == 200
    body = r.json()
    assert body["document_type"] == "aadhaar"
    assert body["fields"]["name"] == "Asha Rao"
    assert body["fields"]["address"] == "12 Main Road, Bengaluru - 560038"
    assert body["fields"]["pincode"] == "560038"
    assert body["meta"]["sides"] == 2
    assert body["warnings"] == []
