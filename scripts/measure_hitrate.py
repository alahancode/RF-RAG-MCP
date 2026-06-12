#!/usr/bin/env python
"""One-off: measure real Hit Rate@K and MRR on the telecom golden set.

Bypasses settings.evaluation.enabled (which is false) by constructing a
CustomEvaluator directly with metrics=[hit_rate, mrr]. Optionally applies the
configured Cross-Encoder reranker so we report both pre- and post-rerank scores.
"""

from __future__ import annotations

import sys
from pathlib import Path

PROJECT_ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(PROJECT_ROOT))

from src.core.settings import load_settings
from src.libs.evaluator.custom_evaluator import CustomEvaluator
from src.observability.evaluation.eval_runner import EvalRunner
from src.core.query_engine.query_processor import QueryProcessor
from src.core.query_engine.hybrid_search import create_hybrid_search
from src.core.query_engine.dense_retriever import create_dense_retriever
from src.core.query_engine.sparse_retriever import create_sparse_retriever
from src.ingestion.storage.bm25_indexer import BM25Indexer
from src.libs.embedding.embedding_factory import EmbeddingFactory
from src.libs.vector_store.vector_store_factory import VectorStoreFactory

import os
TEST_SET = "tests/fixtures/telecom_golden.json"
COLLECTION = "telecom_rf"
TOP_K = int(os.environ.get("TOP_K", "10"))


def build_search(settings):
    vector_store = VectorStoreFactory.create(settings, collection_name=COLLECTION)
    embedding_client = EmbeddingFactory.create(settings)
    dense = create_dense_retriever(
        settings=settings, embedding_client=embedding_client, vector_store=vector_store
    )
    bm25 = BM25Indexer(index_dir=f"data/db/bm25/{COLLECTION}")
    sparse = create_sparse_retriever(
        settings=settings, bm25_indexer=bm25, vector_store=vector_store
    )
    sparse.default_collection = COLLECTION
    return create_hybrid_search(
        settings=settings,
        query_processor=QueryProcessor(),
        dense_retriever=dense,
        sparse_retriever=sparse,
    )


def try_build_reranker(settings):
    try:
        from src.core.query_engine.reranker import create_core_reranker
        rr = create_core_reranker(settings)
        return rr
    except Exception as exc:  # pragma: no cover
        print(f"(reranker unavailable: {exc})")
        return None


def run(label, settings, hybrid, reranker, gold, types):
    # Evaluator only used for retrieval orchestration; metrics computed below
    evaluator = CustomEvaluator(settings=settings, metrics=["hit_rate", "mrr"])
    runner = EvalRunner(
        settings=settings, hybrid_search=hybrid, evaluator=evaluator, reranker=reranker
    )
    report = runner.run(test_set_path=TEST_SET, top_k=TOP_K, collection=COLLECTION)

    hits, rrs = [], []
    by_type = {}
    print(f"\n===== {label} =====")
    for i, qr in enumerate(report.query_results, 1):
        expected = set(gold[i - 1])
        retrieved = qr.retrieved_chunk_ids
        hit = 1.0 if any(c in expected for c in retrieved) else 0.0
        rr = 0.0
        for rank, c in enumerate(retrieved, 1):
            if c in expected:
                rr = 1.0 / rank
                break
        hits.append(hit)
        rrs.append(rr)
        by_type.setdefault(types[i - 1], []).append((hit, rr))
        flag = "" if hit else "  <-- MISS"
        print(f"  [{i:>2}] ({types[i-1][:4]}) hit={hit:.0f} mrr={rr:.3f}  {qr.query[:30]}{flag}")
    n = len(hits)
    print(f"  ----")
    print(f"  Hit Rate@{TOP_K}: {sum(hits)/n:.4f}  ({int(sum(hits))}/{n})")
    print(f"  MRR        : {sum(rrs)/n:.4f}")
    for t, vals in sorted(by_type.items()):
        h = sum(v[0] for v in vals) / len(vals)
        m = sum(v[1] for v in vals) / len(vals)
        print(f"    [{t:<8}] n={len(vals):>2}  HitRate={h:.3f}  MRR={m:.3f}")
    return report


def load_gold():
    import json
    with open(TEST_SET, encoding="utf-8") as f:
        data = json.load(f)
    return [tc["expected_chunk_ids"] for tc in data["test_cases"]], \
           [tc.get("type", "factual") for tc in data["test_cases"]]


def main():
    settings = load_settings()
    gold, types = load_gold()
    hybrid = build_search(settings)
    print("✅ HybridSearch ready")

    # Pre-rerank (hybrid fusion only)
    run(f"Hybrid only (no rerank) @{TOP_K}", settings, hybrid, None, gold, types)

    # Post-rerank
    reranker = try_build_reranker(settings)
    if reranker is not None:
        run(f"Hybrid + Cross-Encoder rerank @{TOP_K}", settings, hybrid, reranker, gold, types)


if __name__ == "__main__":
    main()
