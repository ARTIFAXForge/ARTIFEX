"""Validate drift between eligible PostgreSQL Evidence and Qdrant projection."""

from __future__ import annotations

import argparse
import asyncio
import json

from artifex.core.settings import Settings
from artifex.storage.postgres.database import (
    create_postgres_engine,
    create_postgres_session_factory,
)
from artifex.storage.qdrant import create_qdrant_client, validate_evidence_vector_index


async def main() -> None:
    parser = argparse.ArgumentParser()
    parser.add_argument("--workspace-id", required=True)
    parser.add_argument("--version-id")
    args = parser.parse_args()
    settings = Settings()
    engine = create_postgres_engine(settings)
    manager = create_qdrant_client(settings)
    try:
        report = await validate_evidence_vector_index(
            create_postgres_session_factory(engine, workspace_id=args.workspace_id),
            manager,
            workspace_id=args.workspace_id,
            model=settings.embedding_model,
            version_id=args.version_id,
            collection_name=settings.evidence_qdrant_collection_name,
        )
        print(
            json.dumps(
                {
                    "workspace_id": report.workspace_id,
                    "eligible_evidence": report.eligible_evidence,
                    "qdrant_points": report.qdrant_points,
                    "missing": list(report.missing),
                    "orphan": list(report.orphan),
                    "stale": list(report.stale),
                },
                ensure_ascii=False,
            )
        )
        if report.missing or report.orphan or report.stale:
            raise SystemExit(1)
    finally:
        await manager.client.close()
        await engine.dispose()


if __name__ == "__main__":
    asyncio.run(main(), loop_factory=asyncio.SelectorEventLoop)
