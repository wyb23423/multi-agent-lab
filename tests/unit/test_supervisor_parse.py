"""Supervisor 决策 JSON 解析测试。

验证 _parse_decision 能处理：
    - 新格式：{"agents": [...]}
    - 旧格式：{"next_agent": "..."}
    - 非法 agent 名被过滤
    - end / 空列表都视为结束
    - markdown 代码块包裹
    - 无法解析的脏输出 → 空列表 + "fallback" reason
    - question 字段：Supervisor 在所有路径试过仍信息不足时，向用户追问
"""
from __future__ import annotations

from src.agents.supervisor.agent import _parse_decision

VALID = {"researcher", "writer", "executor", "chat"}


def test_parse_new_format_single():
    agents, reason, question = _parse_decision(
        '{"agents": ["writer"], "reason": "生成文案"}', VALID
    )
    assert agents == ["writer"]
    assert reason == "生成文案"
    assert question == ""


def test_parse_new_format_multi_parallel():
    """多 Agent 并发调度：保持顺序、去重。"""
    agents, _, _ = _parse_decision(
        '{"agents": ["researcher", "executor", "researcher"], "reason": "并行"}',
        VALID,
    )
    assert agents == ["researcher", "executor"]


def test_parse_old_format_single_agent():
    agents, reason, _ = _parse_decision(
        '{"next_agent": "chat", "reason": "闲聊"}', VALID
    )
    assert agents == ["chat"]
    assert reason == "闲聊"


def test_parse_old_format_end():
    agents, _, _ = _parse_decision(
        '{"next_agent": "end", "reason": "done"}', VALID
    )
    assert agents == []


def test_parse_empty_agents_is_end():
    agents, _, _ = _parse_decision(
        '{"agents": [], "reason": "done"}', VALID
    )
    assert agents == []


def test_parse_filters_unknown_agent():
    """未注册的 agent 名要被静默过滤。"""
    agents, _, _ = _parse_decision(
        '{"agents": ["writer", "nonexistent", "chat"], "reason": "x"}', VALID
    )
    assert agents == ["writer", "chat"]


def test_parse_markdown_code_block():
    """LLM 偶尔会把 JSON 包进 ```json ... ```，需要剥壳。"""
    raw = '```json\n{"agents": ["writer"], "reason": "x"}\n```'
    agents, _, _ = _parse_decision(raw, VALID)
    assert agents == ["writer"]


def test_parse_invalid_json_fallback():
    agents, reason, question = _parse_decision("not a json", VALID)
    assert agents == []
    assert reason == "fallback"
    assert question == ""


def test_parse_end_in_agents_list_ignored():
    """即使 agents 列表里混进 'end'，也按结束处理。"""
    agents, _, _ = _parse_decision(
        '{"agents": ["end"], "reason": "x"}', VALID
    )
    assert agents == []


def test_parse_question_for_user():
    """Supervisor 决定向用户追问：agents=[] 且 question 非空。"""
    raw = (
        '{"agents": [], "reason": "researcher/writer 均无法补齐主题", '
        '"question": "请告诉我：1) 主题 2) 受众"}'
    )
    agents, reason, question = _parse_decision(raw, VALID)
    assert agents == []
    assert "主题" in reason
    assert question.startswith("请告诉我")


def test_parse_question_stripped():
    """question 首尾空白应被清掉。"""
    raw = '{"agents": [], "reason": "x", "question": "   补充一下   "}'
    _, _, question = _parse_decision(raw, VALID)
    assert question == "补充一下"
