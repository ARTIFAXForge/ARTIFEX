"""Export active, provenance-valid Evidence from PostgreSQL as JSON."""

from __future__ import annotations

import argparse
import asyncio
import json
from datetime import datetime
from decimal import Decimal
from pathlib import Path

from sqlalchemy import select, text

from artifex.core.settings import Settings
from artifex.models.knowledge_store import (
    EntityEvidence,
    KnowledgeDocument,
    KnowledgeEntity,
    KnowledgeRelation,
    KnowledgeSource,
    KnowledgeVersion,
)
from artifex.storage.postgres.database import (
    create_postgres_engine,
    create_postgres_session_factory,
)

if __import__("sys").platform == "win32":
    import asyncio as _asyncio

    _asyncio.set_event_loop_policy(_asyncio.WindowsSelectorEventLoopPolicy())


def _json_value(value: object) -> object:
    if isinstance(value, (datetime,)):
        return value.isoformat()
    if isinstance(value, Decimal):
        return float(value)
    return value


async def export(workspace_id: str, output: Path) -> int:
    settings = Settings()
    engine = create_postgres_engine(settings)
    factory = create_postgres_session_factory(engine, workspace_id=workspace_id)
    statement = (
        select(EntityEvidence, KnowledgeVersion, KnowledgeDocument, KnowledgeSource,
               KnowledgeEntity, KnowledgeRelation)
        .join(KnowledgeVersion, KnowledgeVersion.version_id == EntityEvidence.version_id)
        .join(KnowledgeDocument, KnowledgeDocument.document_id == KnowledgeVersion.document_id)
        .join(KnowledgeSource, KnowledgeSource.source_id == KnowledgeDocument.source_id)
        .outerjoin(KnowledgeEntity, KnowledgeEntity.entity_id == EntityEvidence.entity_id)
        .outerjoin(KnowledgeRelation, KnowledgeRelation.relation_id == EntityEvidence.relation_id)
        .where(
            EntityEvidence.workspace_id == workspace_id,
            KnowledgeVersion.workspace_id == workspace_id,
            KnowledgeDocument.workspace_id == workspace_id,
            KnowledgeSource.workspace_id == workspace_id,
            KnowledgeVersion.status == "active",
            KnowledgeDocument.status == "active",
            KnowledgeSource.status == "active",
        )
        .order_by(EntityEvidence.evidence_id)
    )
    try:
        async with factory() as session:
            async with session.begin():
                await session.execute(text("SET TRANSACTION READ ONLY"))
                rows = (await session.execute(statement)).all()
        records = []
        for evidence, version, document, source, entity, relation in rows:
            confidence = relation.confidence if relation is not None else entity.confidence if entity is not None else version.quality_score
            records.append({
                "evidence_id": evidence.evidence_id,
                "workspace_id": evidence.workspace_id,
                "evidence_text": evidence.evidence_text,
                "source_url": evidence.source_url,
                "content_hash": evidence.content_hash,
                "locator": evidence.locator_json,
                "created_at": _json_value(evidence.created_at),
                "entity_id": evidence.entity_id,
                "relation_id": evidence.relation_id,
                "confidence": _json_value(confidence),
                "version": {
                    "version_id": version.version_id,
                    "document_id": version.document_id,
                    "version_no": version.version_no,
                    "status": version.status,
                    "quality_score": _json_value(version.quality_score),
                    "valid_from": _json_value(version.valid_from),
                    "valid_to": _json_value(version.valid_to),
                },
                "document": {
                    "document_id": document.document_id,
                    "source_id": document.source_id,
                    "url": document.url,
                    "canonical_url": document.canonical_url,
                    "title": document.title,
                    "published_at": _json_value(document.published_at),
                    "fetched_at": _json_value(document.fetched_at),
                    "status": document.status,
                },
                "source": {
                    "source_id": source.source_id,
                    "name": source.name,
                    "source_type": source.source_type,
                    "trust_score": _json_value(source.trust_score),
                    "status": source.status,
                },
            })
        payload = {
            "workspace_id": workspace_id,
            "valid_evidence_count": len(records),
            "filter": {
                "version_status": "active",
                "document_status": "active",
                "source_status": "active",
                "provenance": "Evidence -> Version -> Document -> Source",
            },
            "evidence": records,
        }
        output.parent.mkdir(parents=True, exist_ok=True)
        output.write_text(json.dumps(payload, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
        print(json.dumps({"output": str(output), "valid_evidence_count": len(records)}, ensure_ascii=False))
        return 0
    finally:
        await engine.dispose()


def main() -> int:
    parser = argparse.ArgumentParser()
    parser.add_argument("--workspace-id", default="ws_default")
    parser.add_argument("--output", type=Path, default=Path("../exports/valid_evidence_ws_default.json"))
    args = parser.parse_args()
    return asyncio.run(export(args.workspace_id, args.output))


if __name__ == "__main__":
    raise SystemExit(main())
