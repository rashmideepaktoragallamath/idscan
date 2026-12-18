import gzip
import io

import cv2
import numpy as np
import qrcode
from fastapi.testclient import TestClient

from app import main, ocr, qr
from app.documents import aadhaar
from app.validators import is_valid_aadhaar, mask_aadhaar, verhoeff_check_digit, verhoeff_valid


def make_aadhaar_number(prefix="23456789012") -> str:
    return prefix + verhoeff_check_digit(prefix)


# ---------------------------------------------------------------- validators
def test_verhoeff_roundtrip():
    n = make_aadhaar_number()
    assert verhoeff_valid(n)
    assert is_valid_aadhaar(n)
    bad = n[:-1] + str((int(n[-1]) + 1) % 10)
    assert not is_valid_aadhaar(bad)


def test_known_verhoeff_vector():
    assert verhoeff_valid("2363")  # classic test vector from the Verhoeff algorithm


def test_mask():
    assert mask_aadhaar("2345 6789 0123") == "XXXX XXXX 0123"


# ---------------------------------------------------------------- text parser
def test_text_parser_front_of_card():
    num = make_aadhaar_number()
    spaced = f"{num[:4]} {num[4:8]} {num[8:]}"
    lines = [
        "Government of India",
        "राहुल शर्मा",
        "Rahul Sharma",
        "DOB: 15/08/1995",
        "MALE",
        spaced,
        "VID: 9123 4567 8901 2345",
    ]
    out = aadhaar.parse_text(lines)
    f = out["fields"]
    assert f["name"] == "Rahul Sharma"
    assert f["dob"] == "15/08/1995"
    assert f["gender"] == "Male"
    assert f["aadhaar_number"] == f"XXXX XXXX {num[-4:]}"
    assert out["checks"]["aadhaar_checksum"] == "valid"
    assert f["vid"].endswith("2345")
    assert num not in str(out)  # full number must never leak


def test_text_parser_ignores_vid_as_number():
    lines = ["Rahul Sharma", "DOB: 01/01/1990", "Male", "VID: 9123 4567 8901 2345"]
    out = aadhaar.parse_text(lines)
    assert out["fields"]["aadhaar_number"] == ""
    assert out["checks"]["aadhaar_checksum"] == "not_found"


def test_female_not_read_as_male():
    out = aadhaar.parse_text(["Priya Nair", "DOB: 02/03/1998", "FEMALE"])
    assert out["fields"]["gender"] == "Female"


def test_misread_digit_warns():
    num = make_aadhaar_number()
    wrong = num[:-1] + str((int(num[-1]) + 1) % 10)
    out = aadhaar.parse_text(["Name Here", "DOB: 01/01/1990", f"{wrong[:4]} {wrong[4:8]} {wrong[8:]}"])
    assert out["checks"]["aadhaar_checksum"] == "invalid"
    assert out["warnings"]


# ---------------------------------------------------------------- QR parsing
def build_secure_qr_text(version_tag=True) -> str:
    """Make a fake (unsigned) secure-QR payload shaped like UIDAI's format."""
    fields = ["3", "1234" + "20240101120000000", "Rahul Sharma", "15-08-1995", "M",
              "S/O Mohan Sharma", "Bengaluru", "Near Park", "12", "Anekal",
              "562106", "Anekal PO", "Karnataka", "Main Road", "Anekal", "Anekal"]
    if version_tag:
        fields.insert(0, "V2")
    payload = b"\xff".join(f.encode() for f in fields) + b"\xff" + b"\xff\xd8fake-photo-bytes\xff" + b"s" * 256
    return str(int.from_bytes(gzip.compress(payload), "big"))


def test_secure_qr_parse():
    for tag in (True, False):
        f = aadhaar.parse_qr_text(build_secure_qr_text(tag))
        assert f["name"] == "Rahul Sharma"
        assert f["dob"] == "15-08-1995"
        assert f["last4"] == "1234"
        assert f["pincode"] == "562106"
        res = aadhaar.result_from_qr(f)
        assert res["fields"]["aadhaar_number"] == "XXXX XXXX 1234"
        assert res["fields"]["dob"] == "15/08/1995" and res["fields"]["gender"] == "Male"
        assert "Karnataka" in res["fields"]["address"]


def test_xml_qr_parse_and_no_full_number():
    uid = make_aadhaar_number("34567890123")
    xml = f'<?xml version="1.0"?><PrintLetterBarcodeData uid="{uid}" name="Asha Rao" gender="F" yob="1990" co="D/O X" dist="Bengaluru" state="Karnataka" pc="560001"/>'
    f = aadhaar.parse_qr_text(xml)
    res = aadhaar.result_from_qr(f)
    assert res["fields"]["name"] == "Asha Rao"
    assert res["fields"]["gender"] == "Female"
    assert res["checks"]["aadhaar_checksum"] == "valid"
    assert uid not in str(res)


def test_xml_with_entity_bomb_is_rejected():
    bomb = '<?xml version="1.0"?><!DOCTYPE x [<!ENTITY a "aaaa"><!ENTITY b "&a;&a;&a;&a;">]><x uid="1" name="&b;"/>'
    assert aadhaar.parse_qr_text(bomb) is None


def test_random_qr_is_not_aadhaar():
    assert aadhaar.parse_qr_text("https://example.com") is None
    assert aadhaar.parse_qr_text("1234567890" * 30) is None


# ---------------------------------------------------------------- image -> QR -> result
def qr_png(text: str) -> bytes:
    q = qrcode.QRCode(border=4, box_size=4, error_correction=qrcode.constants.ERROR_CORRECT_L)
    q.add_data(text)
    q.make(fit=True)
    buf = io.BytesIO()
    q.make_image().save(buf, format="PNG")
    return buf.getvalue()


def test_qr_image_decodes_end_to_end(monkeypatch):
    png = qr_png(build_secure_qr_text())
    img = cv2.imdecode(np.frombuffer(png, np.uint8), cv2.IMREAD_COLOR)
    assert aadhaar.parse_qr_text(qr.read_qr_texts(img)[0])["name"] == "Rahul Sharma"

    # Full API path. OCR must not be needed when the QR works.
    monkeypatch.setattr(ocr, "warm_up", lambda: None)
    monkeypatch.setattr(ocr, "read_lines", lambda *_: (_ for _ in ()).throw(AssertionError("OCR should not run")))
    with TestClient(main.app) as client:
        r = client.post("/api/scan", files={"file": ("card.png", png, "image/png")})
    assert r.status_code == 200
    body = r.json()
    assert body["document_type"] == "aadhaar" and body["source"] == "qr"
    assert body["fields"]["name"] == "Rahul Sharma"
    assert body["fields"]["aadhaar_number"] == "XXXX XXXX 1234"


# ---------------------------------------------------------------- API guards
def test_api_rejects_bad_files(monkeypatch):
    monkeypatch.setattr(ocr, "warm_up", lambda: None)
    with TestClient(main.app) as client:
        assert client.post("/api/scan", files={"file": ("a.txt", b"hello", "text/plain")}).status_code == 422
        assert client.post("/api/scan", files={"file": ("a.png", b"", "image/png")}).status_code == 400
        big = b"x" * (main.config.MAX_FILE_MB * 1024 * 1024 + 10)
        assert client.post("/api/scan", files={"file": ("a.png", big, "image/png")}).status_code == 413


def test_unknown_document_message(monkeypatch):
    monkeypatch.setattr(ocr, "warm_up", lambda: None)
    monkeypatch.setattr(ocr, "read_lines", lambda *_: ["Hello world"])
    blank = cv2.imencode(".png", np.full((200, 300, 3), 255, np.uint8))[1].tobytes()
    with TestClient(main.app) as client:
        body = client.post("/api/scan", files={"file": ("b.png", blank, "image/png")}).json()
    assert body["document_type"] == "unknown" and body["supported"] is False


def test_secure_qr_of_realistic_size_is_read():
    """A real secure QR holds a photo and a 256-byte signature, so its text is over 4,300 digits."""
    import random
    random.seed(1)
    fields = ["V2", "3", "1234" + "20240101120000000", "Rahul Sharma", "15-08-1995", "M", "S/O Mohan Sharma",
              "Bengaluru", "Near Park", "12", "Anekal", "562106", "Anekal PO", "Karnataka", "Main Road", "Anekal", "Anekal"]
    photo_and_signature = bytes(random.getrandbits(8) for _ in range(2600))
    payload = b"\xff".join(f.encode() for f in fields) + b"\xff" + photo_and_signature
    text = str(int.from_bytes(gzip.compress(payload), "big"))
    assert len(text) > 4300
    f = aadhaar.parse_qr_text(text)
    assert f is not None and f["name"] == "Rahul Sharma" and f["last4"] == "1234"


def test_absurdly_long_qr_text_is_refused():
    assert aadhaar.parse_qr_text("1" * (aadhaar.MAX_QR_DIGITS + 1)) is None


def test_address_drops_repeated_parts():
    from app.documents.aadhaar import _address
    out = _address({"care_of": "S/O: Raj", "vtc": "Vaishali", "district": "Vaishali", "state": "Bihar", "pincode": "844113"})
    assert out == "S/O: Raj, Vaishali, Bihar - 844113"
