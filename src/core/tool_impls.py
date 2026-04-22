"""工具的底层实现（纯函数）。

这里只放"怎么做"的实现，不定义工具 schema。
每个 Agent 的 tools.py 自己决定要不要暴露、叫什么名、怎么描述。

这样做的好处：
    - 实现只写一遍，多个 Agent 想用同一个能力直接 import 即可
    - 工具"对外的声明"（schema）完全由 Agent 内部掌控，上层无法感知
"""
from __future__ import annotations

from src.memory.semantic import SemanticMemory
from src.rag.retriever import HybridRetriever


async def rag_search_impl(query: str, top_k: int = 5) -> str:
    """在本地知识库混合检索，返回 Top-K 片段的拼接字符串。"""
    retriever = HybridRetriever()
    hits = await retriever.retrieve(query=query, top_k=top_k)
    if not hits:
        return "（知识库未命中任何内容）"
    lines = []
    for i, h in enumerate(hits, 1):
        src = h["metadata"].get("source", "")
        lines.append(f"[{i}] 来源:{src}\n{h['text']}")
    return "\n\n".join(lines)


async def memory_search_impl(user_id: str, query: str, top_k: int = 5) -> str:
    """查询指定用户的长期记忆。"""
    mem = SemanticMemory()
    hits = await mem.search(user_id=user_id, query=query, top_k=top_k)
    if not hits:
        return "（没有相关记忆）"
    return "\n".join(
        f"- [{h['metadata'].get('kind', 'fact')}] {h['text']}" for h in hits
    )
