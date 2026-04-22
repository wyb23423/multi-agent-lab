"""Supervisor 的 gap_tried_agents 派生逻辑。

关键点：
    这个集合**不是**独立 state 字段，而是每次 supervisor_node 被调用时
    从 agent_outputs 即时派生。
    这是"agent 被重试成功后自动从 tried 集合中消失"的实现基础。
"""
from __future__ import annotations

from src.agents.supervisor.agent import _gap_agents


def test_empty_outputs_returns_empty():
    assert _gap_agents({}) == []


def test_agent_with_gap_report_is_tried():
    """answer 以 [信息不足] 开头 → 认为该 agent 为当前 gap 尝试过但失败。"""
    outputs = {"writer": "[信息不足]\n缺少：主题\n已尝试：无"}
    assert _gap_agents(outputs) == ["writer"]


def test_agent_with_successful_answer_is_not_tried():
    """正常产出不属于 gap 失败，不计入。"""
    outputs = {"writer": "这是一段文稿。"}
    assert _gap_agents(outputs) == []


def test_successful_retry_removes_agent_from_tried():
    """关键语义：writer 被重试成功 → agent_outputs[writer] 已被覆盖为
    成功产出 → 派生集合里不再包含 writer。"""
    # 模拟第一次失败
    first = {"writer": "[信息不足]\n缺少：主题"}
    assert _gap_agents(first) == ["writer"]
    # 模拟经过 researcher 补齐信息后，writer 重试成功；
    # agent_outputs 经 _merge_dict reducer 后，writer 的值被覆盖
    after_retry = {
        "writer": "这是一段按新主题写好的文稿。",
        "researcher": "主题相关资料如下……",
    }
    assert _gap_agents(after_retry) == []


def test_mixed_results():
    """同一轮内多个 agent，有的 gap 有的成功 —— 只返回 gap 那部分。"""
    outputs = {
        "writer": "[信息不足]\n缺少：受众画像",
        "researcher": "已检索到……",  # 成功
        "executor": "[信息不足]\n缺少：目标文件路径",
    }
    # 结果按 agent 名排序返回，保证 prompt 输入稳定
    assert _gap_agents(outputs) == ["executor", "writer"]


def test_leading_whitespace_tolerated():
    """LLM 可能在前缀前带一点空格/换行 —— lstrip 后能识别。"""
    outputs = {"writer": "  \n[信息不足] 缺少主题"}
    assert _gap_agents(outputs) == ["writer"]


def test_prefix_anywhere_else_not_counted():
    """只认开头；正文中间出现 [信息不足] 字样不算 gap 汇报。"""
    outputs = {
        "writer": "这是一段正常文稿，提到过往 [信息不足] 的问题已解决。"
    }
    assert _gap_agents(outputs) == []
