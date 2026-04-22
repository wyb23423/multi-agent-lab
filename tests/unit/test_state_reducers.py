"""AgentState 的并发 reducer 测试。

验证 reducer 在"多个并发分支同时返回增量 state"时的合并语义：
    - _merge_dict：agent_outputs 字典做 shallow merge，后者覆盖前者
      （这个"后者覆盖"是 supervisor 派生 gap_tried_agents 的基础：
       某个 agent 被重试并成功 → 旧的 [信息不足] 汇报被新产出覆盖 →
       该 agent 自动从"gap 里仍失败"的集合中消失）
    - _max_int：step_count 取最大值，避免多路汇合时倒退
"""
from __future__ import annotations

from src.agents.state import _max_int, _merge_dict


def test_merge_dict_basic():
    assert _merge_dict({"a": "1"}, {"b": "2"}) == {"a": "1", "b": "2"}


def test_merge_dict_overwrite():
    """同 key 时，后者（增量）覆盖前者（旧状态）。"""
    assert _merge_dict({"a": "1"}, {"a": "2"}) == {"a": "2"}


def test_merge_dict_none_handling():
    """并发初始时任一侧可能是 None，必须容错。"""
    assert _merge_dict(None, {"a": "1"}) == {"a": "1"}
    assert _merge_dict({"a": "1"}, None) == {"a": "1"}
    assert _merge_dict(None, None) == {}


def test_merge_dict_returns_new_dict():
    """不能直接 mutate 入参，否则会污染 LangGraph 的 checkpoint。"""
    a = {"a": "1"}
    b = {"b": "2"}
    merged = _merge_dict(a, b)
    merged["c"] = "3"
    assert "c" not in a
    assert "c" not in b


def test_max_int_basic():
    assert _max_int(1, 3) == 3
    assert _max_int(5, 2) == 5
    assert _max_int(0, 0) == 0


def test_max_int_none_handling():
    assert _max_int(None, 3) == 3
    assert _max_int(3, None) == 3
    assert _max_int(None, None) == 0
