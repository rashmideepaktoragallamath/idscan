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
    assert out["checks"]["underage_at_issue"] is True
    assert any("under 18" in w for w in out["warnings"])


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


# ------------------------------------------- layouts seen on real sample cards
PAN_BILINGUAL = [
    "आयकर विभाग", "भारत सरकार", "INCOME TAX DEPARTMENT", "GOVT. OF INDIA", "स्थायी लेखा संख्या कार्ड",
    "Permanent Account Number Card", "ABCDE1234F", "नाम / Name", "राहुल कुमार", "RAHUL KUMAR",
    "पिता का नाम / Father's Name", "सुरेश कुमार", "SURESH KUMAR", "जन्म की तारीख / Date of Birth", "15/08/1994",
]


def test_pan_hindi_and_english_lines():
    f = pan.parse_text(PAN_BILINGUAL)["fields"]
    assert f["name"] == "RAHUL KUMAR"          # not the father's name
    assert f["father_name"] == "SURESH KUMAR"
    assert f["dob"] == "15/08/1994"
    assert f["pan_number"] == "ABCDE1234F"


def test_pan_hindi_and_english_on_one_line():
    lines = ["INCOME TAX DEPARTMENT", "ABCPK1234F", "नाम / Name", "राहुल कुमार RAHUL KUMAR",
             "पिता का नाम / Father's Name", "सुरेश कुमार SURESH KUMAR", "15/08/1994"]
    f = pan.parse_text(lines)["fields"]
    assert (f["name"], f["father_name"]) == ("RAHUL KUMAR", "SURESH KUMAR")


def test_pan_missing_english_name_is_not_replaced_by_fathers_name():
    lines = ["INCOME TAX DEPARTMENT", "ABCPK1234F", "नाम / Name", "राहुल कुमार",
             "पिता का नाम / Father's Name", "सुरेश कुमार", "SURESH KUMAR", "15/08/1994"]
    out = pan.parse_text(lines)
    assert out["fields"]["name"] == ""
    assert out["fields"]["father_name"] == "SURESH KUMAR"
    assert any("Name" in w for w in out["warnings"])


DL_DELHI = [
    "THE UNION OF INDIA", "GOVT. OF NCT OF DELHI MOTOR DRIVING LICENCE", "DL No: DL01 20200876572",
    "DOI: 14-07-2020", "Valid Till: 13-07-2040 (NT)", "DLR 14-07-2020", "FORM 7 RULE 16 (2)",
    "AUTHORISATION TO DRIVE FOLLOWING CLASS", "OF VEHICLES THROUGHOUT INDIA", "COV", "DOI",
    "LMV 14-07-2020", "MCWG 14-07-2020", "DOB: 24-11-1988 BG: B+VE", "Name MALHOTRA VIKRAMADITYA",
    "S/DW of: KRISHAN GOPAL MALHOTRA", "Add: B-4/112, SAFDARJUNG ENCLAVE,", "NEW DELHI, DELHI", "PIN: 110029",
]


def test_licence_delhi_layout():
    out = licence.parse_text(DL_DELHI)
    f = out["fields"]
    assert f["licence_number"] == "DL01 20200876572"
    assert f["name"] == "MALHOTRA VIKRAMADITYA"
    assert f["relative_name"] == "KRISHAN GOPAL MALHOTRA"
    assert f["dob"] == "24/11/1988" and f["blood_group"] == "B+"
    assert f["issue_date"] == "14/07/2020" and f["valid_till_non_transport"] == "13/07/2040"
    assert "SAFDARJUNG" in f["address"] and "DELHI" in f["address"] and f["pincode"] == "110029"
    assert f["vehicle_classes"] == "LMV, MCWG"
    assert out["checks"]["licence_number_format"] == "valid"


# --------------------------------------------- weak Aadhaar clues must not misdetect others
def test_weak_aadhaar_clues_when_header_is_missing():
    lines = ["Rahul Kumar", "DOB: 15/08/1994", "MALE", "2222 3333 4444"]
    assert _detect(lines) == "aadhaar"
    assert _detect(["Rahul Kumar", "Year of Birth: 1994", "FEMALE", "2222 3333 4444"]) == "aadhaar"


def test_weak_clues_do_not_pull_a_licence_or_pan_to_aadhaar():
    assert _detect(DL_DELHI) == "driving_licence"       # prints DOB
    assert _detect(DL_LINES) == "driving_licence"
    assert _detect(PAN_BILINGUAL) == "pan"
    # a licence whose header was missed, still prints DL No: strong enough on its own
    assert _detect(["DL No: DL01 20200876572", "DOB: 24-11-1988", "Name MALHOTRA V", "BG: B+VE"]) == "driving_licence"


def test_dob_and_gender_without_a_number_are_not_aadhaar():
    assert _detect(["Name Someone", "DOB: 01/01/1990", "Male"]) == "unknown"


def test_pan_warning_names_the_character_and_valid_types():
    out = pan.parse_text(PAN_BILINGUAL)             # the well-known sample number ABCDE1234F has D as 4th letter
    text = " ".join(out["warnings"])
    assert "'D'" in text and "P, C, H, F, A, T, B, L, J or G" in text
    assert out["fields"]["holder_type"] == ""


# ---------------------------------------------------------------- fallbacks never give a 500
def test_broken_qr_step_falls_back_to_ocr(monkeypatch):
    from app import qr
    monkeypatch.setattr(qr, "read_qr_texts", lambda *_: (_ for _ in ()).throw(RuntimeError("boom")))
    body = _post(monkeypatch, PAN_LINES)
    assert body["document_type"] == "pan" and body["fields"]["pan_number"] == "ABCPK1234F"


def test_reader_crash_gives_a_message_not_a_500(monkeypatch):
    monkeypatch.setitem(__import__("app.scan", fromlist=["_READERS"])._READERS, "pan",
                        lambda lines: (_ for _ in ()).throw(KeyError("x")))
    body = _post(monkeypatch, PAN_LINES)
    assert body["document_type"] == "pan" and body["fields"] == {} and body["warnings"]


# ---- fixes from the 18 Dec screenshots ----
def test_pan_name_is_line_nearest_father_label_when_hindi_line_is_garbled():
    lines = [
        "आयकर विभाग INCOME TAX DEPARTMENT", "GOVT. OF INDIA", "Permanent Account Number Card",
        "ABCDE1234F", "नाम / Name", "TRIAR PARHTST RA ROR", "RAHUL KUMAR",
        "पिता का नाम / Father's Name", "SURESH KUMAR", "जन्म की तारीख / Date of Birth", "15/08/1994",
    ]
    from app.documents import pan
    r = pan.parse_text(lines)
    assert r["fields"]["name"] == "RAHUL KUMAR"
    assert r["fields"]["father_name"] == "SURESH KUMAR"


def test_licence_row_glued_by_ocr_is_split_and_junk_ignored():
    from app.documents import licence
    lines = [
        "DL No: MH12 20260012345 DOI: 15-08-2024", "Valid Till: 14-08-2044 (NT)",
        "COV", "MCWG", "LMV",
        "DOB: 15-08-1994 Blood Group: B+",
        "Name : RAHUL KUMAR S/DW of: SURESH KUMAR Address: 42 MODEL COLONY, PUNE,",
        "MAHARASHTRA 411016", "DEMO Rahul Kumar Issuing Authory Signatun",
    ]
    f = licence.parse_text(lines)["fields"]
    assert f["name"] == "RAHUL KUMAR"
    assert f["relative_name"] == "SURESH KUMAR"
    assert f["valid_till_non_transport"] == "14/08/2044"
    assert f["address"] == "42 MODEL COLONY, PUNE, MAHARASHTRA 411016"
    assert f["pincode"] == "411016"


def test_licence_junk_line_never_becomes_the_name():
    from app.documents import licence
    lines = ["DL No: MH12 20260012345", "DEMO Rahul Kumar Issuing Authory Signatun"]
    assert licence.parse_text(lines)["fields"]["name"] == ""


def test_small_text_rows_stay_separate():
    from app.ocr import _group_into_lines
    items = [(100.0, 10.0, "Name : A"), (108.0, 10.0, "S/DW of: B")]
    assert len(_group_into_lines(items, tol=12.0)) == 1
    assert _group_into_lines(items, tol=5.0) == ["Name : A", "S/DW of: B"]
