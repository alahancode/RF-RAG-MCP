#!/usr/bin/env python
"""Phase 5c/5d — RF Desense Family disambiguation eval (18 items).

For every item in ``data/docs/rf_golden_desense_family.json`` this script:

  1. Runs the production retrieval path (HybridSearch federated across
     telecom_rf + telecom_rf_troubleshooting + Cross-Encoder rerank).
  2. Computes rank-1 accuracy and MRR against the ground-truth chunk_ids in
     ``tests/fixtures/rf_golden_mapping.json`` (_label_to_chunks).
  3. Reports per-root-cause (DESENSE-A..F) consistency: do all 3 paraphrases
     of a root cause hit the same expected case?
  4. (optional, --ablation) Also runs BM25-only and Dense-only retrieval
     (federated, no rerank) and reports rank-1 accuracy for each mode.

Results saved to results/eval_desense_family.json.
"""

from __future__ import annotations

import argparse
import json
import sys
import time
from pathlib import Path
from typing import Any, Dict, List

PROJECT_ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(PROJECT_ROOT))

from src.core.settings import load_settings
from src.core.query_engine.query_processor import QueryProcessor
from src.core.query_engine.hybrid_search import create_hybrid_search
from src.core.query_engine.dense_retriever import create_dense_retriever
from src.core.query_engine.sparse_retriever import create_sparse_retriever
from src.core.query_engine.reranker import create_core_reranker
from src.ingestion.storage.bm25_indexer import BM25Indexer
from src.libs.embedding.embedding_factory import EmbeddingFactory
from src.libs.vector_store.vector_store_factory import VectorStoreFactory

COLLECTIONS = ["telecom_rf", "telecom_rf_troubleshooting"]
GOLDEN_SET_PATH = PROJECT_ROOT / "data" / "docs" / "rf_golden_desense_family.json"
MAPPING_PATH = PROJECT_ROOT / "tests" / "fixtures" / "rf_golden_mapping.json"
RESULTS_DIR = PROJECT_ROOT / "results"

ROOT_CAUSES = ["DESENSE-A", "DESENSE-B", "DESENSE-C", "DESENSE-D", "DESENSE-E", "DESENSE-F"]


def build_components(settings):
    embedding_client = EmbeddingFactory.create(settings)
    qp = QueryProcessor()
    hybrids = {}
    for collection in COLLECTIONS:
        vector_store = VectorStoreFactory.create(settings, collection_name=collection)
        dense = create_dense_retriever(
            settings=settings, embedding_client=embedding_client, vector_store=vector_store
        )
        bm25 = BM25Indexer(index_dir=f"data/db/bm25/{collection}")
        sparse = create_sparse_retriever(
            settings=settings, bm25_indexer=bm25, vector_store=vector_store
        )
        sparse.default_collection = collection
        hybrid = create_hybrid_search(
            settings=settings,
            query_processor=qp,
            dense_retriever=dense,
            sparse_retriever=sparse,
        )
        hybrids[collection] = hybrid
    reranker = create_core_reranker(settings)
    return hybrids, reranker


def retrieve_hybrid_rerank(hybrids, reranker, query, fusion_top_k, final_top_k):
    results = []
    for collection, hybrid in hybrids.items():
        results.extend(hybrid.search(query, top_k=fusion_top_k))
    if reranker is not None and reranker.is_enabled:
        rr = reranker.rerank(query, results, top_k=final_top_k)
        results = rr.results
    else:
        results = results[:final_top_k]
    return results


def retrieve_dense_only(hybrids, query, fusion_top_k, final_top_k):
    results = []
    for collection, hybrid in hybrids.items():
        results.extend(hybrid.dense_retriever.retrieve(query, top_k=fusion_top_k))
    results.sort(key=lambda r: r.score, reverse=True)
    return results[:final_top_k]


def retrieve_sparse_only(hybrids, query, fusion_top_k, final_top_k):
    results = []
    for collection, hybrid in hybrids.items():
        processed = hybrid._process_query(query)
        results.extend(
            hybrid.sparse_retriever.retrieve(processed.keywords, top_k=fusion_top_k, collection=collection)
        )
    results.sort(key=lambda r: r.score, reverse=True)
    return results[:final_top_k]


def rank1_and_mrr(retrieved_ids: List[str], expected_ids: List[str]):
    expected = set(expected_ids)
    rank1 = 1.0 if retrieved_ids and retrieved_ids[0] in expected else 0.0
    rr = 0.0
    for rank, c in enumerate(retrieved_ids, 1):
        if c in expected:
            rr = 1.0 / rank
            break
    return rank1, rr


def load_json(path: Path) -> Dict[str, Any]:
    with path.open("r", encoding="utf-8") as f:
        return json.load(f)


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument("--fusion-top-k", type=int, default=None)
    parser.add_argument("--top-k", type=int, default=None)
    parser.add_argument("--ablation", action="store_true", help="Also run BM25-only / Dense-only ablation")
    args = parser.parse_args()

    settings = load_settings()
    fusion_top_k = args.fusion_top_k or settings.retrieval.fusion_top_k
    final_top_k = args.top_k or settings.rerank.top_k

    golden = load_json(GOLDEN_SET_PATH)
    mapping = load_json(MAPPING_PATH)
    label_to_chunks = mapping["_label_to_chunks"]

    print(f"Building hybrid search + reranker (collections={COLLECTIONS}) ...")
    hybrids, reranker = build_components(settings)
    print(f"Reranker enabled: {reranker.is_enabled if reranker else False} ({reranker.reranker_type if reranker else 'n/a'})")
    print(f"fusion_top_k={fusion_top_k}  final_top_k={final_top_k}  ablation={args.ablation}")

    per_item = []
    t0 = time.monotonic()
    for idx, item in enumerate(golden["items"], 1):
        item_id = item["id"]
        question = item["question"]
        expected_label = item["expected_docs"][0]
        expected_ids = label_to_chunks.get(expected_label, [])

        results = retrieve_hybrid_rerank(hybrids, reranker, question, fusion_top_k, final_top_k)
        retrieved_ids = [r.chunk_id for r in results]
        rank1, rr = rank1_and_mrr(retrieved_ids, expected_ids)

        rec = {
            "id": item_id,
            "question": question,
            "expected_label": expected_label,
            "expected_chunk_ids": expected_ids,
            "hybrid_retrieved_chunk_ids": retrieved_ids,
            "hybrid_rank1": rank1,
            "hybrid_mrr": rr,
        }

        if args.ablation:
            d_results = retrieve_dense_only(hybrids, question, fusion_top_k, final_top_k)
            d_ids = [r.chunk_id for r in d_results]
            d_rank1, d_mrr = rank1_and_mrr(d_ids, expected_ids)
            rec["dense_retrieved_chunk_ids"] = d_ids
            rec["dense_rank1"] = d_rank1
            rec["dense_mrr"] = d_mrr

            s_results = retrieve_sparse_only(hybrids, question, fusion_top_k, final_top_k)
            s_ids = [r.chunk_id for r in s_results]
            s_rank1, s_mrr = rank1_and_mrr(s_ids, expected_ids)
            rec["bm25_retrieved_chunk_ids"] = s_ids
            rec["bm25_rank1"] = s_rank1
            rec["bm25_mrr"] = s_mrr

        per_item.append(rec)

        flag = "" if rank1 else "  <-- MISS"
        extra = ""
        if args.ablation:
            extra = f" | dense_rank1={d_rank1:.0f} bm25_rank1={s_rank1:.0f}"
        print(f"[{idx:>2}/{len(golden['items'])}] {item_id} ({expected_label}) hybrid_rank1={rank1:.0f} mrr={rr:.3f}{extra}{flag}")

    elapsed = time.monotonic() - t0
    print(f"\nRetrieval phase done in {elapsed:.1f}s")

    # ---- Aggregation ----
    n = len(per_item)
    overall = {
        "n": n,
        "rank1_accuracy": sum(r["hybrid_rank1"] for r in per_item) / n,
        "mrr": sum(r["hybrid_mrr"] for r in per_item) / n,
    }
    if args.ablation:
        overall["dense_rank1_accuracy"] = sum(r["dense_rank1"] for r in per_item) / n
        overall["dense_mrr"] = sum(r["dense_mrr"] for r in per_item) / n
        overall["bm25_rank1_accuracy"] = sum(r["bm25_rank1"] for r in per_item) / n
        overall["bm25_mrr"] = sum(r["bm25_mrr"] for r in per_item) / n

    # Per-root-cause consistency: do all 3 paraphrases hit expected_label's chunk(s) at rank1?
    by_root_cause = {}
    for rc in ROOT_CAUSES:
        recs = [r for r in per_item if r["expected_label"] == rc]
        if not recs:
            continue
        rank1_flags = [r["hybrid_rank1"] for r in recs]
        # consistency: do all 3 land on the SAME top-1 chunk (regardless of correctness)?
        top1_chunks = [r["hybrid_retrieved_chunk_ids"][0] if r["hybrid_retrieved_chunk_ids"] else None for r in recs]
        same_top1 = len(set(top1_chunks)) == 1
        by_root_cause[rc] = {
            "n": len(recs),
            "rank1_accuracy": sum(rank1_flags) / len(recs),
            "all_correct": all(rank1_flags),
            "all_same_top1_chunk": same_top1,
            "top1_chunks": top1_chunks,
            "item_ids": [r["id"] for r in recs],
        }

    print("\n===== SUMMARY =====")
    print(f"Overall (n={overall['n']}): " + "  ".join(f"{k}={v:.4f}" for k, v in overall.items() if k != "n"))
    print("\nPer-root-cause consistency:")
    for rc, a in by_root_cause.items():
        print(f"  {rc}: rank1_accuracy={a['rank1_accuracy']:.3f}  all_correct={a['all_correct']}  all_same_top1_chunk={a['all_same_top1_chunk']}  ids={a['item_ids']}")

    # ---- Save ----
    RESULTS_DIR.mkdir(exist_ok=True)
    out_path = RESULTS_DIR / "eval_desense_family.json"
    with out_path.open("w", encoding="utf-8") as f:
        json.dump({
            "collections": COLLECTIONS,
            "fusion_top_k": fusion_top_k,
            "final_top_k": final_top_k,
            "ablation": args.ablation,
            "overall": overall,
            "by_root_cause": by_root_cause,
            "items": per_item,
        }, f, ensure_ascii=False, indent=2)
    print(f"\nSaved results to {out_path}")


if __name__ == "__main__":
    main()
