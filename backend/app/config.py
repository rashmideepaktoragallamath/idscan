"""Settings. Everything can be overridden with environment variables."""
import os

MAX_FILE_MB = int(os.getenv("MAX_FILE_MB", "10"))
MAX_PDF_PAGES = int(os.getenv("MAX_PDF_PAGES", "3"))
# Longest image side (pixels) sent to the OCR engine. Bigger photos are shrunk.
OCR_MAX_SIDE = int(os.getenv("OCR_MAX_SIDE", "1200"))
# Small photos below this longest side are upscaled and gently sharpened before OCR (capped at 3x).
OCR_MIN_SIDE = int(os.getenv("OCR_MIN_SIDE", "900"))
OCR_ENABLE_UPSCALE = os.getenv("OCR_ENABLE_UPSCALE", "1") == "1"
# Longest image side kept for QR reading (QR codes on cards are small and dense).
QR_MAX_SIDE = int(os.getenv("QR_MAX_SIDE", "3000"))
# How many scans may run at the same moment; the rest wait in a short queue.
MAX_CONCURRENT_SCANS = int(os.getenv("MAX_CONCURRENT_SCANS", "2"))
# Scans one visitor may start per minute (0 = no limit). Keeps a public demo from being flooded.
RATE_LIMIT_PER_MIN = int(os.getenv("RATE_LIMIT_PER_MIN", "10"))
ALLOWED_ORIGINS = [
    o.strip()
    for o in os.getenv("ALLOWED_ORIGINS", "http://localhost:3000,http://127.0.0.1:3000").split(",")
    if o.strip()
]

# Set DEBUG_TEXT=1 to include the text the OCR read in every scan result ("debug_text").
# For local troubleshooting only: it contains the personal details from the document.
DEBUG_TEXT = os.getenv("DEBUG_TEXT", "") == "1"

# --- OCR speed & robustness settings (see README, "Speed"). Leave model names empty for the library default.
# Longest image side the text-detection step works at. Smaller is faster but may miss tiny print.
OCR_DET_MAX_SIDE = int(os.getenv("OCR_DET_MAX_SIDE", "1280"))
OCR_DET_MODEL = os.getenv("OCR_DET_MODEL", "PP-OCRv5_mobile_det")  # set to "" for the heavier default model
OCR_REC_MODEL = os.getenv("OCR_REC_MODEL", "PP-OCRv5_mobile_rec")  # set to "" for the heavier default model
OCR_CPU_THREADS = int(os.getenv("OCR_CPU_THREADS", "0"))  # 0 = library default

# Downscaled side used only when probing 90/180/270 degree rotations on unreadable/sideways photos.
OCR_ORIENT_SIDE = int(os.getenv("OCR_ORIENT_SIDE", "480"))
# Total wall-clock budget (seconds) per scan for optional retries (orientation, deskew, contrast, ROI).
OCR_MAX_SCAN_SECONDS = float(os.getenv("OCR_MAX_SCAN_SECONDS", "12.0"))
# Confidence below which a field is flagged for manual checking and eligible for hi-res ROI re-read.
OCR_LOW_CONF = float(os.getenv("OCR_LOW_CONF", "0.85"))
# Preprocessing stages (all run locally with OpenCV; disable individually for testing if needed).
OCR_ENABLE_CARD_CROP = os.getenv("OCR_ENABLE_CARD_CROP", "1") == "1"
OCR_ENABLE_DESKEW = os.getenv("OCR_ENABLE_DESKEW", "1") == "1"
OCR_ENABLE_ORIENTATION_RETRY = os.getenv("OCR_ENABLE_ORIENTATION_RETRY", "1") == "1"
OCR_ENABLE_ROI_REREAD = os.getenv("OCR_ENABLE_ROI_REREAD", "1") == "1"
