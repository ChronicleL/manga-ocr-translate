"""End-to-end manga text extraction pipeline."""

from __future__ import annotations

import re

from dataclasses import dataclass, field
from pathlib import Path
from typing import Any, Dict, List, Optional, Sequence, Tuple

import numpy as np

from .detector import ComicTextDetector, PageDetection
from .image_io import imread
from .reading_order import TextBlock, group_text_lines

# Sentinel key for the catch-all / primary recognizer in the dict.
_DEFAULT_LANG = "default"


_FULLWIDTH_TRANS = str.maketrans(
    {chr(0xFF01 + i): chr(0x21 + i) for i in range(94)} | {0x3000: ord(" ")}
)


def clean_ocr_text(text: str, language: str = "unknown") -> str:
    """Clean up common OCR artifacts in manga speech bubbles.

    - Vertical ellipsis (… / ⋯) is frequently misrecognized as colons (： or :)
      at the beginning or end of lines.
    - Stray punctuation or noise around speech bubble boundaries.
    - Fullwidth ASCII letters/digits in English blocks are normalized to halfwidth.
    """
    if not text:
        return ""
    cleaned = text.strip()
    if language == "eng":
        cleaned = cleaned.translate(_FULLWIDTH_TRANS)
    # 句首误识别的冒号转换为省略号 (例如 "：ごめん" -> "…ごめん")
    if cleaned.startswith(("：", ":")):
        cleaned = re.sub(r"^[：:]+", "…", cleaned)
    # 句末误识别的冒号转换为省略号（英文以字母/数字结尾的正常冒号如 "ASSESSMENT:" 保留）
    if cleaned.endswith(("：", ":")) and not (
        language == "eng" or re.search(r"[A-Za-z0-9]\s*:$", cleaned)
    ):
        cleaned = re.sub(r"[：:]+$", "…", cleaned)
    # 孤立全半角冒号
    if cleaned in (":", "："):
        cleaned = "…"
    # 清洗句首的多余逗号或顿号噪点 (例如 "、佐々木さんに" -> "佐々木さんに")
    cleaned = re.sub(r"^[、，,\s]+", "", cleaned)
    return cleaned


def _join_lines(
    lines: Sequence["ExtractedLine"],
    language: str = "unknown",
    vertical: bool = False,
) -> str:
    """Join line texts cleanly: vertical/CJK joins tightly, horizontal Latin inserts spaces."""
    parts = [line.text.strip() for line in lines if line.text and line.text.strip()]
    if not parts:
        return ""
    if vertical:
        return "".join(parts)

    out = parts[0]
    for nxt in parts[1:]:
        is_ascii_join = bool(
            re.search(r"[A-Za-z0-9.,!?;:'\")\]\-]$", out)
            and re.match(r"^[A-Za-z0-9(\"'\[$]", nxt)
        )
        if language == "eng" or is_ascii_join:
            if (
                len(out) >= 2
                and out.endswith("-")
                and out[-2].islower()
                and nxt[0].islower()
            ):
                out = out[:-1] + nxt
            else:
                out = f"{out} {nxt}"
        else:
            out = f"{out}{nxt}"
    return out


@dataclass
class ExtractedLine:
    """A recognized text line."""

    polygon: List[List[float]]
    text: str

    def to_dict(self) -> Dict[str, Any]:
        return {"polygon": self.polygon, "text": self.text}


@dataclass
class ExtractedBlock:
    """A recognized text block in reading order."""

    xyxy: List[int]
    language: str
    vertical: bool
    lines: List[ExtractedLine] = field(default_factory=list)

    @property
    def text(self) -> str:
        joined = _join_lines(self.lines, language=self.language, vertical=self.vertical)
        return clean_ocr_text(joined, language=self.language)

    def to_dict(self) -> Dict[str, Any]:
        return {
            "bbox": self.xyxy,
            "language": self.language,
            "vertical": self.vertical,
            "text": self.text,
            "lines": [line.to_dict() for line in self.lines],
        }


@dataclass
class PageResult:
    """Extraction result for one page."""

    source: str
    width: int
    height: int
    blocks: List[ExtractedBlock] = field(default_factory=list)

    @property
    def text(self) -> str:
        """Full page text, one block per line, in reading order."""
        return "\n".join(block.text for block in self.blocks if block.text)

    def to_dict(self) -> Dict[str, Any]:
        return {
            "source": self.source,
            "width": self.width,
            "height": self.height,
            "block_count": len(self.blocks),
            "text": self.text,
            "blocks": [block.to_dict() for block in self.blocks],
        }


def crop_polygon_region(
    image: np.ndarray,
    polygon: np.ndarray,
    pad_ratio: float = 0.12,
    min_pad: int = 2,
) -> Optional[np.ndarray]:
    """Crop the axis-aligned region around a text-line polygon."""
    poly = np.asarray(polygon, dtype=np.float32).reshape(-1, 2)
    x1, y1 = float(poly[:, 0].min()), float(poly[:, 1].min())
    x2, y2 = float(poly[:, 0].max()), float(poly[:, 1].max())
    w, h = x2 - x1, y2 - y1
    px = max(int(round(w * pad_ratio)), min_pad)
    py = max(int(round(h * pad_ratio)), min_pad)

    top = max(0, int(np.floor(y1)) - py)
    left = max(0, int(np.floor(x1)) - px)
    bottom = min(image.shape[0], int(np.ceil(y2)) + py)
    right = min(image.shape[1], int(np.ceil(x2)) + px)
    if bottom <= top or right <= left:
        return None
    return image[top:bottom, left:right]


def _recognize_all(recognizer: Any, crops: Sequence[np.ndarray],
                   on_progress=None) -> List[str]:
    """Recognize crops in one go when the recognizer supports batching."""
    if hasattr(recognizer, "recognize_many"):
        return list(map(str, recognizer.recognize_many(crops, on_progress=on_progress)))
    results = []
    total = len(crops)
    for i, crop in enumerate(crops):
        results.append(str(recognizer.recognize(crop)))
        if on_progress:
            on_progress(i + 1, total)
    return results


class MangaExtractor:
    """Detect, order and read text from manga page images.

    Supports routing detected blocks to different recognizers by language:
    ``recognizers["eng"]`` handles English blocks, ``recognizers["default"]``
    (or the legacy ``recognizer`` kwarg) handles everything else.
    """

    def __init__(
        self,
        detector: Optional[ComicTextDetector] = None,
        recognizer: Optional[Any] = None,       # legacy single-recognizer param
        recognizers: Optional[Dict[str, Any]] = None,   # lang → recognizer
        model_path: str | Path = "models/comic-text-detector.onnx",
        channel_order: str = "bgr",
    ) -> None:
        if detector is None:
            detector = ComicTextDetector(model_path, channel_order=channel_order)
        self.detector = detector
        # Build the internal recognizer dict. Legacy ``recognizer=`` wraps to "default".
        if recognizers is not None:
            self._recognizers: Dict[str, Any] = recognizers
        elif recognizer is not None:
            self._recognizers = {_DEFAULT_LANG: recognizer}
        else:
            self._recognizers = {}
        # Keep a legacy alias for code that reads ._recognizer directly.
        self._recognizer = self._recognizers.get(_DEFAULT_LANG)

    def load_recognizer(self):
        """Create the default OCR recognizer on demand."""
        if self._recognizer is None:
            from .recognizer import MangaOcrRecognizer

            self._recognizer = MangaOcrRecognizer()
        return self._recognizer

    def detect(self, image: np.ndarray) -> PageDetection:
        return self.detector.detect(image)

    def extract_blocks(self, image: np.ndarray) -> tuple[PageDetection, List[TextBlock]]:
        """Detect text and return it grouped into reading-order blocks."""
        detection = self.detector.detect(image)
        blocks = group_text_lines(
            detection.blocks,
            detection.lines,
            detection.line_scores,
            detection.mask,
            detection.width,
            detection.height,
        )
        return detection, blocks

    def extract_page(self, image: np.ndarray, source: str = "",
                     on_progress=None) -> PageResult:
        """Run the full pipeline (detection + ordering + OCR) on an image.

        ``on_progress``, if given, is called with ``(stage, done, total)``
        where *stage* is ``"detect"`` (once, after detection) or ``"ocr"``
        (repeatedly, after each recognition batch):

        * ``("detect", n_blocks, n_lines)`` – detection finished; n_blocks text
          blocks and n_lines text lines were found.
        * ``("ocr", done, total)``           – *done* of *total* lines recognised.
        """
        detection, blocks = self.extract_blocks(image)

        result_blocks: List[ExtractedBlock] = []
        # lang_slots: per-recognizer key → [(block_idx, line_idx, crop)]
        lang_slots: Dict[str, List[Tuple[int, int, np.ndarray]]] = {}
        total_crops = 0

        # When English blocks form the strict majority of a page and an English
        # recognizer is loaded, horizontal blocks mislabeled as "ja"/"unknown"
        # (common on stylized/bold webtoon bubbles) should also route to "eng".
        eng_majority = (
            "eng" in self._recognizers
            and sum(1 for b in blocks if b.language == "eng")
            > sum(1 for b in blocks if b.language != "eng")
        )

        for block in blocks:
            eff_lang = block.language
            if eng_majority and not block.vertical and eff_lang != "eng":
                eff_lang = "eng"
            extracted = ExtractedBlock(
                xyxy=list(block.xyxy),
                language=eff_lang,
                vertical=block.vertical,
            )
            # Pick the recognizer for this block's language; fall back to "default".
            rec_key = (eff_lang
                       if eff_lang in self._recognizers
                       else _DEFAULT_LANG)
            rec = self._recognizers.get(rec_key)
            for polygon in block.lines:
                extracted.lines.append(
                    ExtractedLine(
                        polygon=[[float(x), float(y)] for x, y in polygon],
                        text="",
                    )
                )
                if rec is not None:
                    crop = crop_polygon_region(image, polygon)
                    if crop is not None:
                        lang_slots.setdefault(rec_key, []).append(
                            (len(result_blocks), len(extracted.lines) - 1, crop))
                        total_crops += 1
            result_blocks.append(extracted)

        if on_progress:
            on_progress("detect", len(blocks), total_crops)

        # Run each recognizer over its own batch; progress counts across all.
        if lang_slots:
            ocr_done = 0

            def _progress(done: int, total: int) -> None:
                nonlocal ocr_done
                ocr_done += done - getattr(_progress, "_prev", 0)
                setattr(_progress, "_prev", done)
                if on_progress:
                    on_progress("ocr", ocr_done, total_crops)

            for rec_key, slot_list in lang_slots.items():
                rec = self._recognizers[rec_key]
                crops_for_rec = [crop for _, _, crop in slot_list]
                _progress._prev = 0  # type: ignore[attr-defined]
                ocr_cb = _progress if on_progress else None
                texts = _recognize_all(rec, crops_for_rec, on_progress=ocr_cb)
                for (block_index, line_index, _), text in zip(slot_list, texts):
                    blk = result_blocks[block_index]
                    blk.lines[line_index].text = clean_ocr_text(text, language=blk.language)

        return PageResult(
            source=source,
            width=detection.width,
            height=detection.height,
            blocks=result_blocks,
        )

    def redetect_region(self, image: np.ndarray, xyxy: Sequence[int]) -> "ExtractedBlock":
        """Re-detect and OCR within a user-supplied rectangle.

        Detection runs on the cropped sub-image with looser thresholds (the letterbox
        zoom improves recall on small text). If nothing is detected, the whole rectangle
        is treated as a single text line.  Always returns an ``ExtractedBlock`` (text may
        be empty if no recognizer is loaded or the crop is blank).
        """
        x1, y1, x2, y2 = (int(v) for v in xyxy)
        h, w = image.shape[:2]
        x1 = max(0, x1); y1 = max(0, y1)
        x2 = min(w, x2); y2 = min(h, y2)
        crop = image[y1:y2, x1:x2]
        if crop.size == 0:
            return ExtractedBlock(xyxy=[x1, y1, x2, y2], language="unknown", vertical=False)

        # Detect on the crop with looser thresholds for better recall.
        old_conf = self.detector.conf_thresh
        old_box  = self.detector.box_score_thresh
        self.detector.conf_thresh      = 0.2
        self.detector.box_score_thresh = 0.4
        try:
            detection = self.detector.detect(crop)
        finally:
            self.detector.conf_thresh      = old_conf
            self.detector.box_score_thresh = old_box

        ch, cw = crop.shape[:2]
        sub_blocks = group_text_lines(
            detection.blocks, detection.lines, detection.line_scores,
            detection.mask, cw, ch,
        )

        if sub_blocks:
            primary = sub_blocks[0]
            result_xyxy = [
                int(primary.xyxy[0]) + x1, int(primary.xyxy[1]) + y1,
                int(primary.xyxy[2]) + x1, int(primary.xyxy[3]) + y1,
            ]
            vertical = primary.vertical
            detected_lang = getattr(primary, "language", "unknown") or "unknown"
            line_polys: List[List[List[float]]] = []
            for blk in sub_blocks:
                for poly in blk.lines:
                    line_polys.append([[float(p[0]) + x1, float(p[1]) + y1] for p in poly])
        else:
            # Fallback: treat the entire rectangle as one line.
            result_xyxy = [x1, y1, x2, y2]
            vertical = False
            detected_lang = "eng" if ("eng" in self._recognizers and _DEFAULT_LANG not in self._recognizers) else "ja"
            line_polys = [[[float(x1), float(y1)], [float(x2), float(y1)],
                           [float(x2), float(y2)], [float(x1), float(y2)]]]

        extracted = ExtractedBlock(xyxy=result_xyxy, language=detected_lang, vertical=vertical)

        rec_key = detected_lang if detected_lang in self._recognizers else _DEFAULT_LANG
        recognizer = self._recognizers.get(rec_key, self._recognizer)
        if recognizer is not None and line_polys:
            crops = [crop_polygon_region(image, poly) for poly in line_polys]
            crops = [c for c in crops if c is not None]
            if crops:
                texts = _recognize_all(recognizer, crops)
                for poly, text in zip(line_polys, texts):
                    extracted.lines.append(ExtractedLine(
                        polygon=poly,
                        text=clean_ocr_text(text, language=detected_lang),
                    ))

        return extracted

    def extract_file(self, path: str | Path) -> PageResult:
        path = Path(path)
        image = imread(path)
        return self.extract_page(image, source=str(path))
