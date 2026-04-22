"""pytest 全局夹具。

策略：每个测试 session 使用独立的临时 sqlite 文件。
    - 通过环境变量 SQLITE_PATH 切换
    - 清掉 get_settings 和 db._engine 的缓存，保证生效
    - init_db 建表
不依赖真实 LLM / embedding 服务，因此这里只负责 DB 层。
"""
from __future__ import annotations

import os
from pathlib import Path

import pytest
import pytest_asyncio


@pytest.fixture(scope="session")
def _tmp_sqlite_path(tmp_path_factory) -> str:
    d = tmp_path_factory.mktemp("mal-tests")
    return str(d / "app.db")


@pytest_asyncio.fixture(scope="session", autouse=True)
async def _init_db(_tmp_sqlite_path):
    """session 级：一次性切到临时 db + 建表。"""
    # 把默认向量/docs 目录也挪到临时路径，避免污染工作区的 data/
    base = Path(_tmp_sqlite_path).parent
    os.environ["SQLITE_PATH"] = _tmp_sqlite_path
    os.environ["VECTOR_DIR"] = str(base / "vectors")
    os.environ["DOCS_DIR"] = str(base / "docs")

    # 这些模块导入时会读 settings，必须在 setenv 后清缓存
    from src.config.settings import get_settings
    get_settings.cache_clear()

    import src.core.db as db_mod
    db_mod._engine = None  # 强制重新构建 engine

    await db_mod.init_db()
    yield

    # 收尾：释放 engine（避免 Windows 下文件被占）
    if db_mod._engine is not None:
        await db_mod._engine.dispose()
        db_mod._engine = None


@pytest_asyncio.fixture(autouse=True)
async def _clean_tables():
    """每个测试前清空业务表，互不影响；engine 和 schema 保留。"""
    from sqlalchemy import delete
    from src.core.db import facts, get_conn, messages, sessions, summaries

    async with get_conn() as conn:
        for t in (messages, summaries, facts, sessions):
            await conn.execute(delete(t))
    yield
