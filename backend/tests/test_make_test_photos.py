import importlib.util
import pathlib

import cv2
import numpy as np

_p = pathlib.Path(__file__).resolve().parent.parent / "scripts" / "make_test_photos.py"
_spec = importlib.util.spec_from_file_location("make_test_photos", _p)
mp = importlib.util.module_from_spec(_spec)
_spec.loader.exec_module(mp)


def _card():
    img = np.full((300, 480, 3), (235, 215, 190), np.uint8)
    cv2.putText(img, "SAMPLE CARD", (30, 150), cv2.FONT_HERSHEY_SIMPLEX, 1.4, (0, 0, 0), 3)
    return img


def test_photo_has_requested_size_and_shows_the_card():
    rng = np.random.default_rng(3)
    photo = mp.make_photo(_card(), rng, (800, 600))
    assert photo.shape == (600, 800, 3) and photo.dtype == np.uint8
    assert photo.std() > 10          # not a flat image


def test_same_seed_gives_same_photo_and_different_seed_differs():
    a = mp.make_photo(_card(), np.random.default_rng(5), (640, 480))
    b = mp.make_photo(_card(), np.random.default_rng(5), (640, 480))
    c = mp.make_photo(_card(), np.random.default_rng(6), (640, 480))
    assert np.array_equal(a, b) and not np.array_equal(a, c)


def test_cli_writes_the_requested_number_of_photos(tmp_path):
    cards = tmp_path / "cards"
    cards.mkdir()
    cv2.imwrite(str(cards / "c1.png"), _card())
    cv2.imwrite(str(cards / "c2.png"), _card())
    out = tmp_path / "out"
    assert mp.main([str(cards), "--out", str(out), "--per-card", "3", "--size", "640x480", "--sideways"]) == 0
    files = sorted(p.name for p in out.iterdir())
    assert len(files) == 6 and files[0].startswith("c1_photo01")
    assert cv2.imread(str(out / files[0])).shape == (480, 640, 3)


def test_own_background_photos_are_used(tmp_path):
    bgd = tmp_path / "bg"
    bgd.mkdir()
    cv2.imwrite(str(bgd / "b.jpg"), np.full((200, 300, 3), (10, 200, 10), np.uint8))
    photo = mp.make_photo(_card(), np.random.default_rng(2), (640, 480), [bgd / "b.jpg"])
    assert photo[:, :, 1].mean() > photo[:, :, 0].mean()     # greenish background shows through
