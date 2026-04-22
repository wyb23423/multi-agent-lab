"""上下文构建器单测（通过 mock 避免真调 LLM / embedding）。"""
from __future__ import annotations

import pytest

from src.core.tokenizer import count_messages_tokens


@pytest.mark.asyncio
async def test_count_messages_tokens():
    msgs = [
        {"role": "system", "content": "你是助手。"},
        {"role": "user", "content": "你好"},
        {"role": "assistant", "content": "你好，有什么可以帮忙的？"},
    ]
    total = count_messages_tokens(msgs)
    assert total > 0
