"""Token 计数工具。

使用 tiktoken；遇到不在 tiktoken 内置字典里的模型名，回退到 cl100k_base。
对于 Claude / Qwen 这种非 OpenAI 家族的模型也先用 cl100k_base 估算，
误差通常在 ±10% 以内，做 prompt 裁剪够用了。真要精确可以后续接各自 SDK。
"""
from __future__ import annotations

from functools import lru_cache

import tiktoken


@lru_cache
def _get_encoder(model: str) -> tiktoken.Encoding:
    try:
        return tiktoken.encoding_for_model(model)
    except KeyError:
        return tiktoken.get_encoding("cl100k_base")


def count_tokens(text: str, model: str = "gpt-4o-mini") -> int:
    """返回文本的 token 数。"""
    if not text:
        return 0
    return len(_get_encoder(model).encode(text))


def count_messages_tokens(
    messages: list[dict[str, str]], model: str = "gpt-4o-mini"
) -> int:
    """估算 OpenAI chat messages 的总 token（含角色开销）。"""
    enc = _get_encoder(model)
    total = 0
    for m in messages:
        # 每条 message 约有 4 token 的角色/分隔符开销
        total += 4
        for v in m.values():
            if isinstance(v, str):
                total += len(enc.encode(v))
    total += 2  # 结束标识
    return total


def truncate_to_tokens(text: str, max_tokens: int, model: str = "gpt-4o-mini") -> str:
    """把文本按 token 截断到 max_tokens 以内。"""
    enc = _get_encoder(model)
    ids = enc.encode(text)
    if len(ids) <= max_tokens:
        return text
    return enc.decode(ids[:max_tokens])
