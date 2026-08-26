from __future__ import annotations

import asyncio
from types import SimpleNamespace
from unittest.mock import AsyncMock, MagicMock

from artifex.models.knowledge_store import KnowledgeSource, KnowledgeSourceStatus
from artifex.storage.postgres.knowledge_store import KnowledgeStoreRepository


def _definition(source_id: str, *, enabled: bool = True) -> SimpleNamespace:
    return SimpleNamespace(
        source_id=source_id,
        name=f"Source {source_id}",
        domains=("example.com",),
        source_type="official_docs",
        trust_score=0.9,
        knowledge_domains=("software",),
        enabled=enabled,
    )


def _source(source_id: str, *, status: str) -> KnowledgeSource:
    return KnowledgeSource(
        workspace_id="ws_1",
        source_id=source_id,
        name="Old name",
        domains=["old.example.com"],
        source_type="community",
        trust_score=0.5,
        knowledge_domains=["old"],
        status=status,
    )


def test_sync_sources_loads_existing_registry_in_one_query() -> None:
    disabled = _source(
        "source_disabled",
        status=KnowledgeSourceStatus.INACTIVE.value,
    )
    removed = _source("source_removed", status=KnowledgeSourceStatus.ACTIVE.value)
    session = MagicMock()
    session.scalars = AsyncMock(
        return_value=MagicMock(all=MagicMock(return_value=[disabled, removed]))
    )
    session.flush = AsyncMock()
    registry = SimpleNamespace(
        sources=(
            _definition("source_disabled", enabled=True),
            _definition("source_new", enabled=True),
        )
    )

    synced = asyncio.run(
        KnowledgeStoreRepository(session).sync_sources(
            workspace_id="ws_1",
            registry=registry,
        )
    )

    assert [source.source_id for source in synced] == [
        "source_disabled",
        "source_new",
    ]
    assert disabled.name == "Source source_disabled"
    assert disabled.status == KnowledgeSourceStatus.INACTIVE.value
    assert removed.status == KnowledgeSourceStatus.INACTIVE.value
    created = session.add.call_args.args[0]
    assert created.source_id == "source_new"
    assert created.status == KnowledgeSourceStatus.ACTIVE.value
    session.scalars.assert_awaited_once()
    session.flush.assert_awaited_once_with()
