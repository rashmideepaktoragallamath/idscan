import cv2
import numpy as np
from fastapi.testclient import TestClient

from app import detect, main, ocr
from app.documents import licence, pan


# ----------------------------------------------------------------------- PAN
PAN_LINES = [
    "INCOME TAX DEPARTMENT", "GOVT. OF INDIA", "Permanent Account Number Card", "ABCPK1234F",
    "Name", "RAHUL KUMAR", "Father's Name", "MOHAN KUMAR", "Date of Birth", "15/08/1994", "Signature",
]


def test_pan_by_labels():
    out = pan.parse_text(PAN_LINES)
    f = out["fields"]
    assert f["pan_number"] == "ABCPK1234F"
    assert f["name"] == "RAHUL KUMAR"
    assert f["father_name"] == "MOHAN KUMAR"
    assert f["dob"] == "15/08/1994"
    assert f["holder_type"] == "Individual"
    assert out["checks"]["surname_initial"] == "match"
    assert out["warnings"] == []


def test_pan_labels_on_same_line():
    lines = ["INCOME TAX DEPARTMENT", "ABCPK1234F", "Name: RAHUL KUMAR", "Father's Name: MOHAN KUMAR", "DOB: 15-08-1994"]
    f = pan.parse_text(lines)["fields"]
    assert (f["name"], f["father_name"], f["dob"]) == ("RAHUL KUMAR", "MOHAN KUMAR", "15/08/1994")


def test_pan_without_labels_uses_order():
    lines = ["INCOME TAX DEPARTMENT", "ABCPK1234F", "RAHUL KUMAR", "MOHAN KUMAR", "15/08/1994"]
    f = pan.parse_text(lines)["fields"]
    assert (f["name"], f["father_name"]) == ("RAHUL KUMAR", "MOHAN KUMAR")


def test_pan_ocr_confusions_are_fixed_by_position():
    assert pan.find_pan(["A8CPK1Z34F"]) == "ABCPK1234F"   # 8 in a letter slot, Z in a digit slot
    assert pan.find_pan(["ABCPKI234F"]) == "ABCPK1234F"   # I in a digit slot
    assert pan.find_pan(["hello world"]) == ""


def test_pan_surname_mismatch_warns():
    lines = [l.replace("ABCPK1234F", "ABCPX1234F") for l in PAN_LINES]
    out = pan.parse_text(lines)
    assert out["checks"]["surname_initial"] == "mismatch" and out["warnings"]


def test_pan_company_has_no_name_check():
    out = pan.parse_text(["INCOME TAX DEPARTMENT", "AAACC1234D", "Name", "ACME TRADERS PRIVATE LIMITED"])
    assert out["fields"]["holder_type"] == "Company"
    assert "surname_initial" not in out["checks"]


# ------------------------------------------------------------- driving licence
DL_LINES = [
    "Union of India", "Driving Licence", "DL No: KA01 20110012345",
    "Name: RAHUL KUMAR", "S/D/W of: MOHAN KUMAR", "DOB: 15/08/1994", "Blood Group: B+",
    "Address: 12 MAIN ROAD", "INDIRANAGAR BENGALURU 560038",
    "Date of Issue: 10/03/2011", "Valid Till (NT): 09/03/2031", "Valid Till (TR): 09/03/2014",
    "COV: MCWG LMV",
]


def test_licence_by_labels():
    out = licence.parse_text(DL_LINES)
    f = out["fields"]
    assert f["licence_number"] == "KA01 20110012345"
    assert f["name"] == "RAHUL KUMAR"
    assert f["relative_name"] == "MOHAN KUMAR"
    assert f["dob"] == "15/08/1994"
    assert f["blood_group"] == "B+"
    assert f["issue_date"] == "10/03/2011"
    assert f["valid_till_non_transport"] == "09/03/2031"
    assert f["valid_till_transport"] == "09/03/2014"
    assert f["vehicle_classes"] == "MCWG, LMV"
    assert f["pincode"] == "560038"
    assert "BENGALURU" in f["address"] and "MAIN ROAD" in f["address"]
    assert out["checks"]["licence_number_format"] == "valid"
    assert out["checks"]["expired"] is False
    assert out["warnings"] == []


def test_licence_number_formats():
    for raw in ("DL-0420110149646", "DL04 20110149646", "dl 04-2011-0149646"):
        number, ok = licence.find_dl_number(raw)
        assert number == "DL04 20110149646" and ok


def test_licence_unknown_state_warns():
    out = licence.parse_text(["Driving Licence", "DL No: ZZ01 20110012345", "Name: A B C"])
    assert out["checks"]["licence_number_format"] == "invalid" and out["warnings"]


def test_licence_expired_warns():
    lines = [l.replace("09/03/2031", "09/03/2015") for l in DL_LINES]
    out = licence.parse_text(lines)
    assert out["checks"]["expired"] is True
    assert any("passed" in w for w in out["warnings"])


def test_licence_different_label_style():
    lines = ["DRIVING LICENCE", "Licence No. MH12 20150001234", "Name", "PRIYA NAIR", "Son/Daughter/Wife of",
             "SURESH NAIR", "Date of Birth", "02/03/1998", "Validity (NT) 01/01/2035"]
    f = licence.parse_text(lines)["fields"]
    assert f["licence_number"] == "MH12 20150001234"
    assert f["name"] == "PRIYA NAIR" and f["relative_name"] == "SURESH NAIR"
    assert f["dob"] == "02/03/1998" and f["valid_till_non_transport"] == "01/01/2035"


# ------------------------------------------------------------------ detection
def _detect(lines):
    return detect.detect("\n".join(lines), lines)


def test_detects_each_document():
    assert _detect(PAN_LINES) == "pan"
    assert _detect(DL_LINES) == "driving_licence"
    assert _detect(["Government of India", "Rahul Sharma", "DOB: 15/08/1995", "MALE", "2345 6789 0123", "Aadhaar"]) == "aadhaar"
    assert _detect(["Hello", "world"]) == "unknown"


# ------------------------------------------------------------------ end to end
def _blank():
    return cv2.imencode(".png", np.full((200, 300, 3), 255, np.uint8))[1].tobytes()


def _post(monkeypatch, lines):
    monkeypatch.setattr(ocr, "warm_up", lambda: None)
    monkeypatch.setattr(ocr, "read_lines", lambda *_: lines)
    with TestClient(main.app) as client:
        return client.post("/api/scan", files={"file": ("x.png", _blank(), "image/png")}).json()


def test_api_routes_pan(monkeypatch):
    body = _post(monkeypatch, PAN_LINES)
    assert body["document_type"] == "pan" and body["supported"] is True
    assert body["fields"]["pan_number"] == "ABCPK1234F"


def test_api_routes_licence(monkeypatch):
    body = _post(monkeypatch, DL_LINES)
    assert body["document_type"] == "driving_licence" and body["supported"] is True
    assert body["fields"]["licence_number"] == "KA01 20110012345"
