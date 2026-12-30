from unittest.mock import Mock

import numpy as np
from PIL import Image
from rapidocr import LangRec, ModelType, OCRVersion

from module.ocr.ocr import OCR


def test_v6_recognition_keeps_v4_detector(monkeypatch):
    import importlib

    ocr_module = importlib.import_module("module.ocr.ocr")
    constructor = Mock()
    monkeypatch.setattr(ocr_module, "RapidOCR", constructor)
    instance = object.__new__(OCR)
    instance.config_path = None
    instance._make_engine(use_v6=True)

    params = constructor.call_args.kwargs["params"]
    assert params["Det.ocr_version"] == OCRVersion.PPOCRV4
    assert params["Rec.ocr_version"] == OCRVersion.PPOCRV6
    assert params["Rec.model_type"] == ModelType.SMALL
    assert params["Rec.lang_type"] == LangRec.EN


def test_v6_lazy_inference_failure_falls_back_once(monkeypatch):
    instance = object.__new__(OCR)
    instance.logger = Mock()
    instance.config_path = None
    instance.using_v6 = True
    instance.engine = Mock(side_effect=RuntimeError("model unavailable"))
    fallback_result = Mock(boxes=None)
    fallback_engine = Mock(return_value=fallback_result)
    make_engine = Mock(return_value=fallback_engine)
    monkeypatch.setattr(instance, "_make_engine", make_engine)

    image = Image.fromarray(np.zeros((150, 600), dtype=np.uint8))
    assert instance.run(image) is fallback_result
    assert not instance.using_v6
    assert instance.run(image) is fallback_result
    make_engine.assert_called_once_with(use_v6=False)
    assert fallback_engine.call_count == 2
