"""WriterAgent 实现。"""
from __future__ import annotations

from pathlib import Path

from src.agents.base import BaseAgent, build_react_subgraph
from src.agents.writer.tools import TOOL_SCHEMAS, dispatch, get_skill_catalog

_PROMPT_TEMPLATE = (
    Path(__file__).parent / "prompts" / "main.md"
).read_text(encoding="utf-8")


class WriterAgent(BaseAgent):
    name = "writer"
    description = (
        "中文内容创作。当用户需要写公众号 / 小红书 / 短视频口播 / 营销文稿 / "
        "结构化文章时使用。内部有写作规范 skill 库。"
    )

    def __init__(self) -> None:
        # 启动时把当前 skill 清单注入 prompt（目录变更需要重启生效）
        self._prompt = _PROMPT_TEMPLATE.replace(
            "{skill_catalog}", get_skill_catalog()
        )
        super().__init__()

    def _build_subgraph(self):
        return build_react_subgraph(
            agent_name=self.name,
            system_prompt=self._prompt,
            tool_schemas=TOOL_SCHEMAS,
            dispatch=dispatch,
            max_steps=8,
            temperature=0.5,
        )
