"""Gemini LLM implementation (OpenAI-compatible)."""
from __future__ import annotations

import os
from typing import Any, Optional

from src.libs.llm.openai_llm import OpenAILLM


class GeminiLLMError(RuntimeError):
    """Raised when Gemini API call fails."""


class GeminiLLM(OpenAILLM):
    """Gemini LLM provider — OpenAI-compatible endpoint.

    Inherits all chat logic from OpenAILLM; overrides base URL and
    API key resolution.
    """

    DEFAULT_BASE_URL = "https://generativelanguage.googleapis.com/v1beta/openai/"

    def __init__(
        self,
        settings: Any,
        api_key: Optional[str] = None,
        base_url: Optional[str] = None,
        **kwargs: Any,
    ) -> None:
        # Allow base_url from settings.llm.base_url
        resolved_base = (
            base_url
            or getattr(settings.llm, "base_url", None)
            or self.DEFAULT_BASE_URL
        )
        # Allow api_key from settings or env
        resolved_key = (
            api_key
            or getattr(settings.llm, "api_key", None)
            or os.environ.get("GEMINI_API_KEY")
        )
        if not resolved_key:
            raise ValueError(
                "Gemini API key not provided. Set in settings.yaml "
                "(llm.api_key) or GEMINI_API_KEY environment variable."
            )
        super().__init__(
            settings, api_key=resolved_key, base_url=resolved_base, **kwargs
        )
