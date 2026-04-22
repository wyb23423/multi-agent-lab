"""滚动摘要：增量把最老部分压缩为结构化摘要，持续覆盖。

策略：
    - 保留最近 K 轮原文（由调用方决定）
    - 当总 token 超阈值时，取出"早于 K 轮之前"的消息 + 当前摘要，
      喂给 LLM 输出一份更新后的摘要
    - 摘要采用结构化 key：decisions / facts / preferences / todos
"""
from __future__ import annotations

from sqlalchemy import insert, select, update

from src.core.db import get_conn, summaries
from src.core.llm import get_chat_llm
from src.core.logger import logger

SUMMARY_PROMPT = """你是对话摘要助手。请把下方"旧摘要"与"新增对话"合并为一份更新后的结构化摘要。

要求：
1. 以 Markdown 输出，仅包含以下四个二级标题（没有内容则写"无"）：
   ## 关键决策
   ## 事实信息
   ## 用户偏好
   ## 待办事项
2. 每条要点 1-2 句，保留人名、时间、数字等具体信息。
3. 去除寒暄、重复内容。
4. 总长度不超过 500 字。

【旧摘要】
{old_summary}

【新增对话】
{new_messages}

请直接输出新的摘要，不要任何解释。
"""


async def get_summary(session_id: str) -> tuple[str, int]:
    """返回 (摘要内容, 已覆盖到的 message_id)。不存在则返回 ("", 0)。"""
    async with get_conn() as conn:
        row = (
            await conn.execute(
                select(summaries).where(summaries.c.session_id == session_id)
            )
        ).mappings().first()
    if not row:
        return "", 0
    return row["content"] or "", int(row["covered_until_msg_id"] or 0)


async def upsert_summary(
    session_id: str, content: str, covered_until_msg_id: int
) -> None:
    async with get_conn() as conn:
        existing = (
            await conn.execute(
                select(summaries.c.session_id).where(
                    summaries.c.session_id == session_id
                )
            )
        ).first()
        if existing:
            await conn.execute(
                update(summaries)
                .where(summaries.c.session_id == session_id)
                .values(content=content, covered_until_msg_id=covered_until_msg_id)
            )
        else:
            await conn.execute(
                insert(summaries).values(
                    session_id=session_id,
                    content=content,
                    covered_until_msg_id=covered_until_msg_id,
                )
            )


async def rollup_summary(
    session_id: str, older_messages: list[dict], old_summary: str
) -> str:
    """调用 LLM 生成新摘要。older_messages 按时间正序。"""
    if not older_messages:
        return old_summary
    joined = "\n".join(
        f"[{m['role']}] {m['content']}" for m in older_messages
    )
    prompt = SUMMARY_PROMPT.format(
        old_summary=old_summary or "（暂无）", new_messages=joined
    )
    llm = get_chat_llm(temperature=0.2)
    logger.debug("生成滚动摘要，合并 {} 条历史", len(older_messages))
    resp = await llm.ainvoke(prompt)
    return (resp.content or "").strip()
