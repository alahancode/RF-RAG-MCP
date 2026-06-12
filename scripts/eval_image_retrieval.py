#!/usr/bin/env python
"""Phase 5g — RF image retrieval ("搜文字出图") eval (5 items).

The current pipeline does not maintain a separate image index/vector store.
Images are extracted at ingestion time (PyMuPDF), captioned by the configured
Vision LLM (Qwen-VL via DashScope), and the captions are embedded inline in
the parent chunk's text as `[IMAGE: <id>]\n(Description: <caption>)`. So
"search text -> get image" is evaluated in two stages, mirroring how a
downstream consumer would actually have to do it today:

  Stage 1 (chunk retrieval): does the production federated
  HybridSearch + Cross-Encoder rerank path surface the chunk that holds the
  images (`20fd24cc_0008_f87a11b4` in `telecom_rf`, the only chunk in the
  corpus with `image_refs`) in its top-k results for each of the 5 queries?

  Stage 2 (image ranking within the chunk): given that chunk's 13
  (image_id, caption) pairs, embed each caption and the query with the same
  embedding model, rank images by cosine similarity to the query, and check
  whether the rank-1 image matches the expected logical label
  (per the mapping printed for user confirmation).

Metric: "image rank-1" = is the Stage-2 rank-1 image the expected one?
(Reported both unconditionally and conditioned on Stage-1 success, since a
real pipeline could not reach Stage 2 if Stage 1 fails.)

Results saved to results/eval_image_retrieval.json.
"""

from __future__ import annotations

import json
import sys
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
GOLDEN_SET_PATH = PROJECT_ROOT / "data" / "docs" / "rf_golden_image_retrieval.json"
RESULTS_DIR = PROJECT_ROOT / "results"

IMAGE_CHUNK_ID = "20fd24cc_0008_f87a11b4"
IMAGE_CHUNK_COLLECTION = "telecom_rf"

# Phase 5f label mapping (printed for user confirmation).
# Only 5 of the 13 extracted images correspond to one of the 5 logical
# labels in the golden set; the rest are either unrelated diagrams (the
# sensitivity test setup flowchart) or generic pass/fail UI icons (red X /
# green check / yellow warning) that decorate a results table in the PDF.
LABEL_TO_IMAGE = {
    "IMG-NEARFIELD-HEATMAP": "f7ed4661_3_1",  # AMBIGUOUS - see report
    "IMG-INDUCTOR-CT": "f7ed4661_6_1",
    "IMG-FIELD-DIAGRAM": "f7ed4661_8_4",
    "IMG-PCB-LAYOUT": "f7ed4661_4_1",
    "IMG-SCHEMATIC": "f7ed4661_3_2",
}
IMAGE_TO_LABEL = {v: k for k, v in LABEL_TO_IMAGE.items()}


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
    return embedding_client, hybrids, reranker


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


def cosine(a: List[float], b: List[float]) -> float:
    dot = sum(x * y for x, y in zip(a, b))
    na = sum(x * x for x in a) ** 0.5
    nb = sum(y * y for y in b) ** 0.5
    if na == 0 or nb == 0:
        return 0.0
    return dot / (na * nb)


def load_json(path: Path) -> Dict[str, Any]:
    with path.open("r", encoding="utf-8") as f:
        return json.load(f)


def main():
    settings = load_settings()
    fusion_top_k = settings.retrieval.fusion_top_k
    final_top_k = settings.rerank.top_k

    golden = load_json(GOLDEN_SET_PATH)

    print(f"Building hybrid search + reranker (collections={COLLECTIONS}) ...")
    embedding_client, hybrids, reranker = build_components(settings)
    print(f"Reranker enabled: {reranker.is_enabled if reranker else False} ({reranker.reranker_type if reranker else 'n/a'})")
    print(f"fusion_top_k={fusion_top_k}  final_top_k={final_top_k}")

    # ---- Load the 13 (image_id, caption) pairs from the image-bearing chunk ----
    vs = VectorStoreFactory.create(settings, collection_name=IMAGE_CHUNK_COLLECTION)
    res = vs.collection.get(ids=[IMAGE_CHUNK_ID], include=["metadatas"])
    md = res["metadatas"][0]
    raw_captions = md.get("image_captions")
    if isinstance(raw_captions, str):
        import ast
        caption_list = ast.literal_eval("[" + raw_captions + "]")
    else:
        caption_list = raw_captions
    image_ids = [c["id"] for c in caption_list]
    captions = [c["caption"] for c in caption_list]

    print(f"\nLoaded {len(image_ids)} image captions from chunk {IMAGE_CHUNK_ID}")

    # Print the label mapping for confirmation
    print("\n===== Phase 5f label mapping (for confirmation) =====")
    for label, img_id in LABEL_TO_IMAGE.items():
        idx = image_ids.index(img_id)
        cap_preview = captions[idx][:60].replace("\n", " ")
        print(f"  {label:<22} -> {img_id}  | caption preview: {cap_preview}...")
    unmapped = [i for i in image_ids if i not in IMAGE_TO_LABEL]
    print(f"  (unmapped images, no logical label: {unmapped})")

    # Embed all 13 captions once (Qwen embedding API: max 10 texts per call)
    print("\nEmbedding 13 captions ...")
    caption_embeddings: List[List[float]] = []
    for i in range(0, len(captions), 10):
        caption_embeddings.extend(embedding_client.embed(captions[i:i + 10]))

    per_item = []
    for idx, item in enumerate(golden["items"], 1):
        item_id = item["id"]
        question = item["question"]
        expected_label = item["expected_image"]

        # Stage 1: chunk-level retrieval
        results = retrieve_hybrid_rerank(hybrids, reranker, question, fusion_top_k, final_top_k)
        retrieved_ids = [r.chunk_id for r in results]
        chunk_hit = IMAGE_CHUNK_ID in retrieved_ids
        chunk_rank = (retrieved_ids.index(IMAGE_CHUNK_ID) + 1) if chunk_hit else None

        # Stage 2: image ranking within the chunk via caption similarity
        q_emb = embedding_client.embed([question])[0]
        sims = [cosine(q_emb, ce) for ce in caption_embeddings]
        ranked = sorted(zip(image_ids, sims), key=lambda x: x[1], reverse=True)
        top1_image, top1_sim = ranked[0]
        top1_label = IMAGE_TO_LABEL.get(top1_image)
        image_rank1 = 1.0 if top1_label == expected_label else 0.0

        rec = {
            "id": item_id,
            "question": question,
            "expected_label": expected_label,
            "expected_image": LABEL_TO_IMAGE.get(expected_label),
            "stage1_chunk_hit": chunk_hit,
            "stage1_chunk_rank": chunk_rank,
            "stage2_ranked_images": [
                {"image_id": iid, "label": IMAGE_TO_LABEL.get(iid), "similarity": round(sim, 4)}
                for iid, sim in ranked[:5]
            ],
            "stage2_top1_image": top1_image,
            "stage2_top1_label": top1_label,
            "image_rank1": image_rank1,
        }
        per_item.append(rec)

        flag = "" if image_rank1 else "  <-- MISS"
        print(
            f"\n[{idx}/5] {item_id} ({expected_label}) "
            f"stage1_chunk_hit={chunk_hit} (rank={chunk_rank}) "
            f"stage2_top1={top1_image}({top1_label}) sim={top1_sim:.4f} "
            f"image_rank1={image_rank1:.0f}{flag}"
        )

    # ---- Aggregation ----
    n = len(per_item)
    overall = {
        "n": n,
        "image_rank1_accuracy": sum(r["image_rank1"] for r in per_item) / n,
        "stage1_chunk_hit_rate": sum(1 for r in per_item if r["stage1_chunk_hit"]) / n,
    }

    print("\n===== SUMMARY =====")
    print(f"Overall (n={overall['n']}): image_rank1_accuracy={overall['image_rank1_accuracy']:.4f}  stage1_chunk_hit_rate={overall['stage1_chunk_hit_rate']:.4f}")

    # ---- Save ----
    RESULTS_DIR.mkdir(exist_ok=True)
    out_path = RESULTS_DIR / "eval_image_retrieval.json"
    with out_path.open("w", encoding="utf-8") as f:
        json.dump({
            "collections": COLLECTIONS,
            "fusion_top_k": fusion_top_k,
            "final_top_k": final_top_k,
            "image_chunk_id": IMAGE_CHUNK_ID,
            "label_to_image": LABEL_TO_IMAGE,
            "overall": overall,
            "items": per_item,
        }, f, ensure_ascii=False, indent=2)
    print(f"\nSaved results to {out_path}")


if __name__ == "__main__":
    main()
