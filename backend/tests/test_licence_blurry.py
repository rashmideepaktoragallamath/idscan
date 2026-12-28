"""Licence reader on small, blurry photos (OCR text from sample cards)."""

# --- Small, blurry licence photos (OCR text copied from real runs on sample cards) ---

DELHI_SAMPLE = [
    "Transport Department Government of Delhi",
    "Licence to Drive Vehicles Throughout India",
    "Licenoe No. :DL-0420110149546 (P) N",
    "Name ANURAG BREIA",
    "SIWID BODH RAIBREIA",
    "D0B:09/02/1976 BG:U",
    "Address:",
    "HNO-178A2/B MIG FLATS PASCHIM",
    "VIHAR,DELHI 11O063",
    "Authorisation to Drive Date of Issue",
    "INVCRG 01/03/2011",
    "(Holder's Signature)",
    "Issue Date :01/03/2011",
    "Vabdety :08/02/2026",
    "Inv Carr No :NA Issuing Authority (WZ)",
]

MAHARASHTRA_SAMPLE = [
    "THE UNION OF INDIA",
    "MAHARASHTRA STATE MOTOR DRIVING LICENCE",
    "DL NoMH0320080022135 DO/:24-01-2007",
    "Valid Till:23-01-2027 (NT) 09-03-2011 (TR)",
    "DOB 01-12-1987 BG",
    "Nae BABU KHAN",
    "S/DW OfJABBAR KHAN",
    "Add KAMLA RAMAN NAGAR. BAIGANWADI.",
    "GOVANDI. MUMBAL",
    "FIN400043 BPBUKHAN",
    "SgnaturgIDof Signature/Thumb",
]


def test_licence_misread_labels_and_o_for_zero():
    from app.documents import licence
    f = licence.parse_text(DELHI_SAMPLE)["fields"]
    assert f["dob"] == "09/02/1976"
    assert f["relative_name"].startswith("BODH")
    assert f["pincode"] == "110063"
    assert f["address"].endswith("DELHI 110063")
    assert f["valid_till_non_transport"] == "08/02/2026"


def test_licence_misread_name_label_and_pin_label():
    from app.documents import licence
    f = licence.parse_text(MAHARASHTRA_SAMPLE)["fields"]
    assert f["name"] == "BABU KHAN"
    assert f["relative_name"] == "JABBAR KHAN"
    assert f["pincode"] == "400043"
    assert "BPBUKHAN" not in f["address"] and "FIN" not in f["address"]
    assert f["issue_date"] == "24/01/2007"
    assert f["valid_till_non_transport"] == "23/01/2027"
    assert f["valid_till_transport"] == "09/03/2011"
