from __future__ import annotations

import asyncio
from datetime import UTC, datetime
from pathlib import Path

import pytest
from fastapi.testclient import TestClient

from artifex.agent.observability import UsageRecord
from artifex.agent.operations import AgentOperationQueryService
from artifex.agent.rollout import (
    RolloutStage,
    RolloutStateStore,
    WorkspaceRolloutState,
)
import artifex.ioc.provider as provider_module
from artifex.main import create_app


def _observation_service(tmp_path) -> AgentOperationQueryService:
    """构造数据源注入到临时目录的查询服务。"""
    return AgentOperationQueryService(
        observations_dir=tmp_path / "observations",
        price_table_path=tmp_path / "prices.yaml",
        rollout_state_path=tmp_path / "rollout-state.jsonl",
    )


def _price_table(path) -> None:
    path.write_text(
        "version: artifex-prices/1.0\n"
        "entries:\n"
        "  - provider: test\n"
        "    model: m1\n"
        "    input_per_million: 10\n"
        "    output_per_million: 20\n"
        "    cache_read_per_million: 1\n"
        "    cache_write_per_million: 2\n",
        encoding="utf-8",
    )


def _usage_record(**overrides) -> UsageRecord:
    defaults = {
        "record_id": "rec_001",
        "occurred_at": datetime(2026, 8, 18, 8, 0, tzinfo=UTC),
        "workspace_id": "ws_default",
        "actor_id": "actor_1",
        "model": "m1",
        "provider": "test",
        "requests": 1,
        "input_tokens": 1_000_000,
        "output_tokens": 1_000_000,
        "latency_ms": 100,
        "outcome": "completed",
        "accepted": True,
    }
    defaults.update(overrides)
    return UsageRecord(**defaults)


def test_observation_summary_aggregates_records(tmp_path) -> None:
    """写入一条 usage 记录，验证能聚合出关键指标与成本。"""
    (tmp_path / "observations").mkdir(parents=True)
    _price_table(tmp_path / "prices.yaml")
    record = _usage_record()
    (tmp_path / "observations" / "records.jsonl").write_text(
        record.model_dump_json() + "\n",
        encoding="utf-8",
    )

    service = _observation_service(tmp_path)

    async def _run() -> dict[str, object]:
        return await service.observation_summary()

    summary = asyncio.run(_run())

    assert summary["total_records"] == 1
    assert summary["total_requests"] == 1
    assert summary["total_input_tokens"] == 1_000_000
    assert summary["total_output_tokens"] == 1_000_000
    assert summary["latency_ms"] == {"p50": 100, "p95": 100, "p99": 100}
    assert summary["success_rate"] == 1.0
    assert summary["cache_hit_rate"] == 0.0
    assert summary["total_cost_usd"] == 30.0
    assert summary["cost_per_accepted_usd"] == 30.0


def test_observation_summary_empty_directory_returns_zero_summary(tmp_path) -> None:
    """目录无记录时返回全零空摘要，不抛错。"""
    service = _observation_service(tmp_path)

    async def _run() -> dict[str, object]:
        return await service.observation_summary()

    summary = asyncio.run(_run())

    assert summary["total_records"] == 0
    assert summary["total_requests"] == 0
    assert summary["total_input_tokens"] == 0
    assert summary["success_rate"] is None
    assert summary["cost_per_accepted_usd"] is None


def test_rollout_state_returns_stored_stage(tmp_path) -> None:
    """读回已持久化的放量状态字段。"""
    state_path = tmp_path / "rollout-state.jsonl"
    store = RolloutStateStore(state_path)
    store.upsert(
        WorkspaceRolloutState(
            workspace_id="ws_default",
            stage=RolloutStage.ASK_ME,
            updated_at=datetime(2026, 8, 18, 8, 0, tzinfo=UTC),
            updated_by="admin",
            reason="观察期达标",
        )
    )

    service = _observation_service(tmp_path)

    async def _run() -> dict[str, object]:
        return await service.rollout_state("ws_default")

    state = asyncio.run(_run())

    assert state["workspace_id"] == "ws_default"
    assert state["stage"] == "ask_me"
    assert state["updated_by"] == "admin"
    assert state["reason"] == "观察期达标"


def test_rollout_state_returns_default_shadow_when_missing(tmp_path) -> None:
    """未记录时返回默认 shadow 阶段。"""
    service = _observation_service(tmp_path)

    async def _run() -> dict[str, object]:
        return await service.rollout_state("ws_missing")

    state = asyncio.run(_run())

    assert state["workspace_id"] == "ws_missing"
    assert state["stage"] == "shadow"
    assert state["updated_by"] is None
    assert state["reason"] is None


def test_rollout_state_falls_back_to_shadow_on_corrupt_file(tmp_path) -> None:
    """状态文件损坏时不抛 500，而是回退到默认 shadow 阶段。"""
    state_path = tmp_path / "rollout-state.jsonl"
    state_path.write_text("not:a:valid:line\n", encoding="utf-8")

    service = _observation_service(tmp_path)

    async def _run() -> dict[str, object]:
        return await service.rollout_state("ws_default")

    state = asyncio.run(_run())

    assert state["workspace_id"] == "ws_default"
    assert state["stage"] == "shadow"
    assert state["updated_by"] == "system"
    assert "损坏" in (state["reason"] or "")


def test_operation_endpoints_are_registered_in_openapi() -> None:
    """两个只读端点已注册且仅限会话 + workspace 头鉴权。"""
    schema = create_app().openapi()
    paths = schema["paths"]

    observation = paths["/api/v1/agent/operations/observation"]["get"]
    assert observation["operationId"] == "getAgentObservationSummary"
    assert observation["security"] == [{"SessionCookie": [], "WorkspaceHeader": []}]
    assert observation["responses"]["200"]["content"]["application/json"][
        "schema"
    ] == {"$ref": "#/components/schemas/AgentObservationSummaryResponse"}

    rollout = paths["/api/v1/agent/operations/rollout"]["get"]
    assert rollout["operationId"] == "getAgentRolloutState"
    assert rollout["security"] == [{"SessionCookie": [], "WorkspaceHeader": []}]
    assert rollout["responses"]["200"]["content"]["application/json"][
        "schema"
    ] == {"$ref": "#/components/schemas/AgentRolloutStateResponse"}


def test_operation_endpoints_require_authentication() -> None:
    """未登录时先鉴权并返回 401，说明路由已生效。"""
    client = TestClient(create_app())

    assert client.get("/api/v1/agent/operations/observation").status_code == 401
    assert client.get("/api/v1/agent/operations/rollout").status_code == 401


def _override_operation_service(
    monkeypatch: pytest.MonkeyPatch, tmp_path: Path
) -> None:
    """让 dishka 的 provider 解析到临时目录数据源，避免依赖真实运行时目录。"""
    service = _observation_service(tmp_path)
    monkeypatch.setattr(
        provider_module,
        "AgentOperationQueryService",
        lambda *args, **kwargs: service,
    )


def test_dev_observation_route_returns_empty_summary(
    monkeypatch: pytest.MonkeyPatch,
    tmp_path: Path,
) -> None:
    """开发模式下直达路由，空观测目录时返回 200 空摘要。"""
    monkeypatch.setenv("ARTIFEX_ENV", "development")
    monkeypatch.setenv("ARTIFEX_AUTH_MODE", "dev_auto_login")
    monkeypatch.setenv("ARTIFEX_AUTH_DEV_WORKSPACE_ID", "ws_default")
    monkeypatch.setenv("ARTIFEX_AUTH_DEV_ORGANIZATION_ID", "org_default")
    _override_operation_service(monkeypatch, tmp_path)
    client = TestClient(create_app(), client=("127.0.0.1", 50000))

    response = client.get(
        "/api/v1/agent/operations/observation",
        headers={"X-Workspace-ID": "ws_default"},
    )

    assert response.status_code == 200
    assert response.json()["data"]["total_records"] == 0


def test_dev_rollout_route_returns_default_shadow(
    monkeypatch: pytest.MonkeyPatch,
    tmp_path: Path,
) -> None:
    """开发模式下直达路由，无放量记录时返回默认 shadow 阶段。"""
    monkeypatch.setenv("ARTIFEX_ENV", "development")
    monkeypatch.setenv("ARTIFEX_AUTH_MODE", "dev_auto_login")
    monkeypatch.setenv("ARTIFEX_AUTH_DEV_WORKSPACE_ID", "ws_default")
    monkeypatch.setenv("ARTIFEX_AUTH_DEV_ORGANIZATION_ID", "org_default")
    _override_operation_service(monkeypatch, tmp_path)
    client = TestClient(create_app(), client=("127.0.0.1", 50000))

    response = client.get(
        "/api/v1/agent/operations/rollout",
        headers={"X-Workspace-ID": "ws_default"},
    )

    assert response.status_code == 200
    assert response.json()["data"]["stage"] == "shadow"
    assert response.json()["data"]["workspace_id"] == "ws_default"