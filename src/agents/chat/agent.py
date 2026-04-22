"""ChatAgent 实现。不用工具，子图只有 think → END。"""
from __future__ import annotations

from pathlib import Path

from src.agents.base import BaseAgent, build_react_subgraph

_PROMPT = (Path(__file__).parent / "prompts" / "main.md").read_text(encoding="utf-8")


async def _dispatch(*args, **kwargs):
    raise RuntimeError("ChatAgent 不暴露工具，不应该被调用")


class ChatAgent(BaseAgent):
    name = "chat"
    description = (
        "日常闲聊 / 寒暄 / 澄清追问 / 简单问答。当用户问题不涉及检索、创作、执行时使用。"
    )

    def __init__(self) -> None:
        self._prompt = _PROMPT
        super().__init__()

    def _build_subgraph(self):
        return build_react_subgraph(
            agent_name=self.name,
            system_prompt=self._prompt,
            tool_schemas=[],  # 无工具
            dispatch=_dispatch,
            max_steps=1,
            temperature=0.6,
        )
