"""语义记忆（事实条目）。

- 关系库：保存结构化 facts（按 user 隔离）
- 向量库：对 fact.content 做 embedding，供跨会话语义检索

写入时机：每轮对话结束后由 Orchestrator 异步触发抽取。
"""
from __future__ import annotations

import json
from typing import Any

from sqlalchemy import insert, select

from src.core.db import facts, get_conn
from src.core.llm import get_chat_llm
from src.core.logger import logger
from src.rag.retriever import VectorStore

FACT_KINDS = ("preference", "fact", "todo", "decision")

EXTRACT_PROMPT = """你是记忆提取助手。请从下面这段"最新对话"中抽取值得长期记住的信息。

输出 JSON 数组，每项形如：
  {{"kind": "preference|fact|todo|decision", "content": "一句话，具体可检索"}}

要求：
- 只抽取真正值得跨会话记忆的内容（用户偏好、身份信息、长期目标、重要决策、明确待办）。
- 寒暄、临时性问题、常识、已过时信息不要抽。
- 没有可抽取内容时，输出 []。
- 严格输出 JSON，不要加任何注释或 Markdown 代码块。

【最新对话】
{turn}
"""


class SemanticMemory:
    """语义记忆门面，封装抽取 + 存储 + 检索。

    用向量库的 collection 'facts' 做隔离。
    """

    NAMESPACE = "facts"

    def __init__(self) -> None:
        self.vs = VectorStore(namespace=self.NAMESPACE)

    async def extract_and_store(
        self, user_id: str, session_id: str, turn_text: str
    ) -> list[dict[str, Any]]:
        """从一轮对话文本中抽取事实并落库。"""
        llm = get_chat_llm(temperature=0.0)
        resp = await llm.ainvoke(EXTRACT_PROMPT.format(turn=turn_text))
        raw = (resp.content or "").strip()
        # 兼容 LLM 用 markdown 代码块包裹
        if raw.startswith("```"):
            raw = raw.strip("` \n")
            if raw.lower().startswith("json"):
                raw = raw[4:].lstrip("\n")
        try:
            items = json.loads(raw)
            if not isinstance(items, list):
                return []
        except json.JSONDecodeError:
            logger.warning("事实抽取 JSON 解析失败，原文：{}", raw[:200])
            return []

        stored: list[dict[str, Any]] = []
        for it in items:
            kind = it.get("kind")
            content = (it.get("content") or "").strip()
            if kind not in FACT_KINDS or not content:
                continue
            async with get_conn() as conn:
                result = await conn.execute(
                    insert(facts).values(
                        user_id=user_id,
                        session_id=session_id,
                        kind=kind,
                        content=content,
                    )
                )
                fid = int(result.inserted_primary_key[0])
            # 写向量
            await self.vs.add_texts(
                ids=[f"fact-{fid}"],
                texts=[content],
                metadatas=[{
                    "user_id": user_id,
                    "session_id": session_id,
                    "kind": kind,
                    "fact_id": fid,
                }],
            )
            stored.append({"id": fid, "kind": kind, "content": content})
        if stored:
            logger.info("抽取并存储 {} 条事实", len(stored))
        return stored

    async def search(
        self, user_id: str, query: str, top_k: int = 5
    ) -> list[dict[str, Any]]:
        """按语义检索该用户的事实条目。"""
        hits = await self.vs.search(
            query=query, top_k=top_k, where={"user_id": user_id}
        )
        return hits

    async def list_by_user(self, user_id: str, limit: int = 50) -> list[dict[str, Any]]:
        async with get_conn() as conn:
            rows = (
                await conn.execute(
                    select(facts)
                    .where(facts.c.user_id == user_id)
                    .order_by(facts.c.id.desc())
                    .limit(limit)
                )
            ).mappings().all()
        return [dict(r) for r in rows]
