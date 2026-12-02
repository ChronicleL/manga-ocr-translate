"""中栏：阅读与校对视图。

支持单列译文与双语对照模式、全窗口护眼纸张背景、精确字体/字号/粗细/字色定制、
章节标题扉页感排版与宽屏自动居中阅读；支持双击或底栏快捷编辑与校对。
"""

from __future__ import annotations

from typing import Dict, List, Optional

from PySide6.QtCore import QEvent, Qt, QTimer, Signal
from PySide6.QtGui import QFont
from PySide6.QtWidgets import (
    QDialog,
    QFrame,
    QHBoxLayout,
    QPushButton as QtPushButton,
    QSizePolicy,
    QTextBrowser,
    QVBoxLayout,
    QWidget,
)
from qfluentwidgets import (
    BodyLabel,
    CaptionLabel,
    PlainTextEdit,
    PrimaryPushButton,
    PushButton,
    isDarkTheme,
)

from manga_extract.studio.ui_common import BG_DARK, BG_LIGHT, apply_dialog_theme, apply_titlebar_theme
from .config import READER_BG_PRESETS
from .project import Paragraph


def resolve_reader_palette(bg_preset: str, text_color: str, app_dark: bool) -> Dict[str, object]:
    """根据背景预设、自定义文字颜色与系统主题，计算整窗与阅读区完整配色。"""
    preset = READER_BG_PRESETS.get(bg_preset)
    if not preset or bg_preset == "theme":
        if app_dark:
            pal: Dict[str, object] = {
                "win_bg": BG_DARK,
                "card_bg": "#2b2b2b",
                "bg": "#1c1c1c",
                "fg": "#e4e4e7",
                "src_fg": "#9ca3af",
                "pending_fg": "#b8b8c2",
                "bar_bg": "#242428",
                "border": "rgba(255,255,255,0.08)",
                "is_dark": True,
            }
        else:
            pal = {
                "win_bg": BG_LIGHT,
                "card_bg": "#ffffff",
                "bg": "#ffffff",
                "fg": "#1e293b",
                "src_fg": "#64748b",
                "pending_fg": "#475569",
                "bar_bg": "#f4f4f6",
                "border": "rgba(0,0,0,0.08)",
                "is_dark": False,
            }
    else:
        pal = dict(preset)

    if text_color:
        pal["fg"] = text_color
        pal["pending_fg"] = text_color
    pal["trl_fg"] = "#93c5fd" if pal["is_dark"] else "#2563eb"
    return pal


def _css(palette: Dict[str, object], font_family: str = "", font_size: int = 17,
         font_weight: int = 400, line_height: float = 1.95, h_margin: int = 48) -> str:
    """生成注入 QTextBrowser 的 HTML 样式（直接作用于 p 选择器确保 Qt 正确继承）。"""
    fg = palette["fg"]
    src_fg = palette["src_fg"]
    trl_fg = palette["trl_fg"]
    pending_fg = palette["pending_fg"]
    border = palette["border"]
    family = f"'{font_family}'," if font_family else ""
    font_rule = (
        f"font-family:{family}'Microsoft YaHei UI','Yu Gothic UI','Meiryo',sans-serif;"
    )
    src_size = max(11, font_size - 3)
    title_size = max(20, round(font_size * 1.32))
    # Qt RichText CSS 行高支持百分比
    lh_pct = round(line_height * 100)
    return (
        f"body {{ color:{fg}; {font_rule} margin:28px {h_margin}px 36px {h_margin}px; }}"
        f"h2.chapter-title {{ color:{fg}; {font_rule} font-size:{title_size}px; font-weight:700; "
        f"margin:0 0 14px 0; padding-bottom:10px; border-bottom:1px solid {border}; }}"
        f"p {{ color:{fg}; {font_rule} font-size:{font_size}px; font-weight:{font_weight}; "
        f"line-height:{lh_pct}%; margin:0 0 0.95em 0; }}"
        f"p.pending {{ color:{pending_fg}; }}"
        f"p.translating {{ color:{trl_fg}; border-left:2px solid #3b82f6; padding-left:10px; }}"
        f"p.reviewed {{ border-left:3px solid #22c55e; padding-left:10px; }}"
        f"p.src-inline {{ color:{src_fg}; {font_rule} font-size:{src_size}px; font-weight:400; "
        f"line-height:155%; margin:0 0 0.25em 0; }}"
    )


class _EditParagraphDialog(QDialog):
    """双击段落或点击编辑按钮时弹出的译文编辑框（深浅色统一样式）。"""

    def __init__(self, source: str, translation: str, parent: Optional[QWidget] = None) -> None:
        super().__init__(parent)
        self.setWindowTitle("编辑译文")
        self.resize(540, 360)

        layout = QVBoxLayout(self)
        layout.setContentsMargins(18, 16, 18, 16)
        layout.setSpacing(12)

        src_card = QFrame(self)
        src_card.setObjectName("dialogCard")
        src_box = QVBoxLayout(src_card)
        src_box.setContentsMargins(14, 10, 14, 12)
        src_box.setSpacing(6)
        src_box.addWidget(BodyLabel("原文", src_card))
        src_label = CaptionLabel(source, src_card)
        src_label.setWordWrap(True)
        src_box.addWidget(src_label)
        layout.addWidget(src_card)

        layout.addWidget(BodyLabel("译文（保存后自动保护，不会被机翻覆盖）", self))
        self._editor = PlainTextEdit(self)
        self._editor.setPlainText(translation)
        layout.addWidget(self._editor, 1)

        btn_row = QHBoxLayout()
        btn_row.addStretch(1)
        cancel_btn = PushButton("取消", self)
        cancel_btn.clicked.connect(self.reject)
        save_btn = PrimaryPushButton("保存", self)
        save_btn.clicked.connect(self.accept)
        btn_row.addWidget(cancel_btn)
        btn_row.addWidget(save_btn)
        layout.addLayout(btn_row)

        apply_dialog_theme(self)

    def showEvent(self, event) -> None:
        super().showEvent(event)
        apply_titlebar_theme(self, isDarkTheme())

    def translation_text(self) -> str:
        return self._editor.toPlainText().strip()


class ReadingPane(QWidget):
    """整章阅读视图：支持护眼纸张背景、自定义字色字重、双语对照及编辑校对。"""

    paragraphEdited = Signal(int, str)              # para_id, new_translation
    paragraphReviewToggled = Signal(int, bool)      # para_id, reviewed
    paragraphRetranslateRequested = Signal(int)     # para_id

    def __init__(self, parent: QWidget | None = None) -> None:
        super().__init__(parent)

        self._chapter_title: str = ""
        self._paragraphs: List[Paragraph] = []
        self._block_para_indices: List[int] = []
        self._translating_ids: set = set()
        self._active_para_idx: int = -1
        self._bilingual: bool = False

        self._font_family: str = ""
        self._font_size: int = 17
        self._font_weight: int = 400
        self._line_height: float = 1.95
        self._bg_preset: str = "theme"
        self._text_color: str = ""
        self._h_margin: int = 48

        self._browser = QTextBrowser(self)
        self._browser.setOpenLinks(False)
        self._browser.setReadOnly(True)
        self._browser.setHorizontalScrollBarPolicy(
            Qt.ScrollBarPolicy.ScrollBarAlwaysOff)
        self._browser.setLineWrapMode(QTextBrowser.LineWrapMode.WidgetWidth)
        self._browser.cursorPositionChanged.connect(self._on_cursor_changed)
        self._browser.viewport().installEventFilter(self)

        self._render_timer = QTimer(self)
        self._render_timer.setSingleShot(True)
        self._render_timer.setInterval(60)
        self._render_timer.timeout.connect(self._render)

        # 底部原文对照与快捷操作条（按钮使用原生 QPushButton，避免跨主题 QSS 颜色被覆盖）
        source_bar = QWidget(self)
        source_bar.setObjectName("sourceBar")
        sb_layout = QHBoxLayout(source_bar)
        sb_layout.setContentsMargins(14, 7, 14, 7)
        sb_layout.setSpacing(8)
        self._source_prefix = CaptionLabel("原文", self)
        self._source_prefix.setFixedWidth(32)
        self._source_text = CaptionLabel("", self)
        self._source_text.setWordWrap(True)
        self._source_text.setSizePolicy(QSizePolicy.Policy.Expanding, QSizePolicy.Policy.Preferred)

        self._edit_btn = QtPushButton("编辑", self)
        self._edit_btn.setObjectName("paperBtn")
        self._edit_btn.setFixedHeight(26)
        self._edit_btn.setCursor(Qt.CursorShape.PointingHandCursor)
        self._edit_btn.clicked.connect(self._on_edit_clicked)

        self._retranslate_btn = QtPushButton("重译", self)
        self._retranslate_btn.setObjectName("paperBtn")
        self._retranslate_btn.setFixedHeight(26)
        self._retranslate_btn.setCursor(Qt.CursorShape.PointingHandCursor)
        self._retranslate_btn.clicked.connect(self._on_retranslate_clicked)

        self._review_btn = QtPushButton("标记校对", self)
        self._review_btn.setObjectName("paperBtn")
        self._review_btn.setCheckable(True)
        self._review_btn.setFixedHeight(26)
        self._review_btn.setCursor(Qt.CursorShape.PointingHandCursor)
        self._review_btn.clicked.connect(self._on_review_clicked)

        sb_layout.addWidget(self._source_prefix)
        sb_layout.addWidget(self._source_text, 1)
        sb_layout.addWidget(self._edit_btn)
        sb_layout.addWidget(self._retranslate_btn)
        sb_layout.addWidget(self._review_btn)
        self._source_bar = source_bar
        self._source_bar.hide()

        layout = QVBoxLayout(self)
        layout.setContentsMargins(0, 0, 0, 0)
        layout.setSpacing(0)
        layout.addWidget(self._browser, 1)
        layout.addWidget(self._source_bar)

        self.apply_theme()
        self._show_placeholder()

    def resizeEvent(self, event) -> None:
        super().resizeEvent(event)
        new_margin = max(36, (self._browser.viewport().width() - 760) // 2)
        if abs(new_margin - self._h_margin) >= 12:
            self._h_margin = new_margin
            if self._paragraphs:
                self._render_timer.start()

    def eventFilter(self, watched, event) -> bool:
        if watched is self._browser.viewport() and event.type() == QEvent.Type.MouseButtonDblClick:
            self._on_cursor_changed()
            if 0 <= self._active_para_idx < len(self._paragraphs):
                self._open_edit_dialog(self._paragraphs[self._active_para_idx])
                return True
        return super().eventFilter(watched, event)

    # -- 公开 API -------------------------------------------------------
    def current_palette(self, app_dark: Optional[bool] = None) -> Dict[str, object]:
        dark = isDarkTheme() if app_dark is None else app_dark
        return resolve_reader_palette(self._bg_preset, self._text_color, dark)

    def current_bg_color(self) -> str:
        return str(self.current_palette()["bg"])

    def load_paragraphs(self, paragraphs: List[Paragraph], title: str = "") -> None:
        self._chapter_title = title
        self._paragraphs = list(paragraphs)
        self._translating_ids.clear()
        self._active_para_idx = -1
        self._source_bar.hide()
        self._render(reset_scroll=True)

    def clear(self) -> None:
        self._chapter_title = ""
        self._paragraphs = []
        self._block_para_indices = []
        self._translating_ids.clear()
        self._active_para_idx = -1
        self._source_bar.hide()
        self._show_placeholder()

    def set_bilingual(self, enabled: bool) -> None:
        if self._bilingual != bool(enabled):
            self._bilingual = bool(enabled)
            self._render()

    def is_bilingual(self) -> bool:
        return self._bilingual

    def update_paragraph(self, para_id: int, translation: str) -> None:
        """单段更新：收到机翻结果后调用。多条结果密集到来时防抖合并渲染。"""
        for para in self._paragraphs:
            if para.id == para_id:
                para.translation = translation
                self._translating_ids.discard(para_id)
                break
        self._render_timer.start()

    def set_translating(self, para_ids: set, active: bool) -> None:
        if active:
            self._translating_ids.update(para_ids)
        elif not para_ids:
            self._translating_ids.clear()
        else:
            self._translating_ids -= para_ids
        self._render()

    def set_font(self, family: str = "", size: int = 17) -> None:
        """设置阅读字体（向后兼容接口）。"""
        self._font_family = family
        self._font_size = max(10, size)
        self._apply_document_font()
        self._render()

    def set_appearance(
        self,
        font_family: str = "",
        font_size: int = 17,
        font_weight: int = 400,
        line_height: float = 1.95,
        bg_preset: str = "theme",
        text_color: str = "",
    ) -> None:
        """统一更新字体、字号、粗细、行高、字色与背景预设。"""
        self._font_family = font_family
        self._font_size = max(10, font_size)
        self._font_weight = font_weight
        self._line_height = line_height
        self._bg_preset = bg_preset
        self._text_color = text_color
        self._apply_document_font()
        self.apply_theme()

    def refresh(self) -> None:
        self._render()

    def _apply_document_font(self) -> None:
        """直接把字体/像素字号/字重写入 QTextDocument，确保 Qt RichText 100% 生效。"""
        font = QFont(self._font_family or "Microsoft YaHei UI")
        font.setPixelSize(self._font_size)
        try:
            font.setWeight(QFont.Weight(self._font_weight))
        except Exception:
            font.setWeight(QFont.Weight.Normal)
        self._browser.setFont(font)
        self._browser.document().setDefaultFont(font)

    def apply_theme(self) -> None:
        """主题或阅读纸张变更时更新容器背景、滚动条、底栏和 HTML。"""
        self._apply_document_font()
        pal = self.current_palette()
        paper_dark = bool(pal["is_dark"])
        bg = str(pal["bg"])
        fg = str(pal["fg"])
        bar_bg = str(pal["bar_bg"])
        bar_border = str(pal["border"])
        bar_fg = str(pal["src_fg"])
        thumb = "rgba(255,255,255,0.22)" if paper_dark else "rgba(0,0,0,0.18)"
        thumb_hover = "rgba(255,255,255,0.42)" if paper_dark else "rgba(0,0,0,0.35)"
        btn_bg = "rgba(255,255,255,0.08)" if paper_dark else "rgba(0,0,0,0.05)"
        btn_hover = "rgba(255,255,255,0.16)" if paper_dark else "rgba(0,0,0,0.11)"
        btn_border = "rgba(255,255,255,0.16)" if paper_dark else "rgba(0,0,0,0.15)"

        self._source_bar.setStyleSheet(
            f"#sourceBar {{ background: {bar_bg}; border-top: 1px solid {bar_border}; "
            f"border-bottom-left-radius: 7px; border-bottom-right-radius: 7px; }}"
            f"#sourceBar QPushButton#paperBtn {{ background: {btn_bg}; color: {fg}; "
            f"border: 1px solid {btn_border}; border-radius: 5px; padding: 2px 12px; font-size: 12px; }}"
            f"#sourceBar QPushButton#paperBtn:hover {{ background: {btn_hover}; }}"
            f"#sourceBar QPushButton#paperBtn:checked {{ background: rgba(34,197,94,0.18); "
            f"border-color: #22c55e; color: {'#86efac' if paper_dark else '#15803d'}; }}"
        )
        self._source_prefix.setStyleSheet(
            f"color: {bar_fg}; font-size: 11px; font-weight: 600; background: transparent;"
        )
        self._source_text.setStyleSheet(
            f"color: {bar_fg}; font-size: 12px; background: transparent;"
        )
        self._browser.setStyleSheet(f"""
            QTextBrowser {{
                background: {bg};
                color: {fg};
                border: none;
                border-radius: 7px;
            }}
            QScrollBar:vertical {{
                background: transparent;
                width: 8px;
                margin: 4px 3px 4px 0;
            }}
            QScrollBar::handle:vertical {{
                background: {thumb};
                border-radius: 4px;
                min-height: 24px;
            }}
            QScrollBar::handle:vertical:hover {{
                background: {thumb_hover};
            }}
            QScrollBar::add-line:vertical,
            QScrollBar::sub-line:vertical {{
                height: 0;
            }}
            QScrollBar::add-page:vertical,
            QScrollBar::sub-page:vertical {{
                background: transparent;
            }}
            QScrollBar:horizontal {{
                height: 0;
            }}
        """)
        self._render()

    # -- 渲染 ----------------------------------------------------------
    def _render(self, reset_scroll: bool = False) -> None:
        pal = self.current_palette()
        if not self._paragraphs:
            self._show_placeholder(pal)
            return

        self._h_margin = max(36, (self._browser.viewport().width() - 760) // 2)
        self._block_para_indices = []
        css = _css(pal, self._font_family, self._font_size,
                   self._font_weight, self._line_height, self._h_margin)
        parts = [f"<style>{css}</style>"]

        if self._chapter_title:
            parts.append(f'<h2 class="chapter-title">{_html(self._chapter_title)}</h2>')
            self._block_para_indices.append(-1)

        for idx, para in enumerate(self._paragraphs):
            if para.id in self._translating_ids:
                parts.append(f'<p class="translating">{_html(para.source)}</p>')
                self._block_para_indices.append(idx)
            elif para.translation:
                if self._bilingual:
                    parts.append(f'<p class="src-inline">{_html(para.source)}</p>')
                    self._block_para_indices.append(idx)
                cls = ' class="reviewed"' if para.reviewed else ""
                parts.append(f'<p{cls}>{_html(para.translation)}</p>')
                self._block_para_indices.append(idx)
            else:
                parts.append(f'<p class="pending">{_html(para.source)}</p>')
                self._block_para_indices.append(idx)

        bar = self._browser.verticalScrollBar()
        pos = 0 if reset_scroll else bar.value()
        self._browser.setHtml("".join(parts))
        bar.setValue(pos)

    def _show_placeholder(self, pal: Optional[Dict[str, object]] = None) -> None:
        pal = pal or self.current_palette()
        color = pal["src_fg"]
        css = _css(pal, self._font_family, self._font_size,
                   self._font_weight, self._line_height, self._h_margin)
        self._browser.setHtml(
            f"<style>{css}</style>"
            f'<p style="text-align:center;color:{color};margin-top:80px;">'
            "← 从左侧选择一个章节</p>"
        )

    # -- 光标与编辑交互 --------------------------------------------------
    def _on_cursor_changed(self) -> None:
        cursor = self._browser.textCursor()
        block_num = cursor.block().blockNumber()
        if 0 <= block_num < len(self._block_para_indices):
            para_idx = self._block_para_indices[block_num]
            if 0 <= para_idx < len(self._paragraphs):
                self._active_para_idx = para_idx
                para = self._paragraphs[para_idx]
                if para.source:
                    self._source_text.setText(para.source)
                    self._review_btn.setChecked(para.reviewed)
                    self._review_btn.setText("✓ 已校对" if para.reviewed else "标记校对")
                    self._source_bar.show()
                    return
        self._active_para_idx = -1
        self._source_bar.hide()

    def _on_edit_clicked(self) -> None:
        if 0 <= self._active_para_idx < len(self._paragraphs):
            self._open_edit_dialog(self._paragraphs[self._active_para_idx])

    def _open_edit_dialog(self, para: Paragraph) -> None:
        dlg = _EditParagraphDialog(para.source, para.translation, self)
        if dlg.exec():
            new_text = dlg.translation_text()
            if new_text != para.translation:
                self.paragraphEdited.emit(para.id, new_text)

    def _on_retranslate_clicked(self) -> None:
        if 0 <= self._active_para_idx < len(self._paragraphs):
            para = self._paragraphs[self._active_para_idx]
            self.paragraphRetranslateRequested.emit(para.id)

    def _on_review_clicked(self) -> None:
        if 0 <= self._active_para_idx < len(self._paragraphs):
            para = self._paragraphs[self._active_para_idx]
            reviewed = self._review_btn.isChecked()
            self._review_btn.setText("✓ 已校对" if reviewed else "标记校对")
            self.paragraphReviewToggled.emit(para.id, reviewed)


def _html(text: str) -> str:
    """简单 HTML 转义 + 换行转 <br>。"""
    return (text.replace("&", "&amp;")
                .replace("<", "&lt;")
                .replace(">", "&gt;")
                .replace("\n", "<br>"))
