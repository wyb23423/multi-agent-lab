"""ExecutorAgent 实现。

注意：子图的构建**延迟到第一次 run 时**，这样能等 MCPGateway 完成 start()。
"""
from __future__ import annotations

from pathlib import Path

from src.agents.base import BaseAgent, build_react_subgraph
from src.agents.executor.tools import dispatch, get_tool_schemas

_PROMPT = (Path(__file__).parent / "prompts" / "main.md").read_text(encoding="utf-8")


class ExecutorAgent(BaseAgent):
    name = "executor"
    description = (
        "执行实际操作。当用户需要读写文件、调用外部 API、操作外部系统等"
        "'副作用型'任务时使用。能访问所有已连接的 MCP 工具。"
    )

    def __init__(self) -> None:
        self._prompt = _PROMPT
        super().__init__()

    def _build_subgraph(self):
        tool_schemas = get_tool_schemas()
        return build_react_subgraph(
            agent_name=self.name,
            system_prompt=self._prompt,
            tool_schemas=tool_schemas,
            dispatch=dispatch,
            max_steps=10,
            temperature=0.1,
        )
