"""Continuous vertical webtoon reader: seamless top-to-bottom scrolling across a chapter."""

from __future__ import annotations

from pathlib import Path
from typing import Dict, List, Optional, Tuple

from PySide6.QtCore import QPointF, QRect, QRectF, QSize, Qt, QTimer, Signal
from PySide6.QtGui import (
    QColor,
    QImage,
    QImageReader,
    QKeySequence,
    QPainter,
    QPainterPath,
    QPixmap,
    QRegion,
    QShortcut,
)
from PySide6.QtWidgets import (
    QFrame,
    QGraphicsDropShadowEffect,
    QHBoxLayout,
    QScrollArea,
    QVBoxLayout,
    QWidget,
)
from qfluentwidgets import (
    Action,
    BodyLabel,
    CaptionLabel,
    FluentIcon as FIF,
    RoundMenu,
    ToolTipFilter,
    TransparentPushButton,
    TransparentToggleToolButton,
    TransparentToolButton,
    VerticalSeparator,
)

from .shortcuts import hint

MAX_STRIP_PX = 2048      # slice tall images into <= 2048px strips to avoid texture limits
MIN_WIDTH_RATIO = 0.35
MAX_WIDTH_RATIO = 2.0
DEFAULT_WIDTH_RATIO = 0.85
ZOOM_STEP = 1.12
PRELOAD_SCREENS = 1.5    # preload pages within 1.5 viewport heights above/below


def _read_image_size(path: Path) -> Tuple[int, int]:
    """Read pixel dimensions from image header without decoding full pixel data."""
    reader = QImageReader(str(path))
    sz = reader.size()
    if sz.isValid() and sz.width() > 0 and sz.height() > 0:
        return sz.width(), sz.height()
    return 900, 1200


class _WebtoonPageWidget(QWidget):
    """One page inside the continuous vertical scroll column, rendered lazily in strips."""

    activated = Signal(str, int, int)       # page_id, orig_x, orig_y
    reprocessRequested = Signal(str)        # page_id
    overlayToggleRequested = Signal()

    def __init__(
        self,
        page_id: str,
        page_number: int,
        image_path: Path,
        orig_w: int,
        orig_h: int,
        parent: Optional[QWidget] = None,
    ) -> None:
        super().__init__(parent)
        self.page_id = page_id
        self.page_number = page_number
        self.image_path = image_path
        self.orig_w = max(1, orig_w)
        self.orig_h = max(1, orig_h)
        self._display_w = min(900, self.orig_w)
        self._active = False
        self._show_overlay = False
        self._overlay_image: Optional[QImage] = None
        self._strips: List[Tuple[int, QPixmap]] = []   # [(logical_y_offset, pixmap)]
        self._built_key: Optional[Tuple[int, float, bool, int]] = None
        self._overlay_ver = 0
        self._dark = True

        self.setAttribute(Qt.WidgetAttribute.WA_OpaquePaintEvent, False)
        self.setContextMenuPolicy(Qt.ContextMenuPolicy.DefaultContextMenu)
        self._update_geometry()

    def set_theme(self, dark: bool) -> None:
        self._dark = dark
        self.update()

    def set_display_width(self, width: int) -> None:
        width = max(120, width)
        if width == self._display_w:
            return
        self._display_w = width
        self._update_geometry()
        if self._active:
            self._ensure_strips()
        else:
            self._release_strips()

    def _update_geometry(self) -> None:
        display_h = max(40, int(round(self.orig_h * self._display_w / self.orig_w)))
        self.setFixedSize(self._display_w, display_h)

    def set_active(self, active: bool) -> None:
        if active == self._active:
            if active:
                self._ensure_strips()
            return
        self._active = active
        if active:
            self._ensure_strips()
        else:
            self._release_strips()
        self.update()

    def set_overlay_image(self, image: Optional[QImage]) -> None:
        self._overlay_image = image
        self._overlay_ver += 1
        if self._active and self._show_overlay:
            self._ensure_strips()
            self.update()

    def set_show_overlay(self, show: bool) -> None:
        if show == self._show_overlay:
            return
        self._show_overlay = show
        if self._active:
            self._ensure_strips()
            self.update()

    def _release_strips(self) -> None:
        self._strips.clear()
        self._built_key = None

    def _ensure_strips(self) -> None:
        dpr = max(1.0, float(self.devicePixelRatioF()))
        use_overlay = self._show_overlay and (self._overlay_image is not None)
        key = (self._display_w, round(dpr, 2), use_overlay, self._overlay_ver if use_overlay else 0)
        if self._built_key == key and self._strips:
            return

        target_w_px = max(1, int(round(self._display_w * dpr)))
        target_h_px = max(1, int(round(self.height() * dpr)))

        if use_overlay and self._overlay_image is not None:
            img = self._overlay_image
            if img.width() != target_w_px or img.height() != target_h_px:
                img = img.scaled(
                    target_w_px,
                    target_h_px,
                    Qt.AspectRatioMode.IgnoreAspectRatio,
                    Qt.TransformationMode.SmoothTransformation,
                )
        else:
            reader = QImageReader(str(self.image_path))
            reader.setScaledSize(QSize(target_w_px, target_h_px))
            img = reader.read()
            if img.isNull():
                self._strips = []
                self._built_key = key
                return

        strips: List[Tuple[int, QPixmap]] = []
        y_px = 0
        total_h_px = img.height()
        while y_px < total_h_px:
            h_px = min(MAX_STRIP_PX, total_h_px - y_px)
            sub = img.copy(0, y_px, img.width(), h_px)
            pm = QPixmap.fromImage(sub)
            pm.setDevicePixelRatio(dpr)
            strips.append((int(round(y_px / dpr)), pm))
            y_px += h_px

        self._strips = strips
        self._built_key = key

    def paintEvent(self, event) -> None:
        painter = QPainter(self)
        rect = event.rect()
        if self._strips:
            for y_off, pm in self._strips:
                h_log = pm.height() / max(1.0, pm.devicePixelRatio())
                if y_off + h_log < rect.top() or y_off > rect.bottom():
                    continue
                painter.drawPixmap(0, y_off, pm)
        else:
            bg = QColor("#252526") if self._dark else QColor("#f0f0f0")
            fg = QColor("#888888") if self._dark else QColor("#666666")
            painter.fillRect(rect, bg)
            painter.setPen(fg)
            painter.drawText(
                QRect(0, 0, self.width(), min(self.height(), 200)),
                Qt.AlignmentFlag.AlignCenter,
                f"第 {self.page_number} 页",
            )
        painter.end()

    def mouseDoubleClickEvent(self, event) -> None:
        if event.button() == Qt.MouseButton.LeftButton:
            scale = self.orig_w / max(1, self.width())
            ix = int(round(event.position().x() * scale))
            iy = int(round(event.position().y() * scale))
            self.activated.emit(self.page_id, ix, iy)
            event.accept()
            return
        super().mouseDoubleClickEvent(event)

    def contextMenuEvent(self, event) -> None:
        menu = RoundMenu(parent=self)
        act_edit = Action(FIF.EDIT, f"在单页精修模式编辑第 {self.page_number} 页")
        scale = self.orig_w / max(1, self.width())
        ix = int(round(event.pos().x() * scale))
        iy = int(round(event.pos().y() * scale))
        act_edit.triggered.connect(lambda: self.activated.emit(self.page_id, ix, iy))
        menu.addAction(act_edit)

        act_toggle = Action(FIF.PHOTO, "切换原图 / 叠图（空格）")
        act_toggle.triggered.connect(lambda: self.overlayToggleRequested.emit())
        menu.addAction(act_toggle)

        menu.addSeparator()
        act_rec = Action(FIF.SYNC, f"重新识别第 {self.page_number} 页")
        act_rec.triggered.connect(lambda: self.reprocessRequested.emit(self.page_id))
        menu.addAction(act_rec)
        menu.exec(event.globalPos())


class _WebtoonBar(QFrame):
    """Bottom floating control bar for the webtoon scroll reader."""

    exitRequested = Signal()
    overlayToggled = Signal(bool)
    focusToggled = Signal(bool)
    zoomInRequested = Signal()
    zoomOutRequested = Signal()
    fitRequested = Signal()

    def __init__(self, parent: Optional[QWidget] = None) -> None:
        super().__init__(parent)
        self.setObjectName("floatBar")

        self.exit_button = TransparentPushButton(FIF.EDIT, "单页精修", self)
        self.exit_button.clicked.connect(self.exitRequested)
        self.exit_button.setToolTip(hint("返回单页编辑画布", "toggle_webtoon_mode"))
        self.exit_button.installEventFilter(ToolTipFilter(self.exit_button))

        self.page_label = CaptionLabel("0 / 0", self)
        self.page_label.setMinimumWidth(48)
        self.page_label.setAlignment(Qt.AlignmentFlag.AlignCenter)

        self.overlay_button = TransparentToggleToolButton(FIF.PHOTO, self)
        self.overlay_button.toggled.connect(self.overlayToggled)
        self.overlay_button.setToolTip("原图 ⇄ 译文叠图（空格）")
        self.overlay_button.installEventFilter(ToolTipFilter(self.overlay_button))

        self.focus_button = TransparentToggleToolButton(FIF.FULL_SCREEN, self)
        self.focus_button.toggled.connect(self.focusToggled)
        self.focus_button.setToolTip("专注阅读（隐藏左右面板）")
        self.focus_button.installEventFilter(ToolTipFilter(self.focus_button))

        self.zoom_out_button = TransparentToolButton(FIF.ZOOM_OUT, self)
        self.zoom_out_button.clicked.connect(self.zoomOutRequested)
        self.zoom_label = CaptionLabel("85%", self)
        self.zoom_label.setFixedWidth(44)
        self.zoom_label.setAlignment(Qt.AlignmentFlag.AlignCenter)
        self.zoom_in_button = TransparentToolButton(FIF.ZOOM_IN, self)
        self.zoom_in_button.clicked.connect(self.zoomInRequested)
        self.fit_button = TransparentToolButton(FIF.FIT_PAGE, self)
        self.fit_button.clicked.connect(self.fitRequested)

        for btn, tip in (
            (self.zoom_out_button, "缩小阅读宽度（Ctrl + 滚轮）"),
            (self.zoom_in_button, "放大阅读宽度（Ctrl + 滚轮）"),
            (self.fit_button, "重置为舒适阅读宽度"),
        ):
            btn.setToolTip(tip)
            btn.installEventFilter(ToolTipFilter(btn))

        row = QHBoxLayout(self)
        row.setContentsMargins(10, 6, 10, 6)
        row.setSpacing(2)
        row.addWidget(self.exit_button)
        row.addWidget(VerticalSeparator(self))
        row.addWidget(self.page_label)
        row.addWidget(self.overlay_button)
        row.addWidget(self.focus_button)
        row.addWidget(VerticalSeparator(self))
        row.addWidget(self.zoom_out_button)
        row.addWidget(self.zoom_label)
        row.addWidget(self.zoom_in_button)
        row.addWidget(self.fit_button)

        shadow = QGraphicsDropShadowEffect(self)
        shadow.setBlurRadius(24)
        shadow.setOffset(0, 4)
        shadow.setColor(QColor(0, 0, 0, 70))
        self.setGraphicsEffect(shadow)
        self.apply_theme(False)

    def set_page_indicator(self, current: int, total: int) -> None:
        self.page_label.setText(f"{current} / {total}" if total else "0 / 0")

    def set_zoom_ratio(self, ratio: float) -> None:
        self.zoom_label.setText(f"{round(ratio * 100)}%")

    def set_overlay_checked(self, checked: bool) -> None:
        self.overlay_button.blockSignals(True)
        self.overlay_button.setChecked(checked)
        self.overlay_button.blockSignals(False)

    def set_focus_checked(self, checked: bool) -> None:
        self.focus_button.blockSignals(True)
        self.focus_button.setChecked(checked)
        self.focus_button.blockSignals(False)

    def apply_theme(self, dark: bool) -> None:
        background = "rgba(43, 43, 43, 0.94)" if dark else "rgba(255, 255, 255, 0.94)"
        border = "rgba(255, 255, 255, 0.10)" if dark else "rgba(0, 0, 0, 0.10)"
        self.setStyleSheet(
            f"#floatBar {{ background: {background}; border: 1px solid {border};"
            " border-radius: 21px; }"
        )


class _WebtoonScrollArea(QScrollArea):
    """Scroll area supporting Ctrl+Wheel width zoom."""

    zoomStep = Signal(float)

    def wheelEvent(self, event) -> None:
        if event.modifiers() & Qt.KeyboardModifier.ControlModifier:
            delta = event.angleDelta().y()
            if delta:
                self.zoomStep.emit(ZOOM_STEP ** (delta / 120.0))
            event.accept()
            return
        super().wheelEvent(event)


class WebtoonReaderPane(QWidget):
    """Full-chapter continuous vertical scroll reader with lazy strip rendering."""

    exitRequested = Signal()
    pageChanged = Signal(str)
    pageActivated = Signal(str, int, int)
    reprocessRequested = Signal(str)
    overlayToggled = Signal(bool)
    focusToggled = Signal(bool)
    overlayNeeded = Signal(str)

    def __init__(self, parent: Optional[QWidget] = None) -> None:
        super().__init__(parent)
        self._pages: List[_WebtoonPageWidget] = []
        self._by_id: Dict[str, _WebtoonPageWidget] = {}
        self._width_ratio = DEFAULT_WIDTH_RATIO
        self._show_overlay = False
        self._dark = True
        self._current_page_id = ""
        self._programmatic_scroll = False

        self.scroll_area = _WebtoonScrollArea(self)
        self.scroll_area.setWidgetResizable(True)
        self.scroll_area.setFrameShape(QFrame.Shape.NoFrame)
        self.scroll_area.setHorizontalScrollBarPolicy(Qt.ScrollBarPolicy.ScrollBarAsNeeded)
        self.scroll_area.setVerticalScrollBarPolicy(Qt.ScrollBarPolicy.ScrollBarAsNeeded)
        self.scroll_area.setObjectName("webtoonScroll")
        self.scroll_area.setStyleSheet("#webtoonScroll { background: transparent; }")
        self.scroll_area.viewport().setAutoFillBackground(False)
        self.scroll_area.zoomStep.connect(self._zoom_by)
        self.scroll_area.verticalScrollBar().valueChanged.connect(self._on_scrolled)

        self._container = QWidget(self.scroll_area)
        self._container.setStyleSheet("background: transparent;")
        self._column = QVBoxLayout(self._container)
        self._column.setContentsMargins(0, 12, 0, 76)
        self._column.setSpacing(0)
        self._column.setAlignment(Qt.AlignmentFlag.AlignHCenter)
        self.scroll_area.setWidget(self._container)

        layout = QVBoxLayout(self)
        layout.setContentsMargins(0, 0, 0, 0)
        layout.addWidget(self.scroll_area)

        self.hint = BodyLabel("导入页面后可在条漫阅读模式下连续下拉浏览", self)
        self.hint.setAlignment(Qt.AlignmentFlag.AlignCenter)
        self.hint.setWordWrap(True)
        self.hint.setAttribute(Qt.WidgetAttribute.WA_TransparentForMouseEvents)
        self.hint.hide()

        self.bar = _WebtoonBar(self)
        self.bar.exitRequested.connect(self.exitRequested)
        self.bar.overlayToggled.connect(self._on_bar_overlay_toggled)
        self.bar.focusToggled.connect(self.focusToggled)
        self.bar.zoomInRequested.connect(lambda: self._zoom_by(ZOOM_STEP))
        self.bar.zoomOutRequested.connect(lambda: self._zoom_by(1 / ZOOM_STEP))
        self.bar.fitRequested.connect(self.fit_width)

        self._sync_timer = QTimer(self)
        self._sync_timer.setSingleShot(True)
        self._sync_timer.setInterval(30)
        self._sync_timer.timeout.connect(self.sync_visible)

        space = QShortcut(QKeySequence(Qt.Key.Key_Space), self)
        space.setContext(Qt.ShortcutContext.WidgetWithChildrenShortcut)
        space.activated.connect(self.bar.overlay_button.toggle)

    # -- public API ---------------------------------------------------------
    def set_pages(self, entries: List[Tuple[str, Path]]) -> None:
        """Populate vertical strip list from ``[(page_id, image_path)]``."""
        self.clear()
        if not entries:
            self.hint.show()
            self.bar.set_page_indicator(0, 0)
            return
        self.hint.hide()
        target_w = self._compute_display_width()
        for num, (page_id, path) in enumerate(entries, start=1):
            ow, oh = _read_image_size(path)
            widget = _WebtoonPageWidget(page_id, num, path, ow, oh, self._container)
            widget.set_theme(self._dark)
            widget.set_show_overlay(self._show_overlay)
            widget.set_display_width(target_w)
            widget.activated.connect(self.pageActivated)
            widget.reprocessRequested.connect(self.reprocessRequested)
            widget.overlayToggleRequested.connect(self.bar.overlay_button.toggle)
            self._column.addWidget(widget, 0, Qt.AlignmentFlag.AlignHCenter)
            self._pages.append(widget)
            self._by_id[page_id] = widget
        self._current_page_id = entries[0][0]
        self.bar.set_page_indicator(1, len(entries))
        self._sync_timer.start()

    def clear(self) -> None:
        for w in self._pages:
            self._column.removeWidget(w)
            w.deleteLater()
        self._pages.clear()
        self._by_id.clear()
        self._current_page_id = ""
        self.bar.set_page_indicator(0, 0)

    def page_count(self) -> int:
        return len(self._pages)

    def current_page_id(self) -> str:
        return self._current_page_id

    def set_show_overlay(self, show: bool) -> None:
        self._show_overlay = show
        self.bar.set_overlay_checked(show)
        for page in self._pages:
            page.set_show_overlay(show)
        if show:
            self._request_visible_overlays()

    def set_page_overlay(self, page_id: str, image: Optional[QImage]) -> None:
        widget = self._by_id.get(page_id)
        if widget is not None:
            widget.set_overlay_image(image)

    def invalidate_page_overlay(self, page_id: str) -> None:
        widget = self._by_id.get(page_id)
        if widget is not None:
            widget.set_overlay_image(None)
            if self._show_overlay and widget._active:
                self.overlayNeeded.emit(page_id)

    def scroll_to_page(self, page_id: str) -> None:
        widget = self._by_id.get(page_id)
        if widget is None:
            return
        self._programmatic_scroll = True
        try:
            self.scroll_area.verticalScrollBar().setValue(max(0, widget.y() - 8))
            self._current_page_id = page_id
            self.bar.set_page_indicator(widget.page_number, len(self._pages))
        finally:
            self._programmatic_scroll = False
        self.sync_visible()

    def fit_width(self) -> None:
        self._width_ratio = DEFAULT_WIDTH_RATIO
        self._apply_width()

    def _zoom_by(self, factor: float) -> None:
        new_ratio = min(MAX_WIDTH_RATIO, max(MIN_WIDTH_RATIO, self._width_ratio * factor))
        if abs(new_ratio - self._width_ratio) < 1e-4:
            return
        self._width_ratio = new_ratio
        self._apply_width()

    def _compute_display_width(self) -> int:
        vp_w = max(320, self.scroll_area.viewport().width())
        base = max(240, vp_w - 36)
        return max(180, int(round(base * self._width_ratio)))

    def _apply_width(self) -> None:
        self.bar.set_zoom_ratio(self._width_ratio)
        w = self._compute_display_width()
        for page in self._pages:
            page.set_display_width(w)
        self._sync_timer.start()

    def apply_theme(self, dark: bool) -> None:
        self._dark = dark
        self.bar.apply_theme(dark)
        for page in self._pages:
            page.set_theme(dark)

    # -- visibility & scroll sync -------------------------------------------
    def _on_bar_overlay_toggled(self, checked: bool) -> None:
        self.set_show_overlay(checked)
        self.overlayToggled.emit(checked)

    def _on_scrolled(self, _value: int) -> None:
        self._sync_timer.start()

    def sync_visible(self) -> None:
        """Activate pages near the viewport, release distant pages, and track current page."""
        if not self._pages:
            return
        sb = self.scroll_area.verticalScrollBar()
        top = sb.value()
        vp_h = max(100, self.scroll_area.viewport().height())
        bottom = top + vp_h
        center_y = top + vp_h * 0.35
        buf = vp_h * PRELOAD_SCREENS

        active_page: Optional[_WebtoonPageWidget] = None
        best_dist = float("inf")

        for page in self._pages:
            py1 = page.y()
            py2 = py1 + page.height()
            near = (py2 >= top - buf) and (py1 <= bottom + buf)
            page.set_active(near)

            if py1 <= center_y <= py2:
                active_page = page
                best_dist = 0.0
            elif active_page is None or best_dist > 0.0:
                mid = (py1 + py2) / 2.0
                dist = abs(mid - center_y)
                if dist < best_dist:
                    best_dist = dist
                    active_page = page

        if self._show_overlay:
            self._request_visible_overlays()

        if active_page is not None:
            self.bar.set_page_indicator(active_page.page_number, len(self._pages))
            if active_page.page_id != self._current_page_id:
                self._current_page_id = active_page.page_id
                if not self._programmatic_scroll:
                    self.pageChanged.emit(active_page.page_id)

    def _request_visible_overlays(self) -> None:
        for page in self._pages:
            if page._active and page._overlay_image is None:
                self.overlayNeeded.emit(page.page_id)

    def resizeEvent(self, event) -> None:
        super().resizeEvent(event)
        self.hint.setGeometry(self.rect().adjusted(24, 24, -24, -24))
        self._apply_width()
        self._place_bar()
        self._round_corners()

    def showEvent(self, event) -> None:
        super().showEvent(event)
        self._apply_width()
        self._place_bar()
        self.sync_visible()

    def _place_bar(self) -> None:
        self.bar.adjustSize()
        self.bar.move((self.width() - self.bar.width()) // 2,
                      self.height() - self.bar.height() - 18)
        self.bar.raise_()

    def _round_corners(self, radius: int = 7) -> None:
        path = QPainterPath()
        path.addRoundedRect(QRectF(self.rect()), radius, radius)
        self.scroll_area.viewport().setMask(QRegion(path.toFillPolygon().toPolygon()))
