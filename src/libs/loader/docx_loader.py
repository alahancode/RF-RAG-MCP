"""DOCX Loader implementation using MarkItDown.

This module implements DOCX parsing, converting Word documents to standardized
Markdown format. Uses markitdown's built-in DocxConverter internally.

Features:
- Text extraction and Markdown conversion via MarkItDown
- Title extraction from first heading or paragraph
- Graceful degradation if parsing fails
"""

from __future__ import annotations

import hashlib
import logging
from pathlib import Path
from typing import Any, Dict, Optional

try:
    from markitdown import MarkItDown
    MARKITDOWN_AVAILABLE = True
except ImportError:
    MARKITDOWN_AVAILABLE = False

from src.core.types import Document
from src.libs.loader.base_loader import BaseLoader

logger = logging.getLogger(__name__)


class DocxLoader(BaseLoader):
    """DOCX Loader using MarkItDown for text extraction and Markdown conversion.

    This loader:
    1. Converts .docx files to Markdown text via MarkItDown's DocxConverter
    2. Extracts document title from the first heading if available
    3. Records source metadata (path, hash, doc_type)

    Note:
        Image extraction from DOCX is not currently supported.
        Only the text/table content is extracted.
    """

    def __init__(self):
        """Initialize DOCX Loader."""
        if not MARKITDOWN_AVAILABLE:
            raise ImportError(
                "MarkItDown is required for DocxLoader. "
                "Install with: pip install markitdown"
            )
        self._markitdown = MarkItDown()

    def load(self, file_path: str | Path) -> Document:
        """Load and parse a DOCX file.

        Args:
            file_path: Path to the .docx file.

        Returns:
            Document with Markdown text and metadata.

        Raises:
            FileNotFoundError: If the file doesn't exist.
            ValueError: If the file is not a .docx file.
            RuntimeError: If parsing fails critically.
        """
        path = self._validate_file(file_path)
        if path.suffix.lower() != '.docx':
            raise ValueError(f"File is not a DOCX: {path}")

        # Compute document hash for unique ID
        doc_hash = self._compute_file_hash(path)
        doc_id = f"doc_{doc_hash[:16]}"

        # Parse DOCX with MarkItDown
        try:
            result = self._markitdown.convert(str(path))
            text_content = result.text_content if hasattr(result, 'text_content') else str(result)
        except Exception as e:
            logger.error(f"Failed to parse DOCX {path}: {e}")
            raise RuntimeError(f"DOCX parsing failed: {e}") from e

        # Build metadata
        metadata: Dict[str, Any] = {
            "source_path": str(path),
            "doc_type": "docx",
            "doc_hash": doc_hash,
        }

        # Extract title from first heading if available
        title = self._extract_title(text_content)
        if title:
            metadata["title"] = title

        logger.info(f"Loaded DOCX: {path.name} ({len(text_content)} chars)")

        return Document(
            id=doc_id,
            text=text_content,
            metadata=metadata
        )

    def _compute_file_hash(self, file_path: Path) -> str:
        """Compute SHA256 hash of file content."""
        sha256 = hashlib.sha256()
        with open(file_path, 'rb') as f:
            for chunk in iter(lambda: f.read(8192), b''):
                sha256.update(chunk)
        return sha256.hexdigest()

    def _extract_title(self, text: str) -> Optional[str]:
        """Extract title from first Markdown heading or first non-empty line."""
        lines = text.split('\n')

        for line in lines[:20]:
            line = line.strip()
            if line.startswith('# '):
                return line[2:].strip()

        for line in lines[:10]:
            line = line.strip()
            if line:
                return line

        return None
