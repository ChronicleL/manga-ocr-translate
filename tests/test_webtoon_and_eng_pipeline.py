"""Tests for long-strip tiled detection, English OCR/line-joining, webtoon reading order,
auto source-language translation inference, and the continuous webtoon scroll reader."""

from __future__ import annotations

import json
import os
import sys
import unittest
from pathlib import Path
from types import SimpleNamespace
from unittest import mock

import numpy as np

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))
sys.path.insert(0, str(ROOT / "tests"))
os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")

try:
    from manga_extract.studio.bootstrap import prepare_windows_dlls

    prepare_windows_dlls()
    from PySide6.QtCore import QPointF, Qt
    from PySide6.QtWidgets import QApplication

    from _studio_fakes import FakeExtractor, FakeTranslator, dispose_window, make_engine, tempdir, wait_until

    HAVE_QT = True
except Exception:  # pragma: no cover
    HAVE_QT = False

SAMPLES = [ROOT / "samples" / "1.png", ROOT / "samples" / "2.png"]
HAVE_SAMPLES = all(p.is_file() for p in SAMPLES)


class TiledDetectorTests(unittest.TestCase):
    def test_long_strip_triggers_tiled_detection_and_deduplicates(self):
        from manga_extract.detector import (
            ComicTextDetector,
            PageDetection,
            TextBlockDetection,
        )

        det = object.__new__(ComicTextDetector)
        det.input_size = 1024
        det.nms_iou_thresh = 0.35

        seen_slices = []

        def fake_single(tile):
            th, tw = tile.shape[:2]
            seen_slices.append((tw, th))
            # Return a synthetic bubble inside each tile at y=200..300
            blk = TextBlockDetection(xyxy=(100, 200, 400, 300), language="eng", confidence=0.9)
            line = np.array([[[110, 210], [390, 210], [390, 290], [110, 290]]], dtype=np.float32)
            scores = np.array([0.95], dtype=np.float32)
            mask = np.zeros((th, tw), dtype=np.uint8)
            mask[210:290, 110:390] = 255
            return PageDetection(tw, th, [blk], line, scores, mask)

        det._detect_single = fake_single
        tall_img = np.zeros((4000, 900, 3), dtype=np.uint8)
        result = det.detect(tall_img)

        self.assertGreater(len(seen_slices), 1, "Tall strip should be split into multiple tiles")
        self.assertEqual(result.width, 900)
        self.assertEqual(result.height, 4000)
        self.assertGreaterEqual(len(result.blocks), 2)
        self.assertEqual(result.mask.shape, (4000, 900))

    def test_dedup_prefers_unclipped_box_over_clipped_fragment(self):
        from manga_extract.detector import _dedup_tiled_blocks

        clipped_frag = ((100, 980, 400, 1024), "eng", 0.99, True)
        full_box = ((100, 980, 400, 1140), "eng", 0.85, False)
        kept = _dedup_tiled_blocks([clipped_frag, full_box])
        self.assertEqual(len(kept), 1)
        self.assertEqual(kept[0].xyxy, (100, 980, 400, 1140))

    def test_normal_page_uses_single_pass(self):
        from manga_extract.detector import ComicTextDetector, PageDetection

        det = object.__new__(ComicTextDetector)
        det.input_size = 1024
        called = {"single": 0, "tiled": 0}

        def fake_single(img):
            called["single"] += 1
            return PageDetection(img.shape[1], img.shape[0], [], np.zeros((0, 4, 2), np.float32),
                                 np.zeros((0,), np.float32), np.zeros(img.shape[:2], np.uint8))

        def fake_tiled(img):
            called["tiled"] += 1
            return fake_single(img)

        det._detect_single = fake_single
        det._detect_tiled = fake_tiled
        det.detect(np.zeros((1400, 1000, 3), dtype=np.uint8))
        self.assertEqual(called["single"], 1)
        self.assertEqual(called["tiled"], 0)


class EnglishOcrAndPipelineTests(unittest.TestCase):
    def test_english_lines_joined_with_spaces_and_colon_preserved(self):
        from manga_extract.pipeline import ExtractedBlock, ExtractedLine, clean_ocr_text

        blk = ExtractedBlock(
            xyxy=[0, 0, 300, 150],
            language="eng",
            vertical=False,
            lines=[
                ExtractedLine(polygon=[], text="HIS PLAY STYLE REVOLVES"),
                ExtractedLine(polygon=[], text="ENTIRELY AROUND CHASING"),
                ExtractedLine(polygon=[], text="MOMENTARY THRILLS."),
            ],
        )
        self.assertEqual(
            blk.text,
            "HIS PLAY STYLE REVOLVES ENTIRELY AROUND CHASING MOMENTARY THRILLS.",
        )

        # English trailing colon must NOT be turned into ellipsis
        self.assertEqual(
            clean_ocr_text("AND THIS WAS AGNUS'S ASSESSMENT:", language="eng"),
            "AND THIS WAS AGNUS'S ASSESSMENT:",
        )
        # Fullwidth ASCII in English blocks normalizes to halfwidth
        self.assertEqual(clean_ocr_text("ＡＧＮＵＳ．", language="eng"), "AGNUS.")
        # Japanese trailing colon still converts to ellipsis
        self.assertEqual(clean_ocr_text("そんな：", language="ja"), "そんな…")

    def test_eng_majority_page_routes_horizontal_mislabeled_blocks_to_eng(self):
        from manga_extract.pipeline import MangaExtractor

        calls = {"default": [], "eng": []}

        class FakeRec:
            def __init__(self, key):
                self.key = key

            def recognize_many(self, images, on_progress=None):
                calls[self.key].extend(images)
                return ["TEXT"] * len(images)

        with mock.patch("manga_extract.pipeline.crop_polygon_region",
                        return_value=np.zeros((10, 10, 3), dtype=np.uint8)), \
             mock.patch("manga_extract.pipeline.group_text_lines") as mock_group:
            mock_group.return_value = [
                SimpleNamespace(xyxy=[0, 0, 100, 50], language="eng", vertical=False,
                                lines=[[[0, 0], [100, 0], [100, 50], [0, 50]]]),
                SimpleNamespace(xyxy=[0, 60, 100, 110], language="eng", vertical=False,
                                lines=[[[0, 60], [100, 60], [100, 110], [0, 110]]]),
                SimpleNamespace(xyxy=[0, 120, 100, 170], language="ja", vertical=False,
                                lines=[[[0, 120], [100, 120], [100, 170], [0, 170]]]),
            ]
            ext = MangaExtractor(
                detector=SimpleNamespace(
                    conf_thresh=0.4, box_score_thresh=0.6,
                    detect=lambda img: SimpleNamespace(
                        blocks=[], lines=[], line_scores=[], mask=None, width=100, height=200)),
                recognizers={"default": FakeRec("default"), "eng": FakeRec("eng")},
            )
            res = ext.extract_page(np.zeros((200, 100, 3), dtype=np.uint8))

        self.assertEqual(len(calls["eng"]), 3)
        self.assertEqual(len(calls["default"]), 0)
        self.assertEqual([b.language for b in res.blocks], ["eng", "eng", "eng"])

    def test_trocr_recognizer_uses_trocr_processor_and_images_kwarg(self):
        from manga_extract.recognizer import TrOCRRecognizer

        captured = {}

        class FakeProc:
            def __call__(self, *args, **kwargs):
                captured["args"] = args
                captured["kwargs"] = kwargs
                imgs = kwargs.get("images")
                n = len(imgs) if isinstance(imgs, list) else 1
                return SimpleNamespace(pixel_values=FakeTensor(n))

            def batch_decode(self, gen, skip_special_tokens=True):
                return ["AGNUS."] * len(gen)

        class FakeTensor:
            def __init__(self, n=1):
                self.n = n

            def to(self, _dev):
                return self

        class FakeModel:
            device = "cpu"

            def to(self, _dev):
                return self

            def eval(self):
                return self

            def generate(self, pv, max_new_tokens=300):
                return [[1, 2]] * pv.n

        with mock.patch("transformers.TrOCRProcessor.from_pretrained", return_value=FakeProc()), \
             mock.patch("transformers.VisionEncoderDecoderModel.from_pretrained", return_value=FakeModel()):
            rec = TrOCRRecognizer("microsoft/trocr-base-printed", device="cpu", batch_size=2)
            out = rec.recognize(np.zeros((20, 60, 3), dtype=np.uint8))
            self.assertEqual(out, "AGNUS.")
            self.assertEqual(captured["args"], ())
            self.assertIn("images", captured["kwargs"])
            self.assertNotIn("padding", captured["kwargs"])

            out_batch = rec.recognize_many([
                np.zeros((20, 60, 3), dtype=np.uint8),
                np.zeros((20, 60, 3), dtype=np.uint8),
            ])
            self.assertEqual(out_batch, ["AGNUS.", "AGNUS."])
            self.assertNotIn("padding", captured["kwargs"])


class WebtoonReadingOrderTests(unittest.TestCase):
    def test_webtoon_sorts_strictly_top_to_bottom_and_horizontal_ties(self):
        from manga_extract.reading_order import TextBlock, _sort_blocks

        # 900x16000 strip: blocks placed across what would be one giant 4000px grid cell
        b_top_right = TextBlock(xyxy=[500, 300, 800, 420], language="eng")
        b_top_left = TextBlock(xyxy=[100, 310, 400, 430], language="eng")
        b_mid = TextBlock(xyxy=[100, 1200, 400, 1320], language="eng")
        b_low_right = TextBlock(xyxy=[500, 2600, 800, 2720], language="eng")
        b_very_low_left = TextBlock(xyxy=[100, 3400, 400, 3520], language="eng")

        ordered = _sort_blocks(
            [b_very_low_left, b_top_right, b_low_right, b_mid, b_top_left],
            im_w=900,
            im_h=16000,
        )
        # Same row (300/310) sorts left-to-right for English, then strictly descending by y
        self.assertEqual(
            ordered,
            [b_top_left, b_top_right, b_mid, b_low_right, b_very_low_left],
        )


class AutoSourceLanguageTranslationTests(unittest.TestCase):
    def test_infer_source_lang_detects_english_even_when_fallback_is_ja(self):
        from manga_extract.translation import AIConfig, AITranslator, infer_source_lang

        items = ["AGNUS.", "HE IS TRULY TALENT INCARNATE."]
        self.assertEqual(infer_source_lang(items, "ja"), "en")
        # Stray Japanese hallucination inside an overwhelmingly English batch still infers "en"
        self.assertEqual(infer_source_lang(items + ["いつも"], "ja"), "en")
        self.assertEqual(infer_source_lang(["佐々木さんに"], "ja"), "ja")
        self.assertEqual(infer_source_lang(["안녕하세요"], "ja"), "ko")

        captured = {}

        def fake_post(url, payload, headers, timeout):
            captured["sys"] = payload["messages"][0]["content"]
            return {"choices": [{"message": {"content": json.dumps({"translations": ["亚格努斯。", "他真是天才的化身。"]}, ensure_ascii=False)}}]}

        cfg = AIConfig(prompt="你负责日文漫画对白的专业汉化。", api_key="sk-test")
        translator = AITranslator(cfg, source_lang="ja")
        with mock.patch("manga_extract.translation._http_post_json", side_effect=fake_post):
            out = translator.translate(items)

        self.assertEqual(out, ["亚格努斯。", "他真是天才的化身。"])
        self.assertIn("英文漫画翻译", captured["sys"])
        self.assertIn("忽略风格说明中提及的日文字样", captured["sys"])


@unittest.skipUnless(HAVE_QT and HAVE_SAMPLES, "PySide6 or sample images missing")
class WebtoonReaderWindowTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.app = QApplication.instance() or QApplication([])

    def setUp(self):
        self.tmp = tempdir(self)

    def _make_window(self, pages: int = 2):
        from manga_extract.studio.config import StudioConfig
        from manga_extract.studio.main_window import MainWindow
        from manga_extract.studio.project import Project
        from manga_extract.translation import TranslationConfig

        extractor = FakeExtractor()
        engine = make_engine(extractor)
        self.addCleanup(engine.stop)
        tconfig = TranslationConfig()
        tconfig.build_translator = lambda: FakeTranslator()
        window = MainWindow(
            StudioConfig(auto_recognize=True),
            engine=engine,
            translation_config=tconfig,
            translate_config_path=self.tmp / "translate_config.json",
        )
        self.addCleanup(dispose_window, self.app, window)
        self.addCleanup(window.overlay.shutdown)
        self.addCleanup(window.translator.stop)
        self.assertTrue(wait_until(self.app, lambda: window._engine_ready))

        project = Project.create(self.tmp / "p")
        window.project = project
        window._enter_project()
        window.import_paths([str(p) for p in SAMPLES[:pages]])
        ids = [p.id for p in project.pages]
        self.assertTrue(wait_until(self.app, lambda: all(project.load_page(i) is not None for i in ids)))
        return window, project, ids

    def test_toggle_webtoon_mode_populates_pages_and_jumps_back_on_double_click(self):
        window, project, ids = self._make_window(pages=2)
        window.show()
        self.app.processEvents()

        window.set_webtoon_mode(True)
        self.app.processEvents()
        self.assertTrue(window._webtoon_mode)
        self.assertEqual(window.centre_stack.currentIndex(), 1)
        self.assertEqual(window.webtoon.page_count(), 2)

        # Focus toggle hides left/right sidebars and restores on exit
        window.webtoon.bar.focus_button.setChecked(True)
        self.app.processEvents()
        self.assertFalse(window._left_pane.isVisible())
        self.assertFalse(window._right_pane.isVisible())

        # Double-clicking page 2 exits webtoon mode and selects page 2
        window._on_webtoon_page_activated(ids[1], 15, 25)
        self.app.processEvents()
        self.assertFalse(window._webtoon_mode)
        self.assertEqual(window.centre_stack.currentIndex(), 0)
        self.assertEqual(window.pages.current_id(), ids[1])
        self.assertTrue(window._left_pane.isVisible())
        self.assertTrue(window._right_pane.isVisible())

    def test_webtoon_overlay_toggle_syncs_with_window_and_renders_translated_page(self):
        window, project, ids = self._make_window(pages=1)
        window.translate_current()
        self.assertTrue(wait_until(self.app, lambda: not window._translate_jobs))

        window.set_webtoon_mode(True)
        window.webtoon.bar.overlay_button.setChecked(True)
        self.app.processEvents()

        self.assertTrue(window._overlay_pref)
        self.assertTrue(wait_until(self.app, lambda: ids[0] in window._overlay_cache, timeout=5.0))
        self.assertIsNotNone(window.webtoon._by_id[ids[0]]._overlay_image)


if __name__ == "__main__":
    unittest.main()
