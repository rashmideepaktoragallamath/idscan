"""FastAPI server. Uploads are read in memory and never written to disk."""
import asyncio
import logging
import time
from contextlib import asynccontextmanager

from fastapi import FastAPI, File, Form, HTTPException, Request, UploadFile
from fastapi.middleware.cors import CORSMiddleware

from . import config, imaging, ocr, ratelimit, scan

# Log events only. Never log names, numbers or file contents.
logging.basicConfig(level=logging.INFO)
log = logging.getLogger("idscan")

_slots = asyncio.Semaphore(config.MAX_CONCURRENT_SCANS)


@asynccontextmanager
async def lifespan(app: FastAPI):
    try:
        await asyncio.to_thread(ocr.warm_up)  # load OCR model once, at start
        log.info("OCR model loaded")
    except Exception as e:  # server still works for QR-only scans
        log.warning("OCR model not loaded: %s", type(e).__name__)
    yield


app = FastAPI(title="ID Scanner", lifespan=lifespan)
app.add_middleware(
    CORSMiddleware,
    allow_origins=config.ALLOWED_ORIGINS,
    allow_methods=["POST", "GET"],
    allow_headers=["*"],
)


@app.get("/health")
def health():
    return {"status": "ok"}


@app.post("/api/scan")
async def scan_document(
    request: Request,
    file: UploadFile = File(...),
    back_file: UploadFile | None = File(None),
    password: str | None = Form(None),
):
    ratelimit.check(request)
    limit = config.MAX_FILE_MB * 1024 * 1024
    data = await file.read(limit + 1)
    if len(data) > limit:
        raise HTTPException(413, f"File is larger than {config.MAX_FILE_MB} MB.")
    if not data:
        raise HTTPException(400, "The file is empty.")

    back_data: bytes | None = None
    if back_file is not None:
        back_data = await back_file.read(limit + 1)
        if len(back_data) > limit:
            raise HTTPException(413, f"Back-side file is larger than {config.MAX_FILE_MB} MB.")
        if not back_data:
            back_data = None

    start = time.perf_counter()
    async with _slots:  # at most N scans at once; others wait here
        try:
            images = await asyncio.to_thread(imaging.load_images, data, password)
            if back_data is not None:
                back_images = await asyncio.to_thread(imaging.load_images, back_data, password)
                result = await asyncio.to_thread(scan.scan_pair, images, back_images)
            else:
                result = await asyncio.to_thread(scan.scan_images, images)
        except imaging.ScanError as e:
            raise HTTPException(422, detail={"code": e.code, "message": e.message})
        except Exception as e:
            log.exception("scan failed")
            raise HTTPException(500, "Something went wrong while reading the document.")
        finally:
            del data
            del back_data

    result["processing_ms"] = int((time.perf_counter() - start) * 1000)
    log.info("scan done type=%s source=%s ms=%d", result["document_type"], result["source"], result["processing_ms"])
    return result
