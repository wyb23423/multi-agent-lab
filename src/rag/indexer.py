"""文档入库：文件 → chunk → 向量。"""
from __future__ import annotations

import hashlib
from pathlib import Path

from src.core.logger import logger
from src.rag.retriever import VectorStore
from src.rag.splitter import split_text

DOC_NAMESPACE = "docs"


def _doc_id(path: str, chunk_index: int) -> str:
    h = hashlib.md5(path.encode("utf-8")).hexdigest()[:10]
    return f"doc-{h}-{chunk_index}"


class RagIndexer:
    def __init__(self) -> None:
        self.vs = VectorStore(namespace=DOC_NAMESPACE)

    async def ingest_text(
        self,
        source: str,
        text: str,
        extra_meta: dict | None = None,
    ) -> int:
        """把一段文本切片并入库，返回 chunk 数。"""
        chunks = split_text(text, extra_meta={"source": source, **(extra_meta or {})})
        if not chunks:
            return 0
        ids = [_doc_id(source, c.index) for c in chunks]
        texts = [c.text for c in chunks]
        metas = [{"source": source, "chunk_index": c.index, **c.meta} for c in chunks]
        await self.vs.add_texts(ids=ids, texts=texts, metadatas=metas)
        logger.info("入库 source={} chunks={}", source, len(chunks))
        return len(chunks)

    async def ingest_file(self, path: str | Path) -> int:
        p = Path(path)
        text = p.read_text(encoding="utf-8")
        return await self.ingest_text(source=str(p), text=text)
