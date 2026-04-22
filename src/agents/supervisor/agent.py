"""Supervisor 节点。

从 AgentRegistry 动态读取可用 Agent；加新 Agent 无需改 Supervisor 代码。
prompt 文件与其他 Agent 一致，放在同级的 prompts/main.md。

并发决策：
    输出 next_agents 为 list[str]；`[]` 或 `["end"]` 表示结束。
    graph.py 的条件路由会把多个 Agent 并发分发（Send API）。
"""
from __future__ import annotations

import json
from pathlib import Path

from src.agents.registry import get_agent_registry
from src.agents.state import AgentState
from src.config.settings import get_settings
from src.core.llm import get_chat_llm
from src.core.logger import logger
from src.memory.events import emit_agent_state
from src.memory.summary import get_summary
from src.memory.working import load_recent

_PROMPT_PATH = Path(__file__).parent / "prompts" / "main.md"


def _preview(text: str, limit: int = 200) -> str:
    if not text:
        return "（无）"
    text = text.strip().replace("\n", " ")
    return text if len(text) <= limit else text[:limit] + "..."


def _outputs_preview(outputs: dict[str, str], per_limit: int = 200) -> str:
    if not outputs:
        return "（无）"
    trimmed = {k: _preview(v, per_limit) for k, v in outputs.items()}
    return json.dumps(trimmed, ensure_ascii=False)


# Agent 的"信息不足"汇报约定（见 src.agents.base.INFO_GAP_GUIDELINE），
# 正文应以该前缀开头。
_GAP_PREFIX = "[信息不足]"


def _gap_agents(outputs: dict[str, str]) -> list[str]:
    """从 agent_outputs 派生"当前 gap 里已尝试但仍失败"的 agent 集合。

    派生逻辑：某个 agent 的最新产出是"信息不足"汇报 → 它被算作为当前 gap
    尝试过且失败。若它被重试并成功，其产出会被 _merge_dict reducer 覆盖，
    它就自动从本集合中消失 —— 天然支持"获取到信息后清理、进入下一个子任务
    重新搜索所有路径"的需求。
    """
    result: list[str] = []
    for name, ans in outputs.items():
        if ans and ans.lstrip().startswith(_GAP_PREFIX):
            result.append(name)
    return sorted(result)


def _has_successful_output(outputs: dict[str, str]) -> bool:
    """是否已有 Agent 给出"非信息不足"的成功产出。

    用于兜底 LLM 的决策：只要本轮已经有任何一条可交付的答案，Supervisor
    就不应当再向用户追问（否则 finalize_node 会用 question 覆盖真实答案，
    造成"agent 已经输出了内容、最后又跳出追问"的诡异现象）。
    """
    for ans in outputs.values():
        if ans and not ans.lstrip().startswith(_GAP_PREFIX):
            return True
    return False


# Supervisor 拿对话上下文时的限制，避免把它自己的 prompt 撑爆。
# Supervisor 每轮会被调用多次（每次路由决策一次），保持"短而够用"。
_CONTEXT_RECENT_LIMIT = 6      # 取最近 N 条 text 消息
_CONTEXT_PER_MSG_CHARS = 400   # 单条消息正文截断阈值


async def _build_conversation_context(session_id: str) -> str:
    """给 Supervisor 拼装一段精简的对话上下文。

    为什么需要：Supervisor 只看单轮 `user_query` 时，容易误读短答复。
    典型场景——上一轮它追问了用户"这稿发哪个平台"，用户本轮只回"公众号"
    或"自由发挥"。如果 Supervisor 不知道上一条 assistant 是一次追问，
    就会把这句短答当成新的模糊请求，在子 Agent 已经成功产出后又触发一次
    追问，覆盖掉真实答案。

    为什么不直接用 `build_context`：那条路径是给子 Agent 用的，会拼系统
    prompt + 语义记忆 + 摘要 + 最近原文，开销偏大；而 Supervisor 在一轮
    对话里会被反复调用，需要极轻量的上下文。这里只拿"滚动摘要 + 最近少量
    原文"，并做单条截断。
    """
    try:
        recent = await load_recent(session_id, limit=_CONTEXT_RECENT_LIMIT)
    except Exception as e:
        logger.warning("Supervisor 载入最近对话失败，忽略: {}", e)
        recent = []

    try:
        summary, _ = await get_summary(session_id)
    except Exception as e:
        logger.warning("Supervisor 载入滚动摘要失败，忽略: {}", e)
        summary = ""

    parts: list[str] = []
    if summary:
        parts.append(f"（较早历史摘要）\n{summary}")

    if recent:
        lines: list[str] = []
        for m in recent:
            role = m.get("role") or ""
            content = (m.get("content") or "").strip()
            if not role or not content:
                continue
            if len(content) > _CONTEXT_PER_MSG_CHARS:
                content = content[:_CONTEXT_PER_MSG_CHARS] + "..."
            lines.append(f"[{role}] {content}")
        if lines:
            parts.append("（最近对话，按时间升序）\n" + "\n".join(lines))

    return "\n\n".join(parts) if parts else "（无历史）"


def _parse_decision(
    raw: str, valid_names: set[str]
) -> tuple[list[str], str, str]:
    """把 LLM 的 JSON 原文解析成 (agents_list, reason, question)。

    兼容三种格式：
        - {"agents": ["a", "b"], "reason": "...", "question": "..."}  新格式
        - {"agents": [], "reason": "...", "question": "..."}          结束并向用户追问
        - {"next_agent": "a" | "end", "reason": "..."}                旧格式
    过滤掉不存在的 agent 名；空列表或 ["end"] 都视为结束（可伴随 question）。
    question 可选；有值时表示"所有可用路径都试过，请用户补充"。
    """
    raw = raw.strip()
    if raw.startswith("```"):
        raw = raw.strip("` \n")
        if raw.lower().startswith("json"):
            raw = raw[4:].lstrip("\n")

    try:
        decision = json.loads(raw)
    except json.JSONDecodeError:
        logger.warning("Supervisor JSON 解析失败: {}", raw[:200])
        return [], "fallback", ""

    reason = str(decision.get("reason", ""))
    question = str(decision.get("question", "") or "").strip()

    # 新格式
    if isinstance(decision.get("agents"), list):
        agents = [str(x) for x in decision["agents"]]
    elif "next_agent" in decision:
        agents = [str(decision["next_agent"])]
    else:
        agents = []

    # 规范化：去掉 end / 空串 / 未注册的
    cleaned: list[str] = []
    for a in agents:
        if not a or a.lower() == "end":
            continue
        if a not in valid_names:
            logger.warning("Supervisor 返回未知 agent '{}'，忽略", a)
            continue
        if a not in cleaned:  # 去重
            cleaned.append(a)
    return cleaned, reason, question


async def supervisor_node(state: AgentState) -> dict:
    session_id = state.get("session_id", "")
    step = state.get("step_count", 0) + 1
    if step > get_settings().agent_max_steps:
        logger.warning("Supervisor 达到最大步数，强制结束")
        await emit_agent_state(
            session_id=session_id,
            agent="end",
            phase="routing",
            reason="达到最大步数",
        )
        return {"next_agents": [], "step_count": step}

    reg = get_agent_registry()
    outputs = state.get("agent_outputs") or {}
    gap_tried = _gap_agents(outputs)
    conversation_context = await _build_conversation_context(session_id)
    prompt = _PROMPT_PATH.read_text(encoding="utf-8").format(
        agent_catalog=reg.catalog(),
        user_query=state.get("user_query", ""),
        agent_outputs_preview=_outputs_preview(outputs),
        last_agent=state.get("last_agent", "（无）"),
        gap_tried_agents=", ".join(gap_tried) if gap_tried else "（无）",
        step_count=state.get("step_count", 0),
        conversation_context=conversation_context,
    )

    llm = get_chat_llm(temperature=0.0)
    resp = await llm.ainvoke(prompt)
    raw = (resp.content or "").strip()

    agents, reason, question = _parse_decision(raw, set(reg.names()))

    # 硬兜底：当本轮已经有任何一条成功产出时，强制丢弃 question。
    # 这条规则在 prompt 里已经说明，但放在代码里形成不变式，防止 LLM
    # 偶尔抽风把追问覆盖掉已交付的答案。
    if question and _has_successful_output(outputs):
        logger.warning(
            "Supervisor 返回 question 但已有成功产出，忽略以避免覆盖答案: {}",
            question[:120],
        )
        question = ""

    logger.info(
        "Supervisor step={} → agents={} reason={}{}",
        step,
        agents,
        reason,
        "（附带追问用户）" if question else "",
    )

    # 为了前端体验，每个被选中的 agent 都派发一条 routing 事件；
    # 结束则派发一条 agent='end'
    if agents:
        for a in agents:
            await emit_agent_state(
                session_id=session_id,
                agent=a,
                phase="routing",
                reason=reason,
            )
    else:
        await emit_agent_state(
            session_id=session_id, agent="end", phase="routing", reason=reason
        )

    update: dict = {
        "next_agents": agents,
        "reason": reason,
        "step_count": step,
    }
    if question:
        update["supervisor_question"] = question
    return update
