#!/usr/bin/env python
"""Ablation study: Dense-only vs Sparse-only vs Hybrid(RRF) vs Hybrid+Rerank.

Query-time only (no re-ingestion); the golden set stays valid. Reports Hit
Rate@K and MRR per retrieval strategy, broken down by query type, so we can
quantify the contribution of each component.
"""

from __future__ import annotations

import json
import os
import sys
from pathlib import Path

PROJECT_ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(PROJECT_ROOT))

from src.core.settings import load_settings
from src.core.query_engine.query_processor import QueryProcessor
from src.core.query_engine.hybrid_search import create_hybrid_search
from src.core.query_engine.dense_retriever import create_dense_retriever
from src.core.query_engine.sparse_retriever import create_sparse_retriever
from src.ingestion.storage.bm25_indexer import BM25Indexer
from src.libs.embedding.embedding_factory import EmbeddingFactory
from src.libs.vector_store.vector_store_factory import VectorStoreFactory
from src.core.query_engine.reranker import create_core_reranker

TEST_SET = "tests/fixtures/telecom_golden.json"
COLLECTION = "telecom_rf"
TOP_K = int(os.environ.get("TOP_K", "10"))


def cid(r):
    for attr in ("chunk_id", "id"):
        if hasattr(r, attr):
            return str(getattr(r, attr))
    if isinstance(r, dict):
        return str(r.get("chunk_id") or r.get("id"))
    return str(r)


def score(retrieved_ids, expected):
    expected = set(expected)
    hit = 1.0 if any(c in expected for c in retrieved_ids) else 0.0
    rr = 0.0
    for rank, c in enumerate(retrieved_ids, 1):
        if c in expected:
            rr = 1.0 / rank
            break
    return hit, rr


def summarize(name, rows, types):
    n = len(rows)
    hr = sum(r[0] for r in rows) / n
    mrr = sum(r[1] for r in rows) / n
    line = f"{name:<26} HitRate@{TOP_K}={hr:.3f} ({int(sum(r[0] for r in rows))}/{n})  MRR={mrr:.3f}"
    by = {}
    for (h, m), t in zip(rows, types):
        by.setdefault(t, []).append((h, m))
    parts = []
    for t in ("factual", "judgment", "comparative"):
        if t in by:
            v = by[t]
            parts.append(f"{t[:4]}={sum(x[0] for x in v)/len(v):.2f}/{sum(x[1] for x in v)/len(v):.2f}")
    return line + "   [" + "  ".join(parts) + "]"


def main():
    settings = load_settings()
    with open(TEST_SET, encoding="utf-8") as f:
        cases = json.load(f)["test_cases"]
    queries = [c["query"] for c in cases]
    golds = [c["expected_chunk_ids"] for c in cases]
    types = [c.get("type", "factual") for c in cases]

    vector_store = VectorStoreFactory.create(settings, collection_name=COLLECTION)
    embedding_client = EmbeddingFactory.create(settings)
    dense = create_dense_retriever(settings=settings, embedding_client=embedding_client, vector_store=vector_store)
    bm25 = BM25Indexer(index_dir=f"data/db/bm25/{COLLECTION}")
    sparse = create_sparse_retriever(settings=settings, bm25_indexer=bm25, vector_store=vector_store)
    sparse.default_collection = COLLECTION
    qp = QueryProcessor()
    hybrid = create_hybrid_search(settings=settings, query_processor=qp,
                                  dense_retriever=dense, sparse_retriever=sparse)
    reranker = create_core_reranker(settings)
    print(f"✅ ready | {len(queries)} queries | top_k={TOP_K}\n")

    dense_rows, sparse_rows, hybrid_rows, rerank_rows = [], [], [], []

    for q, gold in zip(queries, golds):
        # Dense-only
        d = dense.retrieve(query=q, top_k=TOP_K)
        dense_rows.append(score([cid(r) for r in d], gold))

        # Sparse-only (needs tokenized keywords)
        kw = qp.process(q).keywords
        s = sparse.retrieve(keywords=kw, top_k=TOP_K, collection=COLLECTION) if kw else []
        sparse_rows.append(score([cid(r) for r in s], gold))

        # Hybrid (RRF fusion)
        h = hybrid.search(query=q, top_k=TOP_K)
        h = h if isinstance(h, list) else h.results
        hybrid_rows.append(score([cid(r) for r in h], gold))

        # Hybrid + Cross-Encoder rerank (retrieve 2x, rerank to top_k)
        h2 = hybrid.search(query=q, top_k=TOP_K * 2)
        h2 = h2 if isinstance(h2, list) else h2.results
        rr = reranker.rerank(query=q, results=h2, top_k=TOP_K).results
        rerank_rows.append(score([cid(r) for r in rr], gold))

    print("=" * 100)
    print("ABLATION  (per-type shown as Hit/MRR)")
    print("=" * 100)
    print(summarize("[1] Dense-only (vector)", dense_rows, types))
    print(summarize("[2] Sparse-only (BM25)", sparse_rows, types))
    print(summarize("[3] Hybrid (RRF fusion)", hybrid_rows, types))
    print(summarize("[4] Hybrid + Cross-Encoder", rerank_rows, types))


if __name__ == "__main__":
    main()
