"""右栏：术语表面板（支持添加、双击编辑、备注与删除）。"""

from __future__ import annotations

from typing import Optional

from PySide6.QtWidgets import (
    QDialog,
    QFrame,
    QHBoxLayout,
    QListWidget,
    QListWidgetItem,
    QVBoxLayout,
    QWidget,
)
from qfluentwidgets import (
    BodyLabel,
    CaptionLabel,
    FluentIcon as FIF,
    LineEdit,
    PrimaryPushButton,
    PushButton,
    StrongBodyLabel,
    isDarkTheme,
)

from manga_extract.studio.ui_common import apply_dialog_theme, apply_titlebar_theme
from novel_extract.glossary import Glossary, GlossaryEntry
from .project import NovelProject


class _EditGlossaryDialog(QDialog):
    """双击术语条目时弹出的编辑对话框。"""

    def __init__(self, entry: GlossaryEntry, parent: Optional[QWidget] = None) -> None:
        super().__init__(parent)
        self.setWindowTitle("编辑术语")
        self.resize(380, 240)

        layout = QVBoxLayout(self)
        layout.setContentsMargins(18, 16, 18, 16)
        layout.setSpacing(10)

        card = QFrame(self)
        card.setObjectName("dialogCard")
        card_layout = QVBoxLayout(card)
        card_layout.setContentsMargins(14, 12, 14, 14)
        card_layout.setSpacing(8)

        card_layout.addWidget(BodyLabel("原文", card))
        self.src_edit = LineEdit(card)
        self.src_edit.setText(entry.source)
        card_layout.addWidget(self.src_edit)

        card_layout.addWidget(BodyLabel("译文", card))
        self.trl_edit = LineEdit(card)
        self.trl_edit.setText(entry.target)
        card_layout.addWidget(self.trl_edit)

        card_layout.addWidget(BodyLabel("备注（可选）", card))
        self.note_edit = LineEdit(card)
        self.note_edit.setText(entry.note)
        card_layout.addWidget(self.note_edit)
        layout.addWidget(card)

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


class GlossaryPanel(QWidget):
    """术语表右栏：列表 + 新增 / 双击编辑 / 删除。"""

    def __init__(self, parent: QWidget | None = None) -> None:
        super().__init__(parent)
        self.setObjectName("glossaryPanel")
        self.setMinimumWidth(240)
        self._glossary: Optional[Glossary] = None
        self._project: Optional[NovelProject] = None
        self._build_ui()

    # -- UI 构建 --------------------------------------------------------
    def _build_ui(self) -> None:
        root = QVBoxLayout(self)
        root.setContentsMargins(12, 12, 12, 12)
        root.setSpacing(10)

        root.addWidget(StrongBodyLabel("术语表", self))

        self._list = QListWidget(self)
        self._list.setAlternatingRowColors(True)
        self._list.itemDoubleClicked.connect(self._on_edit)
        root.addWidget(self._list, 1)

        hint = CaptionLabel(
            "人名、地名、技能名的固定译法（双击可编辑）。\n翻译时会自动按批次匹配并注入给 AI。", self)
        hint.setWordWrap(True)
        root.addWidget(hint)

        # 分隔线
        line = QFrame(self)
        line.setFrameShape(QFrame.Shape.HLine)
        line.setStyleSheet("border: none; border-top: 1px solid #334155;")
        root.addWidget(line)

        # 新增输入区
        root.addWidget(BodyLabel("新增术语", self))
        self._src_input = LineEdit(self)
        self._src_input.setPlaceholderText("原文（如：キリト）")
        self._trl_input = LineEdit(self)
        self._trl_input.setPlaceholderText("译文（如：桐人）")
        self._note_input = LineEdit(self)
        self._note_input.setPlaceholderText("备注（可选，如：男主）")
        for w in (self._src_input, self._trl_input, self._note_input):
            root.addWidget(w)

        btn_row = QHBoxLayout()
        self._add_btn = PushButton(FIF.ADD, "添加", self)
        self._add_btn.clicked.connect(self._on_add)
        self._del_btn = PushButton(FIF.DELETE, "删除选中", self)
        self._del_btn.clicked.connect(self._on_delete)
        btn_row.addWidget(self._add_btn)
        btn_row.addWidget(self._del_btn)
        root.addLayout(btn_row)

        self._empty_hint = CaptionLabel("暂无术语，翻译前建议先添加人名对照。", self)
        self._empty_hint.setWordWrap(True)
        root.addWidget(self._empty_hint)

    # -- 项目绑定 -------------------------------------------------------
    def set_project(self, project: Optional[NovelProject]) -> None:
        self._project = project
        if project is None:
            self._glossary = None
            self._list.clear()
            return
        self._glossary = Glossary.load(project.glossary_path)
        self._refresh()

    def save_glossary(self) -> None:
        if self._project and self._glossary:
            self._glossary.save(self._project.glossary_path)

    # -- 参数读取 -------------------------------------------------------
    def get_glossary(self) -> Glossary:
        return self._glossary or Glossary()

    # -- 内部 -----------------------------------------------------------
    def _refresh(self) -> None:
        self._list.clear()
        if not self._glossary:
            self._empty_hint.show()
            return
        has = bool(self._glossary.entries)
        self._empty_hint.setVisible(not has)
        for e in self._glossary.entries:
            text = f"{e.source}  →  {e.target}"
            if e.note:
                text += f"  ({e.note})"
            self._list.addItem(QListWidgetItem(text))

    def _on_add(self) -> None:
        source = self._src_input.text().strip()
        target = self._trl_input.text().strip()
        note = self._note_input.text().strip()
        if not source or not target or not self._glossary:
            return
        self._glossary.add(source, target, note)
        self._src_input.clear()
        self._trl_input.clear()
        self._note_input.clear()
        self._refresh()
        self.save_glossary()

    def _on_edit(self, _item: QListWidgetItem) -> None:
        row = self._list.currentRow()
        if row < 0 or not self._glossary or row >= len(self._glossary.entries):
            return
        entry = self._glossary.entries[row]
        dlg = _EditGlossaryDialog(entry, self)
        if dlg.exec():
            new_src = dlg.src_edit.text().strip()
            new_trl = dlg.trl_edit.text().strip()
            new_note = dlg.note_edit.text().strip()
            if new_src and new_trl:
                self._glossary.update(entry.source, new_src, new_trl, new_note)
                self._refresh()
                self.save_glossary()

    def _on_delete(self) -> None:
        row = self._list.currentRow()
        if row < 0 or not self._glossary or row >= len(self._glossary.entries):
            return
        entry = self._glossary.entries[row]
        self._glossary.remove(entry.source)
        self._refresh()
        self.save_glossary()

    def apply_theme(self, dark: bool, card_bg: str = "", border_color: str = "", fg_color: str = "") -> None:
        """随主题或纸张背景更新右栏背景和文字颜色。"""
        card = card_bg or ("#2d2d2d" if dark else "#f8f8f8")
        border = border_color or ("rgba(255,255,255,0.08)" if dark else "rgba(0,0,0,0.08)")
        text = fg_color or ("#dde2e8" if dark else "#1e293b")
        item_bg = "rgba(255,255,255,0.04)" if dark else "rgba(0,0,0,0.03)"
        self.setStyleSheet(
            f"GlossaryPanel {{ background: {card}; border: none; border-radius: 8px; }}"
            f"GlossaryPanel QLabel {{ color: {text}; background: transparent; }}"
            f"QListWidget {{ background: {item_bg}; border: 1px solid {border}; "
            f"  border-radius: 6px; color: {text}; }}"
            f"QListWidget::item {{ padding: 4px 6px; }}"
            f"QListWidget::item:selected {{ background: rgba(59,130,246,0.25); }}"
        )

    def show_message(self, text: str) -> None:
        self._empty_hint.setText(text)
        self._empty_hint.show()
