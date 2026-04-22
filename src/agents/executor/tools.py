"""ExecutorAgent 的工具：主要来自 MCP gateway。

Executor 从全局 MCPGateway 按需取工具（目前取全部，可通过 servers / include
参数过滤）。如果之后想让 Executor 只操作特定 server，改这里即可，
其他 Agent 依然完全看不到 MCP 工具。
"""
from __future__ import annotations

from typing import Any

from src.core.logger import logger
from src.mcp_gateway.gateway import get_mcp_gateway


def get_tool_schemas() -> list[dict[str, Any]]:
    """启动时一次性读取当前已连接 MCP server 的所有工具。

    注意：MCPGateway.start() 必须在这之前完成。这里返回的是快照，
    Gateway 如果后续 reload 了工具列表，Executor 需要重建子图。
    """
    try:
        return get_mcp_gateway().list_openai_tools()
    except Exception as e:
        logger.warning("Executor 读取 MCP 工具失败：{}", e)
        return []


async def dispatch(tool_name: str, args: dict[str, Any], ctx: dict[str, Any]) -> str:
    gateway = get_mcp_gateway()
    if not gateway.has_tool(tool_name):
        raise ValueError(f"Executor 未知工具 {tool_name}")
    result = await gateway.call_tool(tool_name, args)
    return str(result)
