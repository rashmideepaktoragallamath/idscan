import sys
import types

from app import config, ocr


def _fake_paddleocr(accepts):
    """A stand-in PaddleOCR class that only accepts the option names in `accepts`."""
    calls = []

    class Fake:
        def __init__(self, **kw):
            calls.append(kw)
            bad = set(kw) - accepts
            if bad:
                raise ValueError(f"Unknown argument: {sorted(bad)}")

    mod = types.ModuleType("paddleocr")
    mod.PaddleOCR = Fake
    return mod, calls


def test_speed_settings_are_passed(monkeypatch):
    allowed = {"lang", "use_doc_orientation_classify", "use_doc_unwarping", "use_textline_orientation",
               "text_det_limit_type", "text_det_limit_side_len"}
    mod, calls = _fake_paddleocr(allowed)
    monkeypatch.setitem(sys.modules, "paddleocr", mod)
    monkeypatch.setattr(config, "OCR_DET_MODEL", "")   # the default is now the mobile models
    monkeypatch.setattr(config, "OCR_REC_MODEL", "")
    ocr._build_engine()
    assert calls[-1]["text_det_limit_type"] == "max"
    assert calls[-1]["text_det_limit_side_len"] == config.OCR_DET_MAX_SIDE


def test_falls_back_when_options_are_unknown(monkeypatch):
    mod, calls = _fake_paddleocr({"lang", "use_doc_orientation_classify", "use_doc_unwarping", "use_textline_orientation"})
    monkeypatch.setitem(sys.modules, "paddleocr", mod)
    monkeypatch.setattr(config, "OCR_DET_MODEL", "")
    monkeypatch.setattr(config, "OCR_REC_MODEL", "")
    assert ocr._build_engine() is not None      # still starts, just without the speed options
    assert "text_det_limit_type" not in calls[-1]


def test_custom_models_skip_lang(monkeypatch):
    monkeypatch.setattr(config, "OCR_DET_MODEL", "PP-OCRv5_mobile_det")
    monkeypatch.setattr(config, "OCR_REC_MODEL", "PP-OCRv5_mobile_rec")
    allowed = {"use_doc_orientation_classify", "use_doc_unwarping", "use_textline_orientation",
               "text_det_limit_type", "text_det_limit_side_len", "text_detection_model_name", "text_recognition_model_name"}
    mod, calls = _fake_paddleocr(allowed)
    monkeypatch.setitem(sys.modules, "paddleocr", mod)
    ocr._build_engine()
    assert "lang" not in calls[-1] and calls[-1]["text_detection_model_name"] == "PP-OCRv5_mobile_det"
