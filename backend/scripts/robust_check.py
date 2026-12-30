"""Checks how well the scanner copes with bad photos. Run it on your own sample cards.

For every card photo it makes damaged copies (turned, tilted, cluttered background, blurred, glare,
a finger over the card ...), scans each copy, and checks that the same fields come back as for the
clean photo. It prints only field NAMES and pass/fail, never the values on the card.

    cd backend
    python scripts\\robust_check.py "D:\\Apsis\\samples"              # a folder of images
    python scripts\\robust_check.py card.png --variants rot90,blur   # one image, chosen tests
    python scripts\\robust_check.py "D:\\Apsis\\samples" --quick     # fewer tests, faster

Run it once on `main` and once on `robust-pipeline` and compare the summaries.
Use your own or sample cards only. Keep them outside the git folder.
"""
import argparse
import pathlib
import re
import sys
import time

import cv2
import numpy as np

ROOT = pathlib.Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))

IMAGE_EXT = {".png", ".jpg", ".jpeg", ".webp", ".bmp"}


# ---------- damaged copies ----------
def _rotate_expand(img, angle, border=(235, 235, 235)):
    h, w = img.shape[:2]
    m = cv2.getRotationMatrix2D((w / 2, h / 2), angle, 1.0)
    cos, sin = abs(m[0, 0]), abs(m[0, 1])
    nw, nh = int(h * sin + w * cos), int(h * cos + w * sin)
    m[0, 2] += nw / 2 - w / 2
    m[1, 2] += nh / 2 - h / 2
    return cv2.warpAffine(img, m, (nw, nh), flags=cv2.INTER_LINEAR, borderValue=border)


def v_rot90(img):
    return cv2.rotate(img, cv2.ROTATE_90_CLOCKWISE)


def v_rot180(img):
    return cv2.rotate(img, cv2.ROTATE_180)


def v_rot270(img):
    return cv2.rotate(img, cv2.ROTATE_90_COUNTERCLOCKWISE)


def v_tilt10(img):
    return _rotate_expand(img, 10)


def v_tilt_15(img):
    return _rotate_expand(img, -15)


def v_background(img):
    """The card tilted a little and lying on a cluttered, dark, wood-like surface."""
    rng = np.random.default_rng(7)
    mask = _rotate_expand(np.full_like(img, 255), 7, border=(0, 0, 0))
    card = _rotate_expand(img, 7, border=(0, 0, 0))
    ch, cw = card.shape[:2]
    H, W = int(ch * 1.4), int(cw * 1.4)
    bg = rng.integers(30, 120, (H // 8 + 1, W // 8 + 1, 3), dtype=np.uint8)
    bg = cv2.resize(bg, (W, H), interpolation=cv2.INTER_CUBIC)
    stripes = (np.sin(np.arange(W) / 9.0) * 18).astype(np.int16)
    bg = np.clip(bg.astype(np.int16) + stripes[None, :, None], 0, 255).astype(np.uint8)
    y0, x0 = (H - ch) // 2, (W - cw) // 2
    region = bg[y0:y0 + ch, x0:x0 + cw]
    region[mask > 127] = card[mask > 127]
    return bg


def v_blur(img):
    return cv2.GaussianBlur(img, (0, 0), 2.2)


def _blur(sigma):
    return lambda img: cv2.GaussianBlur(img, (0, 0), sigma)


def v_glare(img):
    h, w = img.shape[:2]
    yy, xx = np.mgrid[0:h, 0:w]
    d = ((xx - w * 0.62) / (w * 0.22)) ** 2 + ((yy - h * 0.35) / (h * 0.18)) ** 2
    g = np.clip(1.0 - d, 0, 1) ** 1.5 * 220
    return np.clip(img.astype(np.float32) + g[..., None], 0, 255).astype(np.uint8)


def v_finger(img):
    """A skin-coloured blob over the lower right of the card, like a thumb holding it."""
    h, w = img.shape[:2]
    out = img.copy()
    cv2.ellipse(out, (int(w * 0.62), int(h * 0.9)), (int(w * 0.07), int(h * 0.09)), 20, 0, 360, (110, 140, 190), -1)
    return out


def v_lowres(img):
    h, w = img.shape[:2]
    s = 480 / max(h, w)
    return cv2.resize(img, (max(1, int(w * s)), max(1, int(h * s))), interpolation=cv2.INTER_AREA) if s < 1 else img.copy()


def v_jpeg(img):
    ok, buf = cv2.imencode(".jpg", img, [cv2.IMWRITE_JPEG_QUALITY, 25])
    return cv2.imdecode(buf, cv2.IMREAD_COLOR)


VARIANTS = {
    "rot90": v_rot90, "rot180": v_rot180, "rot270": v_rot270,
    "tilt10": v_tilt10, "tilt-15": v_tilt_15, "background": v_background,
    "blur1": _blur(1.0), "blur2": _blur(1.6), "blur": v_blur, "blur3": _blur(3.0), "blur4": _blur(4.0), "glare": v_glare, "finger": v_finger, "lowres": v_lowres, "jpeg": v_jpeg,
}
QUICK = ["rot90", "rot180", "tilt10", "background", "blur"]


# ---------- scanning and comparing ----------
def _norm(v) -> str:
    return re.sub(r"\s+", " ", str(v or "")).strip().lower()


def compare(base: dict, other: dict) -> tuple[list[str], list[str]]:
    """Fields filled in the clean scan: which came back the same, which did not (names only)."""
    bf, of = base.get("fields", {}) or {}, other.get("fields", {}) or {}
    keys = [k for k, v in bf.items() if _norm(v)]
    same = [k for k in keys if _norm(of.get(k)) == _norm(bf[k])]
    return same, [k for k in keys if k not in same]


def scan_image(img) -> tuple[dict, float]:
    from app import imaging, scan  # imported late so the script can show help without loading OCR
    ok, buf = cv2.imencode(".png", img)
    images = imaging.load_images(buf.tobytes(), None)
    t = time.perf_counter()
    res = scan.scan_images(images)
    return res, time.perf_counter() - t


def adjustments(res: dict) -> str:
    m = res.get("meta") or {}
    bits = []
    if m.get("card_cropped"):
        bits.append("crop")
    if m.get("rotated_deg"):
        bits.append(f"rot{m['rotated_deg']}")
    if m.get("deskew_deg"):
        bits.append(f"skew{m['deskew_deg']}")
    if m.get("enhanced_retry"):
        bits.append("contrast")
    if m.get("roi_reread"):
        bits.append("zoom")
    return ",".join(bits) or "-"


def collect_images(path: pathlib.Path) -> list[pathlib.Path]:
    if path.is_file():
        return [path]
    return sorted(p for p in path.iterdir() if p.suffix.lower() in IMAGE_EXT)


def main(argv=None, scanner=scan_image) -> int:
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("path", help="an image, or a folder of images")
    ap.add_argument("--variants", help="comma-separated list. Choices: " + ", ".join(VARIANTS))
    ap.add_argument("--quick", action="store_true", help="only " + ", ".join(QUICK))
    ap.add_argument("--show-names", action="store_true", help="print file names (hidden by default)")
    args = ap.parse_args(argv)

    names = args.variants.split(",") if args.variants else (QUICK if args.quick else list(VARIANTS))
    bad = [n for n in names if n not in VARIANTS]
    if bad:
        print("Unknown variant:", ", ".join(bad))
        return 2
    files = collect_images(pathlib.Path(args.path))
    if not files:
        print("No images found.")
        return 2

    totals = {n: {"fields": 0, "same": 0, "secs": 0.0, "runs": 0, "crashed": 0} for n in names}
    print(f"{'card':<6}{'test':<12}{'fields':<8}{'secs':<7}{'source':<7}{'adjusted':<22}{'not the same'}")
    for idx, f in enumerate(files, 1):
        label = f"#{idx}" + (f" {f.name}" if args.show_names else "")
        img = cv2.imread(str(f), cv2.IMREAD_COLOR)
        if img is None:
            print(f"{label:<6}could not open the file")
            continue
        try:
            base, secs = scanner(img)
        except Exception as e:  # keep going with the next card
            print(f"{label:<6}{'clean':<12}CRASH {type(e).__name__}")
            continue
        n_base = len([1 for v in (base.get("fields") or {}).values() if _norm(v)])
        print(f"{label:<6}{'clean':<12}{n_base:<8}{secs:<7.1f}{base.get('source', '?'):<7}"
              f"{adjustments(base):<22}type={base.get('document_type')}")
        if n_base == 0:
            print("      the clean photo gave no fields, so its damaged copies are skipped")
            continue
        for name in names:
            t = totals[name]
            try:
                res, secs = scanner(VARIANTS[name](img))
            except Exception as e:
                t["crashed"] += 1
                t["fields"] += n_base
                print(f"{'':<6}{name:<12}CRASH {type(e).__name__}")
                continue
            same, diff = compare(base, res)
            wrong_type = res.get("document_type") != base.get("document_type")
            t["fields"] += n_base
            t["same"] += len(same)
            t["secs"] += secs
            t["runs"] += 1
            note = ", ".join(diff) + ("  (type changed)" if wrong_type else "")
            print(f"{'':<6}{name:<12}{f'{len(same)}/{n_base}':<8}{secs:<7.1f}{res.get('source', '?'):<7}"
                  f"{adjustments(res):<22}{note or 'all same'}")

    print("\nSUMMARY (share of the clean-photo fields that came back the same)")
    print(f"{'test':<12}{'same':<9}{'avg secs':<10}{'crashes'}")
    all_f = all_s = 0
    for name in names:
        t = totals[name]
        if not t["fields"]:
            continue
        pct = 100 * t["same"] / t["fields"]
        avg = t["secs"] / t["runs"] if t["runs"] else 0
        print(f"{name:<12}{pct:>5.0f}%   {avg:<10.1f}{t['crashed']}")
        all_f += t["fields"]
        all_s += t["same"]
    if all_f:
        print(f"{'ALL':<12}{100 * all_s / all_f:>5.0f}%")
    return 0


if __name__ == "__main__":
    sys.exit(main())
