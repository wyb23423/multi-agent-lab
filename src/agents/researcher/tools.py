"""ResearcherAgent 的私有工具集。

外部（Supervisor / 兄弟 Agent）完全感知不到这些工具。
"""
from __future__ import annotations

from typing import Any

from src.core.tool_impls import memory_search_impl, rag_search_impl


TOOL_SCHEMAS: list[dict[str, Any]] = [
    {
        "type": "function",
        "function": {
            "name": "rag_search",
            "description": "在本地知识库进行混合检索，返回 Top-K 相关片段。",
            "parameters": {
                "type": "object",
                "properties": {
                    "query": {"type": "string", "description": "检索查询"},
                    "top_k": {"type": "integer", "default": 5},
                },
                "required": ["query"],
            },
        },
    },
    {
        "type": "function",
        "function": {
            "name": "memory_search",
            "description": "查询当前用户的长期记忆（偏好 / 事实 / 决策 / 待办）。",
            "parameters": {
                "type": "object",
                "properties": {
                    "query": {"type": "string"},
                    "top_k": {"type": "integer", "default": 5},
                },
                "required": ["query"],
            },
        },
    },
]


async def dispatch(tool_name: str, args: dict[str, Any], ctx: dict[str, Any]) -> str:
    if tool_name == "rag_search":
        return await rag_search_impl(
            query=args["query"], top_k=args.get("top_k", 5)
        )
    if tool_name == "memory_search":
        return await memory_search_impl(
            user_id=ctx["user_id"],
            query=args["query"],
            top_k=args.get("top_k", 5),
        )
    raise ValueError(f"Researcher 未知工具 {tool_name}")
