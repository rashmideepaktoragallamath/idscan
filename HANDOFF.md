# HANDOFF: ID Scanner project (paste this into a new chat to continue)

## What we are building
An internship project at Apsis. A web tool where a user uploads an identity document
(photo or PDF) and gets the information on it back, shown in a clean UI.
Start with Aadhaar, then PAN card and driving licence. No fixed order for users: they upload
any ID and the tool detects the type. We BUILD the readers one at a time.
The user (intern) will describe the UI they want; we improve step by step.

## Decisions made
- Frontend: Next.js (React) + TypeScript + Tailwind, deployed on **Vercel** (Apsis gives no server).
- Backend: **Python + FastAPI + PaddleOCR + OpenCV**, packaged in Docker. User chose PaddleOCR on purpose.
- Backend CANNOT run on Vercel (heavy ML libs, 500 MB Python function cap, 4.5 MB request body cap).
  It needs an always-on host (small VPS with 2-4 GB RAM, or Cloud Run with min 1 instance).
  Avoid free tiers that sleep (the user disliked Streamlit's slow start). Not decided yet where.
- Browser uploads image directly to the backend (so Vercel's body limit doesn't matter).
- Privacy rules: files processed in memory only, never saved; full Aadhaar number never returned
  (only `XXXX XXXX 1234`); no personal data in logs; test with dummy or own documents only.
- UIDAI has an OVSE registration route for businesses verifying Aadhaar. Mentor should confirm
  before any real use: https://uidai.gov.in/en/ovse
- Hugging Face Spaces was ruled out (creating a Docker Space needs a paid plan).

## Folder layout
Project folder name: `idscan`
```
idscan/
  HANDOFF.md
  README.md                  run instructions
  backend/
    Dockerfile
    requirements.txt  requirements-dev.txt
    app/
      main.py                FastAPI: GET /health, POST /api/scan (file, optional password)
      config.py              limits via env vars
      imaging.py             image/PDF -> arrays (PyMuPDF), resize
      qr.py                  QR decoding (zxing-cpp)
      ocr.py                 PaddleOCR wrapper (loaded once, supports v2 and v3 API)
      scan.py                pipeline: QR first, OCR fallback, document-type detection
      validators.py          Verhoeff checksum, Aadhaar masking
      documents/aadhaar.py   secure QR + XML QR parser, OCR text parser
    tests/test_aadhaar.py    15 tests
```

## Status: DONE (backend step 1)
- Aadhaar reader: secure QR (V2 tag handled), old XML QR (parsed with defusedxml), OCR text fallback.
- Fields: name, dob, gender, masked number, address/pincode (QR only), VID (masked), warnings.
- API guards: 10 MB cap, 3 PDF pages, 2 concurrent scans, password-protected PDFs supported.
- PAN and driving licence are only DETECTED, returning "not built yet".
- 15 tests pass. Tested with synthetic data only.

## NOT verified yet
- Real PaddleOCR reading on real card photos (sandbox blocked the model download).
  The OCR parser is tuned to the standard card layout and probably needs tweaks from real results.
- Secure-QR field order was written from the UIDAI spec and tested only on synthetic payloads.
- UIDAI digital-signature verification is not implemented (so the tool does not prove a card is genuine).

## Next steps (in order)
1. User runs the backend locally (see README) with a sample Aadhaar and reports the output; fix parser.
2. Build the Next.js UI (upload, preview, results panel) per the user's UI wishes. Ask them.
3. Add PAN reader (`app/documents/pan.py`, pattern like ABCDE1234F), then driving licence
   (layouts vary by state, so match by labels like DOB / DL No, not by position).
4. Deploy: backend on an always-on host, frontend on Vercel, set `ALLOWED_ORIGINS` to the Vercel URL.
5. Later: UIDAI signature check, optional high-accuracy mode with a vision model (needs mentor approval
   because ID images would leave our server).

## How to continue in a new chat
Paste this file plus the code (or the repo link) and say:
"Continue from HANDOFF.md. Next step is <step number>."
