"""Backend selection and bounded fallback policy for GraphRAG."""

from __future__ import annotations

import asyncio
from dataclasses import dataclass
from typing import Any, Protocol

from artifex.rag.graphrag.models import GraphRAGContext


class GraphRAGBackend(Protocol):
    async def retrieve(self, *, workspace_id: str, query: str, top_k: int) -> GraphRAGContext: ...


@dataclass(frozen=True, slots=True)
class GraphRAGBackendSettings:
    primary: str = "artifex"
    fallback: str = "microsoft"
    fallback_enabled: bool = True
    on_timeout: bool = True
    on_empty: bool = True
    on_error: bool = True
    timeout_seconds: float = 30.0


class GraphRAGBackendSelector:
    def __init__(self, backends: dict[str, GraphRAGBackend], settings: GraphRAGBackendSettings) -> None:
        if settings.primary not in backends or settings.fallback not in backends:
            raise ValueError("primary and fallback GraphRAG backends must be registered")
        if settings.timeout_seconds <= 0:
            raise ValueError("GraphRAG timeout_seconds must be positive")
        self._backends = backends
        self._settings = settings

    async def retrieve(self, *, workspace_id: str, query: str, top_k: int) -> tuple[str, GraphRAGContext, dict[str, Any]]:
        settings = self._settings
        try:
            context = await asyncio.wait_for(
                self._backends[settings.primary].retrieve(workspace_id=workspace_id, query=query, top_k=top_k),
                timeout=settings.timeout_seconds,
            )
            if not isinstance(context, GraphRAGContext):
                raise TypeError(f"backend {settings.primary} returned {type(context).__name__}, expected GraphRAGContext")
            if context.is_empty and settings.fallback_enabled and settings.on_empty:
                return await self._fallback(workspace_id, query, top_k, "empty")
            return settings.primary, context, {"fallback_used": False, "fallback_reason": None}
        except TimeoutError:
            if settings.fallback_enabled and settings.on_timeout:
                return await self._fallback(workspace_id, query, top_k, "timeout")
            raise
        except Exception:
            if settings.fallback_enabled and settings.on_error:
                return await self._fallback(workspace_id, query, top_k, "error")
            raise

    async def _fallback(self, workspace_id: str, query: str, top_k: int, reason: str) -> tuple[str, GraphRAGContext, dict[str, Any]]:
        context = await asyncio.wait_for(
            self._backends[self._settings.fallback].retrieve(workspace_id=workspace_id, query=query, top_k=top_k),
            timeout=self._settings.timeout_seconds,
        )
        if not isinstance(context, GraphRAGContext):
            raise TypeError(f"fallback backend returned {type(context).__name__}, expected GraphRAGContext")
        return self._settings.fallback, context, {"fallback_used": True, "fallback_reason": reason}


__all__ = ["GraphRAGBackendSettings", "GraphRAGBackendSelector"]
