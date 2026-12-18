# IDScan: read Aadhaar, PAN and driving licence

Upload an Aadhaar, PAN or driving licence (photo or PDF) and get the fields back. Nothing is saved.

- `backend/`  Python API (FastAPI + PaddleOCR)
- `frontend/` web UI (Next.js)
- `deploy/`   server setup files, see `DEPLOY.md`
- `HANDOFF.md` current status, for continuing in a new chat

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

## Run the web UI

Needs Node 20 or newer. In a second terminal, with the backend already running:

```bash
cd frontend
npm install
npm run dev
```

Open http://localhost:3000. The page talks to `http://localhost:8000` (change it in `frontend/.env.local`).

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

## Speed (scans take too long on a CPU)

1. Time the settings on your own card image (nothing from the card is printed):
   ```bash
   cd backend
   python scripts/time_ocr.py path\to\card.png
   ```
   Look at the "second run" column and the "lines" column. Pick the fastest setting whose line count
   stays close to the default.
2. Apply the winner with environment variables before starting the server (Windows PowerShell):
   ```
   $env:OCR_DET_MAX_SIDE="960"
   $env:OCR_DET_MODEL="PP-OCRv5_mobile_det"     # only if the mobile models won
   $env:OCR_REC_MODEL="PP-OCRv5_mobile_rec"
   uvicorn app.main:app --port 8000
   ```
   If PaddleOCR rejects an option, the server logs a warning and starts with the simpler setup.
3. `DEBUG_TEXT=1` adds the text the OCR read to each result (`debug_text`). Local troubleshooting only,
   because it contains the document's personal details.

## Adding another ID type

1. Create `backend/app/documents/<name>.py` with a `parse_text(lines)` function (see `pan.py`).
2. Add clues for it in `backend/app/detect.py` and register it in `_READERS` in `backend/app/scan.py`.
3. Add its fields in `frontend/lib/documents.ts`.

## Not done yet

- UIDAI digital-signature check (proves the Aadhaar QR was issued by UIDAI).
- Login and rate limiting on the API (needed before sharing it widely).
- PAN and licence readers have been tested on made-up text lines only, not on real card photos.
