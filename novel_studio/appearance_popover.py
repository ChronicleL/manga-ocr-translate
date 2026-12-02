"""阅读外观弹出面板：护眼纸张背景、字号、字体粗细与文字颜色实时定制。"""

from __future__ import annotations

from pathlib import Path
from typing import Dict, List, Optional

from PySide6.QtCore import QPoint, Qt, Signal
from PySide6.QtGui import QColor
from PySide6.QtWidgets import (
    QColorDialog,
    QFrame,
    QGraphicsDropShadowEffect,
    QGridLayout,
    QHBoxLayout,
    QVBoxLayout,
    QWidget,
)
from qfluentwidgets import (
    BodyLabel,
    CaptionLabel,
    ComboBox,
    PushButton,
    StrongBodyLabel,
    ToolButton,
    FluentIcon as FIF,
    isDarkTheme,
)

from .config import FONT_WEIGHTS, LINE_HEIGHTS, READER_BG_PRESETS, NovelConfig

_WEIGHT_LABELS = {
    300: "细体",
    400: "标准",
    500: "适中",
    700: "加粗",
}

_LINE_HEIGHT_LABELS = {
    1.65: "紧凑",
    1.95: "舒适",
    2.25: "宽松",
}

_TEXT_COLOR_PRESETS = [
    ("", "默认", None),
    ("#1e293b", "墨黑", "#1e293b"),
    ("#433422", "暖棕", "#433422"),
    ("#3d5245", "竹青", "#3d5245"),
    ("#94a3b8", "柔灰", "#94a3b8"),
    ("#e4e4e7", "月白", "#e4e4e7"),
]


class AppearancePopover(QWidget):
    """点击顶部「阅读外观」时弹出的半悬浮卡片，所见即所得实时预览。"""

    appearanceChanged = Signal()

    def __init__(self, config: NovelConfig, accent: QColor, parent: Optional[QWidget] = None) -> None:
        super().__init__(parent)
        self._config = config
        self._accent = accent.name()
        self.setWindowFlags(
            Qt.WindowType.Popup
            | Qt.WindowType.FramelessWindowHint
            | Qt.WindowType.NoDropShadowWindowHint
        )
        self.setAttribute(Qt.WidgetAttribute.WA_TranslucentBackground)

        outer = QVBoxLayout(self)
        outer.setContentsMargins(10, 8, 10, 14)

        self._card = QFrame(self)
        self._card.setObjectName("appearanceCard")
        shadow = QGraphicsDropShadowEffect(self._card)
        shadow.setBlurRadius(24)
        shadow.setOffset(0, 6)
        shadow.setColor(QColor(0, 0, 0, 85))
        self._card.setGraphicsEffect(shadow)
        outer.addWidget(self._card)

        self._bg_buttons: Dict[str, PushButton] = {}
        self._weight_buttons: Dict[int, PushButton] = {}
        self._lh_buttons: Dict[float, PushButton] = {}
        self._color_buttons: Dict[str, PushButton] = {}
        self._font_paths: List[str] = [""]
        self._building = True
        self._build_card_ui()
        self._building = False
        self._sync_from_config()
        self.apply_theme()

    def _build_card_ui(self) -> None:
        box = QVBoxLayout(self._card)
        box.setContentsMargins(18, 16, 18, 16)
        box.setSpacing(14)

        header = QHBoxLayout()
        header.addWidget(StrongBodyLabel("阅读外观", self._card))
        header.addStretch(1)
        reset_btn = PushButton("恢复默认", self._card)
        reset_btn.setFixedHeight(26)
        reset_btn.clicked.connect(self._reset_defaults)
        header.addWidget(reset_btn)
        box.addLayout(header)

        # 1. 背景纸张预设
        box.addWidget(BodyLabel("阅读背景", self._card))
        bg_grid = QGridLayout()
        bg_grid.setSpacing(8)
        for idx, (key, info) in enumerate(READER_BG_PRESETS.items()):
            cell = QWidget(self._card)
            cell_layout = QVBoxLayout(cell)
            cell_layout.setContentsMargins(0, 0, 0, 0)
            cell_layout.setSpacing(4)
            cell_layout.setAlignment(Qt.AlignmentFlag.AlignCenter)

            btn = PushButton("", cell)
            btn.setCheckable(True)
            btn.setFixedSize(44, 30)
            btn.setCursor(Qt.CursorShape.PointingHandCursor)
            btn.clicked.connect(lambda _=False, k=key: self._select_bg(k))
            self._bg_buttons[key] = btn

            lbl = CaptionLabel(str(info["label"]), cell)
            lbl.setAlignment(Qt.AlignmentFlag.AlignCenter)
            cell_layout.addWidget(btn, 0, Qt.AlignmentFlag.AlignCenter)
            cell_layout.addWidget(lbl)
            bg_grid.addWidget(cell, idx // 3, idx % 3)
        box.addLayout(bg_grid)

        # 2. 字体与字号
        box.addWidget(BodyLabel("字体与字号", self._card))
        font_row = QHBoxLayout()
        font_row.setSpacing(8)
        self._font_box = ComboBox(self._card)
        self._font_box.addItem("自动（系统 CJK 字体）")
        try:
            from manga_extract.typeset import list_system_fonts
            for name, path in list_system_fonts():
                self._font_box.addItem(name)
                self._font_paths.append(path)
        except Exception:
            pass
        if self._config.reader_font_path and self._config.reader_font_path not in self._font_paths:
            self._font_box.addItem(Path(self._config.reader_font_path).name)
            self._font_paths.append(self._config.reader_font_path)
        self._font_box.currentIndexChanged.connect(self._on_font_changed)

        dec_btn = ToolButton(FIF.REMOVE, self._card)
        dec_btn.setFixedSize(30, 30)
        dec_btn.clicked.connect(lambda: self._step_size(-1))
        self._size_label = CaptionLabel(f"{self._config.reader_font_size}px", self._card)
        self._size_label.setFixedWidth(40)
        self._size_label.setAlignment(Qt.AlignmentFlag.AlignCenter)
        inc_btn = ToolButton(FIF.ADD, self._card)
        inc_btn.setFixedSize(30, 30)
        inc_btn.clicked.connect(lambda: self._step_size(1))

        font_row.addWidget(self._font_box, 1)
        font_row.addWidget(dec_btn)
        font_row.addWidget(self._size_label)
        font_row.addWidget(inc_btn)
        box.addLayout(font_row)

        # 3. 字体粗细
        box.addWidget(BodyLabel("字体粗细", self._card))
        weight_row = QHBoxLayout()
        weight_row.setSpacing(6)
        for w in FONT_WEIGHTS:
            btn = PushButton(_WEIGHT_LABELS[w], self._card)
            btn.setCheckable(True)
            btn.setFixedHeight(28)
            btn.setCursor(Qt.CursorShape.PointingHandCursor)
            btn.clicked.connect(lambda _=False, fw=w: self._select_weight(fw))
            self._weight_buttons[w] = btn
            weight_row.addWidget(btn, 1)
        box.addLayout(weight_row)

        # 3.5 行距
        box.addWidget(BodyLabel("段落行距", self._card))
        lh_row = QHBoxLayout()
        lh_row.setSpacing(6)
        for lh in LINE_HEIGHTS:
            btn = PushButton(_LINE_HEIGHT_LABELS[lh], self._card)
            btn.setCheckable(True)
            btn.setFixedHeight(28)
            btn.setCursor(Qt.CursorShape.PointingHandCursor)
            btn.clicked.connect(lambda _=False, v=lh: self._select_line_height(v))
            self._lh_buttons[lh] = btn
            lh_row.addWidget(btn, 1)
        box.addLayout(lh_row)

        # 4. 文字颜色
        box.addWidget(BodyLabel("文字颜色", self._card))
        color_row = QHBoxLayout()
        color_row.setSpacing(8)
        for code, title, swatch in _TEXT_COLOR_PRESETS:
            btn = PushButton("默" if not code else "", self._card)
            btn.setCheckable(True)
            btn.setToolTip(title)
            btn.setFixedSize(28, 28)
            btn.setCursor(Qt.CursorShape.PointingHandCursor)
            btn.clicked.connect(lambda _=False, c=code: self._select_color(c))
            self._color_buttons[code] = btn
            color_row.addWidget(btn)

        self._custom_color_btn = PushButton("自定义…", self._card)
        self._custom_color_btn.setFixedHeight(28)
        self._custom_color_btn.clicked.connect(self._pick_custom_color)
        color_row.addStretch(1)
        color_row.addWidget(self._custom_color_btn)
        box.addLayout(color_row)

        self._card.setFixedWidth(332)

    def show_below(self, anchor: QWidget) -> None:
        self._sync_from_config()
        self.apply_theme()
        self.adjustSize()
        pos = anchor.mapToGlobal(QPoint(0, anchor.height() + 4))
        # 尽量右对齐或保证不超出主窗口右边
        screen = anchor.screen()
        if screen is not None:
            avail = screen.availableGeometry()
            if pos.x() + self.width() > avail.right():
                pos.setX(max(avail.left(), avail.right() - self.width()))
        self.move(pos)
        self.show()

    def apply_theme(self) -> None:
        dark = isDarkTheme()
        card_bg = "#2b2b2e" if dark else "#ffffff"
        border = "rgba(255,255,255,0.12)" if dark else "rgba(0,0,0,0.10)"
        fg = "#f4f4f5" if dark else "#18181b"
        sub = "#a1a1aa" if dark else "#52525b"
        btn_bg = "rgba(255,255,255,0.06)" if dark else "rgba(0,0,0,0.04)"
        btn_border = "rgba(255,255,255,0.10)" if dark else "rgba(0,0,0,0.10)"

        self._card.setStyleSheet(
            f"#appearanceCard {{ background: {card_bg}; border: 1px solid {border}; border-radius: 12px; }}"
            f"#appearanceCard QLabel {{ color: {fg}; background: transparent; }}"
            f"#appearanceCard CaptionLabel {{ color: {sub}; background: transparent; }}"
        )

        # 刷新背景预设色块样式
        for key, btn in self._bg_buttons.items():
            swatch = str(READER_BG_PRESETS[key]["swatch"])
            if not swatch:
                swatch = "qlineargradient(x1:0,y1:0,x2:1,y2:1, stop:0 #ffffff, stop:0.49 #ffffff, stop:0.51 #1c1c1c, stop:1 #1c1c1c)"
            checked = (key == self._config.reader_bg_preset)
            ring = f"2px solid {self._accent}" if checked else f"1px solid {btn_border}"
            btn.setStyleSheet(
                f"PushButton {{ background: {swatch}; border: {ring}; border-radius: 7px; }}"
            )

        # 刷新粗细与行距按钮样式
        for w, btn in self._weight_buttons.items():
            checked = (w == self._config.reader_font_weight)
            bg = self._accent if checked else btn_bg
            tc = "#ffffff" if checked else fg
            bd = self._accent if checked else btn_border
            btn.setStyleSheet(
                f"PushButton {{ background: {bg}; color: {tc}; border: 1px solid {bd}; border-radius: 6px; }}"
            )
        for lh, btn in self._lh_buttons.items():
            checked = abs(lh - self._config.reader_line_height) < 0.01
            bg = self._accent if checked else btn_bg
            tc = "#ffffff" if checked else fg
            bd = self._accent if checked else btn_border
            btn.setStyleSheet(
                f"PushButton {{ background: {bg}; color: {tc}; border: 1px solid {bd}; border-radius: 6px; }}"
            )

        # 刷新文字颜色圆点样式
        cur_color = self._config.reader_text_color.lower()
        for code, _title, swatch in _TEXT_COLOR_PRESETS:
            btn = self._color_buttons[code]
            checked = (code.lower() == cur_color)
            ring = f"2px solid {self._accent}" if checked else f"1px solid {btn_border}"
            fill = swatch or ("#3f3f46" if dark else "#e4e4e7")
            tc = "#f4f4f5" if dark else "#18181b"
            btn.setStyleSheet(
                f"PushButton {{ background: {fill}; color: {tc}; border: {ring}; "
                f"border-radius: 14px; font-size: 11px; padding: 0; }}"
            )

        # 自定义颜色按钮提示
        preset_codes = {c.lower() for c, _, _ in _TEXT_COLOR_PRESETS}
        is_custom = bool(cur_color) and cur_color not in preset_codes
        if is_custom:
            self._custom_color_btn.setStyleSheet(
                f"PushButton {{ background: {cur_color}; color: #ffffff; border: 2px solid {self._accent}; "
                f"border-radius: 6px; padding: 2px 10px; }}"
            )
        else:
            self._custom_color_btn.setStyleSheet(
                f"PushButton {{ background: {btn_bg}; color: {fg}; border: 1px solid {btn_border}; "
                f"border-radius: 6px; padding: 2px 10px; }}"
            )

    def _sync_from_config(self) -> None:
        self._building = True
        self._size_label.setText(f"{self._config.reader_font_size}px")
        fp = self._config.reader_font_path
        idx = self._font_paths.index(fp) if fp in self._font_paths else 0
        self._font_box.setCurrentIndex(idx)
        for key, btn in self._bg_buttons.items():
            btn.setChecked(key == self._config.reader_bg_preset)
        for w, btn in self._weight_buttons.items():
            btn.setChecked(w == self._config.reader_font_weight)
        for lh, btn in self._lh_buttons.items():
            btn.setChecked(abs(lh - self._config.reader_line_height) < 0.01)
        cur = self._config.reader_text_color.lower()
        for code, btn in self._color_buttons.items():
            btn.setChecked(code.lower() == cur)
        self._building = False

    def _select_bg(self, key: str) -> None:
        self._config.reader_bg_preset = key
        # 切换护眼纸张时自动切回该纸张的最佳对比默认文字色，避免深纸配深字
        self._config.reader_text_color = ""
        self._sync_from_config()
        self.apply_theme()
        self.appearanceChanged.emit()

    def _select_weight(self, weight: int) -> None:
        self._config.reader_font_weight = weight
        self._sync_from_config()
        self.apply_theme()
        self.appearanceChanged.emit()

    def _select_line_height(self, lh: float) -> None:
        self._config.reader_line_height = lh
        self._sync_from_config()
        self.apply_theme()
        self.appearanceChanged.emit()

    def _select_color(self, color_code: str) -> None:
        self._config.reader_text_color = color_code
        self._sync_from_config()
        self.apply_theme()
        self.appearanceChanged.emit()

    def _pick_custom_color(self) -> None:
        initial = QColor(self._config.reader_text_color or "#333333")
        color = QColorDialog.getColor(initial, self, "选择阅读文字颜色")
        if color.isValid():
            self._config.reader_text_color = color.name()
            self._sync_from_config()
            self.apply_theme()
            self.appearanceChanged.emit()

    def _step_size(self, delta: int) -> None:
        self._config.reader_font_size = max(12, min(32, self._config.reader_font_size + delta))
        self._size_label.setText(f"{self._config.reader_font_size}px")
        self.appearanceChanged.emit()

    def _on_font_changed(self, idx: int) -> None:
        if self._building or not (0 <= idx < len(self._font_paths)):
            return
        self._config.reader_font_path = self._font_paths[idx]
        self.appearanceChanged.emit()

    def _reset_defaults(self) -> None:
        self._config.reader_bg_preset = "theme"
        self._config.reader_text_color = ""
        self._config.reader_font_weight = 400
        self._config.reader_line_height = 1.95
        self._config.reader_font_size = 17
        self._config.reader_font_path = ""
        self._sync_from_config()
        self.apply_theme()
        self.appearanceChanged.emit()
