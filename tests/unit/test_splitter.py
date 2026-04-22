"""切片器单测（不依赖外部服务）。"""
from __future__ import annotations

from src.rag.splitter import split_text


def test_split_basic():
    text = "这是第一句。这是第二句！这是第三句？" * 30
    chunks = split_text(text, chunk_size=200, overlap=40)
    assert len(chunks) >= 2
    for c in chunks:
        assert c.text.strip()


def test_split_empty():
    assert split_text("") == []
