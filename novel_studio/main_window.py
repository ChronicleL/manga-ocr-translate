"""小说翻译工作台主窗口（对齐漫画版 UI 框架）。"""

from __future__ import annotations

import itertools
from pathlib import Path
from typing import Dict, List, Optional, Set, Tuple

from PySide6.QtCore import QByteArray, Qt, QTimer
from PySide6.QtGui import QColor, QIcon, QKeySequence, QShortcut
from PySide6.QtWidgets import (
    QFileDialog,
    QFrame,
    QHBoxLayout,
    QSplitter,
    QStackedWidget,
    QVBoxLayout,
    QWidget,
)
from qframelesswindow import FramelessMainWindow, StandardTitleBar
from qfluentwidgets import (
    Action,
    BodyLabel,
    CaptionLabel,
    FluentIcon as FIF,
    IndeterminateProgressBar,
    InfoBar,
    InfoBarPosition,
    PrimaryPushButton,
    PushButton,
    RoundMenu,
    StrongBodyLabel,
    Theme,
    TitleLabel,
    TransparentDropDownPushButton,
    TransparentPushButton,
    TransparentTogglePushButton,
    isDarkTheme,
    qconfig,
    setTheme,
    setThemeColor,
)

from manga_extract.studio.config import TRANSLATE_CONFIG_PATH
from manga_extract.studio.settings_dialog import SettingsDialog, apply_translation_settings
from manga_extract.studio.ui_common import BG_DARK, BG_LIGHT, system_accent
from manga_extract.translation import TranslationConfig

from novel_extract.chunker import make_chunks
from novel_extract.parser import parse_txt
from .appearance_popover import AppearancePopover
from .chapters_panel import ChaptersPanel
from .config import APP_ICON_PATH, READER_BG_PRESETS, NovelConfig
from .editor import ReadingPane
from .glossary_panel import GlossaryPanel
from .project import NovelProject, Paragraph, ProjectError
from .workers import TranslationWorker, build_novel_translator

_THEMES = {"auto": Theme.AUTO, "light": Theme.LIGHT, "dark": Theme.DARK}
_THEME_LABELS = {"auto": "跟随系统", "light": "浅色", "dark": "深色"}


def _resolve_dark(theme_key: str) -> bool:
    """把配置的主题字符串转为 bool，auto 时读 Windows 注册表（同步可靠）。

    不依赖 qfluentwidgets 的 isDarkTheme()，避免 setTheme() 后初始化时序问题。
    """
    if theme_key == "dark":
        return True
    if theme_key == "light":
        return False
    # auto：直接读注册表，不走 Qt 信号链路
    try:
        import winreg
        with winreg.OpenKey(
            winreg.HKEY_CURRENT_USER,
            r"SOFTWARE\Microsoft\Windows\CurrentVersion\Themes\Personalize",
        ) as key:
            value, _ = winreg.QueryValueEx(key, "AppsUseLightTheme")
            return value == 0   # 0 = 深色模式
    except Exception:
        return isDarkTheme()


def _pane(parent=None, name="pane") -> QFrame:
    frame = QFrame(parent)
    frame.setObjectName(name)
    return frame


def _tool_group(parent: QWidget) -> tuple[QFrame, QHBoxLayout]:
    """创建顶部工具栏功能分组胶囊容器，组内放置全透明扁平按钮。"""
    box = QFrame(parent)
    box.setObjectName("toolGroup")
    row = QHBoxLayout(box)
    row.setContentsMargins(3, 2, 3, 2)
    row.setSpacing(2)
    return box, row


class WelcomePage(QWidget):
    def __init__(self, parent=None):
        super().__init__(parent)
        self.import_button = PrimaryPushButton(FIF.DOCUMENT, "导入 txt 文件", self)
        self.open_button = PushButton(FIF.FOLDER, "打开已有项目", self)
        self._recent_box = QVBoxLayout()
        self._recent_title = StrongBodyLabel("最近项目", self)
        self._recent_title.hide()
        self._recent_buttons: List[PushButton] = []
        self.recentChosen = None

        buttons = QHBoxLayout()
        buttons.setSpacing(12)
        buttons.addWidget(self.import_button)
        buttons.addWidget(self.open_button)
        buttons.addStretch(1)

        column = QVBoxLayout()
        column.setSpacing(10)
        column.addWidget(TitleLabel("小说翻译工作台", self))
        column.addWidget(BodyLabel("导入 txt 文件，AI 翻译，导出双语或纯译文。", self))
        column.addSpacing(14)
        column.addLayout(buttons)
        column.addSpacing(22)
        column.addWidget(self._recent_title)
        column.addLayout(self._recent_box)

        holder = QWidget(self)
        holder.setLayout(column)
        holder.setMaximumWidth(520)

        outer = QHBoxLayout(self)
        outer.addStretch(1)
        outer.addWidget(holder, 0, Qt.AlignmentFlag.AlignVCenter)
        outer.addStretch(1)

    def set_recent(self, folders: List[str]) -> None:
        for btn in self._recent_buttons:
            self._recent_box.removeWidget(btn)
            btn.deleteLater()
        self._recent_buttons.clear()
        self._recent_title.setVisible(bool(folders))
        for folder in folders:
            path = Path(folder)
            if not path.is_dir():
                continue
            btn = PushButton(FIF.FOLDER, path.name, self)
            btn.clicked.connect(lambda _=False, f=folder: self.recentChosen and self.recentChosen(f))
            self._recent_box.addWidget(btn)
            self._recent_buttons.append(btn)


class NovelMainWindow(FramelessMainWindow):
    def __init__(self, config: NovelConfig,
                 translation_config: Optional[TranslationConfig] = None) -> None:
        super().__init__()
        self.setTitleBar(StandardTitleBar(self))
        self._config = config
        self._translation_config = (translation_config or
                                    TranslationConfig.load(TRANSLATE_CONFIG_PATH))
        self._project: Optional[NovelProject] = None
        self._current_chapter: int = -1
        self._paragraphs: List[Paragraph] = []
        self._save_timer = QTimer(self)
        self._save_timer.setSingleShot(True)
        self._save_timer.setInterval(800)
        self._save_timer.timeout.connect(self._auto_save)

        # 翻译调度：job_id -> (ch_idx, chunk_id, responsible_para_ids)
        self._translator_worker = TranslationWorker()
        self._translate_jobs: Dict[int, Tuple[int, int, Set[int]]] = {}
        self._job_counter = itertools.count(1)
        self._translate_total = 0
        self._translate_done = 0
        self._translate_failed = 0
        self._last_translate_error = ""

        self.setWindowTitle("小说翻译工作台")
        self.resize(1280, 800)
        self.setMinimumSize(900, 600)

        self._syncing_theme = False
        self._is_dark: bool = self._resolve_effective_dark()
        setTheme(Theme.DARK if self._is_dark else Theme.LIGHT)
        self._accent = QColor(system_accent())
        setThemeColor(self._accent)
        self._appearance_popover: Optional[AppearancePopover] = None
        self._build_ui()
        qconfig.themeChanged.connect(self._on_theme_changed)
        self._restore_geometry()
        self._connect_workers()
        self.welcome.set_recent(self._existing_recent())
        if APP_ICON_PATH.is_file():
            icon = QIcon(str(APP_ICON_PATH))
            self.setWindowIcon(icon)
            self.titleBar.setIcon(icon)
        self.titleBar.setTitle(self.windowTitle())
        self._push_reader_appearance()

    # -- 构建 UI --------------------------------------------------------
    def _build_ui(self) -> None:
        central = QWidget(self)
        self.setCentralWidget(central)
        # 必须在 setCentralWidget 之后置顶 titleBar，否则 central 会遮挡右上角三键点击
        self.titleBar.raise_()

        root = QVBoxLayout(central)
        root.setContentsMargins(0, self.titleBar.height(), 0, 0)
        root.setSpacing(0)

        self.project_label = StrongBodyLabel("", self)
        self.project_label.hide()

        # 组 1：项目文件
        grp_file, row_file = _tool_group(self)
        self.act_import = TransparentPushButton(FIF.DOCUMENT, "导入 txt", grp_file)
        self.act_import.clicked.connect(self._import_txt)
        self.act_open = TransparentPushButton(FIF.FOLDER, "打开项目", grp_file)
        self.act_open.clicked.connect(self._open_project)
        self.act_close = TransparentPushButton(FIF.CLOSE, "关闭项目", grp_file)
        self.act_close.clicked.connect(self._close_project)
        self.act_close.setVisible(False)
        for w in (self.act_import, self.act_open, self.act_close):
            row_file.addWidget(w)

        # 组 2：翻译、校对与导出
        grp_work, row_work = _tool_group(self)
        self.translate_button = TransparentDropDownPushButton(FIF.LANGUAGE, "翻译", grp_work)
        translate_menu = RoundMenu(parent=self)
        act_chapter = Action(FIF.PLAY, "翻译本章")
        act_chapter.triggered.connect(lambda: self._translate_chapter(overwrite=False))
        act_retranslate = Action(FIF.UPDATE, "重译本章（保留已校对）")
        act_retranslate.triggered.connect(lambda: self._translate_chapter(overwrite=True))
        act_all = Action(FIF.SYNC, "翻译全书")
        act_all.triggered.connect(self._translate_all)
        translate_menu.addActions([act_chapter, act_retranslate, act_all])
        self.translate_button.setMenu(translate_menu)

        self.act_cancel = TransparentPushButton(FIF.CANCEL, "取消", grp_work)
        self.act_cancel.clicked.connect(self._cancel_translation)
        self.act_cancel.setVisible(False)

        self.act_review_chapter = TransparentPushButton(FIF.ACCEPT, "校对本章", grp_work)
        self.act_review_chapter.clicked.connect(self._toggle_chapter_reviewed)

        self.export_button = TransparentDropDownPushButton(FIF.SAVE, "导出", grp_work)
        export_menu = RoundMenu(parent=self)
        act_bilingual = Action(FIF.DOCUMENT, "双语对照 txt…")
        act_bilingual.triggered.connect(lambda: self._export_txt(bilingual=True))
        act_translated = Action(FIF.SAVE_AS, "纯译文 txt…")
        act_translated.triggered.connect(lambda: self._export_txt(bilingual=False))
        export_menu.addActions([act_bilingual, act_translated])
        self.export_button.setMenu(export_menu)
        for w in (self.translate_button, self.act_cancel, self.act_review_chapter, self.export_button):
            row_work.addWidget(w)

        # 组 3：阅读视图
        grp_view, row_view = _tool_group(self)
        self.act_bilingual = TransparentTogglePushButton(FIF.VIEW, "双语对照", grp_view)
        self.act_bilingual.toggled.connect(self._toggle_bilingual)

        self.act_glossary = TransparentTogglePushButton(FIF.BOOK_SHELF, "术语表", grp_view)
        self.act_glossary.setChecked(self._config.right_panel_visible)
        self.act_glossary.toggled.connect(self._toggle_right_panel)

        self.act_focus_mode = TransparentTogglePushButton(FIF.FULL_SCREEN, "专注", grp_view)
        self.act_focus_mode.toggled.connect(self._toggle_focus_mode)
        for w in (self.act_bilingual, self.act_glossary, self.act_focus_mode):
            row_view.addWidget(w)

        # 组 4：外观与设置（靠右）
        grp_pref, row_pref = _tool_group(self)
        self.appearance_button = TransparentPushButton(FIF.BRUSH, "阅读外观", grp_pref)
        self.appearance_button.clicked.connect(self._open_appearance)
        self.settings_button = TransparentPushButton(FIF.SETTING, "设置", grp_pref)
        self.settings_button.clicked.connect(self._open_settings)
        self.theme_button = TransparentDropDownPushButton(FIF.PALETTE, "主题", grp_pref)
        theme_menu = RoundMenu(parent=self)
        for key, label in _THEME_LABELS.items():
            action = Action(label)
            action.triggered.connect(lambda _=False, k=key: self._set_theme(k))
            theme_menu.addAction(action)
        self.theme_button.setMenu(theme_menu)
        for w in (self.appearance_button, self.settings_button, self.theme_button):
            row_pref.addWidget(w)

        bar_row = QHBoxLayout()
        bar_row.setContentsMargins(14, 4, 14, 8)
        bar_row.setSpacing(8)
        bar_row.addWidget(self.project_label)
        bar_row.addWidget(grp_file)
        bar_row.addWidget(grp_work)
        bar_row.addWidget(grp_view)
        bar_row.addStretch(1)
        bar_row.addWidget(grp_pref)
        root.addLayout(bar_row)

        # 欢迎页 / 工作区（QStackedWidget）
        self.stack = QStackedWidget(self)
        self.welcome = WelcomePage(self)
        self.welcome.import_button.clicked.connect(self._import_txt)
        self.welcome.open_button.clicked.connect(self._open_project)
        self.welcome.recentChosen = self._load_project
        self.stack.addWidget(self.welcome)
        self.stack.addWidget(self._build_workspace())
        root.addWidget(self.stack, 1)

        # 状态栏（和漫画工作台一样，把进度条精巧放在状态栏）
        status = QWidget(self)
        status_row = QHBoxLayout(status)
        status_row.setContentsMargins(16, 4, 16, 8)
        status_row.setSpacing(12)
        self.status_left = CaptionLabel("就绪", self)
        self._progress_bar = IndeterminateProgressBar(self)
        self._progress_bar.setFixedWidth(110)
        self._progress_bar.hide()
        self.status_right = CaptionLabel("", self)
        status_row.addWidget(self.status_left, 1)
        status_row.addWidget(self._progress_bar, 0, Qt.AlignmentFlag.AlignVCenter)
        status_row.addWidget(self.status_right)
        root.addWidget(status)

    def _build_workspace(self) -> QWidget:
        holder = QWidget(self)
        layout = QHBoxLayout(holder)
        layout.setContentsMargins(12, 0, 12, 0)

        self.splitter = QSplitter(Qt.Orientation.Horizontal, holder)
        self.splitter.setHandleWidth(8)
        self.splitter.setChildrenCollapsible(False)

        # 左：章节列表
        left = _pane(self.splitter)
        left_layout = QVBoxLayout(left)
        left_layout.setContentsMargins(0, 0, 0, 6)
        self.chapters_panel = ChaptersPanel(left)
        self.chapters_panel.chapterSelected.connect(self._on_chapter_selected)
        left_layout.addWidget(self.chapters_panel)
        self._left_pane = left

        # 中：阅读视图
        centre = _pane(self.splitter, "readerPane")
        centre_layout = QVBoxLayout(centre)
        centre_layout.setContentsMargins(1, 1, 1, 1)
        self.reader = ReadingPane(centre)
        centre_layout.addWidget(self.reader)

        # 右：术语表（由顶部「术语表」按钮控制显隐，折叠时完全隐藏不留窄条）
        right = _pane(self.splitter)
        right_inner = QVBoxLayout(right)
        right_inner.setContentsMargins(0, 0, 0, 0)
        right_inner.setSpacing(0)

        self.glossary_panel = GlossaryPanel(right)
        self.glossary_panel.show_message("导入项目后，在这里维护人名、地名等术语的固定译法。")
        right_inner.addWidget(self.glossary_panel, 1)
        self._right_pane = right

        self.splitter.addWidget(left)
        self.splitter.addWidget(centre)
        self.splitter.addWidget(right)
        self.splitter.setStretchFactor(0, 0)
        self.splitter.setStretchFactor(1, 1)
        self.splitter.setStretchFactor(2, 0)

        # 根据配置决定右栏初始状态
        if self._config.right_panel_visible:
            w = max(240, self._config.right_panel_width)
            saved = self._config.splitter_sizes
            if len(saved) == 3 and saved[2] >= 240:
                self.splitter.setSizes(saved)
            else:
                self.splitter.setSizes([230, 770, w])
            right.setVisible(True)
        else:
            right.setVisible(False)
            saved = self._config.splitter_sizes
            if len(saved) >= 2 and saved[0] > 0:
                self.splitter.setSizes([saved[0], max(400, sum(saved[1:])), 0])
            else:
                self.splitter.setSizes([230, 1050, 0])

        layout.addWidget(self.splitter)
        return holder

    def _connect_workers(self) -> None:
        self._translator_worker.signals.translated.connect(self._on_translated)
        self._translator_worker.signals.failed.connect(self._on_translation_failed)
        self.reader.paragraphEdited.connect(self._on_paragraph_edited)
        self.reader.paragraphReviewToggled.connect(self._on_paragraph_review_toggled)
        self.reader.paragraphRetranslateRequested.connect(self._on_paragraph_retranslate)

        QShortcut(QKeySequence("Alt+Left"), self, activated=lambda: self._step_chapter(-1))
        QShortcut(QKeySequence("Alt+Right"), self, activated=lambda: self._step_chapter(1))
        QShortcut(QKeySequence("Ctrl+T"), self, activated=lambda: self._translate_chapter(overwrite=False))
        QShortcut(QKeySequence("Ctrl+Shift+T"), self, activated=self._translate_all)
        QShortcut(QKeySequence("Ctrl+="), self, activated=lambda: self._adjust_font_size(1))
        QShortcut(QKeySequence("Ctrl+-"), self, activated=lambda: self._adjust_font_size(-1))
        QShortcut(QKeySequence("F11"), self, activated=self.act_focus_mode.toggle)

    # -- 颜色 / 主题 ---------------------------------------------------
    def _resolve_effective_dark(self) -> bool:
        preset = READER_BG_PRESETS.get(self._config.reader_bg_preset)
        if preset and self._config.reader_bg_preset != "theme":
            return bool(preset["is_dark"])
        return _resolve_dark(self._config.theme)

    def _sync_effective_theme(self) -> None:
        effective = self._resolve_effective_dark()
        self._is_dark = effective
        if isDarkTheme() != effective:
            self._syncing_theme = True
            try:
                setTheme(Theme.DARK if effective else Theme.LIGHT)
            finally:
                self._syncing_theme = False

    def _refresh_window_stylesheet(self) -> None:
        pal = self.reader.current_palette(self._is_dark)
        win_bg = str(pal["win_bg"])
        card_bg = str(pal["card_bg"])
        viewer = str(pal["bg"])
        border = str(pal["border"])
        fg = str(pal["fg"])
        muted_fg = str(pal["src_fg"])
        is_dark = bool(pal["is_dark"])
        group_bg = "rgba(255,255,255,0.045)" if is_dark else "rgba(0,0,0,0.035)"
        group_border = "rgba(255,255,255,0.06)" if is_dark else "rgba(0,0,0,0.05)"
        self.setStyleSheet(
            f"NovelMainWindow, QMainWindow {{ background: {win_bg}; }}"
            f"#toolGroup {{ background: {group_bg}; border: 1px solid {group_border}; border-radius: 8px; }}"
            f"#pane {{ background: {card_bg}; border: 1px solid {border}; border-radius: 8px; }}"
            f"#readerPane {{ background: {viewer}; border: 1px solid {border}; border-radius: 8px; }}"
            "QSplitter::handle { background: transparent; }"
        )
        self.project_label.setStyleSheet(f"color: {fg};")
        self.status_left.setStyleSheet(f"color: {muted_fg};")
        self.status_right.setStyleSheet(f"color: {muted_fg};")
        self._apply_custom_titlebar_colors(win_bg, fg, is_dark)

    def _apply_custom_titlebar_colors(self, win_bg: str, fg: str, is_dark: bool) -> None:
        """让 StandardTitleBar 底色、标题与最小化/最大化/关闭三键颜色完全对齐全窗口。"""
        tb = getattr(self, "titleBar", None)
        if tb is None:
            return
        tb.setStyleSheet(f"StandardTitleBar {{ background: {win_bg}; }}")
        if hasattr(tb, "titleLabel"):
            tb.titleLabel.setStyleSheet(
                f"color: {fg}; background: transparent; font: 12px 'Microsoft YaHei UI'; padding: 0 4px;"
            )
        normal = QColor(fg)
        hover_bg = QColor(255, 255, 255, 22) if is_dark else QColor(0, 0, 0, 16)
        pressed_bg = QColor(255, 255, 255, 36) if is_dark else QColor(0, 0, 0, 28)
        for btn in (tb.minBtn, tb.maxBtn):
            btn.setNormalColor(normal)
            btn.setHoverColor(normal)
            btn.setPressedColor(normal)
            btn.setHoverBackgroundColor(hover_bg)
            btn.setPressedBackgroundColor(pressed_bg)
        tb.closeBtn.setNormalColor(normal)

    def _apply_colors(self) -> None:
        dark = self._is_dark
        pal = self.reader.current_palette(dark)
        is_paper = (self._config.reader_bg_preset != "theme")
        self._refresh_window_stylesheet()
        self.reader.apply_theme()
        self.glossary_panel.apply_theme(
            dark,
            card_bg=str(pal["card_bg"]) if is_paper else "",
            border_color=str(pal["border"]) if is_paper else "",
            fg_color=str(pal["fg"]) if is_paper else "",
        )
        self.chapters_panel.apply_theme(
            dark,
            fg=str(pal["fg"]) if is_paper else "",
            muted_fg=str(pal["pending_fg"]) if is_paper else "",
        )
        if self._appearance_popover is not None:
            self._appearance_popover.apply_theme()

    def resizeEvent(self, event) -> None:
        super().resizeEvent(event)
        if hasattr(self, "titleBar") and self.titleBar is not None:
            self.titleBar.raise_()

    def showEvent(self, event) -> None:
        super().showEvent(event)
        if hasattr(self, "titleBar") and self.titleBar is not None:
            self.titleBar.raise_()

    def _on_theme_changed(self, _theme=None) -> None:
        if self._syncing_theme:
            return
        self._is_dark = isDarkTheme()
        self._apply_colors()

    def _set_theme(self, key: str) -> None:
        self._config.theme = key
        # 切换系统深浅色时，如处于非匹配明暗的纸张预设则重置为跟随主题
        self._config.reader_bg_preset = "theme"
        self._config.reader_text_color = ""
        self._sync_effective_theme()
        self._apply_colors()

    # -- 窗口状态 -------------------------------------------------------
    def _restore_geometry(self) -> None:
        if self._config.window_geometry:
            try:
                self.restoreGeometry(QByteArray.fromBase64(
                    self._config.window_geometry.encode()))
            except Exception:
                pass

    def _toggle_focus_mode(self, enabled: bool) -> None:
        """专注阅读模式：一键收起/恢复左右侧栏。"""
        self._left_pane.setVisible(not enabled)
        if enabled:
            self._right_pane.setVisible(False)
        else:
            self._right_pane.setVisible(self.act_glossary.isChecked())

    def _toggle_right_panel(self, visible: Optional[bool] = None) -> None:
        """折叠/展开右侧术语表（无窄条，直接显隐整栏）。"""
        if visible is None:
            visible = not self._right_pane.isVisible()
        sizes = list(self.splitter.sizes())
        if not visible and len(sizes) == 3 and sizes[2] >= 200:
            self._config.right_panel_width = sizes[2]
        self._right_pane.setVisible(visible)
        if len(sizes) == 3:
            if visible:
                w = max(240, self._config.right_panel_width)
                sizes[1] = max(260, sizes[1] - w)
                sizes[2] = w
            else:
                sizes[1] += sizes[2]
                sizes[2] = 0
            self.splitter.setSizes(sizes)
        self._config.right_panel_visible = visible

    def _save_state(self) -> None:
        self._config.window_geometry = self.saveGeometry().toBase64().data().decode()
        if self.stack.currentIndex() == 1:
            sizes = self.splitter.sizes()
            if any(sizes):
                self._config.splitter_sizes = sizes
        self._config.right_panel_visible = self._right_pane.isVisible()
        self._config.save()

    def closeEvent(self, event) -> None:
        self._save_timer.stop()   # 防止关窗后定时器延迟触发
        self._auto_save()
        self._translator_worker.stop()
        self._save_state()
        super().closeEvent(event)

    # -- 最近项目 -------------------------------------------------------
    def _existing_recent(self) -> List[str]:
        return [p for p in self._config.recent_projects if Path(p).is_dir()]

    # -- 项目操作 -------------------------------------------------------
    def _open_project(self) -> None:
        folder = QFileDialog.getExistingDirectory(self, "打开小说项目", "")
        if folder:
            self._load_project(folder)

    def _load_project(self, folder: str | Path) -> None:
        folder = Path(folder)
        # 取消正在进行的翻译，防止旧结果写入新项目
        if self._translate_jobs:
            self._translator_worker.cancel_all()
            self._translate_jobs.clear()
            self._finish_translate_ui()
        try:
            project = NovelProject.load(folder)
        except ProjectError as exc:
            InfoBar.error("无法打开项目", str(exc), parent=self,
                          position=InfoBarPosition.TOP)
            return
        self._project = project
        self._current_chapter = -1
        self._paragraphs = []
        self.reader.clear()
        self.chapters_panel.set_project(project)
        self.chapters_panel.apply_theme(self._is_dark)
        self.glossary_panel.set_project(project)
        self.project_label.setText(project.name)
        self.project_label.show()
        self.act_close.setVisible(True)
        self.stack.setCurrentIndex(1)
        self.setWindowTitle(f"小说翻译工作台 — {project.name}")
        self._config.remember_project(folder)
        self.set_status(f"已打开：{project.name}（{len(project.chapters)} 章）")
        if project.chapters:
            self.chapters_panel.select_chapter(0)

    def _close_project(self) -> None:
        """关闭当前项目，回到欢迎页。"""
        if self._translate_jobs:
            self._translator_worker.cancel_all()
            self._translate_jobs.clear()
            self._finish_translate_ui()
        self._save_timer.stop()
        self._auto_save()
        self._project = None
        self._current_chapter = -1
        self._paragraphs = []
        self.reader.clear()
        self.chapters_panel.set_project(None)
        self.glossary_panel.set_project(None)
        self.project_label.setText("")
        self.project_label.hide()
        self.act_close.setVisible(False)
        self.stack.setCurrentIndex(0)
        self.setWindowTitle("小说翻译工作台")
        self.set_status("就绪")
        self.welcome.set_recent(self._existing_recent())

    # -- 导入 -----------------------------------------------------------
    def _import_txt(self) -> None:
        path, _ = QFileDialog.getOpenFileName(
            self, "导入 txt 文件", "", "文本文件 (*.txt);;所有文件 (*)")
        if not path:
            return
        folder = QFileDialog.getExistingDirectory(self, "选择项目保存目录", "")
        if not folder:
            return

        txt_path = Path(path)
        project_folder = Path(folder) / txt_path.stem

        overwrite_existing = False
        # 目标文件夹已是有效项目时，询问直接打开或覆盖导入
        if (project_folder / "novel.json").exists():
            from qfluentwidgets import MessageBox as MBox
            dlg = MBox("文件夹已存在",
                       f"「{project_folder.name}」已经是一个项目，\n直接打开还是重新导入覆盖？",
                       self)
            dlg.yesButton.setText("直接打开")
            dlg.cancelButton.setText("覆盖导入")
            if dlg.exec():
                self._load_project(project_folder)
                return
            overwrite_existing = True

        try:
            parsed = parse_txt(txt_path)
        except Exception as exc:
            InfoBar.error("解析失败", str(exc), parent=self, position=InfoBarPosition.TOP)
            return
        if not parsed:
            InfoBar.warning("提示", "文件中未检测到有效段落。", parent=self,
                            position=InfoBarPosition.TOP)
            return

        try:
            project = NovelProject.create(
                folder=project_folder,
                name=txt_path.stem,
                source_lang=getattr(self._translation_config, "source_lang", "ja") or "ja",
                target_lang=self._translation_config.target_lang,
                clean_existing=overwrite_existing,
            )
            for chapter in parsed:
                project.add_chapter(chapter.title, "\n\n".join(chapter.paragraphs), save_meta=False)
            project.save()
        except Exception as exc:
            InfoBar.error("创建项目失败", str(exc), parent=self, position=InfoBarPosition.TOP)
            return

        self._load_project(project_folder)
        total = sum(len(c.paragraphs) for c in parsed)
        InfoBar.success("导入成功", f"{len(parsed)} 章，共 {total} 段落",
                        parent=self, position=InfoBarPosition.TOP)

    # -- 导出 -----------------------------------------------------------
    def _export_txt(self, bilingual: bool = True) -> None:
        if not self._project:
            InfoBar.warning("提示", "请先打开或导入项目。", parent=self,
                            position=InfoBarPosition.TOP)
            return
        suffix = "双语" if bilingual else "译文"
        default = str(Path(self._config.last_export_folder or Path.home())
                      / f"{self._project.name}_{suffix}.txt")
        path, _ = QFileDialog.getSaveFileName(self, "导出", default, "文本文件 (*.txt)")
        if not path:
            return
        self._config.last_export_folder = str(Path(path).parent)

        from novel_extract.exporter import export_bilingual_txt, export_translated_txt

        chapters_data = []
        for idx, meta in enumerate(self._project.chapters):
            paras = self._project.load_paragraphs(idx)
            if bilingual:
                chapters_data.append((meta.title, [(p.source, p.translation) for p in paras]))
            else:
                chapters_data.append((meta.title, [p.translation for p in paras]))
        try:
            if bilingual:
                export_bilingual_txt(chapters_data, Path(path))
            else:
                export_translated_txt(chapters_data, Path(path))
            InfoBar.success("导出成功", path, parent=self, position=InfoBarPosition.TOP)
        except Exception as exc:
            InfoBar.error("导出失败", str(exc), parent=self, position=InfoBarPosition.TOP)

    # -- 章节选择 -------------------------------------------------------
    def _on_chapter_selected(self, index: int) -> None:
        if index == self._current_chapter or not self._project:
            return
        self._auto_save()
        self._current_chapter = index
        self._paragraphs = self._project.load_paragraphs(index)
        meta = self._project.chapters[index]
        self.reader.load_paragraphs(self._paragraphs, title=meta.title)
        self.set_status(f"{meta.title}（{len(self._paragraphs)} 段落）")

    # -- 翻译 -----------------------------------------------------------
    def _translate_chapter(self, overwrite: bool = False) -> None:
        if not self._project or self._current_chapter < 0:
            InfoBar.warning("提示", "请先选择一个章节。", parent=self,
                            position=InfoBarPosition.TOP)
            return
        self._submit_chapters([self._current_chapter], overwrite=overwrite)

    def _translate_all(self) -> None:
        if not self._project:
            InfoBar.warning("提示", "请先打开项目。", parent=self,
                            position=InfoBarPosition.TOP)
            return
        self._submit_chapters(list(range(len(self._project.chapters))), overwrite=False)

    def _submit_chapters(self, chapter_indices: List[int], overwrite: bool = False,
                         only_para_ids: Optional[Set[int]] = None) -> None:
        translator = self._build_translator()
        if translator is None:
            return

        batch_size = self._config.batch_size
        overlap = self._config.overlap

        total_batches = 0
        for ch_idx in chapter_indices:
            if ch_idx == self._current_chapter:
                paras = self._paragraphs
            else:
                paras = self._project.load_paragraphs(ch_idx)
            if only_para_ids is not None:
                to_translate = [p for p in paras if p.id in only_para_ids and p.source]
            else:
                to_translate = [p for p in paras if p.wants_machine_translation(overwrite=overwrite)]
            if not to_translate:
                continue
            chunks = make_chunks([p.source for p in to_translate], batch_size, overlap)
            assigned_ids: Set[int] = set()
            for chunk_id, para_indices in chunks:
                items = [(to_translate[i].id, to_translate[i].source)
                         for i in para_indices]
                # 重叠段仅提供上下文，由首次包含它的批次负责写回，避免并发互相覆盖
                resp_ids = {to_translate[i].id for i in para_indices} - assigned_ids
                assigned_ids.update(resp_ids)
                if ch_idx == self._current_chapter:
                    self.reader.set_translating(resp_ids, True)
                job_id = next(self._job_counter)
                self._translate_jobs[job_id] = (ch_idx, chunk_id, resp_ids)
                self._translator_worker.submit(job_id, f"{ch_idx}:{chunk_id}",
                                               items, translator)
                total_batches += 1

        if total_batches == 0:
            InfoBar.info("提示", "所有段落均已翻译或已校对。", parent=self,
                         position=InfoBarPosition.TOP)
            return

        self._translate_total = total_batches
        self._translate_done = 0
        self._translate_failed = 0
        self._last_translate_error = ""
        self.act_cancel.setVisible(True)
        self.translate_button.setEnabled(False)
        self._progress_bar.show()
        self._progress_bar.start()
        self._update_translate_ui()

    def _build_translator(self):
        glossary = self.glossary_panel.get_glossary()
        try:
            return build_novel_translator(
                self._translation_config, glossary,
                source_lang=self._project.source_lang if self._project else "ja")
        except Exception as exc:
            InfoBar.error("翻译配置错误", str(exc), parent=self,
                          position=InfoBarPosition.TOP, duration=8000)
            return None

    def _cancel_translation(self) -> None:
        self._translator_worker.cancel_all()
        self._translate_jobs.clear()
        self.reader.set_translating(set(), False)
        if self._project:
            self._project.save()
        self._finish_translate_ui()
        self.set_status("翻译已取消")

    def _update_translate_ui(self) -> None:
        done, total = self._translate_done + self._translate_failed, self._translate_total
        self.set_status(f"翻译中… {done}/{total} 批")
        self.status_right.setText(f"{done}/{total}")

    def _finish_translate_ui(self) -> None:
        self._translate_total = self._translate_done = self._translate_failed = 0
        self._last_translate_error = ""
        self.act_cancel.setVisible(False)
        self.translate_button.setEnabled(True)
        self._progress_bar.stop()
        self._progress_bar.hide()
        self.status_right.setText("")

    # -- 翻译结果 -------------------------------------------------------
    def _on_translated(self, job_id: int, page_id: str,
                       results: list, _api_count=None) -> None:
        job = self._translate_jobs.pop(job_id, None)
        if job is None or not self._project:
            return
        ch_idx, _chunk_id, resp_ids = job

        if ch_idx == self._current_chapter:
            paras = self._paragraphs
        else:
            paras = self._project.load_paragraphs(ch_idx)

        para_map = {p.id: p for p in paras}
        changed = False
        allow_overwrite = (len(resp_ids) == 1)
        for para_id, _source, translation in results:
            if para_id not in resp_ids:
                continue
            para = para_map.get(para_id)
            if para and para.apply_machine_translation(translation, overwrite=True if allow_overwrite else True):
                changed = True
                if ch_idx == self._current_chapter:
                    self.reader.update_paragraph(para_id, para.translation)

        if ch_idx == self._current_chapter:
            self.reader.set_translating(resp_ids, False)

        if changed:
            self._project.save_paragraphs(ch_idx, paras, save_meta=False)

        meta = self._project.chapters[ch_idx]
        translated_n = sum(1 for p in paras if p.source and p.translation)
        total_n = sum(1 for p in paras if p.source)
        self._translate_done += 1
        self._check_batch_completion(ch_idx, meta, translated_n, total_n)

    def _on_translation_failed(self, job_id: int, page_id: str,
                               message: str, _api_count=None) -> None:
        job = self._translate_jobs.pop(job_id, None)
        if job is None or not self._project:
            return
        ch_idx, _chunk_id, resp_ids = job
        if ch_idx == self._current_chapter:
            self.reader.set_translating(resp_ids, False)
        self._translate_failed += 1
        self._last_translate_error = message.splitlines()[0] if message else "未知错误"
        meta = self._project.chapters[ch_idx]
        self._check_batch_completion(ch_idx, meta, meta.translated_count, meta.paragraph_count)

    def _check_batch_completion(self, ch_idx: int, meta, translated_n: int, total_n: int) -> None:
        still_running = bool(self._translate_jobs)
        if still_running:
            self.chapters_panel.update_chapter(ch_idx, meta,
                                               done=translated_n, total=total_n)
            self._update_translate_ui()
            return

        if self._project:
            self._project.save()
        self.chapters_panel.update_chapter(ch_idx, meta)
        total = self._translate_total
        done = self._translate_done
        failed = self._translate_failed
        err = self._last_translate_error
        self._finish_translate_ui()
        if failed == 0:
            self.set_status(f"翻译完成：{total} 批次")
            InfoBar.success("翻译完成", f"共处理 {total} 批次", parent=self,
                            position=InfoBarPosition.TOP, duration=4000)
        elif done > 0:
            self.set_status(f"翻译部分完成：成功 {done}/{total} 批，失败 {failed} 批")
            InfoBar.warning("部分批次翻译失败",
                            f"成功 {done} 批，失败 {failed} 批（{err}）",
                            parent=self, position=InfoBarPosition.TOP, duration=8000)
        else:
            self.set_status("翻译失败")
            InfoBar.error("翻译失败", err, parent=self,
                          position=InfoBarPosition.TOP, duration=10000)

    # -- 阅读/校对/快捷键交互 -------------------------------------------
    def _toggle_bilingual(self, checked: bool) -> None:
        self.reader.set_bilingual(checked)

    def _on_paragraph_edited(self, para_id: int, new_text: str) -> None:
        for para in self._paragraphs:
            if para.id == para_id:
                para.edit_translation(new_text)
                self.reader.refresh()
                self._save_timer.start()
                break

    def _on_paragraph_review_toggled(self, para_id: int, reviewed: bool) -> None:
        for para in self._paragraphs:
            if para.id == para_id:
                para.reviewed = reviewed
                self.reader.refresh()
                self._save_timer.start()
                break

    def _on_paragraph_retranslate(self, para_id: int) -> None:
        if not self._project or self._current_chapter < 0:
            return
        for para in self._paragraphs:
            if para.id == para_id:
                # 明确单段重译时解除人工保护标志
                para.reviewed = False
                para.translation_edited = False
                break
        self._submit_chapters([self._current_chapter], overwrite=True, only_para_ids={para_id})

    def _toggle_chapter_reviewed(self) -> None:
        if not self._project or self._current_chapter < 0 or not self._paragraphs:
            return
        has_src = [p for p in self._paragraphs if p.source]
        if not has_src:
            return
        all_reviewed = all(p.reviewed for p in has_src)
        new_state = not all_reviewed
        for p in has_src:
            p.reviewed = new_state
        self.reader.refresh()
        self._auto_save()
        self.set_status("已标记本章为已校对" if new_state else "已取消本章校对标记")

    def _step_chapter(self, delta: int) -> None:
        if not self._project or not self._project.chapters:
            return
        nxt = max(0, min(len(self._project.chapters) - 1, self._current_chapter + delta))
        if nxt != self._current_chapter:
            self.chapters_panel.select_chapter(nxt)

    def _adjust_font_size(self, delta: int) -> None:
        self._config.reader_font_size = max(12, min(32, self._config.reader_font_size + delta))
        self._config.save()
        self._push_reader_font()
        self.set_status(f"阅读字号：{self._config.reader_font_size}px")

    # -- 自动保存 -------------------------------------------------------
    def _auto_save(self) -> None:
        if self._project and self._current_chapter >= 0 and self._paragraphs:
            self._project.save_paragraphs(self._current_chapter, self._paragraphs)
            ch = self._project.chapters[self._current_chapter]
            self.chapters_panel.update_chapter(self._current_chapter, ch)

    # -- 设置 -----------------------------------------------------------
    def _open_settings(self) -> None:
        scale = self._config.reader_font_size / 17.0
        dlg = SettingsDialog(
            self,
            self._translation_config,
            None,
            [],
            style=(self._config.reader_font_path, scale),
            novel_mode=True,
        )
        if dlg.exec():
            apply_translation_settings(self._translation_config, dlg.result_translation)
            self._translation_config.save(TRANSLATE_CONFIG_PATH)
            if self._project and self._project.source_lang != self._translation_config.source_lang:
                self._project.source_lang = self._translation_config.source_lang
                self._project.target_lang = self._translation_config.target_lang
                self._project.save()
            # 保存字体与字号设置
            if dlg.result_style:
                font_path, new_scale = dlg.result_style
                self._config.reader_font_path = font_path
                self._config.reader_font_size = max(12, min(32, round(17 * new_scale)))
                self._config.save()
                self._push_reader_appearance()

    def _open_appearance(self) -> None:
        if self._appearance_popover is None:
            self._appearance_popover = AppearancePopover(self._config, self._accent, self)
            self._appearance_popover.appearanceChanged.connect(self._on_appearance_changed)
        self._appearance_popover.show_below(self.appearance_button)

    def _on_appearance_changed(self) -> None:
        self._push_reader_appearance()
        self._config.save()

    def _push_reader_appearance(self) -> None:
        """把字体、粗细、行距、字色和全窗口阅读纸张主题应用到界面。"""
        path = self._config.reader_font_path
        family = ""
        if path:
            from PySide6.QtGui import QFontDatabase
            fid = QFontDatabase.addApplicationFont(path)
            families = QFontDatabase.applicationFontFamilies(fid) if fid >= 0 else []
            family = families[0] if families else ""
            if not family:
                try:
                    from manga_extract.typeset import list_system_fonts
                    for name, p in list_system_fonts():
                        if p == path:
                            family = name
                            break
                except Exception:
                    pass
        self._sync_effective_theme()
        self.reader.set_appearance(
            font_family=family,
            font_size=self._config.reader_font_size,
            font_weight=self._config.reader_font_weight,
            line_height=self._config.reader_line_height,
            bg_preset=self._config.reader_bg_preset,
            text_color=self._config.reader_text_color,
        )
        self._apply_colors()

    def _push_reader_font(self) -> None:
        self._push_reader_appearance()

    def set_status(self, text: str) -> None:
        self.status_left.setText(text)
