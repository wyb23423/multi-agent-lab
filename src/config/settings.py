"""全局配置。

从环境变量或 .env 文件加载。所有模块都通过 `get_settings()` 获取，
保证单例且可在测试时被 override。
"""
from __future__ import annotations

import json
from functools import lru_cache
from pathlib import Path
from typing import Any

from pydantic import Field, field_validator
from pydantic_settings import BaseSettings, SettingsConfigDict


class Settings(BaseSettings):
    model_config = SettingsConfigDict(
        env_file=".env",
        env_file_encoding="utf-8",
        case_sensitive=False,
        extra="ignore",
    )

    # === LLM ===
    llm_api_key: str = Field(default="", alias="LLM_API_KEY")
    llm_base_url: str = Field(default="https://api.openai.com/v1", alias="LLM_BASE_URL")
    llm_model: str = Field(default="gpt-4o-mini", alias="LLM_MODEL")
    llm_temperature: float = Field(default=0.3, alias="LLM_TEMPERATURE")

    # === Embedding ===
    embed_api_key: str = Field(default="", alias="EMBED_API_KEY")
    embed_base_url: str = Field(default="https://api.openai.com/v1", alias="EMBED_BASE_URL")
    embed_model: str = Field(default="text-embedding-3-small", alias="EMBED_MODEL")
    embed_dim: int = Field(default=1536, alias="EMBED_DIM")

    # === 记忆 ===
    memory_recent_turns: int = Field(default=6, alias="MEMORY_RECENT_TURNS")
    max_prompt_tokens: int = Field(default=8000, alias="MAX_PROMPT_TOKENS")
    max_completion_tokens: int = Field(default=1500, alias="MAX_COMPLETION_TOKENS")

    # === 路径 ===
    sqlite_path: str = Field(default="./data/app.db", alias="SQLITE_PATH")
    vector_dir: str = Field(default="./data/vectors", alias="VECTOR_DIR")
    docs_dir: str = Field(default="./data/docs", alias="DOCS_DIR")

    # === Agent 运行限制 ===
    agent_max_steps: int = Field(default=20, alias="AGENT_MAX_STEPS")

    # === MCP（JSON 字符串） ===
    mcp_servers_raw: str = Field(default="{}", alias="MCP_SERVERS")

    @field_validator("mcp_servers_raw")
    @classmethod
    def _validate_mcp_json(cls, v: str) -> str:
        # 仅校验，真正解析在 mcp_servers 属性里
        json.loads(v or "{}")
        return v

    @property
    def mcp_servers(self) -> dict[str, dict[str, Any]]:
        """解析 MCP 服务器配置。

        格式示例：
            {
              "fs": {"command": "npx", "args": ["-y", "@mcp/server-filesystem", "./data"]},
              "github": {"url": "https://mcp.example.com/sse"}
            }
        """
        return json.loads(self.mcp_servers_raw or "{}")

    def ensure_dirs(self) -> None:
        """启动时保证相关目录存在。"""
        for p in (self.vector_dir, self.docs_dir):
            Path(p).mkdir(parents=True, exist_ok=True)
        Path(self.sqlite_path).parent.mkdir(parents=True, exist_ok=True)


@lru_cache
def get_settings() -> Settings:
    """单例获取。"""
    return Settings()
