import logging
from pathlib import Path

import cv2
import numpy as np
from cv2 import createCLAHE
from PIL import Image
from rapidocr import EngineType, LangDet, LangRec, ModelType, OCRVersion, RapidOCR
from rapidocr.utils.output import RapidOCROutput

from utils.singletonmeta import SingletonMeta

# 相对仓库根的配置路径。必须用 '/'：写成 `r"assets\config\default_rapidocr.yaml"` 时
# 只有 Windows 会把它当路径分隔符，其它平台是一个带反斜杠的文件名 ⇒ 永远找不到文件，
# 而 rapidocr 在 config_path 不存在时**静默**回落自带的默认配置
# （EngineConfig.onnxruntime.intra_op_num_threads: -1 = 用满全部核）。
OCR_CONFIG_PATH = Path("assets/config/default_rapidocr.yaml")


def _pad_text_crop(gray: np.ndarray) -> tuple[np.ndarray, int]:
    """给贴边的局部文字留出检测空间。整屏和长条截图保持原尺寸。"""
    height, width = gray.shape
    if height > 128 or width > 512:
        return gray, 0

    border = np.concatenate((gray[0], gray[-1], gray[:, 0], gray[:, -1]))
    # 过厚的边框会降低小字的有效放大倍率。已有纯色背景的框只需隔开边界。
    if height < 30:
        pad = 2
    elif border.std() < 2:
        pad = 1
    else:
        pad = 16
    padded = cv2.copyMakeBorder(gray, pad, pad, pad, pad, cv2.BORDER_CONSTANT, value=int(border.mean()))
    return padded, pad


class OCR(metaclass=SingletonMeta):
    def __init__(self, logger: logging.Logger):
        self.logger = logger
        config_path = str(OCR_CONFIG_PATH) if OCR_CONFIG_PATH.is_file() else None
        if config_path is None:
            # 找不到就明确说出来：静默回落会让 CPU 占用翻几倍且无从察觉。
            logger.warning(f"未找到 OCR 配置 {OCR_CONFIG_PATH}，改用 rapidocr 默认配置（线程数不受限）")
        self.config_path = config_path
        # Keep the tested detector and coordinates. PP-OCRv6 Small is multilingual
        # and performed best on the recorded English game UI at similar latency.
        self.using_v6 = hasattr(OCRVersion, "PPOCRV6") and hasattr(ModelType, "SMALL")
        try:
            self.engine = self._make_engine(use_v6=self.using_v6)
        except Exception:
            if not self.using_v6:
                raise
            self._fallback_to_v4()
        self.logger.info("OCR recognition model: %s", "PP-OCRv6 Small" if self.using_v6 else "PP-OCRv4 Mobile")

    def _make_engine(self, *, use_v6: bool) -> RapidOCR:
        return RapidOCR(
            params={
                "Global.use_cls": False,
                "Det.engine_type": EngineType.ONNXRUNTIME,
                "Det.lang_type": LangDet.CH,
                "Det.model_type": ModelType.MOBILE,
                "Det.ocr_version": OCRVersion.PPOCRV4,
                "Rec.engine_type": EngineType.ONNXRUNTIME,
                "Rec.lang_type": LangRec.EN if use_v6 else LangRec.CH,
                "Rec.model_type": ModelType.SMALL if use_v6 else ModelType.MOBILE,
                "Rec.ocr_version": OCRVersion.PPOCRV6 if use_v6 else OCRVersion.PPOCRV4,
            },
            config_path=self.config_path,
        )

    def _fallback_to_v4(self) -> None:
        self.logger.exception("PP-OCRv6 inference failed; reverting to PP-OCRv4 Mobile")
        self.engine = self._make_engine(use_v6=False)
        self.using_v6 = False

    def run(self, image: Image.Image | np.ndarray | str) -> RapidOCROutput:
        """执行OCR识别，支持Image对象、文件路径和np.ndarray对象"""
        try:
            if isinstance(image, str):
                with Image.open(image) as image_file:
                    image_array = np.array(image_file)
            elif isinstance(image, Image.Image):
                image_array = np.array(image)
            elif isinstance(image, np.ndarray):
                image_array = image
            else:
                image_array = np.array(image)

            if image_array.ndim == 2:
                img_cv_gray = image_array
            elif image_array.ndim == 3:
                channel_count = image_array.shape[2]
                if channel_count == 1:
                    img_cv_gray = image_array[:, :, 0]
                elif channel_count == 3:
                    img_cv_gray = cv2.cvtColor(image_array, cv2.COLOR_RGB2GRAY)
                elif channel_count == 4:
                    img_cv_gray = cv2.cvtColor(image_array, cv2.COLOR_RGBA2GRAY)
                else:
                    raise ValueError(f"不支持的图像通道数: {channel_count}")
            else:
                raise ValueError(f"不支持的图像维度: {image_array.ndim}")

            # 自适应均衡化(均值化后更亮)
            clahe = createCLAHE(clipLimit=2.0, tileGridSize=(8, 8))
            padded, pad = _pad_text_crop(img_cv_gray)
            processed_image = clahe.apply(padded)
            try:
                results = self.engine(processed_image)
            except Exception:
                if not self.using_v6:
                    raise
                # New RapidOCR initializes the model lazily on its first call.
                # An unavailable/incompatible model falls back once, not per frame.
                self._fallback_to_v4()
                results = self.engine(processed_image)
            if pad and results.boxes is not None:
                # 调用方按原图计算点击位置，检测框和可视化底图都要去掉补边。
                height, width = img_cv_gray.shape
                np.clip(results.boxes - pad, 0, (width - 1, height - 1), out=results.boxes)
                if results.img is not None:
                    results.img = results.img[pad:-pad, pad:-pad]
            self.log_results(results)
            return results
        except Exception as e:
            self.logger.error(e)
            return RapidOCROutput()

    def log_results(self, ocr_results: RapidOCROutput) -> None:
        """记录OCR识别记录"""
        self.logger.debug(f"OCR识别结果：{ocr_results.txts}")
