"""把翻译结果导出为 txt 文件。"""

from __future__ import annotations

import os
from pathlib import Path
from typing import List, Tuple


def export_bilingual_txt(
    chapters: List[Tuple[str, List[Tuple[str, str]]]],
    output_path: Path,
) -> None:
    """导出双语对照 txt。

    chapters: [(chapter_title, [(source_para, translation_para), ...])]
    """
    lines: List[str] = []
    for title, pairs in chapters:
        lines += [f"{'=' * 40}", title, f"{'=' * 40}", ""]
        for source, translation in pairs:
            if source:
                lines.append(f"【原文】{source}")
            if translation:
                lines.append(f"【译文】{translation}")
            else:
                lines.append("【译文】（未翻译）")
            lines.append("")
    _atomic_write(output_path, "\n".join(lines))


def export_translated_txt(
    chapters: List[Tuple[str, List[str]]],
    output_path: Path,
) -> None:
    """导出纯译文 txt。

    chapters: [(chapter_title, [translation_para, ...])]
    """
    lines: List[str] = []
    for title, translations in chapters:
        lines += [title, ""]
        for t in translations:
            if t:
                lines += [t, ""]
    _atomic_write(output_path, "\n".join(lines))


def _atomic_write(path: Path, content: str) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    tmp = path.with_name(path.name + ".tmp")
    tmp.write_text(content, encoding="utf-8")
    os.replace(tmp, path)
