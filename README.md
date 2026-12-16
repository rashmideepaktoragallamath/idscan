# ID Scanner (backend, step 1: Aadhaar)

Upload an Aadhaar photo or PDF, get the fields back as JSON. Nothing is saved.

## Run on your laptop

Needs Python 3.10-3.12.

```bash
cd backend
python -m venv .venv
.venv\Scripts\activate          # Windows   (Mac/Linux: source .venv/bin/activate)
pip install -r requirements.txt
pip install -r requirements-dev.txt
uvicorn app.main:app --reload --port 8000
```

First start downloads the PaddleOCR models (a few minutes, internet needed). After that they are cached.

Open http://localhost:8000/docs, try `POST /api/scan`, and upload a card image.

## Run the tests

```bash
cd backend
pytest -q
```

## Run with Docker

```bash
cd backend
docker build -t idscan .
docker run -p 8000:8000 -e ALLOWED_ORIGINS=http://localhost:3000 idscan
```

## How a scan works

1. Image or PDF is decoded in memory (PDF pages are rendered; password-protected e-Aadhaar PDFs need the `password` field).
2. QR code is tried first (secure QR and old XML QR). If found, no OCR is needed.
3. Otherwise PaddleOCR reads the text and the Aadhaar parser pulls out the fields.
4. The Aadhaar number is always returned masked (`XXXX XXXX 1234`).

## Response example

```json
{
  "document_type": "aadhaar",
  "supported": true,
  "source": "qr",
  "fields": {"name": "...", "dob": "15-08-1995", "gender": "M", "aadhaar_number": "XXXX XXXX 1234", "address": "...", "pincode": "..."},
  "checks": {"qr_format": "secure_qr", "aadhaar_checksum": "not_available", "signature_verified": false},
  "warnings": [],
  "processing_ms": 120
}
```

## Settings (environment variables)

`MAX_FILE_MB`, `MAX_PDF_PAGES`, `OCR_MAX_SIDE`, `MAX_CONCURRENT_SCANS`, `ALLOWED_ORIGINS` (set this to your Vercel URL when deployed).

## Adding the next ID (PAN, driving licence)

Create `app/documents/pan.py` with a `parse_text(lines)` function, then hook it into `app/scan.py`
where `_detect_other` currently only recognises PAN and licence.

## Not done yet

- UIDAI digital-signature check (proves the QR was issued by UIDAI).
- PAN and driving licence readers.
- Frontend (Next.js on Vercel).
