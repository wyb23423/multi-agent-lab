"""上下文构建器：把三层记忆 + 当前 query 组装成送给 LLM 的最终 messages。

这是抗 token 溢出的核心：
    - 系统指令
    - 语义记忆命中（高优先级事实，简短）
    - 滚动摘要（更早历史的压缩）
    - 最近 N 轮原文
    - 当前用户输入

如果整体 token 仍超 max_prompt_tokens，从摘要 / 早轮次开始裁剪。
"""
from __future__ import annotations

from typing import Any

from src.config.settings import get_settings
from src.core.logger import logger
from src.core.tokenizer import count_messages_tokens, truncate_to_tokens
from src.memory.semantic import SemanticMemory
from src.memory.summary import get_summary
from src.memory.working import load_recent


async def build_context(
    *,
    session_id: str,
    user_id: str,
    user_query: str,
    system_prompt: str,
) -> list[dict[str, str]]:
    """组装最终 messages。"""
    s = get_settings()

    # 1) 最近原文
    recent = await load_recent(session_id, s.memory_recent_turns * 2)

    # 2) 摘要
    summary, _ = await get_summary(session_id)

    # 3) 语义记忆
    mem = SemanticMemory()
    facts = await mem.search(user_id=user_id, query=user_query, top_k=5)
    facts_text = ""
    if facts:
        facts_text = "\n".join(
            f"- [{h['metadata'].get('kind', 'fact')}] {h['text']}" for h in facts
        )

    # 4) 组装
    sys_parts = [system_prompt.strip()]
    if facts_text:
        sys_parts.append(f"\n## 关于该用户的长期记忆\n{facts_text}")
    if summary:
        sys_parts.append(f"\n## 历史对话摘要\n{summary}")
    system_msg = {"role": "system", "content": "\n".join(sys_parts)}

    # 当前 user_query 可能已被 orchestrator 先行入库，这里去重避免末尾重复
    if recent and recent[-1]["role"] == "user" and recent[-1]["content"] == user_query:
        recent = recent[:-1]

    msgs: list[dict[str, str]] = [system_msg]
    for m in recent:
        if m["role"] in ("user", "assistant"):
            msgs.append({"role": m["role"], "content": m["content"]})
    msgs.append({"role": "user", "content": user_query})

    # 5) 超限裁剪：从 index=1 开始逐步删除老消息（保留 system 和最后一条）
    total = count_messages_tokens(msgs, s.llm_model)
    while total > s.max_prompt_tokens and len(msgs) > 2:
        dropped = msgs.pop(1)
        logger.debug("裁剪老消息 role={} 长度={}", dropped["role"], len(dropped["content"]))
        total = count_messages_tokens(msgs, s.llm_model)

    # 6) 极端情况 system 仍过长：截断 system
    if total > s.max_prompt_tokens:
        budget = s.max_prompt_tokens - count_messages_tokens(msgs[1:], s.llm_model) - 50
        if budget > 100:
            msgs[0]["content"] = truncate_to_tokens(
                msgs[0]["content"], budget, s.llm_model
            )

    return msgs
