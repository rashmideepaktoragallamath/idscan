"""PAN and Aadhaar readers on messy OCR text (copied from real runs on sample cards)."""
from app.documents import aadhaar, pan


def test_pan_label_with_junk_in_front():
    lines = ["B fasT HIRT RpR", "INCOME TAX DEPARTMENT GOVT. OFINDIA", "Permanent Account Number Card",
             "FFQPD2288B", "A/Name", "SOHRAAB DANISH", "faTH/Father's Name", "AFZAL ANISH",
             "04022019", "Date of Birth", "14/04/1997 TeR/Signature"]
    f = pan.parse_text(lines)["fields"]
    assert f["name"] == "SOHRAAB DANISH"
    assert f["father_name"] == "AFZAL ANISH"
    assert f["dob"] == "14/04/1997"


def test_pan_without_labels_ignores_junk_header():
    lines = ["FAHNT HRC RCPR", "INCOME TAX DEPARTMENT GOVT. OF INDIA", "PRATISHTHA RINWA",
             "ARVIND RINWA", "21/10/1984", "Permanent Account Number", "AXDPR2606K"]
    f = pan.parse_text(lines)["fields"]
    assert f["name"] == "PRATISHTHA RINWA"
    assert f["father_name"] == "ARVIND RINWA"


def test_pan_without_labels_ignores_header_junk_with_vowels():
    # 'faHsT HRA' has vowels, so only skipping up to the glued header catches it.
    lines = ["faHsT HRA", "INCOME TAXDEPARTMENT GOVT.OFINDIA", "PRATISHTHA RINWA",
             "ARVIND RINWA", "21/10/1984", "Permanent Account Number", "AXDPR2606K",
             "Prutiah M", "Slgnature"]
    out = pan.parse_text(lines)
    f = out["fields"]
    assert f["name"] == "PRATISHTHA RINWA"
    assert f["father_name"] == "ARVIND RINWA"
    assert f["dob"] == "21/10/1984"
    assert out["checks"]["surname_initial"] == "match"


def test_pan_missing_name_label_walks_back_from_father_below_header():
    lines = ["FHTST", "INCOME TAX DEPARTMENT", "HIRA",
             "Permanent Account Number Card GOVTOFINDIA", "IFYPS6838F",
             "ANUJ SHARMA", "fam Tra/Father's Name", "RAM SHARMA",
             "Date of Birth", "05/07/1997"]
    out = pan.parse_text(lines)
    assert out["fields"]["name"] == "ANUJ SHARMA"
    assert out["fields"]["father_name"] == "RAM SHARMA"
    assert out["checks"]["surname_initial"] == "match"


def test_pan_placeholder_text_is_not_a_name():
    lines = ["Permanent Account Number Card", "ABCDE1234A", "FIRST NAME MIDDLE NAME SURNAME",
             "FATHER NAME", "DD/MM/YYYY", "DD MM YYYY"]
    f = pan.parse_text(lines)["fields"]
    assert f["father_name"] != "DD MM YYYY"


def test_pan_back_side_is_recognised():
    lines = ["If this card is lost / someone's lost card is found,", "please inform / return to :",
             "Income Tax PAN Services Unit, NSDL", "4th Floor, Mantri Sterling,"]
    out = pan.parse_text(lines)
    assert out["fields"]["name"] == "" and out["fields"]["father_name"] == ""
    assert any("back of a PAN card" in w for w in out["warnings"])


def test_aadhaar_gender_next_to_stray_symbol_and_watermark_not_a_name():
    lines = ["HRR", "GOVERNMENTOFINDI", "hutters", "/DOB:02/06/1985", "可FEMALE □", "000000000000"]
    f = aadhaar.parse_text(lines)["fields"]
    assert f["gender"] == "Female"
    assert f["name"] == ""
    assert f["dob"] == "02/06/1985"


def test_aadhaar_back_side_address():
    lines = ["Unique Identification Authority of India", "Address:", "C/O: K Ramanjaneya Reddy, Plot No 53,54",
             "Flat No 503, Aditya Hills,Hill Top Towers,", "Pearl Block,Mithila Nagar, Mithilanagar,",
             "Nizampet, Medchal-malkajgiri,", "Telangana - 500090", "4143 6712 1950", "VID : 9146 4654 2825 5910",
             "1947 help@uidai.gov.in www.uidai.gov.in"]
    out = aadhaar.parse_text(lines)
    addr = out["fields"]["address"]
    assert addr.startswith("C/O: K Ramanjaneya Reddy") and addr.endswith("Telangana - 500090")
    assert "VID" not in addr and "help@" not in addr
    assert out["fields"]["aadhaar_number"] == "XXXX XXXX 1950"
    assert out["fields"]["pincode"] == "500090"
    assert not any("Name could not" in w or "Date of birth" in w for w in out["warnings"])


def test_pan_father_name_ignores_trailing_print_date():
    lines = ["faHsT HIRT", "INCOME TAX DEPARTMENT GOVT.OFINDIA", "Permanent Account Number Card",
             "FUIPM6282F", "T/Name", "MANIKANDAN SRIDHARAN", "fuT T r/Father'sName",
             "SRIDHARAN 06112019", "Date of Birth", "11/11/1999"]
    out = pan.parse_text(lines)
    f = out["fields"]
    assert f["name"] == "MANIKANDAN SRIDHARAN"
    assert f["father_name"] == "SRIDHARAN"
    assert f["dob"] == "11/11/1999"
    assert out["checks"]["surname_initial"] == "match"


def test_pan_name_drops_hologram_noise_and_recovers_date_bad_slash():
    lines = ["Biledpy faHsT HRd", "INCOMETAX DEPARTMENT GOVT.OFINDIA",
             "SANGEETA R BARDE TCZPNTE", "HARISH GOVIND SHAHIR", "14/0711966",
             "Permanent Account Number", "ADHPB7061Q"]
    out = pan.parse_text(lines)
    f = out["fields"]
    assert f["name"] == "SANGEETA R BARDE"
    assert f["father_name"] == "HARISH GOVIND SHAHIR"
    assert f["dob"] == "14/07/1966"
    assert out["checks"]["surname_initial"] == "match"
