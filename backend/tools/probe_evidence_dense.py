"""Read-only live probe for Qdrant dense retrieval and PostgreSQL hydration."""

from __future__ import annotations

import argparse
import asyncio
import json

from artifex.core.settings import Settings
from artifex.ioc.container import create_container
from artifex.llm import EmbeddingProvider
from artifex.storage.postgres.database import (
    create_postgres_engine,
    create_postgres_session_factory,
)
from artifex.storage.postgres.evidence_retrieval import EvidenceRetrievalRepository
from artifex.storage.qdrant import DenseEvidenceRetriever, create_qdrant_client


async def main() -> None:
    parser = argparse.ArgumentParser()
    parser.add_argument("--workspace-id", required=True)
    parser.add_argument("--query", required=True)
    parser.add_argument("--top-k", type=int, default=5)
    args = parser.parse_args()
    settings = Settings()
    engine = create_postgres_engine(settings)
    manager = create_qdrant_client(settings)
    container = create_container()
    provider = await container.get(EmbeddingProvider)
    try:
        async with create_postgres_session_factory(
            engine, workspace_id=args.workspace_id
        )() as session:
            rows = await DenseEvidenceRetriever(
                EvidenceRetrievalRepository(session),
                manager,
                provider,
                model=settings.embedding_model,
                dimension=settings.embedding_dimension,
                collection_name=settings.evidence_qdrant_collection_name,
            ).search(workspace_id=args.workspace_id, query=args.query, top_k=args.top_k)
        print(
            json.dumps(
                [
                    {
                        "evidence_id": item.row.evidence.evidence_id,
                        "dense_score": item.dense_score,
                        "dense_rank": item.dense_rank,
                        "version_id": item.row.version.version_id,
                        "source_id": item.row.source.source_id,
                        "source_url": item.row.evidence.source_url,
                        "confidence": float(
                            item.row.relation.confidence
                            if item.row.relation
                            else item.row.entity.confidence
                            if item.row.entity
                            else item.row.version.quality_score
                        ),
                        "locator": item.row.evidence.locator_json,
                    }
                    for item in rows
                ],
                ensure_ascii=False,
            )
        )
    finally:
        await container.close()
        await manager.client.close()
        await engine.dispose()


if __name__ == "__main__":
    asyncio.run(main(), loop_factory=asyncio.SelectorEventLoop)
