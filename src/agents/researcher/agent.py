"""ResearcherAgent 实现。"""
from __future__ import annotations

from pathlib import Path

from src.agents.base import BaseAgent, build_react_subgraph
from src.agents.researcher.tools import TOOL_SCHEMAS, dispatch

_PROMPT = (Path(__file__).parent / "prompts" / "main.md").read_text(encoding="utf-8")


class ResearcherAgent(BaseAgent):
    name = "researcher"
    description = (
        "信息查询与事实核查。当用户需要从知识库或历史记忆中获取答案时使用"
        "（问答型、检索型需求）。不擅长创作与执行操作。"
    )

    def __init__(self) -> None:
        self._prompt = _PROMPT
        super().__init__()

    def _build_subgraph(self):
        return build_react_subgraph(
            agent_name=self.name,
            system_prompt=self._prompt,
            tool_schemas=TOOL_SCHEMAS,
            dispatch=dispatch,
            max_steps=6,
            temperature=0.2,
        )
