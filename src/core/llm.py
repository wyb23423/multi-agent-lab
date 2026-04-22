"""LLM 与 Embedding 客户端封装。

所有 Agent / 记忆 / 摘要都通过这里获取 LLM，便于统一切换底层实现。
使用 langchain-openai 的 ChatOpenAI，只要是 OpenAI 兼容接口都能用
（OpenAI、DeepSeek、Qwen DashScope 兼容模式、vLLM 等）。
"""
from __future__ import annotations

from functools import lru_cache

from langchain_openai import ChatOpenAI, OpenAIEmbeddings

from src.config.settings import get_settings


@lru_cache
def get_chat_llm(temperature: float | None = None) -> ChatOpenAI:
    """默认对话 LLM。

    注意：lru_cache 对参数做 key，不同 temperature 返回不同实例。
    """
    s = get_settings()
    return ChatOpenAI(
        model=s.llm_model,
        api_key=s.llm_api_key,
        base_url=s.llm_base_url,
        temperature=s.llm_temperature if temperature is None else temperature,
        max_tokens=s.max_completion_tokens,
        timeout=60,
        max_retries=2,
    )


@lru_cache
def get_embeddings() -> OpenAIEmbeddings:
    """Embedding 模型。"""
    s = get_settings()
    return OpenAIEmbeddings(
        model=s.embed_model,
        api_key=s.embed_api_key or s.llm_api_key,
        base_url=s.embed_base_url,
        dimensions=s.embed_dim,
    )
