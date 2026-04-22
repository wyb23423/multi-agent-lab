"""端到端测试用的假 LLM。

不依赖外部服务，行为可预测：
    - 根据 messages 中的关键词匹配预设响应
    - 每个规则维护自己的 response 游标，末尾停留
    - 同时覆盖 `_astream`，保证 LangGraph 的 astream_events 能观察到 on_chat_model_stream 事件
    - 无视 `bind_tools`（不触发工具调用，让 agent 直接 answer → END）
"""
from __future__ import annotations

from typing import Any

from langchain_core.language_models.fake_chat_models import FakeListChatModel
from langchain_core.messages import AIMessageChunk, BaseMessage
from langchain_core.outputs import ChatGenerationChunk
from pydantic import Field


class ScriptedChatModel(FakeListChatModel):
    """基于关键词分派响应的假聊天模型。

    rules: list[(keyword, responses)]
        - keyword 按顺序匹配：命中第一个 keyword 就取其 responses
        - responses 按次序递增，末尾保持最后一项
    default_text: 所有规则都不命中时的兜底文本
    """

    # 新增字段（以 Pydantic v2 的 Field 声明，避免可变默认值共享问题）
    rules: list[tuple[str, list[str]]] = Field(default_factory=list)
    default_text: str = "好的。"
    indices: dict[int, int] = Field(default_factory=dict)
    # 基类要求 responses，给个空占位，我们不用它
    responses: list[str] = Field(default_factory=list)

    def bind_tools(self, tools: list[Any], **_: Any) -> "ScriptedChatModel":
        # 忽略 tools：假模型永远不返回 tool_calls
        return self

    def _pick(self, messages: list[BaseMessage] | str) -> str:
        if isinstance(messages, str):
            full = messages
        else:
            full = "\n".join(
                getattr(m, "content", "") if not isinstance(m, str) else m
                for m in messages
            )
        for idx, (kw, resps) in enumerate(self.rules):
            if not resps or kw not in full:
                continue
            cursor = self.indices.get(idx, 0)
            picked = resps[min(cursor, len(resps) - 1)]
            # 停留在最后一项（方便 supervisor 第二次进来继续拿 end 决策）
            self.indices[idx] = min(cursor + 1, len(resps) - 1)
            return picked
        return self.default_text

    # ---- 同步 ----
    def _call(self, messages, stop=None, run_manager=None, **kwargs):  # type: ignore[override]
        return self._pick(messages)

    def _stream(self, messages, stop=None, run_manager=None, **kwargs):  # type: ignore[override]
        text = self._pick(messages)
        yield ChatGenerationChunk(
            message=AIMessageChunk(content=text, chunk_position="last")
        )

    # ---- 异步 ----
    async def _astream(self, messages, stop=None, run_manager=None, **kwargs):  # type: ignore[override]
        text = self._pick(messages)
        # 切 3 段模拟"打字机"流，便于前端 token 事件断言
        parts = _split_roughly(text, 3)
        for i, piece in enumerate(parts):
            pos = "last" if i == len(parts) - 1 else None
            yield ChatGenerationChunk(
                message=AIMessageChunk(content=piece, chunk_position=pos)
            )


def _split_roughly(text: str, n: int) -> list[str]:
    if not text:
        return [""]
    n = max(1, min(n, len(text)))
    size = max(1, len(text) // n)
    out: list[str] = []
    i = 0
    while i < len(text) and len(out) < n - 1:
        out.append(text[i : i + size])
        i += size
    out.append(text[i:])  # 最后一段吞掉剩余
    return out
