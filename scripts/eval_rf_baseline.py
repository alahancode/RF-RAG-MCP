#!/usr/bin/env python
"""RF golden-set evaluation (Phase 1d/1e/1f and Phase 3).

For every item in ``data/docs/rf_rag_golden_testset.json`` this script:

  1. Runs the production retrieval path (HybridSearch + Cross-Encoder rerank)
     against the ``telecom_rf`` collection.
  2. Computes retrieval metrics Hit Rate@K and MRR against the ground-truth
     chunk_ids in ``tests/fixtures/rf_golden_mapping.json``.
  3. (optional, default on) Computes Ragas ``context_precision`` /
     ``context_recall`` using the configured Gemini LLM as judge, with the
     golden ``reference_answer`` as the reference (no answer-generation step
     needed for these two retrieval-grounded metrics).

Results are aggregated overall and per category (factual / judgment /
comparative / troubleshooting) and written to
``results/eval_<label>.json`` for later before/after comparison.

Usage:
    python scripts/eval_rf_baseline.py --label baseline
    python scripts/eval_rf_baseline.py --label baseline --no-ragas
    python scripts/eval_rf_baseline.py --label after_adaptation --top-k 5
"""

from __future__ import annotations

import argparse
import asyncio
import json
import sys
import time
from pathlib import Path
from typing import Any, Dict, List, Optional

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

# Phase 3 (RF adaptation 2e): troubleshooting_cases now lives in its own
# collection. Evaluation must federate search across both collections and
# rerank the merged candidate pool.
COLLECTIONS = ["telecom_rf", "telecom_rf_troubleshooting"]
GOLDEN_SET_PATH = PROJECT_ROOT / "data" / "docs" / "rf_rag_golden_testset.json"
MAPPING_PATH = PROJECT_ROOT / "tests" / "fixtures" / "rf_golden_mapping.json"
RESULTS_DIR = PROJECT_ROOT / "results"

CATEGORY_ORDER = ["factual", "judgment", "comparative", "troubleshooting"]


# ---------------------------------------------------------------------------
# Retrieval setup
# ---------------------------------------------------------------------------

def build_search(settings):
    """Build one HybridSearch per collection plus a single shared reranker."""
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


def retrieve(hybrids, reranker, query: str, fusion_top_k: int, final_top_k: int):
    results = []
    for collection, hybrid in hybrids.items():
        results.extend(hybrid.search(query, top_k=fusion_top_k))
    if reranker is not None and reranker.is_enabled:
        rr = reranker.rerank(query, results, top_k=final_top_k)
        results = rr.results
    else:
        results = results[:final_top_k]
    return results


# ---------------------------------------------------------------------------
# Retrieval metrics
# ---------------------------------------------------------------------------

def hit_rate_and_mrr(retrieved_ids: List[str], expected_ids: List[str]):
    expected = set(expected_ids)
    hit = 1.0 if any(c in expected for c in retrieved_ids) else 0.0
    rr = 0.0
    for rank, c in enumerate(retrieved_ids, 1):
        if c in expected:
            rr = 1.0 / rank
            break
    return hit, rr


def context_recall_chunks(retrieved_ids: List[str], expected_ids: List[str]):
    """Fraction of expected chunk_ids that were retrieved (chunk-level recall)."""
    if not expected_ids:
        return None
    expected = set(expected_ids)
    found = expected & set(retrieved_ids)
    return len(found) / len(expected)


# ---------------------------------------------------------------------------
# Ragas (context_precision / context_recall, LLM-as-judge)
# ---------------------------------------------------------------------------

QWEN_DASHSCOPE_BASE_URL = "https://dashscope.aliyuncs.com/compatible-mode/v1"
QWEN_JUDGE_MODEL = "qwen-plus"


def build_ragas_llm(settings):
    """Build the Ragas judge LLM.

    NOTE: settings.llm (Gemini) currently returns HTTP 429 (quota=0 on the
    configured project) and 400/404 for other Gemini model variants, so it
    cannot be used as the Ragas judge. Per user decision, we reuse the
    existing Qwen credentials (settings.embedding.api_key, DashScope) with
    the qwen-plus chat model via its OpenAI-compatible endpoint instead.
    """
    from langchain_openai import ChatOpenAI
    from ragas.llms import LangchainLLMWrapper

    llm = ChatOpenAI(
        model=QWEN_JUDGE_MODEL,
        api_key=settings.embedding.api_key,
        base_url=QWEN_DASHSCOPE_BASE_URL,
        temperature=0.0,
    )
    return LangchainLLMWrapper(llm)


async def ragas_score_one(cp, cr, sample, sem: asyncio.Semaphore):
    from ragas.dataset_schema import SingleTurnSample

    s = SingleTurnSample(
        user_input=sample["question"],
        retrieved_contexts=sample["contexts"],
        reference=sample["reference"],
    )
    async with sem:
        try:
            precision = await cp.single_turn_ascore(s)
        except Exception as exc:  # pragma: no cover
            print(f"  [ragas] context_precision failed for {sample['id']}: {exc}")
            precision = None
        try:
            recall = await cr.single_turn_ascore(s)
        except Exception as exc:  # pragma: no cover
            print(f"  [ragas] context_recall failed for {sample['id']}: {exc}")
            recall = None
    return sample["id"], precision, recall


async def run_ragas(settings, samples: List[Dict[str, Any]], concurrency: int = 5):
    from ragas.metrics import LLMContextPrecisionWithReference, LLMContextRecall

    llm = build_ragas_llm(settings)
    cp = LLMContextPrecisionWithReference(llm=llm)
    cr = LLMContextRecall(llm=llm)

    sem = asyncio.Semaphore(concurrency)
    tasks = [ragas_score_one(cp, cr, s, sem) for s in samples]
    out = {}
    for fut in asyncio.as_completed(tasks):
        item_id, precision, recall = await fut
        out[item_id] = {"context_precision": precision, "context_recall": recall}
        print(f"  [ragas] {item_id}: context_precision={precision} context_recall={recall}")
    return out


# ---------------------------------------------------------------------------
# Main
# ---------------------------------------------------------------------------

def load_json(path: Path) -> Dict[str, Any]:
    with path.open("r", encoding="utf-8") as f:
        return json.load(f)


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument("--label", required=True, help="Run label, e.g. baseline / after_adaptation")
    parser.add_argument("--fusion-top-k", type=int, default=None, help="Override retrieval.fusion_top_k")
    parser.add_argument("--top-k", type=int, default=None, help="Override rerank.top_k (final retrieved count)")
    parser.add_argument("--no-ragas", action="store_true", help="Skip Ragas context_precision/context_recall")
    parser.add_argument("--ragas-concurrency", type=int, default=4)
    args = parser.parse_args()

    settings = load_settings()
    fusion_top_k = args.fusion_top_k or settings.retrieval.fusion_top_k
    final_top_k = args.top_k or settings.rerank.top_k

    golden = load_json(GOLDEN_SET_PATH)
    mapping = load_json(MAPPING_PATH)
    items_map = mapping["items"]

    print(f"Building hybrid search + reranker (collections={COLLECTIONS}) ...")
    hybrids, reranker = build_search(settings)
    print(f"Reranker enabled: {reranker.is_enabled if reranker else False} ({reranker.reranker_type if reranker else 'n/a'})")
    print(f"fusion_top_k={fusion_top_k}  final_top_k={final_top_k}")

    per_item = []
    ragas_samples = []

    t0 = time.monotonic()
    for idx, item in enumerate(golden["items"], 1):
        item_id = item["id"]
        question = item["question"]
        category = item["type"]
        expected_ids = items_map.get(item_id, [])

        results = retrieve(hybrids, reranker, question, fusion_top_k, final_top_k)
        retrieved_ids = [r.chunk_id for r in results]
        contexts = [r.text for r in results]

        hit, rr = hit_rate_and_mrr(retrieved_ids, expected_ids)
        chunk_recall = context_recall_chunks(retrieved_ids, expected_ids)

        rec = {
            "id": item_id,
            "type": category,
            "question": question,
            "expected_chunk_ids": expected_ids,
            "retrieved_chunk_ids": retrieved_ids,
            "hit": hit,
            "mrr": rr,
            "chunk_recall": chunk_recall,
        }
        per_item.append(rec)

        flag = "" if hit else "  <-- MISS"
        print(f"[{idx:>2}/{len(golden['items'])}] {item_id} ({category[:4]}) hit={hit:.0f} mrr={rr:.3f} chunk_recall={chunk_recall}{flag}")

        if not args.no_ragas:
            ragas_samples.append({
                "id": item_id,
                "question": question,
                "contexts": contexts if contexts else [""],
                "reference": item["reference_answer"],
            })

    retrieval_elapsed = time.monotonic() - t0
    print(f"\nRetrieval phase done in {retrieval_elapsed:.1f}s")

    # ---- Ragas ----
    if not args.no_ragas:
        print(f"\nRunning Ragas context_precision/context_recall on {len(ragas_samples)} items "
              f"(concurrency={args.ragas_concurrency}) ...")
        t1 = time.monotonic()
        ragas_results = asyncio.run(run_ragas(settings, ragas_samples, args.ragas_concurrency))
        print(f"Ragas phase done in {time.monotonic() - t1:.1f}s")
        for rec in per_item:
            r = ragas_results.get(rec["id"], {})
            rec["ragas_context_precision"] = r.get("context_precision")
            rec["ragas_context_recall"] = r.get("context_recall")

    # ---- Aggregation ----
    def agg(records):
        n = len(records)
        if n == 0:
            return {}
        out = {
            "n": n,
            "hit_rate": sum(r["hit"] for r in records) / n,
            "mrr": sum(r["mrr"] for r in records) / n,
        }
        chunk_recalls = [r["chunk_recall"] for r in records if r["chunk_recall"] is not None]
        if chunk_recalls:
            out["chunk_recall"] = sum(chunk_recalls) / len(chunk_recalls)
        if not args.no_ragas:
            cps = [r["ragas_context_precision"] for r in records if r.get("ragas_context_precision") is not None]
            crs = [r["ragas_context_recall"] for r in records if r.get("ragas_context_recall") is not None]
            if cps:
                out["context_precision"] = sum(cps) / len(cps)
            if crs:
                out["context_recall"] = sum(crs) / len(crs)
        return out

    overall = agg(per_item)
    by_category = {}
    for cat in CATEGORY_ORDER:
        recs = [r for r in per_item if r["type"] == cat]
        by_category[cat] = agg(recs)

    print("\n===== SUMMARY =====")
    print(f"Overall (n={overall['n']}): " + "  ".join(f"{k}={v:.4f}" for k, v in overall.items() if k != "n"))
    for cat in CATEGORY_ORDER:
        a = by_category[cat]
        if not a:
            continue
        print(f"  [{cat:<15}] (n={a['n']}): " + "  ".join(f"{k}={v:.4f}" for k, v in a.items() if k != "n"))

    # ---- Save ----
    RESULTS_DIR.mkdir(exist_ok=True)
    out_path = RESULTS_DIR / f"eval_{args.label}.json"
    with out_path.open("w", encoding="utf-8") as f:
        json.dump({
            "label": args.label,
            "collections": COLLECTIONS,
            "fusion_top_k": fusion_top_k,
            "final_top_k": final_top_k,
            "ragas_enabled": not args.no_ragas,
            "overall": overall,
            "by_category": by_category,
            "items": per_item,
        }, f, ensure_ascii=False, indent=2)
    print(f"\nSaved results to {out_path}")


if __name__ == "__main__":
    main()
