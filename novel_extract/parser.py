"""txt 文件解析：自动检测编码、章节边界与段落分割。"""

from __future__ import annotations

import re
from dataclasses import dataclass, field
from pathlib import Path
from typing import List


@dataclass
class ParsedChapter:
    title: str
    paragraphs: List[str] = field(default_factory=list)


# 章节标题检测规则（单行）
_CHAPTER_PATTERNS = [
    re.compile(r'^第\s*[〇一二三四五六七八九十百千万\d０-９]+\s*[章話話节節回幕篇].*$'),
    re.compile(r'^(?:Chapter|CHAPTER|Part|PART|Act|ACT)\s+\w+.*$'),
    re.compile(r'^(?:プロローグ|エピローグ|序章|终章|終章|Prologue|Epilogue'
               r'|Interlude|後記|あとがき|序言|尾声).*$', re.IGNORECASE),
]


def _is_chapter_title(line: str, prev_empty: bool, next_empty: bool) -> bool:
    s = line.strip()
    if not s or len(s) > 60:
        return False
    if not (prev_empty or next_empty):
        return False
    for pat in _CHAPTER_PATTERNS:
        if pat.match(s):
            return True
    return False


def _read_text_with_encoding(path: Path) -> str:
    """用全量字节严格探测编码，避免前段纯 ASCII 导致误判为 UTF-8。"""
    raw = path.read_bytes()
    for enc in ("utf-8-sig", "utf-8", "gb18030", "shift_jis", "euc-jp", "big5"):
        try:
            return raw.decode(enc)
        except (UnicodeDecodeError, LookupError):
            continue
    return raw.decode("utf-8", errors="replace")


def _split_paragraphs(lines: List[str]) -> List[str]:
    """把行列表按空行切成段落。"""
    paragraphs: List[str] = []
    current: List[str] = []
    for line in lines:
        stripped = line.rstrip()
        if stripped:
            current.append(stripped)
        else:
            if current:
                paragraphs.append("\n".join(current))
                current = []
    if current:
        paragraphs.append("\n".join(current))
    return [p for p in paragraphs if p.strip()]


def parse_txt(path: Path) -> List[ParsedChapter]:
    """解析 txt 文件，返回章节列表。无章节标题时整本作为一章。"""
    text = _read_text_with_encoding(path)
    lines = text.splitlines()

    # 检测章节边界
    chapter_starts: List[tuple] = []   # (line_index, title)
    for i, line in enumerate(lines):
        prev_empty = i == 0 or not lines[i - 1].strip()
        next_empty = i >= len(lines) - 1 or not lines[i + 1].strip()
        if _is_chapter_title(line, prev_empty, next_empty):
            chapter_starts.append((i, line.strip()))

    if not chapter_starts:
        return [ParsedChapter(title=path.stem, paragraphs=_split_paragraphs(lines))]

    chapters: List[ParsedChapter] = []

    # 章节标题前的内容作为序言
    if chapter_starts[0][0] > 0:
        pre = _split_paragraphs(lines[:chapter_starts[0][0]])
        if pre:
            chapters.append(ParsedChapter(title="序言", paragraphs=pre))

    for idx, (start, title) in enumerate(chapter_starts):
        end = chapter_starts[idx + 1][0] if idx + 1 < len(chapter_starts) else len(lines)
        body = _split_paragraphs(lines[start + 1:end])
        if body:
            chapters.append(ParsedChapter(title=title, paragraphs=body))

    return chapters or [ParsedChapter(title=path.stem, paragraphs=_split_paragraphs(lines))]
