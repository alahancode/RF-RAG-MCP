"""Gemini Vision LLM implementation (OpenAI-compatible)."""
from __future__ import annotations

import os
from typing import Any, Optional

from src.libs.llm.openai_vision_llm import OpenAIVisionLLM


class GeminiVisionLLMError(RuntimeError):
    """Raised when Gemini Vision API call fails."""


class GeminiVisionLLM(OpenAIVisionLLM):
    """Gemini Vision LLM provider — OpenAI-compatible endpoint.

    Inherits all vision chat logic from OpenAIVisionLLM; overrides base URL and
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
        # Allow base_url from settings.vision_llm.base_url
        resolved_base = (
            base_url
            or getattr(settings.vision_llm, "base_url", None)
            or self.DEFAULT_BASE_URL
        )
        # Allow api_key from settings or env
        resolved_key = (
            api_key
            or getattr(settings.vision_llm, "api_key", None)
            or os.environ.get("GEMINI_API_KEY")
        )
        if not resolved_key:
            raise ValueError(
                "Gemini API key not provided. Set in settings.yaml "
                "(vision_llm.api_key) or GEMINI_API_KEY environment variable."
            )
        super().__init__(
            settings, api_key=resolved_key, base_url=resolved_base, **kwargs
        )
