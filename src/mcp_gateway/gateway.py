"""MCP 工具网关。

职责：
    1. 启动时按 settings.mcp_servers 连接所有配置的 MCP server（stdio / SSE）
    2. 列出所有工具，转换为 LangChain / OpenAI function calling schema
    3. 统一暴露 `call_tool(name, args)` 入口
    4. 集中处理超时、异常、日志

注意：本实现只提供最小可用骨架，MCP Python SDK 的 API 在快速演进，
具体连接方式请以当前安装版本的文档为准。下方代码基于 mcp>=1.1.0 写法，
用 `StdioServerParameters` + `stdio_client` 连接命令行 MCP server。

用户可通过 .env 的 MCP_SERVERS 字段配置多个 server。
"""
from __future__ import annotations

import asyncio
from contextlib import AsyncExitStack
from typing import Any

from src.config.settings import get_settings
from src.core.logger import logger

try:
    # MCP SDK 结构可能随版本变化；此处按 1.x 写法导入
    from mcp import ClientSession, StdioServerParameters
    from mcp.client.stdio import stdio_client
    _MCP_AVAILABLE = True
except ImportError:
    _MCP_AVAILABLE = False
    logger.warning("未安装 mcp 包，MCP 功能将被禁用（pip install mcp）")


class MCPGateway:
    """管理多个 MCP server 连接的门面。

    线程/协程安全：每次 call_tool 在对应 session 上发起调用，
    session 的并发由 MCP SDK 自身处理；如果你的场景并发很高，
    可以考虑给每个 server 维护一个连接池。
    """

    def __init__(self) -> None:
        self._stack: AsyncExitStack | None = None
        self._sessions: dict[str, Any] = {}  # server_name -> ClientSession
        self._tools: dict[str, dict[str, Any]] = {}  # tool_full_name -> schema
        self._started = False

    async def start(self) -> None:
        if self._started or not _MCP_AVAILABLE:
            return
        self._stack = AsyncExitStack()
        await self._stack.__aenter__()

        servers = get_settings().mcp_servers
        for name, cfg in servers.items():
            try:
                await self._connect(name, cfg)
            except Exception as e:
                logger.exception("连接 MCP server {} 失败: {}", name, e)
        self._started = True
        logger.info("MCP 网关启动，共接入 {} 个 server，{} 个工具",
                    len(self._sessions), len(self._tools))

    async def _connect(self, name: str, cfg: dict[str, Any]) -> None:
        """根据配置连接一个 MCP server。目前只支持 stdio。"""
        if "command" not in cfg:
            logger.warning("MCP server {} 配置缺少 command，跳过", name)
            return
        params = StdioServerParameters(
            command=cfg["command"],
            args=cfg.get("args", []),
            env=cfg.get("env"),
        )
        # 用 ExitStack 管理生命周期
        stdio = await self._stack.enter_async_context(stdio_client(params))
        read, write = stdio
        session = await self._stack.enter_async_context(ClientSession(read, write))
        await session.initialize()

        # 列出该 server 的工具
        tools_resp = await session.list_tools()
        for t in tools_resp.tools:
            full_name = f"{name}__{t.name}"
            self._tools[full_name] = {
                "server": name,
                "name": t.name,
                "description": t.description or "",
                "input_schema": t.inputSchema or {"type": "object", "properties": {}},
            }
        self._sessions[name] = session
        logger.info("MCP server '{}' 已连接，工具数 {}", name, len(tools_resp.tools))

    def list_openai_tools(
        self,
        servers: list[str] | None = None,
        include: list[str] | None = None,
        exclude: list[str] | None = None,
    ) -> list[dict[str, Any]]:
        """转成 OpenAI function calling schema。

        支持按 server / 名称白名单 / 名称黑名单过滤，便于每个 Agent 只拉
        自己关心的 MCP 工具，不互相污染。
        """
        out = []
        for full_name, info in self._tools.items():
            if servers is not None and info["server"] not in servers:
                continue
            if include is not None and full_name not in include:
                continue
            if exclude is not None and full_name in exclude:
                continue
            out.append({
                "type": "function",
                "function": {
                    "name": full_name,
                    "description": info["description"],
                    "parameters": info["input_schema"],
                },
            })
        return out

    def has_tool(self, full_name: str) -> bool:
        return full_name in self._tools

    async def call_tool(
        self, full_name: str, arguments: dict[str, Any], timeout: float = 30.0
    ) -> Any:
        """统一工具调用入口。full_name 形如 'fs__read_file'。"""
        if full_name not in self._tools:
            raise ValueError(f"未知工具：{full_name}")
        info = self._tools[full_name]
        session = self._sessions.get(info["server"])
        if session is None:
            raise RuntimeError(f"server '{info['server']}' 未连接")
        logger.info("调用 MCP 工具 {} args={}", full_name, arguments)
        try:
            result = await asyncio.wait_for(
                session.call_tool(info["name"], arguments), timeout=timeout
            )
        except asyncio.TimeoutError:
            logger.error("MCP 工具 {} 超时", full_name)
            raise
        # MCP result.content 为 list[TextContent | ImageContent | ...]
        texts = []
        for c in getattr(result, "content", []) or []:
            t = getattr(c, "text", None)
            if t is not None:
                texts.append(t)
        return "\n".join(texts) if texts else result

    async def close(self) -> None:
        if self._stack is not None:
            await self._stack.aclose()
            self._stack = None
        self._sessions.clear()
        self._tools.clear()
        self._started = False


_gateway: MCPGateway | None = None


def get_mcp_gateway() -> MCPGateway:
    global _gateway
    if _gateway is None:
        _gateway = MCPGateway()
    return _gateway
