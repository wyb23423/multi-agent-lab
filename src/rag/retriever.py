"""向量库封装 + 混合检索。

- VectorStore：Chroma 的薄封装，按 namespace 划 collection
- HybridRetriever：向量 + BM25，RRF 融合

Chroma 的 python 客户端本身是同步的，我们用 `asyncio.to_thread` 包成异步调用，
避免阻塞事件循环。
"""
from __future__ import annotations

import asyncio
from typing import Any

import chromadb
from chromadb.config import Settings as ChromaSettings
from rank_bm25 import BM25Okapi

from src.config.settings import get_settings
from src.core.llm import get_embeddings
from src.core.logger import logger


def _get_chroma_client() -> chromadb.ClientAPI:
    s = get_settings()
    s.ensure_dirs()
    return chromadb.PersistentClient(
        path=s.vector_dir,
        settings=ChromaSettings(anonymized_telemetry=False),
    )


class VectorStore:
    """以 namespace 作为 collection name 的向量存储。"""

    def __init__(self, namespace: str) -> None:
        self.namespace = namespace
        client = _get_chroma_client()
        # get_or_create_collection 本身是同步
        self.collection = client.get_or_create_collection(name=namespace)
        self.embeddings = get_embeddings()

    async def _embed(self, texts: list[str]) -> list[list[float]]:
        # langchain-openai 提供 async 接口
        return await self.embeddings.aembed_documents(texts)

    async def _embed_query(self, query: str) -> list[float]:
        return await self.embeddings.aembed_query(query)

    async def add_texts(
        self,
        ids: list[str],
        texts: list[str],
        metadatas: list[dict[str, Any]] | None = None,
    ) -> None:
        if not texts:
            return
        vectors = await self._embed(texts)
        metadatas = metadatas or [{} for _ in texts]
        await asyncio.to_thread(
            self.collection.upsert,
            ids=ids,
            embeddings=vectors,
            documents=texts,
            metadatas=metadatas,
        )
        logger.debug("namespace={} 新增向量 {}", self.namespace, len(texts))

    async def search(
        self,
        query: str,
        top_k: int = 5,
        where: dict[str, Any] | None = None,
    ) -> list[dict[str, Any]]:
        vec = await self._embed_query(query)
        res = await asyncio.to_thread(
            self.collection.query,
            query_embeddings=[vec],
            n_results=top_k,
            where=where,
        )
        items: list[dict[str, Any]] = []
        ids = res.get("ids", [[]])[0]
        docs = res.get("documents", [[]])[0]
        metas = res.get("metadatas", [[]])[0]
        dists = res.get("distances", [[]])[0]
        for i, doc in enumerate(docs):
            items.append({
                "id": ids[i],
                "text": doc,
                "metadata": metas[i] or {},
                "distance": dists[i] if i < len(dists) else None,
            })
        return items


class HybridRetriever:
    """向量 + BM25 混合检索。

    每次检索都临时对命中的候选做 BM25（轻量 RAG 这样够用；
    大规模时应该把 BM25 索引持久化，比如换 Elasticsearch）。
    """

    def __init__(self, namespace: str = "docs") -> None:
        self.vs = VectorStore(namespace=namespace)

    async def retrieve(
        self,
        query: str,
        top_k: int = 5,
        candidate_k: int = 20,
    ) -> list[dict[str, Any]]:
        # 1) 向量召回更多候选
        vec_hits = await self.vs.search(query=query, top_k=candidate_k)
        if not vec_hits:
            return []
        # 2) 在候选里做 BM25
        tokenized = [self._tokenize(h["text"]) for h in vec_hits]
        bm25 = BM25Okapi(tokenized)
        bm_scores = bm25.get_scores(self._tokenize(query))

        # 3) RRF 融合
        vec_rank = {h["id"]: i for i, h in enumerate(vec_hits)}
        bm_order = sorted(
            range(len(vec_hits)), key=lambda i: bm_scores[i], reverse=True
        )
        bm_rank = {vec_hits[idx]["id"]: rank for rank, idx in enumerate(bm_order)}

        k_rrf = 60  # 经验常数

        def rrf(doc_id: str) -> float:
            score = 0.0
            if doc_id in vec_rank:
                score += 1.0 / (k_rrf + vec_rank[doc_id])
            if doc_id in bm_rank:
                score += 1.0 / (k_rrf + bm_rank[doc_id])
            return score

        ranked = sorted(vec_hits, key=lambda h: rrf(h["id"]), reverse=True)
        for h in ranked:
            h["rrf_score"] = rrf(h["id"])
        return ranked[:top_k]

    @staticmethod
    def _tokenize(text: str) -> list[str]:
        # 简化实现：按空白 + 单字中文。中文更精细可接 jieba。
        out: list[str] = []
        for token in text.split():
            if all("\u4e00" <= c <= "\u9fff" for c in token):
                out.extend(list(token))
            else:
                out.append(token.lower())
        # 保险：如果上面没拆出中文（整段粘连），再按字符拆一次
        if not out:
            out = list(text)
        return out
