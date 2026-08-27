from __future__ import annotations

import asyncio
from datetime import UTC, datetime
from types import SimpleNamespace
from unittest.mock import AsyncMock

import artifex.evolution.ecosystem_worker as worker_module
from artifex.evolution.ecosystem_worker import EcosystemTrendScanWorker


class _Session:
    async def commit(self) -> None:
        return None


class _SessionContext:
    async def __aenter__(self) -> _Session:
        return _Session()

    async def __aexit__(self, *_: object) -> None:
        return None


class _SessionFactory:
    def __call__(self) -> _SessionContext:
        return _SessionContext()


class _Repository:
    claims: set[str] = set()
    claimed_ids: list[str] = []
    requested_sources: list[tuple[str, ...]] = []

    def __init__(self, _: object) -> None:
        pass

    async def claim_scheduled_scan(
        self,
        *,
        scan_run_id: str,
        requested_sources,
        **_: object,
    ) -> bool:
        self.claimed_ids.append(scan_run_id)
        self.requested_sources.append(tuple(requested_sources))
        if scan_run_id in self.claims:
            return False
        self.claims.add(scan_run_id)
        return True


def test_same_schedule_bucket_is_claimed_once(monkeypatch) -> None:
    _Repository.claims.clear()
    _Repository.claimed_ids.clear()
    _Repository.requested_sources.clear()
    scan = AsyncMock(
        return_value=SimpleNamespace(
            scan_run_id="ecoscan_sched_test",
            status="succeeded",
            evidence_count=10,
            topic_count=2,
            fetch_request_count=4,
            web_request_count=4,
            cache_hit_count=0,
            duration_ms=20,
        )
    )
    monkeypatch.setattr(worker_module, "EcosystemTrendRepository", _Repository)
    monkeypatch.setattr(worker_module, "run_ecosystem_scan", scan)
    settings = SimpleNamespace(
        ecosystem_trend_scan_interval_hours=24,
        ecosystem_trend_scan_sources="github,npm",
        ecosystem_trend_scan_max_items_per_request=30,
        ecosystem_trend_scan_source_concurrency=4,
    )
    worker = EcosystemTrendScanWorker(
        _SessionFactory(),  # type: ignore[arg-type]
        SimpleNamespace(),  # type: ignore[arg-type]
        settings,  # type: ignore[arg-type]
    )
    observed_at = datetime(2026, 8, 25, 8, tzinfo=UTC)

    first = asyncio.run(worker.run_once(now=observed_at))
    second = asyncio.run(worker.run_once(now=observed_at))

    assert first is True
    assert second is False
    assert _Repository.claimed_ids[0] == _Repository.claimed_ids[1]
    assert _Repository.requested_sources == [("github", "npm"), ("github", "npm")]
    assert scan.await_count == 1
    assert [item.source_type for item in scan.await_args.kwargs["adapters"]] == [
        "github",
        "npm",
    ]


def test_source_configuration_changes_schedule_identity(monkeypatch) -> None:
    _Repository.claims.clear()
    _Repository.claimed_ids.clear()
    _Repository.requested_sources.clear()
    scan = AsyncMock(
        return_value=SimpleNamespace(
            scan_run_id="ecoscan_sched_test",
            status="succeeded",
            evidence_count=0,
            topic_count=0,
            fetch_request_count=0,
            web_request_count=0,
            cache_hit_count=0,
            duration_ms=1,
        )
    )
    monkeypatch.setattr(worker_module, "EcosystemTrendRepository", _Repository)
    monkeypatch.setattr(worker_module, "run_ecosystem_scan", scan)
    common = {
        "ecosystem_trend_scan_interval_hours": 6,
        "ecosystem_trend_scan_max_items_per_request": 30,
        "ecosystem_trend_scan_source_concurrency": 2,
    }
    github_worker = EcosystemTrendScanWorker(
        _SessionFactory(),  # type: ignore[arg-type]
        SimpleNamespace(),  # type: ignore[arg-type]
        SimpleNamespace(**common, ecosystem_trend_scan_sources="github"),  # type: ignore[arg-type]
    )
    npm_worker = EcosystemTrendScanWorker(
        _SessionFactory(),  # type: ignore[arg-type]
        SimpleNamespace(),  # type: ignore[arg-type]
        SimpleNamespace(**common, ecosystem_trend_scan_sources="npm"),  # type: ignore[arg-type]
    )
    observed_at = datetime(2026, 8, 25, 8, tzinfo=UTC)

    assert asyncio.run(github_worker.run_once(now=observed_at)) is True
    assert asyncio.run(npm_worker.run_once(now=observed_at)) is True
    assert _Repository.claimed_ids[0] != _Repository.claimed_ids[1]
    assert scan.await_count == 2


def test_scan_depth_configuration_changes_schedule_identity(monkeypatch) -> None:
    _Repository.claims.clear()
    _Repository.claimed_ids.clear()
    _Repository.requested_sources.clear()
    scan = AsyncMock(
        return_value=SimpleNamespace(
            scan_run_id="ecoscan_sched_test",
            status="succeeded",
            evidence_count=0,
            topic_count=0,
            fetch_request_count=0,
            web_request_count=0,
            cache_hit_count=0,
            duration_ms=1,
        )
    )
    monkeypatch.setattr(worker_module, "EcosystemTrendRepository", _Repository)
    monkeypatch.setattr(worker_module, "run_ecosystem_scan", scan)
    common = {
        "ecosystem_trend_scan_interval_hours": 24,
        "ecosystem_trend_scan_sources": "github,npm",
        "ecosystem_trend_scan_source_concurrency": 2,
    }
    shallow_worker = EcosystemTrendScanWorker(
        _SessionFactory(),  # type: ignore[arg-type]
        SimpleNamespace(),  # type: ignore[arg-type]
        SimpleNamespace(  # type: ignore[arg-type]
            **common,
            ecosystem_trend_scan_max_items_per_request=30,
        ),
    )
    deep_worker = EcosystemTrendScanWorker(
        _SessionFactory(),  # type: ignore[arg-type]
        SimpleNamespace(),  # type: ignore[arg-type]
        SimpleNamespace(  # type: ignore[arg-type]
            **common,
            ecosystem_trend_scan_max_items_per_request=50,
        ),
    )
    observed_at = datetime(2026, 8, 25, 8, tzinfo=UTC)

    assert asyncio.run(shallow_worker.run_once(now=observed_at)) is True
    assert asyncio.run(deep_worker.run_once(now=observed_at)) is True
    assert _Repository.claimed_ids[0] != _Repository.claimed_ids[1]
    assert scan.await_count == 2
    assert [item.kwargs["max_items_per_request"] for item in scan.await_args_list] == [
        30,
        50,
    ]


def test_homebrew_mirror_configuration_changes_schedule_identity(monkeypatch) -> None:
    _Repository.claims.clear()
    _Repository.claimed_ids.clear()
    _Repository.requested_sources.clear()
    scan = AsyncMock(
        return_value=SimpleNamespace(
            scan_run_id="ecoscan_sched_test",
            status="succeeded",
            evidence_count=0,
            topic_count=0,
            fetch_request_count=0,
            web_request_count=0,
            cache_hit_count=0,
            duration_ms=1,
        )
    )
    monkeypatch.setattr(worker_module, "EcosystemTrendRepository", _Repository)
    monkeypatch.setattr(worker_module, "run_ecosystem_scan", scan)
    common = {
        "ecosystem_trend_scan_interval_hours": 24,
        "ecosystem_trend_scan_sources": "juejin,homebrew",
        "ecosystem_trend_scan_max_items_per_request": 50,
        "ecosystem_trend_scan_source_concurrency": 2,
    }
    tuna_worker = EcosystemTrendScanWorker(
        _SessionFactory(),  # type: ignore[arg-type]
        SimpleNamespace(),  # type: ignore[arg-type]
        SimpleNamespace(  # type: ignore[arg-type]
            **common,
            ecosystem_trend_homebrew_api_base_url=(
                "https://mirrors.tuna.tsinghua.edu.cn/homebrew-bottles/api"
            ),
        ),
    )
    custom_worker = EcosystemTrendScanWorker(
        _SessionFactory(),  # type: ignore[arg-type]
        SimpleNamespace(),  # type: ignore[arg-type]
        SimpleNamespace(  # type: ignore[arg-type]
            **common,
            ecosystem_trend_homebrew_api_base_url="https://mirror.example.cn/api",
        ),
    )
    observed_at = datetime(2026, 8, 25, 8, tzinfo=UTC)

    assert asyncio.run(tuna_worker.run_once(now=observed_at)) is True
    assert asyncio.run(custom_worker.run_once(now=observed_at)) is True
    assert _Repository.claimed_ids[0] != _Repository.claimed_ids[1]
    assert scan.await_count == 2
    assert [
        next(
            item.api_base_url
            for item in call.kwargs["adapters"]
            if item.source_type == "homebrew"
        )
        for call in scan.await_args_list
    ] == [
        "https://mirrors.tuna.tsinghua.edu.cn/homebrew-bottles/api",
        "https://mirror.example.cn/api",
    ]


def test_taxonomy_version_changes_schedule_identity(monkeypatch) -> None:
    _Repository.claims.clear()
    _Repository.claimed_ids.clear()
    _Repository.requested_sources.clear()
    scan = AsyncMock(
        return_value=SimpleNamespace(
            scan_run_id="ecoscan_sched_test",
            status="succeeded",
            evidence_count=0,
            topic_count=0,
            fetch_request_count=0,
            web_request_count=0,
            cache_hit_count=0,
            duration_ms=1,
        )
    )
    monkeypatch.setattr(worker_module, "EcosystemTrendRepository", _Repository)
    monkeypatch.setattr(worker_module, "run_ecosystem_scan", scan)
    worker = EcosystemTrendScanWorker(
        _SessionFactory(),  # type: ignore[arg-type]
        SimpleNamespace(),  # type: ignore[arg-type]
        SimpleNamespace(  # type: ignore[arg-type]
            ecosystem_trend_scan_interval_hours=24,
            ecosystem_trend_scan_sources="homebrew",
            ecosystem_trend_scan_max_items_per_request=50,
            ecosystem_trend_scan_source_concurrency=1,
        ),
    )
    observed_at = datetime(2026, 8, 25, 8, tzinfo=UTC)

    monkeypatch.setattr(worker_module, "TAXONOMY_VERSION", "ecosystem-topics/1.0")
    assert asyncio.run(worker.run_once(now=observed_at)) is True
    monkeypatch.setattr(worker_module, "TAXONOMY_VERSION", "ecosystem-topics/1.1")
    assert asyncio.run(worker.run_once(now=observed_at)) is True

    assert _Repository.claimed_ids[0] != _Repository.claimed_ids[1]
    assert scan.await_count == 2


def test_worker_waits_until_next_fixed_hour_bucket() -> None:
    settings = SimpleNamespace(
        ecosystem_trend_scan_interval_hours=6,
        ecosystem_trend_scan_sources="github",
        ecosystem_trend_scan_max_items_per_request=30,
        ecosystem_trend_scan_source_concurrency=1,
    )
    worker = EcosystemTrendScanWorker(
        _SessionFactory(),  # type: ignore[arg-type]
        SimpleNamespace(),  # type: ignore[arg-type]
        settings,  # type: ignore[arg-type]
    )

    wait_seconds = worker._seconds_until_next_bucket(
        datetime(2026, 8, 25, 8, 30, tzinfo=UTC)
    )

    assert wait_seconds == 3.5 * 3600


def test_worker_passes_rebuildable_semantic_cache_when_local_embeddings_enabled(
    monkeypatch,
) -> None:
    _Repository.claims.clear()
    _Repository.claimed_ids.clear()
    _Repository.requested_sources.clear()
    scan = AsyncMock(
        return_value=SimpleNamespace(
            scan_run_id="ecoscan_semantic",
            status="succeeded",
            evidence_count=1,
            topic_count=1,
            fetch_request_count=1,
            web_request_count=1,
            cache_hit_count=0,
            duration_ms=5,
        )
    )
    monkeypatch.setattr(worker_module, "EcosystemTrendRepository", _Repository)
    monkeypatch.setattr(worker_module, "run_ecosystem_scan", scan)
    provider = SimpleNamespace()
    semantic_index = SimpleNamespace()
    worker = EcosystemTrendScanWorker(
        _SessionFactory(),  # type: ignore[arg-type]
        SimpleNamespace(),  # type: ignore[arg-type]
        SimpleNamespace(  # type: ignore[arg-type]
            embedding_enabled=True,
            ecosystem_trend_scan_interval_hours=24,
            ecosystem_trend_scan_sources="github",
            ecosystem_trend_scan_max_items_per_request=30,
            ecosystem_trend_scan_source_concurrency=1,
        ),
        embedding_provider=provider,  # type: ignore[arg-type]
        semantic_index=semantic_index,  # type: ignore[arg-type]
    )

    assert asyncio.run(
        worker.run_once(now=datetime(2026, 8, 26, 8, tzinfo=UTC))
    )
    assert scan.await_args.kwargs["embedding_provider"] is provider
    assert scan.await_args.kwargs["semantic_index"] is semantic_index
