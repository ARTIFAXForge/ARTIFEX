from __future__ import annotations

from dataclasses import dataclass
from typing import Any

from qdrant_client import AsyncQdrantClient

from artifex.core.settings import Settings


@dataclass(frozen=True, slots=True)
class QdrantClientManager:
    """Manage the Qdrant async client lifecycle and provide health checking."""

    client: AsyncQdrantClient
    prefer_grpc: bool

    async def health_check(self) -> dict[str, Any]:
        """
        Execute a lightweight Qdrant health probe.

        Returns cluster/collection service liveness by calling
        ``get_collections`` which exercises both authentication and the
        metadata endpoint without mutating any data.
        """
        collections = await self.client.get_collections()
        return {
            "ok": True,
            "collection_count": len(collections.collections),
            "transport": "grpc" if self.prefer_grpc else "http",
        }


def create_qdrant_client(settings: Settings) -> QdrantClientManager:
    """
    Create an async Qdrant client from application settings.

    When API key is present in settings it is passed as the ``api_key``
    parameter for Qdrant Cloud or other authenticated deployments.  The
    ``prefer_grpc`` flag is honoured when both HTTP and gRPC transports
    are available; local disk-mode instances should leave ``qdrant_grpc_port``
    unset to fall back to the HTTP transport.
    """
    prefer_grpc = settings.qdrant_grpc_port is not None and settings.qdrant_prefer_grpc
    grpc_port = settings.qdrant_grpc_port if prefer_grpc else None

    kwargs: dict[str, Any] = {
        "host": settings.qdrant_host,
        "port": settings.qdrant_port,
        "prefer_grpc": prefer_grpc,
    }
    if grpc_port is not None:
        kwargs["grpc_port"] = grpc_port
    if settings.qdrant_api_key is not None:
        secret = settings.qdrant_api_key.get_secret_value()
        if secret:
            kwargs["api_key"] = secret
    if settings.qdrant_https:
        kwargs["https"] = True
    if settings.qdrant_timeout_seconds > 0:
        kwargs["timeout"] = settings.qdrant_timeout_seconds

    client = AsyncQdrantClient(**kwargs)
    return QdrantClientManager(client=client, prefer_grpc=prefer_grpc)
