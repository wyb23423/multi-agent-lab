"""Skill 加载器。

Skill 是一个**目录**，对文件类型不做任何假设。最低约束只有：
    <skill>/_meta.json    ← 元数据（name / description / triggers / version）
    <skill>/SKILL.md      ← 主指令

除此之外可以自由放 references/、templates/、scripts/、assets/ ... 加载器
提供统一的"按相对路径读文件"和"列出 skill 下所有文件"两个原语，
让 Agent 的 LLM 自己决定什么时候读哪个文件，避免把机制写死。

用法：每个 Agent 在自己包内持有一个 SkillRegistry(base_dir=...) 实例，
指向自己私有的 skills 子目录。全局没有共享注册表。
"""
from __future__ import annotations

import json
from dataclasses import dataclass
from pathlib import Path

from src.core.logger import logger

# 扫描时跳过的文件/目录名
_SKIP_NAMES = {"__pycache__", ".DS_Store"}

# list_files 默认忽略的后缀（编译产物 / 图片二进制等）
_DEFAULT_IGNORE_SUFFIXES = {".pyc", ".pyo"}


@dataclass
class SkillMeta:
    name: str
    description: str
    triggers: list[str]
    version: str
    path: Path

    def to_catalog_line(self) -> str:
        triggers = ", ".join(self.triggers) if self.triggers else ""
        extra = f"（触发词：{triggers}）" if triggers else ""
        return f"- {self.name}: {self.description}{extra}"


class SkillRegistry:
    """Skill 注册表。只扫元数据，不预读任何正文。"""

    def __init__(self, base_dir: str | Path) -> None:
        self.base_dir = Path(base_dir)
        self._items: dict[str, SkillMeta] = {}
        self.scan()

    # ---------- 扫描与查询 ----------

    def scan(self) -> None:
        self._items.clear()
        if not self.base_dir.exists():
            logger.debug("Skills 目录不存在，跳过：{}", self.base_dir)
            return
        for sub in sorted(self.base_dir.iterdir()):
            if not sub.is_dir() or sub.name in _SKIP_NAMES:
                continue
            meta_file = sub / "_meta.json"
            skill_file = sub / "SKILL.md"
            if not meta_file.exists() or not skill_file.exists():
                continue
            try:
                data = json.loads(meta_file.read_text(encoding="utf-8"))
            except json.JSONDecodeError as e:
                logger.error("skill meta 解析失败 {}: {}", meta_file, e)
                continue
            meta = SkillMeta(
                name=data.get("name", sub.name),
                description=data.get("description", ""),
                triggers=list(data.get("triggers", [])),
                version=str(data.get("version", "0.1.0")),
                path=sub,
            )
            self._items[meta.name] = meta
        if self._items:
            logger.info("[{}] 加载 {} 个 skill", self.base_dir.name, len(self._items))

    def is_empty(self) -> bool:
        return not self._items

    def list_metas(self) -> list[SkillMeta]:
        return list(self._items.values())

    def catalog(self) -> str:
        if not self._items:
            return "（无可用 skill）"
        return "\n".join(m.to_catalog_line() for m in self._items.values())

    # ---------- 文件读取原语 ----------

    def list_files(
        self,
        skill_name: str,
        subdir: str | None = None,
        ignore_suffixes: set[str] | None = None,
    ) -> list[str]:
        """列出 skill 下所有可读文件的相对路径（相对 skill 根）。

        - subdir：只列出某个子目录下的文件，如 "references" / "templates"
        - ignore_suffixes：额外忽略的后缀
        """
        meta = self._items.get(skill_name)
        if not meta:
            return []
        start = meta.path / subdir if subdir else meta.path
        if not start.exists() or not start.is_dir():
            return []
        ignore = _DEFAULT_IGNORE_SUFFIXES | (ignore_suffixes or set())
        out: list[str] = []
        for p in sorted(start.rglob("*")):
            if not p.is_file():
                continue
            if p.suffix.lower() in ignore:
                continue
            if any(part in _SKIP_NAMES for part in p.parts):
                continue
            out.append(str(p.relative_to(meta.path)).replace("\\", "/"))
        return out

    def read_file(self, skill_name: str, rel_path: str) -> str:
        """按 skill 下的相对路径读文件内容。

        做路径归一化防止越权：目标文件必须落在 skill 根目录内。
        典型用法：
            registry.read_file("xhs-writer", "SKILL.md")
            registry.read_file("xhs-writer", "templates/title.md")
            registry.read_file("xhs-writer", "assets/brand-words.json")
        """
        meta = self._items.get(skill_name)
        if not meta:
            return ""
        target = (meta.path / rel_path).resolve()
        base = meta.path.resolve()
        try:
            target.relative_to(base)
        except ValueError:
            logger.warning("路径越权：{}", target)
            return ""
        if not target.exists() or not target.is_file():
            return ""
        try:
            return target.read_text(encoding="utf-8")
        except UnicodeDecodeError:
            logger.warning("文件非文本或非 UTF-8，无法读取：{}", target)
            return ""
        except OSError as e:
            logger.error("读取失败 {}: {}", target, e)
            return ""
