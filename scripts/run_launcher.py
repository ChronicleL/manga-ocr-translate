"""统一工作台启动器：先展示毛玻璃模式选择窗口，手动选择进入漫画汉化或小说翻译工作台。"""

from __future__ import annotations

import json
import os
import sys
from pathlib import Path
from typing import List, Optional


def _prepare_environment() -> None:
    os.environ.setdefault("HF_ENDPOINT", "https://hf-mirror.com")
    if sys.stdout is None or sys.stderr is None:
        stream = open(os.devnull, "w", encoding="utf-8", errors="replace")
        if sys.stdout is None:
            sys.stdout = stream
        if sys.stderr is None:
            sys.stderr = stream


def _add_source_root() -> None:
    if not getattr(sys, "frozen", False):
        root = str(Path(__file__).resolve().parent.parent)
        if root not in sys.path:
            sys.path.insert(0, root)


def _resolve_launcher_dark() -> bool:
    """优先读取用户工作台保存的主题设置，其次回退到系统深浅色。"""
    root = Path(sys.executable).resolve().parent if getattr(sys, "frozen", False) else Path(__file__).resolve().parent.parent
    for cfg_name in ("studio_config.json", "novel_config.json"):
        cfg_path = root / cfg_name
        if cfg_path.is_file():
            try:
                data = json.loads(cfg_path.read_text(encoding="utf-8"))
                theme = data.get("theme")
                if theme == "dark":
                    return True
                if theme == "light":
                    return False
            except (OSError, json.JSONDecodeError):
                pass
    try:
        import winreg
        with winreg.OpenKey(
            winreg.HKEY_CURRENT_USER,
            r"SOFTWARE\Microsoft\Windows\CurrentVersion\Themes\Personalize",
        ) as key:
            value, _ = winreg.QueryValueEx(key, "AppsUseLightTheme")
            return value == 0
    except Exception:
        from qfluentwidgets import isDarkTheme
        return isDarkTheme()


def create_launcher_dialog():
    """构建并返回毛玻璃无边框 LauncherDialog（延迟导入 UI 组件）。"""
    from PySide6.QtCore import Qt, Signal
    from PySide6.QtGui import QColor, QIcon, QKeySequence, QPainter, QPen, QShortcut
    from PySide6.QtWidgets import QFrame, QHBoxLayout, QLabel, QVBoxLayout, QWidget
    from qframelesswindow import FramelessDialog, StandardTitleBar
    from qfluentwidgets import (
        BodyLabel,
        CaptionLabel,
        FluentIcon as FIF,
        IconWidget,
        PrimaryPushButton,
        StrongBodyLabel,
        Theme,
        TitleLabel,
        setTheme,
        setThemeColor,
    )

    from manga_extract.studio.config import APP_ICON_PATH
    from manga_extract.studio.ui_common import system_accent

    class _WorkspaceCard(QFrame):
        """半透明毛玻璃工作台选择卡片。"""

        clicked = Signal()

        def __init__(self, icon, title: str, desc: str, shortcut_hint: str,
                     btn_text: str, badge_bg: str, parent: Optional[QWidget] = None) -> None:
            super().__init__(parent)
            self.setObjectName("launcherCard")
            self.setCursor(Qt.CursorShape.PointingHandCursor)

            box = QVBoxLayout(self)
            box.setContentsMargins(20, 18, 20, 18)
            box.setSpacing(12)

            top = QHBoxLayout()
            top.setSpacing(12)

            icon_box = QFrame(self)
            icon_box.setObjectName("iconBadge")
            icon_box.setFixedSize(40, 40)
            icon_box.setStyleSheet(
                f"#iconBadge {{ background: {badge_bg}; border-radius: 10px; border: none; }}"
            )
            icon_layout = QVBoxLayout(icon_box)
            icon_layout.setContentsMargins(0, 0, 0, 0)
            icon_layout.setAlignment(Qt.AlignmentFlag.AlignCenter)
            badge = IconWidget(icon, icon_box)
            badge.setFixedSize(22, 22)
            icon_layout.addWidget(badge)

            title_col = QVBoxLayout()
            title_col.setSpacing(1)
            title_col.addWidget(StrongBodyLabel(title, self))
            title_col.addWidget(CaptionLabel(f"快捷键 {shortcut_hint}", self))

            top.addWidget(icon_box)
            top.addLayout(title_col, 1)
            box.addLayout(top)

            desc_lbl = BodyLabel(desc, self)
            desc_lbl.setWordWrap(True)
            box.addWidget(desc_lbl, 1)

            btn = PrimaryPushButton(btn_text, self)
            btn.setFixedHeight(34)
            btn.clicked.connect(self.clicked.emit)
            box.addWidget(btn)

        def mousePressEvent(self, event) -> None:
            if event.button() == Qt.MouseButton.LeftButton:
                self.clicked.emit()
                return
            super().mousePressEvent(event)

    class LauncherDialog(FramelessDialog):
        """亚克力毛玻璃无边框工作台选择窗口。"""

        def __init__(self, parent: Optional[QWidget] = None) -> None:
            super().__init__(parent)
            self.setTitleBar(StandardTitleBar(self))
            self.titleBar.minBtn.hide()
            self.titleBar.maxBtn.hide()
            self.titleBar.setDoubleClickEnabled(False)
            self.choice: str = ""
            self._dark: bool = _resolve_launcher_dark()
            self.setWindowTitle("翻译工作台")
            self.setFixedSize(660, 380)
            self.setAttribute(Qt.WidgetAttribute.WA_TranslucentBackground)

            setTheme(Theme.DARK if self._dark else Theme.LIGHT)
            accent = QColor(system_accent())
            setThemeColor(accent)

            if APP_ICON_PATH.is_file():
                icon = QIcon(str(APP_ICON_PATH))
                self.setWindowIcon(icon)
                self.titleBar.setIcon(icon)
            self.titleBar.setTitle("翻译工作台")

            root = QVBoxLayout(self)
            root.setContentsMargins(28, self.titleBar.height() + 14, 28, 26)
            root.setSpacing(18)

            header = QVBoxLayout()
            header.setSpacing(4)
            header.addWidget(TitleLabel("选择工作台", self))
            header.addWidget(CaptionLabel("点击卡片或按数字键 1 / 2 启动对应翻译工作台", self))
            root.addLayout(header)

            cards = QHBoxLayout()
            cards.setSpacing(16)

            badge_bg_manga = f"rgba({accent.red()},{accent.green()},{accent.blue()},0.16)"
            badge_bg_novel = "rgba(16,185,129,0.16)"

            manga_card = _WorkspaceCard(
                FIF.PHOTO,
                "漫画汉化工作台",
                "文本块检测与漫画阅读顺序排序、日/韩/英多语言 OCR、并发 AI 翻译及竖排自动嵌字叠图。",
                "[1]",
                "进入漫画工作台",
                badge_bg_manga,
                self,
            )
            manga_card.clicked.connect(lambda: self._pick("manga"))

            novel_card = _WorkspaceCard(
                FIF.BOOK_SHELF,
                "小说翻译工作台",
                "TXT 智能编码与章节解析、按批术语表注入、护眼纸张沉浸阅读、双语对照及导出。",
                "[2]",
                "进入小说工作台",
                badge_bg_novel,
                self,
            )
            novel_card.clicked.connect(lambda: self._pick("novel"))

            cards.addWidget(manga_card, 1)
            cards.addWidget(novel_card, 1)
            root.addLayout(cards, 1)

            QShortcut(QKeySequence("1"), self, activated=lambda: self._pick("manga"))
            QShortcut(QKeySequence("2"), self, activated=lambda: self._pick("novel"))
            QShortcut(QKeySequence("Esc"), self, activated=self.reject)

            self._apply_acrylic_theme(accent.name())
            self.titleBar.raise_()

        def _apply_acrylic_theme(self, accent_hex: str) -> None:
            dark = self._dark
            fg = "#f4f4f5" if dark else "#18181b"
            sub = "#a1a1aa" if dark else "#52525b"
            card_bg = "rgba(46, 47, 54, 0.80)" if dark else "rgba(255, 255, 255, 0.85)"
            hover_bg = "rgba(58, 60, 68, 0.92)" if dark else "rgba(255, 255, 255, 0.96)"
            border = "rgba(255, 255, 255, 0.14)" if dark else "rgba(0, 0, 0, 0.10)"

            self.setStyleSheet(
                f"QDialog {{ background: transparent; }}"
                f"QLabel {{ background: transparent; color: {fg}; }}"
                f"CaptionLabel {{ background: transparent; color: {sub}; }}"
                f"#launcherCard {{ background: {card_bg}; border: 1px solid {border}; border-radius: 12px; }}"
                f"#launcherCard:hover {{ background: {hover_bg}; border: 1.5px solid {accent_hex}; }}"
            )
            # 配置 FramelessDialog 原生标题栏文字与关闭按钮颜色
            self.titleBar.setStyleSheet("background: transparent;")
            for lbl in self.titleBar.findChildren(QLabel):
                lbl.setStyleSheet(f"color: {fg}; background: transparent; font: 12px 'Microsoft YaHei UI';")
            close_fg = QColor(fg)
            self.titleBar.closeBtn.setNormalColor(close_fg)
            self.titleBar.closeBtn.setHoverColor(QColor("#ffffff"))
            self.titleBar.closeBtn.setHoverBackgroundColor(QColor("#e81123"))
            self._enable_acrylic()

        def _enable_acrylic(self) -> None:
            try:
                self.windowEffect.enableBlurBehindWindow(self.winId())
                self.windowEffect.setAcrylicEffect(
                    self.winId(),
                    gradientColor="1A1B20D9" if self._dark else "F4F5F8E0",
                )
            except Exception:
                pass

        def paintEvent(self, event) -> None:
            painter = QPainter(self)
            painter.setRenderHint(QPainter.RenderHint.Antialiasing)
            fill = QColor(26, 27, 32, 224) if self._dark else QColor(244, 245, 248, 226)
            edge = QColor(255, 255, 255, 28) if self._dark else QColor(0, 0, 0, 24)
            painter.fillRect(self.rect(), fill)
            painter.setPen(QPen(edge, 1))
            painter.drawRect(self.rect().adjusted(0, 0, -1, -1))

        def resizeEvent(self, event) -> None:
            super().resizeEvent(event)
            self.titleBar.raise_()

        def showEvent(self, event) -> None:
            super().showEvent(event)
            self.titleBar.raise_()
            self._enable_acrylic()

        def _pick(self, mode: str) -> None:
            self.choice = mode
            self.accept()

    return LauncherDialog()


def _parse_direct_mode(argv: List[str]) -> str:
    if "--novel" in argv:
        return "novel"
    if "--manga" in argv or any(arg.startswith("--selftest") for arg in argv):
        return "manga"
    return ""


def main(argv: Optional[List[str]] = None) -> int:
    _prepare_environment()
    _add_source_root()

    from manga_extract.studio.bootstrap import prepare_windows_dlls
    prepare_windows_dlls()

    from PySide6.QtGui import QFont, QIcon
    from PySide6.QtWidgets import QApplication, QDialog

    args = list(argv if argv is not None else sys.argv)
    app = QApplication(args)
    app.setApplicationName("TranslationStudio")
    app.setFont(QFont("Microsoft YaHei UI", 9))

    from manga_extract.studio.config import APP_ICON_PATH
    if APP_ICON_PATH.is_file():
        app.setWindowIcon(QIcon(str(APP_ICON_PATH)))

    choice = _parse_direct_mode(args)
    if not choice:
        dialog = create_launcher_dialog()
        if dialog.exec() != QDialog.DialogCode.Accepted or not dialog.choice:
            return 0
        choice = dialog.choice

    if choice == "novel":
        from novel_studio.app import launch_with_app
        _window = launch_with_app(app, args)
    else:
        from manga_extract.studio.app import launch_with_app
        _window = launch_with_app(app, args)

    return app.exec()


def run(argv: Optional[List[str]] = None) -> None:
    code = main(argv)
    for stream in (sys.stdout, sys.stderr):
        try:
            stream.flush()
        except Exception:
            pass
    os._exit(int(code or 0))


if __name__ == "__main__":
    run()
