"""Qwen (Alibaba DashScope) Embedding implementation.

This module provides the Qwen Embedding implementation that works with
Alibaba's DashScope API using OpenAI-compatible interface.
"""

from __future__ import annotations

import os
from typing import Any, Optional

from src.libs.embedding.openai_embedding import OpenAIEmbedding


class QwenEmbeddingError(RuntimeError):
    """Raised when Qwen Embeddings API call fails."""


class QwenEmbedding(OpenAIEmbedding):
    """Qwen (Alibaba DashScope) Embedding provider implementation.
    
    This class implements the BaseEmbedding interface for Alibaba's DashScope API
    using their OpenAI-compatible endpoint. It supports various text embedding models
    including text-embedding-v1, text-embedding-v2, text-embedding-v3, and more.
    
    Attributes:
        api_key: The DashScope API key for authentication.
        model: The model identifier to use (e.g., text-embedding-v3).
        dimensions: Optional dimension setting for supported models.
        base_url: The base URL for DashScope compatible-mode endpoint.
    
    Example:
        >>> from src.core.settings import load_settings
        >>> settings = load_settings('config/settings.yaml')
        >>> embedding = QwenEmbedding(settings)
        >>> vectors = embedding.embed(["hello world", "test"])
    
    Note:
        The Qwen provider uses the OpenAI-compatible interface at:
        https://dashscope.aliyuncs.com/compatible-mode/v1
    """
    
    DEFAULT_BASE_URL = "https://dashscope.aliyuncs.com/compatible-mode/v1"
    
    def __init__(
        self,
        settings: Any,
        api_key: Optional[str] = None,
        base_url: Optional[str] = None,
        **kwargs: Any,
    ) -> None:
        """Initialize the Qwen Embedding provider.
        
        Args:
            settings: Application settings containing Embedding configuration.
            api_key: Optional API key override (falls back to settings.embedding.api_key or env var).
            base_url: Optional base URL override (default: DashScope compatible-mode endpoint).
            **kwargs: Additional configuration overrides.
        
        Raises:
            ValueError: If API key is not provided and not found in environment.
        
        Note:
            The API key is resolved in the following order:
            1. Explicit api_key parameter
            2. settings.embedding.api_key
            3. DASHSCOPE_API_KEY or QWEN_API_KEY environment variable
        """
        # Store Qwen-specific configuration before calling parent __init__
        # This ensures DEFAULT_BASE_URL is used if no override is provided
        if base_url is None and not hasattr(settings.embedding, 'base_url'):
            base_url = self.DEFAULT_BASE_URL
        
        # Resolve API key with Qwen-specific env vars
        resolved_api_key = (
            api_key
            or getattr(settings.embedding, 'api_key', None)
            or os.environ.get("DASHSCOPE_API_KEY")
            or os.environ.get("QWEN_API_KEY")
        )
        
        if not resolved_api_key:
            raise ValueError(
                "Qwen API key not provided. Set in settings.yaml (embedding.api_key), "
                "DASHSCOPE_API_KEY or QWEN_API_KEY environment variable, "
                "or pass api_key parameter."
            )
        
        # Call parent __init__ with resolved api_key and base_url
        super().__init__(
            settings=settings,
            api_key=resolved_api_key,
            base_url=base_url,
            **kwargs,
        )
    
    def get_dimension(self) -> Optional[int]:
        """Get the embedding dimension for the configured Qwen model.
        
        Returns:
            The embedding dimension, or None if not deterministic.
        
        Note:
            If dimensions explicitly configured in settings.embedding.dimensions,
            returns that value. Otherwise returns model-specific defaults:
            - text-embedding-v1: 2048
            - text-embedding-v2: 1024  
            - text-embedding-v3: 1024
        """
        # If dimensions explicitly configured, return it
        if self.dimensions is not None:
            return self.dimensions
        
        # Qwen model-specific defaults
        model_dimensions = {
            "text-embedding-v1": 2048,
            "text-embedding-v2": 1024,
            "text-embedding-v3": 1024,
        }
        
        return model_dimensions.get(self.model)
