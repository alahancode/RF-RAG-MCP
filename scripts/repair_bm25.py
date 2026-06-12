#!/usr/bin/env python
"""One-off repair: rebuild a corrupted BM25 index from current ChromaDB contents.

Background: a concurrent ingestion run corrupted
data/db/bm25/<collection>/<collection>_bm25.json (interleaved writes).
ChromaDB itself is unaffected (each upsert is atomic). This script
re-tokenizes every chunk currently stored in the collection and rebuilds
the BM25 index from scratch so it's consistent with ChromaDB again.

Usage:
    python scripts/repair_bm25.py --collection telecom_rf
"""

from __future__ import annotations

import argparse
import sys
from pathlib import Path

PROJECT_ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(PROJECT_ROOT))

from src.core.settings import load_settings, resolve_path
from src.core.types import Chunk
from src.ingestion.embedding.sparse_encoder import SparseEncoder
from src.ingestion.storage.bm25_indexer import BM25Indexer
from src.libs.vector_store.vector_store_factory import VectorStoreFactory


def main() -> int:
    parser = argparse.ArgumentParser()
    parser.add_argument("--collection", "-c", default="telecom_rf")
    args = parser.parse_args()

    settings = load_settings()
    vector_store = VectorStoreFactory.create(settings, collection_name=args.collection)

    # Pull everything from the underlying chroma collection
    col = vector_store._collection if hasattr(vector_store, "_collection") else vector_store.collection
    total = col.count()
    print(f"Collection '{args.collection}' has {total} vectors in ChromaDB")

    got = col.get(limit=total, include=["documents", "metadatas"])
    chunks = []
    for cid, doc, meta in zip(got["ids"], got["documents"], got["metadatas"]):
        chunks.append(Chunk(id=cid, text=doc or "", metadata=meta or {}))

    print(f"Re-tokenizing {len(chunks)} chunks with SparseEncoder...")
    encoder = SparseEncoder()
    term_stats = encoder.encode(chunks)

    bm25_dir = resolve_path(f"data/db/bm25/{args.collection}")
    indexer = BM25Indexer(index_dir=str(bm25_dir))

    # Remove corrupted/stale files first
    for f in bm25_dir.glob("*"):
        print(f"  removing stale file: {f}")
        f.unlink()

    print(f"Rebuilding BM25 index at {bm25_dir} ...")
    indexer.build(term_stats, collection=args.collection)
    print("Done. Index rebuilt from current ChromaDB contents.")
    return 0


if __name__ == "__main__":
    sys.exit(main())
