"""Shared jieba dictionary loading helpers.

RF-domain adaptation (Phase 2a): both the query-side tokenizer
(``QueryProcessor._tokenize``) and the index-side tokenizer
(``SparseEncoder._tokenize``) call ``jieba.lcut`` directly. jieba keeps a
single global dictionary (``jieba.dt``) per process, so loading the RF
custom dictionary once via ``jieba.load_userdict`` makes both sides
tokenize RF terms (e.g. ``n78``, ``EVM``, ``256QAM``, ``误差矢量幅度``,
``邻道选择性``) consistently, which keeps BM25 query/index terms aligned.

This module provides an idempotent ``ensure_rf_userdict_loaded()`` that both
modules call from their ``__init__``.
"""

from __future__ import annotations

import logging
from pathlib import Path

import jieba

from src.core.settings import resolve_path

logger = logging.getLogger(__name__)

DEFAULT_RF_USERDICT_PATH = "data/docs/rf_userdict.txt"

_loaded_paths: set[str] = set()


def ensure_rf_userdict_loaded(path: str | Path | None = None) -> bool:
    """Load the RF jieba custom dictionary into the global jieba tokenizer.

    Idempotent: safe to call from every ``QueryProcessor``/``SparseEncoder``
    instantiation; the dictionary is only loaded once per process per path.

    Args:
        path: Path to the userdict file. Defaults to
            ``data/docs/rf_userdict.txt`` (repo-relative).

    Returns:
        True if the dictionary was (already, or newly) loaded successfully,
        False if the file was not found or loading failed.
    """
    dict_path = resolve_path(path or DEFAULT_RF_USERDICT_PATH)
    key = str(dict_path)

    if key in _loaded_paths:
        return True

    if not dict_path.exists():
        logger.warning("RF jieba userdict not found at %s; skipping.", dict_path)
        return False

    try:
        jieba.load_userdict(key)
        _loaded_paths.add(key)
        logger.info("Loaded RF jieba userdict from %s", dict_path)
        return True
    except Exception as exc:  # pragma: no cover - defensive
        logger.warning("Failed to load RF jieba userdict from %s: %s", dict_path, exc)
        return False
