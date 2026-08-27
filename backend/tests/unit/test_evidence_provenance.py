import asyncio
from types import SimpleNamespace
from unittest.mock import AsyncMock

from sqlalchemy.dialects import postgresql

from artifex.storage.postgres.evidence_provenance import (
    validate_evidence_provenance,
)


def test_provenance_validator_reports_missing_source_and_status() -> None:
    async def exercise() -> None:
        session = AsyncMock()
        session.execute = AsyncMock(
            return_value=SimpleNamespace(
                all=lambda: [
                    (
                        "kev_1",
                        "kver_1",
                        "kdoc_1",
                        "src_1",
                        "active",
                        "active",
                        None,
                        None,
                    )
                ]
            )
        )

        report = await validate_evidence_provenance(session, workspace_id="ws_1")

        assert report.total_evidence == 1
        assert report.valid == 0
        assert report.broken == 1
        assert report.issues[0].missing == ("source",)
        sql = str(
            session.execute.await_args.args[0].compile(
                dialect=postgresql.dialect()
            )
        )
        assert "dynamic_knowledge_entity_evidence" in sql
        assert "dynamic_knowledge_versions" in sql
        assert "dynamic_knowledge_documents" in sql
        assert "knowledge_sources" in sql

    asyncio.run(exercise())


def test_provenance_validator_accepts_complete_active_chain() -> None:
    async def exercise() -> None:
        session = AsyncMock()
        session.execute = AsyncMock(
            return_value=SimpleNamespace(
                all=lambda: [
                    (
                        "kev_1",
                        "kver_1",
                        "kdoc_1",
                        "src_1",
                        "active",
                        "active",
                        "src_1",
                        "active",
                    )
                ]
            )
        )

        report = await validate_evidence_provenance(session, workspace_id="ws_1")

        assert report.as_dict()["broken"] == 0
        assert report.as_dict()["valid"] == 1

    asyncio.run(exercise())
