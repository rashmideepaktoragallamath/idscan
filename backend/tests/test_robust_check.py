import importlib.util
import pathlib

import cv2
import numpy as np

_p = pathlib.Path(__file__).resolve().parent.parent / "scripts" / "robust_check.py"
_spec = importlib.util.spec_from_file_location("robust_check", _p)
rc = importlib.util.module_from_spec(_spec)
_spec.loader.exec_module(rc)


def _card():
    img = np.full((300, 480, 3), 245, np.uint8)
    cv2.putText(img, "SAMPLE CARD 1234", (30, 150), cv2.FONT_HERSHEY_SIMPLEX, 1.2, (0, 0, 0), 3)
    return img


def test_every_variant_returns_a_valid_image():
    for name, fn in rc.VARIANTS.items():
        out = fn(_card())
        assert out.ndim == 3 and out.shape[2] == 3 and out.dtype == np.uint8, name
        assert min(out.shape[:2]) > 50, name


def test_rotations_swap_the_sides_and_background_is_bigger():
    h, w = _card().shape[:2]
    assert rc.VARIANTS["rot90"](_card()).shape[:2] == (w, h)
    assert rc.VARIANTS["rot180"](_card()).shape[:2] == (h, w)
    assert rc.VARIANTS["background"](_card()).shape[0] > h


def test_compare_lists_field_names_only():
    base = {"fields": {"name": "A B", "dob": "01/01/2000", "empty": ""}}
    same, diff = rc.compare(base, {"fields": {"name": "a  b", "dob": "02/01/2000"}})
    assert same == ["name"] and diff == ["dob"]


def test_main_runs_with_a_stub_scanner_and_prints_no_values(tmp_path, capsys):
    cv2.imwrite(str(tmp_path / "secretname.png"), _card())

    def stub(img):
        fields = {"name": "VERY SECRET PERSON", "dob": "01/01/2000"}
        if img.shape[0] > img.shape[1]:          # pretend sideways photos lose the name
            fields["name"] = ""
        return {"document_type": "pan", "source": "ocr", "fields": fields, "meta": {"rotated_deg": 90}}, 0.1

    assert rc.main([str(tmp_path), "--variants", "rot90,blur"], scanner=stub) == 0
    out = capsys.readouterr().out
    assert "VERY SECRET PERSON" not in out and "secretname" not in out
    assert "rot90" in out and "SUMMARY" in out and "name" in out
