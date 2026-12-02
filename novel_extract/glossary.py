"""术语表：source_term → target_term，可注入 AI 翻译的 System Prompt。"""

from __future__ import annotations

import json
import os
from dataclasses import asdict, dataclass
from pathlib import Path
from typing import List, Optional, Sequence


@dataclass
class GlossaryEntry:
    source: str
    target: str
    note: str = ""

    def to_dict(self) -> dict:
        return asdict(self)

    @classmethod
    def from_dict(cls, data: dict) -> "GlossaryEntry":
        return cls(
            source=str(data.get("source", "")),
            target=str(data.get("target", "")),
            note=str(data.get("note", "")),
        )


class Glossary:
    """术语表，支持 JSON 读写和 prompt 片段生成。"""

    def __init__(self) -> None:
        self.entries: List[GlossaryEntry] = []

    def add(self, source: str, target: str, note: str = "") -> None:
        source, target = source.strip(), target.strip()
        if not source or not target:
            return
        for e in self.entries:
            if e.source == source:
                e.target, e.note = target, note
                return
        self.entries.append(GlossaryEntry(source=source, target=target, note=note))

    def remove(self, source: str) -> None:
        self.entries = [e for e in self.entries if e.source != source]

    def update(self, old_source: str, source: str, target: str, note: str = "") -> None:
        """修改已有术语；若更换了原文则先移除旧条目再添加。"""
        source, target, note = source.strip(), target.strip(), note.strip()
        if not source or not target:
            return
        if old_source != source:
            self.remove(old_source)
        self.add(source, target, note)

    def filter_for_texts(self, texts: Sequence[str]) -> "Glossary":
        """只保留在给定文本中出现过的术语，减少 Prompt Token 消耗。"""
        joined = "\n".join(texts)
        filtered = Glossary()
        filtered.entries = [e for e in self.entries if e.source in joined]
        return filtered

    def to_prompt_fragment(self, texts: Optional[Sequence[str]] = None) -> str:
        """生成注入 system prompt 的术语对照块，无匹配条目时返回空字符串。"""
        entries = self.entries
        if texts is not None:
            joined = "\n".join(texts)
            entries = [e for e in entries if e.source in joined]
        if not entries:
            return ""
        lines = ["【术语对照（人名/地名/技能名，严格遵守，不得更改）】"]
        for e in entries:
            line = f"{e.source} → {e.target}"
            if e.note:
                line += f"（{e.note}）"
            lines.append(line)
        return "\n".join(lines)

    def to_dict(self) -> dict:
        return {"entries": [e.to_dict() for e in self.entries]}

    @classmethod
    def from_dict(cls, data: object) -> "Glossary":
        g = cls()
        if not isinstance(data, dict):
            return g
        for item in data.get("entries", []):
            if isinstance(item, dict):
                e = GlossaryEntry.from_dict(item)
                if e.source and e.target:
                    g.entries.append(e)
        return g

    def save(self, path: Path) -> None:
        path.parent.mkdir(parents=True, exist_ok=True)
        tmp = path.with_name(path.name + ".tmp")
        tmp.write_text(json.dumps(self.to_dict(), ensure_ascii=False, indent=2), encoding="utf-8")
        os.replace(tmp, path)

    @classmethod
    def load(cls, path: Path) -> "Glossary":
        if not path.is_file():
            return cls()
        try:
            return cls.from_dict(json.loads(path.read_text(encoding="utf-8")))
        except (OSError, json.JSONDecodeError):
            return cls()
