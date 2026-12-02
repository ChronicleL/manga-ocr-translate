"""小说工作台（novel_extract + novel_studio）单元测试。"""

from __future__ import annotations

import os
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

from manga_extract.studio.bootstrap import prepare_windows_dlls

prepare_windows_dlls()

from PySide6.QtWidgets import QApplication

from manga_extract.translation import AIConfig, TranslationConfig
from novel_extract.glossary import Glossary, GlossaryEntry
from novel_extract.parser import parse_txt
from novel_studio.appearance_popover import AppearancePopover
from novel_studio.config import APP_ICON_PATH, NOVEL_CONFIG_PATH, NovelConfig
from novel_studio.editor import _EditParagraphDialog
from novel_studio.glossary_panel import _EditGlossaryDialog
from novel_studio.main_window import NovelMainWindow
from novel_studio.project import NovelProject, Paragraph
from novel_studio.workers import NovelAITranslator
from scripts.run_launcher import _parse_direct_mode, create_launcher_dialog
from tests._studio_fakes import dispose_widget, dispose_window


def _app() -> QApplication:
    return QApplication.instance() or QApplication([])


class NovelExtractTests(unittest.TestCase):
    def test_parser_encoding_beyond_8kb_ascii_prefix(self) -> None:
        """前 8KB 为纯 ASCII 时，后续 GBK 内容仍能正确探测解码而不产生乱码。"""
        with tempfile.TemporaryDirectory() as tmp:
            path = Path(tmp) / "book.txt"
            prefix = ("A" * 80 + "\n") * 120  # > 9600 字节纯 ASCII
            body = "第一章 旅途的开始\n\n少年踏上了冒险之旅。\n"
            path.write_bytes((prefix + body).encode("gb18030"))
            chapters = parse_txt(path)
            joined = "\n".join(p for ch in chapters for p in ch.paragraphs)
            self.assertNotIn("\ufffd", joined)
            self.assertIn("少年踏上了冒险之旅。", joined)

    def test_parser_ignores_scene_dividers(self) -> None:
        """正文中的场景分隔线不会被误判为独立章节。"""
        with tempfile.TemporaryDirectory() as tmp:
            path = Path(tmp) / "novel.txt"
            content = (
                "第一章 相遇\n\n"
                "第一段内容。\n\n"
                "─────\n\n"
                "第二段内容。\n\n"
                "***\n\n"
                "第三段内容。\n"
            )
            path.write_text(content, encoding="utf-8")
            chapters = parse_txt(path)
            self.assertEqual(len(chapters), 1)
            self.assertEqual(chapters[0].title, "第一章 相遇")
            self.assertEqual(len(chapters[0].paragraphs), 5)

    def test_glossary_filter_and_update(self) -> None:
        g = Glossary()
        g.add("キリト", "桐人", "男主")
        g.add("アスナ", "亚丝娜", "女主")
        frag = g.to_prompt_fragment(["キリトは剣を抜いた。"])
        self.assertIn("キリト → 桐人（男主）", frag)
        self.assertNotIn("アスナ", frag)

        g.update("アスナ", "明日奈", "亚丝娜", "本名")
        self.assertEqual(len(g.entries), 2)
        self.assertEqual(g.entries[1].source, "明日奈")
        self.assertEqual(g.entries[1].note, "本名")


class NovelTranslatorTests(unittest.TestCase):
    def test_system_prompt_respects_target_lang_and_batch_glossary(self) -> None:
        g = Glossary()
        g.add("勇者", "勇者大人")
        g.add("魔王", "魔王陛下")
        translator = NovelAITranslator(
            config=AIConfig(api_key="dummy"),
            glossary=g,
            target_lang="en",
            source_lang="ja",
        )
        with patch.object(NovelAITranslator, "_request", side_effect=lambda items: ["Hero"] * len(items)):
            captured_prompts = []
            orig_prompt = translator.system_prompt

            def spy_request(items):
                captured_prompts.append(orig_prompt())
                return ["Hero"] * len(items)

            with patch.object(translator, "_request", side_effect=spy_request):
                translator.translate(["勇者が出発した。"])

        self.assertEqual(len(captured_prompts), 1)
        self.assertIn("翻译成English", captured_prompts[0])
        self.assertIn("勇者 → 勇者大人", captured_prompts[0])
        self.assertNotIn("魔王", captured_prompts[0])


class NovelProjectTests(unittest.TestCase):
    def test_wants_machine_translation_skips_existing_unless_overwrite(self) -> None:
        p = Paragraph(id=0, source="テスト", translation="测试")
        self.assertFalse(p.wants_machine_translation(overwrite=False))
        self.assertTrue(p.wants_machine_translation(overwrite=True))

        p.reviewed = True
        self.assertFalse(p.wants_machine_translation(overwrite=True))

        p.reviewed = False
        p.edit_translation("人工修改")
        self.assertTrue(p.translation_edited)
        self.assertFalse(p.wants_machine_translation(overwrite=True))

    def test_create_clean_existing_removes_stale_files(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            folder = Path(tmp) / "proj"
            proj = NovelProject.create(folder, "test")
            proj.add_chapter("ch1", "p1")
            proj.add_chapter("ch2", "p2")
            (folder / "data" / "002.json").write_text("{}", encoding="utf-8")

            proj2 = NovelProject.create(folder, "test2", clean_existing=True)
            proj2.add_chapter("new1", "np1")
            self.assertFalse((folder / "chapters" / "002.txt").exists())
            self.assertFalse((folder / "data" / "002.json").exists())


class NovelMainWindowTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls) -> None:
        os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")
        _app()

    def test_welcome_close_preserves_splitter_sizes(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            cfg_path = Path(tmp) / "novel_config.json"
            cfg = NovelConfig(splitter_sizes=[220, 760, 20])
            tcfg = TranslationConfig()
            win = NovelMainWindow(cfg, translation_config=tcfg)
            try:
                with patch.object(cfg, "save", lambda p=cfg_path: NovelConfig.save(cfg, cfg_path)):
                    win._save_state()
                self.assertEqual(cfg.splitter_sizes, [220, 760, 20])
            finally:
                dispose_window(_app(), win)

    def test_reader_edit_review_bilingual_and_cancel_clears_translating(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            folder = Path(tmp) / "proj"
            proj = NovelProject.create(folder, "测试小说")
            proj.add_chapter("第一章", "原文一\n\n原文二")
            paras = proj.load_paragraphs(0)
            paras[0].translation = "译文一"
            proj.save_paragraphs(0, paras)

            cfg = NovelConfig()
            tcfg = TranslationConfig()
            win = NovelMainWindow(cfg, translation_config=tcfg)
            try:
                with patch.object(cfg, "remember_project"):
                    win._load_project(folder)
                _app().processEvents()

                # 双语对照切换
                win.act_bilingual.setChecked(True)
                self.assertTrue(win.reader.is_bilingual())
                self.assertIn("原文一", win.reader._browser.toPlainText())

                # 模拟正在翻译后取消：蓝色占位必须被清空
                win.reader.set_translating({1}, True)
                self.assertIn(1, win.reader._translating_ids)
                win._cancel_translation()
                self.assertEqual(win.reader._translating_ids, set())

                # 编辑译文与标记校对
                win._on_paragraph_edited(0, "人工译文一")
                self.assertEqual(win._paragraphs[0].translation, "人工译文一")
                self.assertTrue(win._paragraphs[0].translation_edited)

                win._on_paragraph_review_toggled(0, True)
                self.assertTrue(win._paragraphs[0].reviewed)

                # 单批失败不丢弃另一并发批次，且清理失败批次的 translating 占位
                win._translate_jobs = {
                    1: (0, 0, {0}),
                    2: (0, 1, {1}),
                }
                win._translate_total = 2
                win.reader.set_translating({1}, True)
                win._on_translation_failed(2, "0:1", "network timeout")
                self.assertNotIn(1, win.reader._translating_ids)
                self.assertEqual(win._translate_failed, 1)
                self.assertIn(1, win._translate_jobs)
            finally:
                win._save_timer.stop()
                dispose_window(_app(), win)

    def test_dark_theme_startup_syncs_chapters_panel(self) -> None:
        """首次以深色模式启动时，左侧章节列表必须同步深色状态且保留 Fluent 主题样式。"""
        cfg = NovelConfig(theme="dark")
        tcfg = TranslationConfig()
        win = NovelMainWindow(cfg, translation_config=tcfg)
        try:
            self.assertTrue(win._is_dark)
            self.assertTrue(win.chapters_panel._dark)
            # 确认未用自定义滚动条 QSS 覆盖破坏 qfluentwidgets.ListWidget 的内置主题 QSS
            self.assertIn("ListWidget", win.chapters_panel._list.styleSheet())
        finally:
            dispose_window(_app(), win)

    def test_appearance_presets_weight_color_and_dark_dialogs(self) -> None:
        """测试羊皮纸/浅绿护眼全窗口背景、字号/字重/行距真实渲染，以及深色模式下的弹窗样式。"""
        cfg = NovelConfig(
            theme="dark",
            reader_bg_preset="green",
            reader_font_size=22,
            reader_font_weight=500,
            reader_line_height=2.25,
            reader_text_color="#123456",
        )
        raw = cfg.to_dict()
        loaded = NovelConfig.from_dict(raw)
        self.assertEqual(loaded.reader_bg_preset, "green")
        self.assertEqual(loaded.reader_font_size, 22)
        self.assertEqual(loaded.reader_font_weight, 500)
        self.assertAlmostEqual(loaded.reader_line_height, 2.25)
        self.assertEqual(loaded.reader_text_color, "#123456")

        win = NovelMainWindow(loaded, translation_config=TranslationConfig())
        try:
            # 浅绿护眼：整个窗口背景与侧栏卡片协同变色，不再只变阅读框
            self.assertEqual(win.reader.current_bg_color(), "#d7ebd9")
            self.assertIn("#c3dec6", win.styleSheet())
            self.assertIn("#cde5d0", win.styleSheet())
            self.assertFalse(win._is_dark)  # 浅色护眼纸张同步控件为浅色模式

            win.reader.load_paragraphs([Paragraph(id=0, source="测试原文", translation="测试译文")], title="第一章")
            # 检查 QTextDocument 中正文段落的真实渲染字号与粗细
            doc = win.reader._browser.document()
            para_block = doc.begin().next()  # block 0 是章节标题 h2，block 1 是正文段落
            char_fmt = para_block.begin().fragment().charFormat()
            self.assertEqual(char_fmt.font().pixelSize(), 22)
            self.assertEqual(char_fmt.font().weight(), 500)

            pop = AppearancePopover(loaded, win._accent, win)
            try:
                pop._select_bg("parchment")
                win._on_appearance_changed()
                self.assertEqual(loaded.reader_bg_preset, "parchment")
                self.assertEqual(loaded.reader_text_color, "")
                self.assertEqual(win.reader.current_bg_color(), "#f4ecd8")
                self.assertIn("#e8dec4", win.styleSheet())

                pop._select_weight(700)
                pop._step_size(2)
                pop._select_line_height(1.65)
                pop._select_color("#433422")
                win._on_appearance_changed()
                self.assertEqual(win.reader._font_weight, 700)
                self.assertEqual(win.reader._font_size, 24)
                self.assertEqual(win.reader._text_color, "#433422")

                para_block2 = win.reader._browser.document().begin().next()
                char_fmt2 = para_block2.begin().fragment().charFormat()
                self.assertEqual(char_fmt2.font().pixelSize(), 24)
                self.assertEqual(char_fmt2.font().weight(), 700)
            finally:
                dispose_widget(_app(), pop)

            # 切回深夜主题以测试深色弹窗
            win._set_theme("dark")
            edit_dlg = _EditParagraphDialog("原文", "译文", win)
            g_dlg = _EditGlossaryDialog(GlossaryEntry("a", "b"), win)
            try:
                self.assertIn("#202020", edit_dlg.styleSheet())
                self.assertIn("#202020", g_dlg.styleSheet())
            finally:
                dispose_widget(_app(), edit_dlg)
                dispose_widget(_app(), g_dlg)
        finally:
            dispose_window(_app(), win)

    def test_titlebar_clickable_topmost_and_colors_match_paper(self) -> None:
        """验证 32px 紧凑标题栏置顶可点击、颜色随纸张对齐，且工具栏按钮高度统一。"""
        cfg = NovelConfig(reader_bg_preset="parchment")
        win = NovelMainWindow(cfg, translation_config=TranslationConfig())
        try:
            win.show()
            _app().processEvents()
            self.assertEqual(win.titleBar.height(), 32)
            self.assertIn("#e8dec4", win.titleBar.styleSheet())
            # 确认右上角关闭按钮处于最顶层可命中，不被 central widget 遮挡
            close_pos = win.titleBar.closeBtn.mapTo(win, win.titleBar.closeBtn.rect().center())
            self.assertIs(win.childAt(close_pos), win.titleBar.closeBtn)
            # 确认图标与配置路径正确指向仓库根目录
            self.assertTrue(APP_ICON_PATH.is_file())
            self.assertEqual(NOVEL_CONFIG_PATH.parent, Path(__file__).resolve().parent.parent)
            self.assertFalse(win.titleBar.iconLabel.pixmap().isNull())
            # 确认顶部工具栏透明按钮高度一致
            self.assertEqual(win.translate_button.sizeHint().height(), win.settings_button.sizeHint().height())
        finally:
            dispose_window(_app(), win)


class LauncherTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls) -> None:
        os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")
        _app()

    def test_parse_direct_mode(self) -> None:
        self.assertEqual(_parse_direct_mode(["run_launcher.py"]), "")
        self.assertEqual(_parse_direct_mode(["run_launcher.py", "--novel"]), "novel")
        self.assertEqual(_parse_direct_mode(["run_launcher.py", "--manga"]), "manga")
        self.assertEqual(_parse_direct_mode(["run_launcher.py", "--selftest", "out.txt"]), "manga")

    def test_launcher_dialog_selection_and_single_bat(self) -> None:
        root = Path(__file__).resolve().parent.parent
        self.assertTrue((root / "run.bat").is_file())
        self.assertFalse((root / "run_studio.bat").exists())
        self.assertFalse((root / "run_novel.bat").exists())
        self.assertFalse((root / "run_gui.bat").exists())

        dlg = create_launcher_dialog()
        try:
            dlg.show()
            _app().processEvents()
            self.assertTrue(dlg.titleBar.minBtn.isHidden())
            self.assertTrue(dlg.titleBar.maxBtn.isHidden())
            close_pos = dlg.titleBar.closeBtn.mapTo(dlg, dlg.titleBar.closeBtn.rect().center())
            self.assertIs(dlg.childAt(close_pos), dlg.titleBar.closeBtn)
            self.assertFalse(dlg.titleBar.iconLabel.pixmap().isNull())

            # 确认背景像素明暗与 _dark 一致（避开左上角图标区域取样）
            bg_px = dlg.grab().toImage().pixelColor(3, 3)
            if dlg._dark:
                self.assertLess(bg_px.red(), 60)
            else:
                self.assertGreater(bg_px.red(), 200)

            dlg._pick("novel")
            self.assertEqual(dlg.choice, "novel")
            self.assertEqual(dlg.result(), dlg.DialogCode.Accepted)
            dlg._pick("manga")
            self.assertEqual(dlg.choice, "manga")
        finally:
            dispose_widget(_app(), dlg)


if __name__ == "__main__":
    unittest.main()
