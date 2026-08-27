"""Rebuild the disposable dense projection from accepted/current PostgreSQL evidence."""

from __future__ import annotations

import argparse
import asyncio
import json
from dataclasses import asdict

from artifex.core.settings import Settings
from artifex.ioc.container import create_container
from artifex.llm import EmbeddingProvider
from artifex.storage.postgres.database import (
    create_postgres_engine,
    create_postgres_session_factory,
)
from artifex.storage.qdrant import EvidenceVectorProjectionBuilder, create_qdrant_client


async def main() -> None:
    parser = argparse.ArgumentParser()
    parser.add_argument("--workspace-id", required=True)
    parser.add_argument("--version-id")
    parser.add_argument("--batch-size", type=int, default=64)
    parser.add_argument("--recreate", action="store_true")
    parser.add_argument("--dry-run", action="store_true")
    args = parser.parse_args()
    settings = Settings()
    engine = create_postgres_engine(settings)
    container = create_container()
    provider = await container.get(EmbeddingProvider)
    qdrant = create_qdrant_client(settings)
    try:
        result = await EvidenceVectorProjectionBuilder(
            create_postgres_session_factory(engine, workspace_id=args.workspace_id),
            qdrant,
            provider,
            model=settings.embedding_model,
            dimension=settings.embedding_dimension,
            batch_size=args.batch_size,
            collection_name=settings.evidence_qdrant_collection_name,
        ).project_workspace(
            workspace_id=args.workspace_id,
            version_id=args.version_id,
            recreate=args.recreate,
            dry_run=args.dry_run,
        )
        print(json.dumps(asdict(result), ensure_ascii=False))
    finally:
        await container.close()
        await qdrant.client.close()
        await engine.dispose()


if __name__ == "__main__":
    asyncio.run(main(), loop_factory=asyncio.SelectorEventLoop)
