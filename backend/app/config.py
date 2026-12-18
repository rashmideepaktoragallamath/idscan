"""Settings. Everything can be overridden with environment variables."""
import os

MAX_FILE_MB = int(os.getenv("MAX_FILE_MB", "10"))
MAX_PDF_PAGES = int(os.getenv("MAX_PDF_PAGES", "3"))
# Longest image side (pixels) sent to the OCR engine. Bigger photos are shrunk.
OCR_MAX_SIDE = int(os.getenv("OCR_MAX_SIDE", "1200"))
# Longest image side kept for QR reading (QR codes on cards are small and dense).
QR_MAX_SIDE = int(os.getenv("QR_MAX_SIDE", "3000"))
# How many scans may run at the same moment; the rest wait in a short queue.
MAX_CONCURRENT_SCANS = int(os.getenv("MAX_CONCURRENT_SCANS", "2"))
ALLOWED_ORIGINS = [
    o.strip()
    for o in os.getenv("ALLOWED_ORIGINS", "http://localhost:3000,http://127.0.0.1:3000").split(",")
    if o.strip()
]

# Set DEBUG_TEXT=1 to include the text the OCR read in every scan result ("debug_text").
# For local troubleshooting only: it contains the personal details from the document.
DEBUG_TEXT = os.getenv("DEBUG_TEXT", "") == "1"

# --- OCR speed settings (see README, "Speed"). Leave the model names empty to use the library default.
# Longest image side the text-detection step works at. Smaller is faster but may miss tiny print.
OCR_DET_MAX_SIDE = int(os.getenv("OCR_DET_MAX_SIDE", "1280"))
OCR_DET_MODEL = os.getenv("OCR_DET_MODEL", "")   # e.g. PP-OCRv5_mobile_det (lighter, faster)
OCR_REC_MODEL = os.getenv("OCR_REC_MODEL", "")   # e.g. PP-OCRv5_mobile_rec
OCR_CPU_THREADS = int(os.getenv("OCR_CPU_THREADS", "0"))  # 0 = library default
