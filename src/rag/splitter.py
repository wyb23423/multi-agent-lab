"""文档切片。

简单但实用：按段落 → 按句子 递归切分，保持 10% 重叠。
对代码 / 结构化文档建议外部先按语法切好再交给这里做二次切分。
"""
from __future__ import annotations

import re
from dataclasses import dataclass


@dataclass
class Chunk:
    text: str
    index: int
    meta: dict


# 句末标点（中英）后 0 个或多个空白都作为切点，保证连续中文也能被切开；
# 或者遇到空行（段落边界）。lookbehind 是 0 宽，因此标点会保留在前一句末尾。
_SENT_SPLIT = re.compile(r"(?<=[。！？!?\.])\s*|\n{2,}")


def split_text(
    text: str,
    chunk_size: int = 800,
    overlap: int = 80,
    extra_meta: dict | None = None,
) -> list[Chunk]:
    """把长文本切成若干 chunk。

    chunk_size / overlap 单位均为字符（简单可控；token 粒度也行，
    但中文场景字符粒度误差不大）。
    """
    text = text.strip()
    if not text:
        return []

    # 先按句子切出原子单元
    sentences = [s.strip() for s in _SENT_SPLIT.split(text) if s.strip()]
    chunks: list[Chunk] = []
    buf: list[str] = []
    buf_len = 0
    idx = 0
    for sent in sentences:
        if buf_len + len(sent) + 1 <= chunk_size or not buf:
            buf.append(sent)
            buf_len += len(sent) + 1
            continue
        # 溢出，先保存当前 chunk
        chunks.append(
            Chunk(text="\n".join(buf), index=idx, meta=dict(extra_meta or {}))
        )
        idx += 1
        # 构造重叠：从 buf 末尾回溯 overlap 字符作为下一个 chunk 的开头
        tail = []
        tail_len = 0
        for s in reversed(buf):
            if tail_len + len(s) > overlap:
                break
            tail.insert(0, s)
            tail_len += len(s) + 1
        buf = tail + [sent]
        buf_len = sum(len(x) + 1 for x in buf)

    if buf:
        chunks.append(
            Chunk(text="\n".join(buf), index=idx, meta=dict(extra_meta or {}))
        )
    return chunks
