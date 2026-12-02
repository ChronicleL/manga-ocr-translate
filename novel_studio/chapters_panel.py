"""左栏：章节列表面板。

使用 QListWidgetItem.setForeground() 设置状态颜色，不依赖 QLabel stylesheet，
避免 qfluentwidgets ListWidget 的 stylesheet 继承覆盖问题。
右侧状态徽标通过 QStyledItemDelegate 绘制。
"""

from __future__ import annotations

from typing import List, Optional, Tuple

from PySide6.QtCore import Qt, QRect, Signal
from PySide6.QtGui import QBrush, QColor, QFont, QPainter
from PySide6.QtWidgets import (
    QHBoxLayout,
    QListWidgetItem,
    QStyleOptionViewItem,
    QVBoxLayout,
    QWidget,
)
from qfluentwidgets import CaptionLabel, ListItemDelegate, ListWidget, StrongBodyLabel

from .project import (
    ChapterMeta,
    NovelProject,
    STATUS_PENDING,
    STATUS_REVIEWED,
    STATUS_TRANSLATED,
    STATUS_TRANSLATING,
)

_STATUS_LABEL = {
    STATUS_PENDING: "待译",
    STATUS_TRANSLATING: "翻译中",
    STATUS_TRANSLATED: "已译",
    STATUS_REVIEWED: "已校对",
}

# 章节标题颜色：(dark_hex, light_hex)
_STATUS_TITLE_COLOR: dict[str, tuple[str, str]] = {
    STATUS_PENDING:     ("#94a3b8", "#64748b"),
    STATUS_TRANSLATING: ("#60a5fa", "#2563eb"),
    STATUS_TRANSLATED:  ("#60a5fa", "#2563eb"),
    STATUS_REVIEWED:    ("#4ade80", "#16a34a"),
}

# 右侧状态徽标颜色
_STATUS_BADGE_COLOR: dict[str, str] = {
    STATUS_PENDING:     "#64748b",
    STATUS_TRANSLATING: "#3b82f6",
    STATUS_TRANSLATED:  "#3b82f6",
    STATUS_REVIEWED:    "#22c55e",
}

# QListWidgetItem 自定义 role
_ROLE_META_STATUS = Qt.ItemDataRole.UserRole + 1   # 章节状态字符串
_ROLE_BADGE_TEXT  = Qt.ItemDataRole.UserRole + 2   # 右侧徽标文字


class _ChapterDelegate(ListItemDelegate):
    """在每个 item 右侧绘制状态徽标（小字、彩色），并为长标题留出右侧安全区。"""

    def sizeHint(self, option: QStyleOptionViewItem, index):
        sz = super().sizeHint(option, index)
        sz.setHeight(max(sz.height(), 36))
        return sz

    def paint(self, painter: QPainter, option: QStyleOptionViewItem, index) -> None:
        # 收缩 text rect 避免长标题撞到右侧状态徽标
        opt = QStyleOptionViewItem(option)
        opt.rect = option.rect.adjusted(0, 0, -56, 0)
        super().paint(painter, opt, index)

        badge = index.data(_ROLE_BADGE_TEXT)
        status = index.data(_ROLE_META_STATUS)
        if not badge or not status:
            return

        badge_color = QColor(_STATUS_BADGE_COLOR.get(status, "#64748b"))
        font = QFont(option.font)
        font.setPointSize(max(7, font.pointSize() - 2))
        painter.save()
        painter.setFont(font)
        painter.setPen(badge_color)
        badge_rect = QRect(option.rect.right() - 60, option.rect.top(),
                           52, option.rect.height())
        painter.drawText(badge_rect,
                         Qt.AlignmentFlag.AlignRight | Qt.AlignmentFlag.AlignVCenter,
                         badge)
        painter.restore()


class ChaptersPanel(QWidget):
    chapterSelected = Signal(int)   # chapter_index

    def __init__(self, parent: QWidget | None = None) -> None:
        super().__init__(parent)
        self._dark: bool = False
        self._pending_fg: Optional[str] = None
        # 存储 (meta, done, total) 以供 apply_theme 重新着色
        self._metas: List[Tuple[ChapterMeta, int, int]] = []

        header = QHBoxLayout()
        header.setContentsMargins(12, 10, 12, 4)
        self._title = StrongBodyLabel("章节", self)
        self._count = CaptionLabel("", self)
        header.addWidget(self._title)
        header.addStretch(1)
        header.addWidget(self._count)

        self._list = ListWidget(self)
        self._list.setSelectionMode(ListWidget.SelectionMode.SingleSelection)
        self._list.setItemDelegate(_ChapterDelegate(self._list))
        self._list.currentRowChanged.connect(self._on_row_changed)

        layout = QVBoxLayout(self)
        layout.setContentsMargins(0, 0, 0, 0)
        layout.setSpacing(0)
        layout.addLayout(header)
        layout.addWidget(self._list, 1)

    # -- 公开 API -------------------------------------------------------
    def set_project(self, project: Optional[NovelProject]) -> None:
        self._metas.clear()
        self._list.clear()
        if project is None:
            self._count.setText("")
            return
        for meta in project.chapters:
            self._append_chapter(meta)
        self._count.setText(f"{len(project.chapters)} 章" if project.chapters else "")

    def apply_theme(self, dark: bool, fg: str = "", muted_fg: str = "") -> None:
        """更新所有条目的颜色，存储 dark 与纸张文字色供新建条目使用。"""
        self._dark = dark
        self._pending_fg = muted_fg or None
        if fg:
            self._title.setStyleSheet(f"color: {fg};")
        else:
            self._title.setStyleSheet("")
        if muted_fg:
            self._count.setStyleSheet(f"color: {muted_fg};")
        else:
            self._count.setStyleSheet("")
        for idx, (meta, done, total) in enumerate(self._metas):
            item = self._list.item(idx)
            if item:
                self._apply_color(item, meta)

    def update_chapter(self, index: int, meta: ChapterMeta,
                       done: int = -1, total: int = 0) -> None:
        if 0 <= index < len(self._metas):
            self._metas[index] = (meta, done, total)
            item = self._list.item(index)
            if item:
                self._update_item(item, meta, done, total)

    def select_chapter(self, index: int) -> None:
        self._list.setCurrentRow(index)

    def current_index(self) -> int:
        return self._list.currentRow()

    # -- 内部 ----------------------------------------------------------
    def _append_chapter(self, meta: ChapterMeta) -> None:
        item = QListWidgetItem(meta.title)
        self._apply_color(item, meta)
        item.setData(_ROLE_META_STATUS, meta.status)
        item.setData(_ROLE_BADGE_TEXT,
                     _STATUS_LABEL.get(meta.status, meta.status))
        self._list.addItem(item)
        self._metas.append((meta, -1, 0))

    def _update_item(self, item: QListWidgetItem, meta: ChapterMeta,
                     done: int, total: int) -> None:
        item.setText(meta.title)
        self._apply_color(item, meta)
        item.setData(_ROLE_META_STATUS, meta.status)
        badge = (f"{done}/{total}" if done >= 0 and total > 0
                 else _STATUS_LABEL.get(meta.status, meta.status))
        item.setData(_ROLE_BADGE_TEXT, badge)

    def _apply_color(self, item: QListWidgetItem, meta: ChapterMeta) -> None:
        """通过 setForeground 直接设置 item 文字颜色，不受父级 stylesheet 干扰。"""
        if meta.status == STATUS_PENDING and self._pending_fg:
            item.setForeground(QBrush(QColor(self._pending_fg)))
            return
        dark_c, light_c = _STATUS_TITLE_COLOR.get(meta.status, ("#94a3b8", "#64748b"))
        item.setForeground(QBrush(QColor(dark_c if self._dark else light_c)))

    def _on_row_changed(self, row: int) -> None:
        if row >= 0:
            self.chapterSelected.emit(row)
