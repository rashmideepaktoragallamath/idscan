"""Makes realistic 'phone photos' from clean sample cards, so you never need real IDs.

Each output photo puts the card on a cluttered background at a random size, tilt and perspective, with
a soft shadow, uneven lighting, a little blur and noise, and JPEG compression. Use ONLY dummy or sample
cards as input. The script never invents any card details: it only moves your sample card around.

    cd backend
    python scripts\\make_test_photos.py "D:\\Apsis\\samples" --out "D:\\Apsis\\photos"
    python scripts\\make_test_photos.py card.png --out photos --per-card 8 --sideways
    python scripts\\make_test_photos.py samples --out photos --backgrounds "D:\\Apsis\\backgrounds"

--backgrounds is optional: a folder of your own photos of desks, tables, cloth, hands. Without it, the
script draws a cluttered surface. Keep inputs and outputs outside the git folder.
"""
import argparse
import pathlib
import sys

import cv2
import numpy as np

IMAGE_EXT = {".png", ".jpg", ".jpeg", ".webp", ".bmp"}


def synthetic_background(W: int, H: int, rng: np.random.Generator) -> np.ndarray:
    """A cluttered desk-like surface: coloured noise, wood stripes and a few objects."""
    base = rng.integers(40, 170, (H // 10 + 1, W // 10 + 1, 3), dtype=np.uint8)
    bg = cv2.resize(base, (W, H), interpolation=cv2.INTER_CUBIC).astype(np.int16)
    period = rng.uniform(7, 16)
    bg += (np.sin(np.arange(W) / period) * rng.uniform(8, 22)).astype(np.int16)[None, :, None]
    bg = np.clip(bg, 0, 255).astype(np.uint8)
    for _ in range(int(rng.integers(6, 12))):  # clutter
        colour = tuple(int(c) for c in rng.integers(20, 240, 3))
        x, y = int(rng.integers(0, W)), int(rng.integers(0, H))
        kind = int(rng.integers(0, 3))
        if kind == 0:
            cv2.rectangle(bg, (x, y), (x + int(rng.integers(40, W // 4)), y + int(rng.integers(30, H // 4))), colour, -1)
        elif kind == 1:
            cv2.ellipse(bg, (x, y), (int(rng.integers(20, W // 8)), int(rng.integers(15, H // 8))),
                        float(rng.integers(0, 180)), 0, 360, colour, -1)
        else:
            cv2.line(bg, (x, y), (int(rng.integers(0, W)), int(rng.integers(0, H))), colour, int(rng.integers(3, 14)))
    return cv2.GaussianBlur(bg, (0, 0), 1.2)


def load_background(path: pathlib.Path | None, W: int, H: int, rng) -> np.ndarray:
    if path is not None:
        img = cv2.imread(str(path), cv2.IMREAD_COLOR)
        if img is not None:
            s = max(W / img.shape[1], H / img.shape[0])
            img = cv2.resize(img, (int(img.shape[1] * s) + 1, int(img.shape[0] * s) + 1), interpolation=cv2.INTER_AREA)
            y0 = int(rng.integers(0, img.shape[0] - H + 1))
            x0 = int(rng.integers(0, img.shape[1] - W + 1))
            return img[y0:y0 + H, x0:x0 + W].copy()
    return synthetic_background(W, H, rng)


def place_card(card: np.ndarray, bg: np.ndarray, rng: np.random.Generator, jitter: float = 0.07) -> np.ndarray:
    H, W = bg.shape[:2]
    ch, cw = card.shape[:2]
    scale = rng.uniform(0.40, 0.72) * W / cw
    scale = min(scale, 0.80 * H / ch, 0.80 * W / cw)
    card = cv2.resize(card, (max(8, int(cw * scale)), max(8, int(ch * scale))),
                      interpolation=cv2.INTER_AREA if scale < 1 else cv2.INTER_CUBIC)
    h, w = card.shape[:2]
    cx = rng.uniform(w * 0.6 + 0.02 * W, max(w * 0.6 + 0.02 * W + 1, W - w * 0.6 - 0.02 * W))
    cy = rng.uniform(h * 0.6 + 0.02 * H, max(h * 0.6 + 0.02 * H + 1, H - h * 0.6 - 0.02 * H))
    corners = np.float32([[-w / 2, -h / 2], [w / 2, -h / 2], [w / 2, h / 2], [-w / 2, h / 2]])
    a = np.deg2rad(rng.uniform(-25, 25))
    rot = np.float32([[np.cos(a), -np.sin(a)], [np.sin(a), np.cos(a)]])
    dst = corners @ rot.T + np.float32([cx, cy])
    dst += rng.uniform(-jitter, jitter, (4, 2)).astype(np.float32) * np.float32([w, h])
    src = np.float32([[0, 0], [w, 0], [w, h], [0, h]])
    M = cv2.getPerspectiveTransform(src, dst)
    warped = cv2.warpPerspective(card, M, (W, H), flags=cv2.INTER_LINEAR)
    mask = cv2.warpPerspective(np.full((h, w), 255, np.uint8), M, (W, H))
    soft = cv2.GaussianBlur(mask, (0, 0), 1.2).astype(np.float32) / 255.0
    shadow = cv2.GaussianBlur(mask, (0, 0), 14).astype(np.float32) / 255.0
    dx, dy = int(rng.integers(6, 18)), int(rng.integers(8, 22))
    shadow = cv2.warpAffine(shadow, np.float32([[1, 0, dx], [0, 1, dy]]), (W, H))
    out = bg.astype(np.float32) * (1 - 0.5 * shadow)[..., None]
    return out * (1 - soft)[..., None] + warped.astype(np.float32) * soft[..., None]


def finish(img: np.ndarray, rng: np.random.Generator) -> np.ndarray:
    """Uneven light, a little blur and noise, then JPEG compression, like a real phone photo."""
    H, W = img.shape[:2]
    ramp = np.linspace(rng.uniform(0.78, 1.0), rng.uniform(1.0, 1.15), W, dtype=np.float32)[None, :, None]
    if rng.random() < 0.5:
        ramp = np.linspace(rng.uniform(0.8, 1.0), rng.uniform(1.0, 1.12), H, dtype=np.float32)[:, None, None]
    img = img * ramp
    sigma = rng.uniform(0.0, 1.3)
    if sigma > 0.3:
        img = cv2.GaussianBlur(img, (0, 0), sigma)
    img = img + rng.normal(0, rng.uniform(1.0, 4.0), img.shape)
    img = np.clip(img, 0, 255).astype(np.uint8)
    ok, buf = cv2.imencode(".jpg", img, [cv2.IMWRITE_JPEG_QUALITY, int(rng.integers(50, 91))])
    return cv2.imdecode(buf, cv2.IMREAD_COLOR)


def make_photo(card: np.ndarray, rng, size=(1600, 1200), backgrounds=None, sideways=False) -> np.ndarray:
    W, H = size
    if sideways and rng.random() < 0.4:
        card = np.rot90(card, int(rng.integers(1, 4))).copy()
    bg_path = backgrounds[int(rng.integers(0, len(backgrounds)))] if backgrounds else None
    return finish(place_card(card, load_background(bg_path, W, H, rng), rng), rng)


def images_in(path: pathlib.Path) -> list[pathlib.Path]:
    if path.is_file():
        return [path]
    return sorted(p for p in path.iterdir() if p.suffix.lower() in IMAGE_EXT)


def main(argv=None) -> int:
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("cards", help="a sample card image, or a folder of them (dummy cards only)")
    ap.add_argument("--out", required=True, help="folder for the new photos (created if missing)")
    ap.add_argument("--per-card", type=int, default=4, help="photos to make from each card (default 4)")
    ap.add_argument("--backgrounds", help="optional folder of background photos (desks, tables, cloth)")
    ap.add_argument("--sideways", action="store_true", help="some photos get the card turned 90/180/270 degrees")
    ap.add_argument("--size", default="1600x1200", help="photo size, default 1600x1200")
    ap.add_argument("--seed", type=int, default=1, help="same seed gives the same photos")
    args = ap.parse_args(argv)

    cards = images_in(pathlib.Path(args.cards))
    if not cards:
        print("No card images found.")
        return 2
    bgs = images_in(pathlib.Path(args.backgrounds)) if args.backgrounds else []
    W, H = (int(x) for x in args.size.lower().split("x"))
    out = pathlib.Path(args.out)
    out.mkdir(parents=True, exist_ok=True)
    rng = np.random.default_rng(args.seed)
    n = 0
    for cp in cards:
        card = cv2.imread(str(cp), cv2.IMREAD_COLOR)
        if card is None:
            print("could not open", cp.name)
            continue
        for i in range(1, args.per_card + 1):
            photo = make_photo(card, rng, (W, H), bgs, args.sideways)
            cv2.imwrite(str(out / f"{cp.stem}_photo{i:02d}.jpg"), photo)
            n += 1
    print(f"Made {n} photos in {out}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
