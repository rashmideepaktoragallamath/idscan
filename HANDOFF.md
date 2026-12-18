# HANDOFF: ID Scanner project (paste this into a new chat to continue)

## What we are building
An internship project at Apsis. A web tool where a user uploads an identity document (photo or PDF) and gets
the information on it back in a clean UI. Supported: Aadhaar, PAN card, driving licence. The tool detects the
document type itself. The user (intern) is new to this and wants step-by-step explanations; plain language.

## Decisions made
- Frontend: Next.js (App Router) + TypeScript, plain CSS with design tokens (`frontend/app/globals.css`),
  no Tailwind. Deployed on **Vercel** (Apsis gives no server). Needs Node 20+.
- Backend: Python 3.10-3.12, FastAPI, PaddleOCR, OpenCV, Docker. **PaddlePaddle is pinned to 3.2.2**:
  version 3.3.1 crashes on CPU (oneDNN bug, "ConvertPirAttribute2RuntimeAttribute"). Fallback if ever needed:
  `enable_mkldnn=False` in `backend/app/ocr.py` (3 to 6 times slower).
- The backend cannot run on Vercel (500 MB Python cap, 4.5 MB body cap). Recommended host: a 4 GB always-on
  VPS (AWS Lightsail Mumbai or DigitalOcean, $24 per month), Docker + Caddy for HTTPS. See `DEPLOY.md`
  (prices checked 16-17 Dec 2026). Not deployed yet; the user is to confirm credits/host with the mentor.
- Privacy rules: files processed in memory only, never saved; Aadhaar number returned only as
  `XXXX XXXX 1234`; no personal data in logs. PAN and licence numbers come back in full from the API, and the
  UI hides them behind a "Show" button. Use dummy or own documents only.
- UIDAI requires OVSE registration for businesses verifying Aadhaar: https://uidai.gov.in/en/ovse (mentor to confirm).
- Hugging Face Spaces ruled out (Docker Spaces need a paid plan).

## Layout
```
idscan/
  HANDOFF.md  README.md  DEPLOY.md
  backend/
    app/main.py            FastAPI: GET /health, POST /api/scan (file, optional password)
    app/scan.py            pipeline: Aadhaar QR first, else OCR -> detect type -> that reader
    app/detect.py          scores clues to decide aadhaar / pan / driving_licence / unknown
    app/ocr.py  qr.py  imaging.py  validators.py  config.py
    app/documents/aadhaar.py   secure QR + XML QR parser, OCR text parser, Verhoeff checksum
    app/documents/pan.py       PAN by labels (fallback by order), OCR-confusion fixing, 5th-letter check
    app/documents/licence.py   by labels + patterns, state-code check, validity/expiry
    app/documents/common.py    shared label/date helpers
    tests/                 43 tests (all pass)
    scripts/time_ocr.py    compares OCR speed settings on a card image (run locally)
    Dockerfile  requirements.txt  pytest.ini
  frontend/
    app/page.tsx           upload -> reading -> result / error / password states
    components/            Dropzone, Viewfinder (scan-sweep animation), ResultPanel
    lib/api.ts             calls POST {NEXT_PUBLIC_API_URL}/api/scan
    lib/documents.ts       field labels per document, masking, plain-language check messages
  deploy/                  docker-compose.yml, Caddyfile, .env.example
```

## Status
DONE and verified
- Aadhaar backend; on the user's laptop a real Aadhaar image was read by OCR (name, DOB, gender, masked number).
  The checksum warned on that image (sample card or a misread digit; not yet resolved). First scan took ~25 s
  (unknown whether only the first scan is slow).
- PAN and licence readers, auto-detection, API routing: unit tested with made-up text lines only.
- Web UI: built, type-checked, screenshot-checked at desktop, phone and dark mode with mocked API responses
  generated from the real parsers; also run against the real backend for the QR path (see below).

NOT verified
- PaddleOCR on real PAN and licence photos (parsers are label-based, expect tuning from real samples).
- Secure-QR field order on a real card (tested on synthetic payloads only).
- The Docker build and the deploy files (no Docker in the build sandbox).
- UIDAI digital-signature verification is NOT implemented (the tool does not prove a card is genuine).
- API has no login or rate limiting.

## Update 18 Dec
- PAN: Hindi + English lines handled (labels like 'नाम / Name' found by their Latin letters; name no longer
  replaced by the father's name). Licence: 'S/DW of', 'Add:' and several vehicle classes under COV are read.
  Tests use the layouts of the real sample images the user tried. The user also fixed an Aadhaar
  'not recognised' case on their side (details not shared with this chat).
- Speed: real scans took 25 to 77 s on the user's laptop. Added env settings OCR_DET_MAX_SIDE, OCR_DET_MODEL,
  OCR_REC_MODEL, OCR_CPU_THREADS and scripts/time_ocr.py. NOT measured (no OCR models in the build sandbox):
  the user must run the script and report the timings. PaddleOCR in use shows PP-OCRv6 medium models; the
  mobile model names in the script are the PP-OCRv5 ones from the docs and may need adjusting.
- No database by design. Models are pretrained PaddleOCR models, nothing trained by us; field extraction is rules.

## Update 18 Dec (later)
- **Secure QR root cause found and fixed.** The secure-QR text is a decimal number of about 5,000 to 7,000 digits and
  Python 3.10.7+/3.11+ refuse `int()` on more than 4,300 digits, so every real secure QR failed and fell back to OCR.
  `aadhaar.py` now raises the limit to 13,000 and refuses longer text. Tested with a 2.6 KB photo+signature payload
  (fails without the fix, passes with it). NOT yet confirmed on the user's real card.
  The secure QR is compressed and signed, NOT encrypted: no decryption is needed. The earlier idea of a
  `read_qr_raw_bytes` / `parse_secure_qr` stub is unnecessary; zxing-cpp results have `.bytes`, not `.raw_bytes`.
- The user's other-assistant changes were merged: scan.py try/except fallbacks (log error type only),
  weaker Aadhaar clues in detect.py (now only count when a 12-digit number is present and no PAN/licence score >= 3),
  OCR_MAX_SIDE default 1200.
- PAN: the 4th-character check is correct (valid: P C H F A T B L J G). The standard sample PAN ABCDE1234F has D,
  so it always warns. The warning now names the character and the valid list.
- 43 tests pass.

## Next steps
1. User runs backend + `npm run dev` locally, tests real PAN and licence images, and reports output; tune parsers.
2. Investigate the 25 s first scan (repeat scan timing; shrink image or `OCR_MAX_SIDE` if slow).
3. Deploy per `DEPLOY.md` once the host is chosen; set `NEXT_PUBLIC_API_URL` and `ALLOWED_ORIGINS`.
4. Add API protection (shared secret or login, rate limit) before sharing the link.
5. Later: UIDAI signature check, e-PAN QR, optional high-accuracy mode with a vision model (needs mentor
   approval because ID images would leave our server).

## How to continue in a new chat
Paste this file plus the code (or the repo link) and say: "Continue from HANDOFF.md. Next step is <number>."
