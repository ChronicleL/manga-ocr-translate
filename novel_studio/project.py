"""小说项目文件夹模型：章节元数据 + 逐段翻译数据。

项目结构：
  <project>/
  ├── novel.json        — 元数据（书名、语言、章节顺序）
  ├── chapters/         — 原文，每章一个 txt
  │   └── 001.txt
  ├── data/             — 翻译数据，每章一个 json
  │   └── 001.json
  └── glossary.json     — 术语表
"""

from __future__ import annotations

import json
import os
import time
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any, List

SCHEMA_VERSION = 1
PROJECT_FILE = "novel.json"
CHAPTERS_DIR = "chapters"
DATA_DIR = "data"
GLOSSARY_FILE = "glossary.json"

STATUS_PENDING = "pending"
STATUS_TRANSLATING = "translating"
STATUS_TRANSLATED = "translated"
STATUS_REVIEWED = "reviewed"


class ProjectError(RuntimeError):
    pass


def _atomic_write_json(path: Path, payload: Any) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    tmp = path.with_name(path.name + ".tmp")
    tmp.write_text(json.dumps(payload, ensure_ascii=False, indent=2), encoding="utf-8")
    for attempt in range(5):
        try:
            os.replace(tmp, path)
            return
        except PermissionError:
            if attempt == 4:
                raise
            time.sleep(0.02 * (attempt + 1))


# ---------------------------------------------------------------------------
# 段落数据
# ---------------------------------------------------------------------------

@dataclass
class Paragraph:
    id: int
    source: str
    translation: str = ""
    reviewed: bool = False
    translation_edited: bool = False

    def wants_machine_translation(self, overwrite: bool = False) -> bool:
        """机翻不覆盖人工已审定或手动编辑的段落；默认跳过已有译文的段落。"""
        if not self.source or self.reviewed or self.translation_edited:
            return False
        if not overwrite and self.translation:
            return False
        return True

    def apply_machine_translation(self, text: str, overwrite: bool = True) -> bool:
        """写入机翻结果，返回 True 表示实际更新了内容。"""
        if not self.wants_machine_translation(overwrite=overwrite):
            return False
        clean = (text or "").strip()
        if not clean or clean == self.translation:
            return False
        self.translation = clean
        return True

    def edit_translation(self, text: str) -> None:
        """用户手动编辑译文。"""
        self.translation = (text or "").strip()
        self.translation_edited = bool(self.translation)

    def to_dict(self) -> dict:
        return {
            "id": self.id,
            "source": self.source,
            "translation": self.translation,
            "reviewed": self.reviewed,
            "translation_edited": self.translation_edited,
        }

    @classmethod
    def from_dict(cls, data: dict) -> "Paragraph":
        return cls(
            id=int(data.get("id", 0)),
            source=str(data.get("source", "")),
            translation=str(data.get("translation", "")),
            reviewed=bool(data.get("reviewed", False)),
            translation_edited=bool(data.get("translation_edited", False)),
        )


# ---------------------------------------------------------------------------
# 章节元数据
# ---------------------------------------------------------------------------

@dataclass
class ChapterMeta:
    title: str
    filename: str            # chapters/ 下的相对文件名，如 "001.txt"
    paragraph_count: int = 0
    translated_count: int = 0
    status: str = STATUS_PENDING

    def to_dict(self) -> dict:
        return {
            "title": self.title,
            "filename": self.filename,
            "paragraph_count": self.paragraph_count,
            "translated_count": self.translated_count,
            "status": self.status,
        }

    @classmethod
    def from_dict(cls, data: dict) -> "ChapterMeta":
        return cls(
            title=str(data.get("title", "未命名")),
            filename=str(data.get("filename", "")),
            paragraph_count=int(data.get("paragraph_count", 0)),
            translated_count=int(data.get("translated_count", 0)),
            status=str(data.get("status", STATUS_PENDING)),
        )


# ---------------------------------------------------------------------------
# 项目
# ---------------------------------------------------------------------------

class NovelProject:
    """小说项目，管理章节元数据与逐段翻译数据。"""

    def __init__(self, folder: Path, name: str, source_lang: str = "ja",
                 target_lang: str = "zh-CN") -> None:
        self.folder = Path(folder)
        self.name = name
        self.source_lang = source_lang
        self.target_lang = target_lang
        self.chapters: List[ChapterMeta] = []

    # -- 路径 ----------------------------------------------------------------
    def chapter_src_path(self, meta: ChapterMeta) -> Path:
        return self.folder / CHAPTERS_DIR / meta.filename

    def chapter_data_path(self, meta: ChapterMeta) -> Path:
        stem = Path(meta.filename).stem
        return self.folder / DATA_DIR / f"{stem}.json"

    @property
    def glossary_path(self) -> Path:
        return self.folder / GLOSSARY_FILE

    # -- 段落读写 ------------------------------------------------------------
    def load_paragraphs(self, chapter_index: int) -> List[Paragraph]:
        meta = self.chapters[chapter_index]
        path = self.chapter_data_path(meta)
        if path.is_file():
            try:
                data = json.loads(path.read_text(encoding="utf-8"))
                return [Paragraph.from_dict(p) for p in data.get("paragraphs", [])]
            except (OSError, json.JSONDecodeError):
                pass
        return self._init_paragraphs(meta)

    def _init_paragraphs(self, meta: ChapterMeta) -> List[Paragraph]:
        """从原文生成空段落列表（无翻译）。"""
        src = self.chapter_src_path(meta)
        if not src.is_file():
            return []
        lines = src.read_text(encoding="utf-8").splitlines()
        paragraphs: List[Paragraph] = []
        para_id = 0
        current: List[str] = []
        for line in lines:
            if line.strip():
                current.append(line.rstrip())
            elif current:
                paragraphs.append(Paragraph(id=para_id, source="\n".join(current)))
                para_id += 1
                current = []
        if current:
            paragraphs.append(Paragraph(id=para_id, source="\n".join(current)))
        return paragraphs

    def save_paragraphs(self, chapter_index: int, paragraphs: List[Paragraph],
                        save_meta: bool = True) -> None:
        meta = self.chapters[chapter_index]
        _atomic_write_json(self.chapter_data_path(meta),
                           {"paragraphs": [p.to_dict() for p in paragraphs]})
        meta.paragraph_count = len([p for p in paragraphs if p.source])
        meta.translated_count = len([p for p in paragraphs if p.source and p.translation])
        meta.status = _compute_status(paragraphs)
        if save_meta:
            self.save()

    # -- 项目读写 ------------------------------------------------------------
    def save(self) -> None:
        _atomic_write_json(self.folder / PROJECT_FILE, {
            "schema_version": SCHEMA_VERSION,
            "type": "novel",
            "name": self.name,
            "source_lang": self.source_lang,
            "target_lang": self.target_lang,
            "chapters": [c.to_dict() for c in self.chapters],
        })

    @classmethod
    def load(cls, folder: Path | str) -> "NovelProject":
        folder = Path(folder)
        path = folder / PROJECT_FILE
        if not path.is_file():
            raise ProjectError(f"找不到项目文件：{path}")
        try:
            data = json.loads(path.read_text(encoding="utf-8"))
        except (OSError, json.JSONDecodeError) as exc:
            raise ProjectError(f"项目文件损坏：{exc}") from exc
        if data.get("type") != "novel":
            raise ProjectError("不是小说项目文件夹")
        proj = cls(
            folder=folder,
            name=str(data.get("name", folder.name)),
            source_lang=str(data.get("source_lang", "ja")),
            target_lang=str(data.get("target_lang", "zh-CN")),
        )
        proj.chapters = [ChapterMeta.from_dict(c) for c in data.get("chapters", [])]
        return proj

    @classmethod
    def create(cls, folder: Path | str, name: str, source_lang: str = "ja",
               target_lang: str = "zh-CN", clean_existing: bool = False) -> "NovelProject":
        folder = Path(folder)
        folder.mkdir(parents=True, exist_ok=True)
        chapters_dir = folder / CHAPTERS_DIR
        data_dir = folder / DATA_DIR
        chapters_dir.mkdir(exist_ok=True)
        data_dir.mkdir(exist_ok=True)
        if clean_existing:
            for d in (chapters_dir, data_dir):
                for item in d.iterdir():
                    if item.is_file():
                        item.unlink()
        proj = cls(folder=folder, name=name, source_lang=source_lang, target_lang=target_lang)
        proj.save()
        return proj

    def add_chapter(self, title: str, text: str, save_meta: bool = True) -> int:
        """把章节原文写入 chapters/，返回章节索引。"""
        idx = len(self.chapters)
        filename = f"{idx + 1:03d}.txt"
        (self.folder / CHAPTERS_DIR / filename).write_text(text, encoding="utf-8")
        self.chapters.append(ChapterMeta(title=title, filename=filename))
        if save_meta:
            self.save()
        return idx


def _compute_status(paragraphs: List[Paragraph]) -> str:
    has_source = [p for p in paragraphs if p.source]
    if not has_source:
        return STATUS_PENDING
    if all(p.reviewed for p in has_source):
        return STATUS_REVIEWED
    if all(p.translation for p in has_source):
        return STATUS_TRANSLATED
    if any(p.translation for p in has_source):
        return STATUS_TRANSLATING
    return STATUS_PENDING
