from __future__ import annotations

import io

import numpy as np
from PIL import Image


class RapidOCREngine:
    def __init__(self) -> None:
        from rapidocr_onnxruntime import RapidOCR

        self._engine = RapidOCR()

    def __call__(self, image: bytes) -> str:
        result, _ = self._engine(image)
        if not result:
            return ""
        return "\n".join(str(line[1]) for line in result if len(line) > 1)


class EasyOCREngine:
    def __init__(self) -> None:
        import easyocr

        self._engine = easyocr.Reader(["fr", "en"], gpu=False, verbose=False)

    def __call__(self, image: bytes) -> str:
        with Image.open(io.BytesIO(image)) as source:
            pixels = np.asarray(source.convert("RGB"))
        results = self._engine.readtext(pixels, detail=0, paragraph=True)
        return "\n".join(str(line) for line in results)
