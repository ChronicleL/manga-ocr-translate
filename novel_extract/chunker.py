"""把段落列表分成翻译批次（带重叠的滑动窗口）。"""

from __future__ import annotations

from typing import List, Tuple


def make_chunks(paragraphs: List[str], batch_size: int = 30,
                overlap: int = 5) -> List[Tuple[int, List[int]]]:
    """把段落索引分成重叠批次，返回 [(chunk_id, [para_index, ...])]。

    重叠段落的译文以先翻的批次为准，由调用方跳过已翻段落。
    """
    n = len(paragraphs)
    if n == 0:
        return []
    batch_size = max(1, batch_size)
    overlap = max(0, min(overlap, batch_size - 1))
    step = max(1, batch_size - overlap)

    chunks: List[Tuple[int, List[int]]] = []
    chunk_idx = 0
    start = 0
    while start < n:
        end = min(start + batch_size, n)
        chunks.append((chunk_idx, list(range(start, end))))
        if end == n:
            break
        start += step
        chunk_idx += 1
    return chunks
