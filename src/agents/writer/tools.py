"""WriterAgent 的私有工具集。

Writer 拥有一个私有 SkillRegistry，指向 `src/agents/writer/skills/`。
对 Skill 的访问使用**通用原语**：
    - list_skill_files：列出某个 skill 下所有文件
    - read_skill_file ：按相对路径读文件（SKILL.md / templates / assets / references ...）

这样 skill 的目录结构可以完全自由，不必约定死 references/ 必须叫 references/。
"""
from __future__ import annotations

from pathlib import Path
from typing import Any

from src.core.tool_impls import memory_search_impl, rag_search_impl
from src.skills.loader import SkillRegistry


# 该 Agent 私有的 skill 目录
_SKILLS_DIR = Path(__file__).parent / "skills"
_skill_registry = SkillRegistry(base_dir=_SKILLS_DIR)


def get_skill_catalog() -> str:
    """给 system prompt 注入的 skill 清单（只元数据，不含任何正文）。"""
    return _skill_registry.catalog()


TOOL_SCHEMAS: list[dict[str, Any]] = [
    {
        "type": "function",
        "function": {
            "name": "list_skill_files",
            "description": (
                "列出某个 skill 目录下的所有文件（相对 skill 根的路径）。"
                "常用于读完 SKILL.md 后探索还有哪些模板/资源/示例可以参考。"
                "可以用 subdir 参数限定子目录。"
            ),
            "parameters": {
                "type": "object",
                "properties": {
                    "name": {"type": "string", "description": "skill 的 name"},
                    "subdir": {
                        "type": "string",
                        "description": "可选。只列出该子目录，如 'templates' 或 'references'",
                    },
                },
                "required": ["name"],
            },
        },
    },
    {
        "type": "function",
        "function": {
            "name": "read_skill_file",
            "description": (
                "按相对路径读取 skill 下的任意文本文件。"
                "典型用法：第一次调用传 path='SKILL.md' 读主指令；"
                "之后按需读 templates/*、references/*、assets/*.json 等。"
            ),
            "parameters": {
                "type": "object",
                "properties": {
                    "name": {"type": "string", "description": "skill 的 name"},
                    "path": {
                        "type": "string",
                        "description": "相对 skill 根目录的路径，如 'SKILL.md' 或 'templates/intro.md'",
                    },
                },
                "required": ["name", "path"],
            },
        },
    },
    {
        "type": "function",
        "function": {
            "name": "rag_search",
            "description": "在本地知识库检索素材（品牌资料、产品信息等）。",
            "parameters": {
                "type": "object",
                "properties": {
                    "query": {"type": "string"},
                    "top_k": {"type": "integer", "default": 5},
                },
                "required": ["query"],
            },
        },
    },
    {
        "type": "function",
        "function": {
            "name": "memory_search",
            "description": "查询当前用户的长期记忆（写作偏好、历史决策）。",
            "parameters": {
                "type": "object",
                "properties": {
                    "query": {"type": "string"},
                    "top_k": {"type": "integer", "default": 5},
                },
                "required": ["query"],
            },
        },
    },
]


async def dispatch(tool_name: str, args: dict[str, Any], ctx: dict[str, Any]) -> str:
    if tool_name == "list_skill_files":
        files = _skill_registry.list_files(
            skill_name=args["name"], subdir=args.get("subdir")
        )
        if not files:
            return f"（skill '{args['name']}' 下没有可列出的文件）"
        return "\n".join(files)
    if tool_name == "read_skill_file":
        content = _skill_registry.read_file(args["name"], args["path"])
        if not content:
            return f"（未找到或无法读取：skill={args['name']} path={args['path']}）"
        return content
    if tool_name == "rag_search":
        return await rag_search_impl(
            query=args["query"], top_k=args.get("top_k", 5)
        )
    if tool_name == "memory_search":
        return await memory_search_impl(
            user_id=ctx["user_id"],
            query=args["query"],
            top_k=args.get("top_k", 5),
        )
    raise ValueError(f"Writer 未知工具 {tool_name}")
