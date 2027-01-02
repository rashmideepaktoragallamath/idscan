import json
from datetime import date

import numpy as np

from app import config, imaging
from app.documents import aadhaar, licence, pan
from scripts import accuracy_check


# ------------------------------------------------------ upscaling small images
def test_upscale_enlarges_small_image_and_leaves_normal_alone():
    small = np.full((300, 480, 3), 240, dtype=np.uint8)
    out, did = imaging.upscale_and_sharpen(small, min_side=900)
    assert did is True
    assert max(out.shape[:2]) == 900

    normal = np.full((640, 1000, 3), 240, dtype=np.uint8)
    out2, did2 = imaging.upscale_and_sharpen(normal, min_side=900)
    assert did2 is False
    assert out2.shape == normal.shape


def test_upscale_caps_at_3x_and_respects_toggle(monkeypatch):
    tiny = np.full((60, 100, 3), 240, dtype=np.uint8)
    out, did = imaging.upscale_and_sharpen(tiny, min_side=900)
    assert did is True
    assert out.shape[:2] == (180, 300)

    monkeypatch.setattr(config, "OCR_ENABLE_UPSCALE", False)
    out2, did2 = imaging.prepare_for_ocr(tiny)
    assert did2 is False
    assert out2.shape == tiny.shape


# ----------------------------------------------------------- cross-field checks
def test_licence_flags_issue_date_before_birth():
    lines = [
        "Driving Licence", "DL No: KA01 20150012345", "Name: PRIYA NAIR",
        "DOB: 02/03/1998", "Date of Issue: 01/01/1995", "Valid Till (NT): 01/03/2035",
    ]
    out = licence.parse_text(lines)
    assert out["checks"]["issue_after_birth"] is False
    assert any("before the date of birth" in w for w in out["warnings"])


def test_licence_flags_age_under_18_at_issue():
    lines = [
        "Driving Licence", "DL No: KA01 20150012345", "Name: PRIYA NAIR",
        "DOB: 02/03/2000", "Date of Issue: 10/03/2016", "Valid Till (NT): 01/03/2036",
    ]
    out = licence.parse_text(lines)
    assert out["checks"]["issue_after_birth"] is True
    assert out["checks"]["age_at_issue"] == 16
    assert out["checks"]["underage_at_issue"] is True
    assert any("under 18" in w for w in out["warnings"])


def test_licence_flags_expiry_before_issue():
    lines = [
        "Driving Licence", "DL No: KA01 20150012345", "Name: PRIYA NAIR",
        "DOB: 02/03/1990", "Date of Issue: 10/03/2020", "Valid Till (NT): 01/03/2019",
    ]
    out = licence.parse_text(lines)
    assert out["checks"]["expiry_after_issue"] is False
    assert any("before the issue date" in w for w in out["warnings"])


def test_pan_flags_holder_type_mismatch():
    # 'P' (Individual) with a Private Limited company name
    out_p = pan.parse_text(["INCOME TAX DEPARTMENT", "AAAPA1234D", "Name", "ACME PRIVATE LIMITED", "15/08/2015"])
    assert out_p["checks"]["holder_type_match"] == "mismatch"
    assert any("holder" in w.lower() or "4th PAN" in w for w in out_p["warnings"])

    # 'C' (Company) with an ordinary person name
    out_c = pan.parse_text(["INCOME TAX DEPARTMENT", "AAACC1234D", "Name", "RAHUL KUMAR", "15/08/1994"])
    assert out_c["checks"]["holder_type_match"] == "mismatch"

    # Consistent company PAN
    out_ok = pan.parse_text(["INCOME TAX DEPARTMENT", "AAACC1234D", "Name", "ACME PRIVATE LIMITED", "15/08/2015"])
    assert out_ok["checks"]["holder_type_match"] == "match"


def test_aadhaar_flags_future_dob():
    next_year = date.today().year + 1
    out = aadhaar.parse_text(["Government of India", "Rahul Sharma", f"DOB: 15/08/{next_year}", "MALE", "2345 6789 0123"])
    assert out["checks"]["dob_plausible"] == "implausible"
    assert any("implausible" in w.lower() for w in out["warnings"])


# ----------------------------------------------------------- accuracy_check CLI
def test_accuracy_check_init_and_exact_match_scoring(tmp_path, capsys):
    (tmp_path / "card1.png").write_bytes(b"fake")
    (tmp_path / "card2.png").write_bytes(b"fake")

    assert accuracy_check.main([str(tmp_path), "--init"]) == 0
    answers_file = tmp_path / "answers.json"
    assert answers_file.is_file()

    answers = {
        "card1.png": {
            "document_type": "pan",
            "fields": {"pan_number": "ABCPK1234F", "name": "RAHUL KUMAR", "dob": "15/08/1994"},
        },
        "card2.png": {
            "document_type": "aadhaar",
            "fields": {"aadhaar_number": "XXXX XXXX 1234", "name": "SECRET NAME"},
        },
    }
    answers_file.write_text(json.dumps(answers), encoding="utf-8")

    def fake_scanner(img_path, back_path=None):
        if img_path.name == "card1.png":
            return {
                "document_type": "pan",
                "source": "ocr",
                "fields": {"pan_number": "ABCPK 1234F", "name": "rahul kumar", "dob": "15-08-1994"},
            }, 0.5
        return {
            "document_type": "aadhaar",
            "source": "ocr",
            "fields": {"aadhaar_number": "XXXX XXXX 1234", "name": "WRONG NAME"},
        }, 0.7

    rc = accuracy_check.main([str(tmp_path)], scanner=fake_scanner)
    assert rc == 0
    out = capsys.readouterr().out
    assert "4/5 (80.0%)" in out
    assert "Document type : 2/2 (100.0%)" in out
    # Privacy: never print true or misread card values by default.
    assert "SECRET NAME" not in out
    assert "WRONG NAME" not in out
