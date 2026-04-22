"""API 数据模型。"""
from __future__ import annotations

from pydantic import BaseModel, Field


class ChatRequest(BaseModel):
    user_id: str = Field(..., description="用户标识，用于隔离长期记忆")
    session_id: str = Field(..., description="会话标识，用于多轮对话持久化")
    query: str = Field(..., description="用户本轮输入")


class ChatResponse(BaseModel):
    session_id: str
    answer: str
    steps: int
    agents_involved: list[str] = []


class IngestTextRequest(BaseModel):
    source: str
    text: str
    extra_meta: dict | None = None


class IngestResponse(BaseModel):
    chunks: int


class SessionCreateRequest(BaseModel):
    user_id: str
    session_id: str | None = None
    title: str = ""


class SessionRenameRequest(BaseModel):
    title: str


class SessionInfo(BaseModel):
    id: str
    user_id: str
    title: str
    created_at: str | None = None
    updated_at: str | None = None


class TruncateResponse(BaseModel):
    deleted: int
