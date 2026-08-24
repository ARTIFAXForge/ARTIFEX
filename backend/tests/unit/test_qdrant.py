import asyncio
from types import SimpleNamespace
from unittest.mock import AsyncMock, MagicMock, patch

from pydantic import SecretStr
import pytest
from qdrant_client import AsyncQdrantClient

from artifex.core.health import (
    LLM_HEALTH_PROFILES,
    HealthCheckService,
    format_health_report,
)
from artifex.core.settings import LLMProfileSettings, Settings
from artifex.ioc.container import create_container
from artifex.storage.qdrant import (
    QdrantClientManager,
    create_qdrant_client,
)
from tests.fakes import FakeStructuredLLMRuntime


def qdrant_settings(**overrides: object) -> Settings:
    values: dict[str, object] = {
        "_env_file": None,
        "neo4j_user": "neo4j",
        "neo4j_password": SecretStr("neo4j-secret"),
        "neo4j_db": "neo4j",
        "postgres_user": "artifex_user",
        "postgres_password": SecretStr("postgres-secret"),
        "postgres_db": "artifex_db",
        "qdrant_host": "localhost",
        "qdrant_port": 6333,
        "qdrant_grpc_port": None,
        "qdrant_prefer_grpc": False,
        "qdrant_https": False,
        "qdrant_api_key": None,
        "qdrant_timeout_seconds": 10,
    }
    values.update(overrides)
    return Settings(**values)


class _SettingsWithHealthProfiles:
    def __init__(
        self,
        settings: Settings,
        profiles: dict[str, LLMProfileSettings],
    ) -> None:
        self._settings = settings
        self._profiles = profiles

    def llm_profile(self, scenario: str) -> LLMProfileSettings:
        return self._profiles[scenario]

    def __getattr__(self, name: str) -> object:
        return getattr(self._settings, name)


def _health_settings(
    *,
    profiles: dict[str, LLMProfileSettings] | None = None,
    **profile_overrides: object,
) -> _SettingsWithHealthProfiles:
    default_values: dict[str, object] = {
        "base_url": "https://llm.example.com/v1",
        "api_key": "secret-key",
        "model": "test-model",
        "timeout_seconds": 60.0,
        "max_retries": 0,
        "temperature": 0.0,
    }
    default_values.update(profile_overrides)
    default = LLMProfileSettings(**default_values)
    return _SettingsWithHealthProfiles(
        qdrant_settings(),
        profiles or {scenario: default for scenario in LLM_HEALTH_PROFILES},
    )


@pytest.fixture
def isolated_settings_environment(monkeypatch: pytest.MonkeyPatch) -> None:
    env = {
        "ARTIFEX_NEO4J_URI": "bolt://graph.internal:7687",
        "ARTIFEX_NEO4J_USER": "neo4j",
        "ARTIFEX_NEO4J_PASSWORD": "neo4j-secret",
        "ARTIFEX_NEO4J_DB": "neo4j",
        "ARTIFEX_POSTGRES_HOST": "db.internal",
        "ARTIFEX_POSTGRES_USER": "artifex_user",
        "ARTIFEX_POSTGRES_PASSWORD": "postgres-secret",
        "ARTIFEX_POSTGRES_DB": "artifex_db",
        "ARTIFEX_QDRANT_HOST": "qdrant.internal",
        "ARTIFEX_QDRANT_PORT": "6333",
        "ARTIFEX_QDRANT_PREFER_GRPC": "false",
        "ARTIFEX_QDRANT_HTTPS": "false",
        "ARTIFEX_QDRANT_TIMEOUT_SECONDS": "10",
    }
    for name, value in env.items():
        monkeypatch.setenv(name, value)


def _make_mock_client() -> MagicMock:
    client = MagicMock(spec=AsyncQdrantClient)
    client.close = AsyncMock()
    return client


def test_create_qdrant_client_uses_configured_host_and_port() -> None:
    client = _make_mock_client()
    with patch(
        "artifex.storage.qdrant.database.AsyncQdrantClient",
        return_value=client,
    ) as constructor:
        result = create_qdrant_client(
            qdrant_settings(
                qdrant_host="qdrant.internal",
                qdrant_port=6334,
            )
        )

    assert isinstance(result, QdrantClientManager)
    assert result.client is client
    assert result.prefer_grpc is False
    constructor.assert_called_once()
    kwargs = constructor.call_args.kwargs
    assert kwargs["host"] == "qdrant.internal"
    assert kwargs["port"] == 6334
    assert kwargs["prefer_grpc"] is False
    assert "api_key" not in kwargs


def test_create_qdrant_client_passes_api_key_and_https() -> None:
    client = _make_mock_client()
    with patch(
        "artifex.storage.qdrant.database.AsyncQdrantClient",
        return_value=client,
    ) as constructor:
        result = create_qdrant_client(
            qdrant_settings(
                qdrant_host="vector.cloud",
                qdrant_port=6333,
                qdrant_https=True,
                qdrant_api_key=SecretStr("qdrant-cloud-key"),
            )
        )

    assert result.prefer_grpc is False
    kwargs = constructor.call_args.kwargs
    assert kwargs["host"] == "vector.cloud"
    assert kwargs["https"] is True
    assert kwargs["api_key"] == "qdrant-cloud-key"
    assert kwargs["timeout"] == 10.0


def test_create_qdrant_client_passes_false_https_with_api_key() -> None:
    client = _make_mock_client()
    with patch(
        "artifex.storage.qdrant.database.AsyncQdrantClient",
        return_value=client,
    ) as constructor:
        result = create_qdrant_client(
            qdrant_settings(
                qdrant_host="vector.internal",
                qdrant_port=6333,
                qdrant_https=False,
                qdrant_api_key=SecretStr("qdrant-internal-key"),
            )
        )

    assert result.prefer_grpc is False
    kwargs = constructor.call_args.kwargs
    assert kwargs["host"] == "vector.internal"
    assert kwargs["https"] is False
    assert kwargs["api_key"] == "qdrant-internal-key"


def test_create_qdrant_client_enables_grpc_when_configured() -> None:
    client = _make_mock_client()
    with patch(
        "artifex.storage.qdrant.database.AsyncQdrantClient",
        return_value=client,
    ) as constructor:
        result = create_qdrant_client(
            qdrant_settings(
                qdrant_grpc_port=6335,
                qdrant_prefer_grpc=True,
            )
        )

    assert result.prefer_grpc is True
    kwargs = constructor.call_args.kwargs
    assert kwargs["prefer_grpc"] is True
    assert kwargs["grpc_port"] == 6335


def test_create_qdrant_client_does_not_enable_grpc_without_port() -> None:
    client = _make_mock_client()
    with patch(
        "artifex.storage.qdrant.database.AsyncQdrantClient",
        return_value=client,
    ) as constructor:
        result = create_qdrant_client(
            qdrant_settings(
                qdrant_prefer_grpc=True,
            )
        )

    assert result.prefer_grpc is False
    kwargs = constructor.call_args.kwargs
    assert kwargs["prefer_grpc"] is False
    assert "grpc_port" not in kwargs


def test_qdrant_health_check_reports_collection_count() -> None:
    async def run() -> None:
        client = MagicMock(spec=AsyncQdrantClient)
        client.get_collections = AsyncMock(
            return_value=SimpleNamespace(
                collections=[object(), object(), object()],
            )
        )
        manager = QdrantClientManager(client=client, prefer_grpc=False)

        result = await manager.health_check()

        assert result == {
            "ok": True,
            "collection_count": 3,
            "transport": "http",
        }
        client.get_collections.assert_awaited_once_with()

    asyncio.run(run())


def test_qdrant_health_check_reports_grpc_transport() -> None:
    async def run() -> None:
        client = MagicMock(spec=AsyncQdrantClient)
        client.get_collections = AsyncMock(
            return_value=SimpleNamespace(
                collections=[],
            )
        )
        manager = QdrantClientManager(client=client, prefer_grpc=True)

        result = await manager.health_check()

        assert result["transport"] == "grpc"
        assert result["ok"] is True
        assert result["collection_count"] == 0

    asyncio.run(run())


def test_app_scope_provides_and_closes_qdrant_client(
    isolated_settings_environment: None,
) -> None:

    async def run() -> MagicMock:
        client = _make_mock_client()
        manager = QdrantClientManager(client=client, prefer_grpc=False)
        with patch(
            "artifex.ioc.provider.create_qdrant_client",
            return_value=manager,
        ):
            container = create_container()
            try:
                resolved = await container.get(QdrantClientManager)
                assert resolved is manager
            finally:
                await container.close()
        return client

    client = asyncio.run(run())
    client.close.assert_awaited_once_with()


def _mock_health_service_dependencies() -> tuple[
    MagicMock,
    MagicMock,
    MagicMock,
    FakeStructuredLLMRuntime,
    Settings,
]:
    session_factory = MagicMock()
    session_factory.return_value.__aenter__ = AsyncMock(
        return_value=MagicMock(
            execute=AsyncMock(
                return_value=MagicMock(
                    scalar_one=MagicMock(return_value=1),
                )
            ),
        ),
    )
    session_factory.return_value.__aexit__ = AsyncMock(return_value=False)
    neo4j_driver = MagicMock()
    neo4j_driver.execute_query = AsyncMock(
        return_value=SimpleNamespace(
            records=[{"value": 1}],
        )
    )
    qdrant_manager = MagicMock(spec=QdrantClientManager)
    qdrant_manager.health_check = AsyncMock(
        return_value={
            "ok": True,
            "collection_count": 0,
            "transport": "http",
        }
    )
    llm_runtime = FakeStructuredLLMRuntime(model_name="mock-model")
    settings = qdrant_settings()
    return session_factory, neo4j_driver, qdrant_manager, llm_runtime, settings


def test_check_dependencies_includes_vector_store() -> None:
    async def run() -> None:
        (
            session_factory,
            neo4j_driver,
            qdrant_manager,
            llm_runtime,
            settings,
        ) = _mock_health_service_dependencies()
        service = HealthCheckService(
            session_factory=session_factory,
            neo4j_driver=neo4j_driver,
            qdrant_manager=qdrant_manager,
            llm_runtime=llm_runtime,
            settings=settings,
        )
        report = await service.check_dependencies()

        assert report["status"] == "ok"
        assert "vector_store" in report["dependencies"]
        vector = report["dependencies"]["vector_store"]
        assert vector["status"] == "ok"
        assert vector["collections"] == 0
        assert vector["transport"] == "http"
        qdrant_manager.health_check.assert_awaited_once_with()

    asyncio.run(run())


def test_llm_health_check_is_cached_between_dependency_probes() -> None:
    async def run() -> None:
        (
            session_factory,
            neo4j_driver,
            qdrant_manager,
            llm_runtime,
            settings,
        ) = _mock_health_service_dependencies()
        service = HealthCheckService(
            session_factory=session_factory,
            neo4j_driver=neo4j_driver,
            qdrant_manager=qdrant_manager,
            llm_runtime=llm_runtime,
            settings=settings,
        )
        first = await service.check_llm()
        second = await service.check_llm()

        assert first == second
        assert llm_runtime.calls == [
            {
                "prompt": "Reply with exactly: OK",
                "model_settings": {
                    "temperature": 0.0,
                    "max_tokens": 128,
                    "timeout": 10.0,
                },
            }
        ]

    asyncio.run(run())


def test_llm_health_check_reports_each_configured_profile() -> None:
    async def run() -> None:
        (
            session_factory,
            neo4j_driver,
            qdrant_manager,
            _llm_runtime,
            _settings,
        ) = _mock_health_service_dependencies()
        profiles = {
            scenario: LLMProfileSettings(
                base_url=f"https://{scenario.replace('_', '-')}.example.com/v1",
                api_key="secret-key",
                model=f"{scenario}-model",
                timeout_seconds=60.0,
                max_retries=0,
                temperature=0.0,
            )
            for scenario in LLM_HEALTH_PROFILES
        }
        settings = _health_settings(profiles=profiles)
        runtimes = {
            scenario: FakeStructuredLLMRuntime(model_name=f"{scenario}-model")
            for scenario in LLM_HEALTH_PROFILES
        }
        service = HealthCheckService(
            session_factory=session_factory,
            neo4j_driver=neo4j_driver,
            qdrant_manager=qdrant_manager,
            llm_runtimes=runtimes,
            settings=settings,  # type: ignore[arg-type]
        )

        report = await service.check_dependencies()
        llm = report["dependencies"]["llm"]

        assert report["status"] == "ok"
        assert set(llm["profiles"]) == set(LLM_HEALTH_PROFILES)
        assert {
            profile: llm["profiles"][profile]["model"]
            for profile in LLM_HEALTH_PROFILES
        } == {scenario: f"{scenario}-model" for scenario in LLM_HEALTH_PROFILES}
        formatted = format_health_report(report)
        assert "llm.agent_planner" in formatted
        assert "llm.job_extraction" in formatted
        assert "llm.resume_extraction" in formatted
        assert all(runtime.calls for runtime in runtimes.values())

        second_report = await service.check_dependencies()
        assert second_report["dependencies"]["llm"] == llm
        assert all(len(runtime.calls) == 1 for runtime in runtimes.values())

    asyncio.run(run())


def test_llm_health_check_probes_shared_route_once() -> None:
    async def run() -> None:
        (
            session_factory,
            neo4j_driver,
            qdrant_manager,
            _llm_runtime,
            _settings,
        ) = _mock_health_service_dependencies()
        profiles = {
            scenario: LLMProfileSettings(
                base_url="https://llm.example.com/v1/",
                api_key="shared-secret",
                model=f"{scenario}-model",
                timeout_seconds=30.0 + index,
                max_retries=index,
                temperature=index / 10,
                body={"profile": scenario},
            )
            for index, scenario in enumerate(LLM_HEALTH_PROFILES)
        }
        runtimes = {
            scenario: FakeStructuredLLMRuntime(model_name=f"{scenario}-model")
            for scenario in LLM_HEALTH_PROFILES
        }
        service = HealthCheckService(
            session_factory=session_factory,
            neo4j_driver=neo4j_driver,
            qdrant_manager=qdrant_manager,
            llm_runtimes=runtimes,
            settings=_health_settings(profiles=profiles),  # type: ignore[arg-type]
        )

        report = await service.check_dependencies()
        profiles = report["dependencies"]["llm"]["profiles"]

        assert report["status"] == "ok"
        assert all(status["status"] == "ok" for status in profiles.values())
        assert sum(len(runtime.calls) for runtime in runtimes.values()) == 1
        assert len(runtimes["job_extraction"].calls) == 1

    asyncio.run(run())


def test_llm_health_check_marks_only_failed_profile_and_aggregate() -> None:
    async def run() -> None:
        (
            session_factory,
            neo4j_driver,
            qdrant_manager,
            _llm_runtime,
            _settings,
        ) = _mock_health_service_dependencies()
        failed_runtime = FakeStructuredLLMRuntime(model_name="job-extraction-model")
        failed_runtime.complete_text = AsyncMock(
            side_effect=ConnectionError("job provider refused"),
        )
        runtimes = {
            scenario: FakeStructuredLLMRuntime(model_name=f"{scenario}-model")
            for scenario in LLM_HEALTH_PROFILES
        }
        runtimes["job_extraction"] = failed_runtime
        profiles = {
            scenario: LLMProfileSettings(
                base_url="https://llm.example.com/v1",
                api_key=f"{scenario}-secret",
                model=f"{scenario}-model",
                timeout_seconds=60.0,
                max_retries=0,
                temperature=0.0,
            )
            for scenario in LLM_HEALTH_PROFILES
        }
        service = HealthCheckService(
            session_factory=session_factory,
            neo4j_driver=neo4j_driver,
            qdrant_manager=qdrant_manager,
            llm_runtimes=runtimes,
            settings=_health_settings(profiles=profiles),  # type: ignore[arg-type]
        )

        report = await service.check_dependencies()
        profiles = report["dependencies"]["llm"]["profiles"]

        assert report["status"] == "unhealthy"
        assert report["dependencies"]["llm"]["status"] == "error"
        assert profiles["agent_planner"]["status"] == "ok"
        assert profiles["resume_extraction"]["status"] == "ok"
        assert profiles["job_extraction"] == {
            "status": "error",
            "latency_ms": profiles["job_extraction"]["latency_ms"],
            "error": "ConnectionError",
        }

    asyncio.run(run())


def test_llm_health_check_disables_siliconflow_thinking() -> None:
    async def run() -> None:
        (
            session_factory,
            neo4j_driver,
            qdrant_manager,
            llm_runtime,
            _settings,
        ) = _mock_health_service_dependencies()
        settings = _health_settings(
            base_url="https://api.siliconflow.cn/v1",
            model="Qwen/Qwen3.5-35B-A3B",
            thinking_enabled=False,
        )
        service = HealthCheckService(
            session_factory=session_factory,
            neo4j_driver=neo4j_driver,
            qdrant_manager=qdrant_manager,
            llm_runtime=llm_runtime,
            settings=settings,  # type: ignore[arg-type]
        )

        result = await service.check_llm()

        assert result["status"] == "ok"
        assert llm_runtime.calls == [
            {
                "prompt": "Reply with exactly: OK",
                "model_settings": {
                    "temperature": 0.0,
                    "extra_body": {"enable_thinking": False},
                    "max_tokens": 128,
                    "timeout": 10.0,
                },
            }
        ]

    asyncio.run(run())


def test_llm_health_check_preserves_configured_mandatory_reasoning() -> None:
    async def run() -> None:
        (
            session_factory,
            neo4j_driver,
            qdrant_manager,
            llm_runtime,
            _settings,
        ) = _mock_health_service_dependencies()
        settings = _health_settings(
            base_url="https://openrouter.ai/api/v1",
            model="vendor/custom-reasoner",
            reasoning_effort="max",
            supported_reasoning_efforts=("low", "high", "max"),
        )
        service = HealthCheckService(
            session_factory=session_factory,
            neo4j_driver=neo4j_driver,
            qdrant_manager=qdrant_manager,
            llm_runtime=llm_runtime,
            settings=settings,  # type: ignore[arg-type]
        )

        result = await service.check_llm()

        assert result["status"] == "ok"
        assert llm_runtime.calls == [
            {
                "prompt": "Reply with exactly: OK",
                "model_settings": {
                    "temperature": 0.0,
                    "extra_body": {"reasoning": {"effort": "max"}},
                    "max_tokens": 128,
                    "timeout": 10.0,
                },
            }
        ]

    asyncio.run(run())


def test_llm_health_check_preserves_configured_reasoning_strength() -> None:
    async def run() -> None:
        (
            session_factory,
            neo4j_driver,
            qdrant_manager,
            llm_runtime,
            _settings,
        ) = _mock_health_service_dependencies()
        settings = _health_settings(
            base_url="https://api.deepseek.com",
            api_key="agent-secret",
            model="deepseek-v4-flash",
            reasoning_effort="max",
        )
        service = HealthCheckService(
            session_factory=session_factory,
            neo4j_driver=neo4j_driver,
            qdrant_manager=qdrant_manager,
            llm_runtime=llm_runtime,
            settings=settings,  # type: ignore[arg-type]
        )

        result = await service.check_llm()

        assert result["status"] == "ok"
        assert llm_runtime.calls == [
            {
                "prompt": "Reply with exactly: OK",
                "model_settings": {
                    "temperature": 0.0,
                    "reasoning_effort": "max",
                    "extra_body": {"thinking": {"type": "enabled"}},
                    "max_tokens": 128,
                    "timeout": 10.0,
                },
            }
        ]

    asyncio.run(run())


def test_check_qdrant_returns_error_on_timeout() -> None:
    async def run() -> None:
        (
            session_factory,
            neo4j_driver,
            qdrant_manager,
            llm_runtime,
            settings,
        ) = _mock_health_service_dependencies()
        qdrant_manager.health_check = AsyncMock(
            side_effect=TimeoutError("timed out"),
        )
        service = HealthCheckService(
            session_factory=session_factory,
            neo4j_driver=neo4j_driver,
            qdrant_manager=qdrant_manager,
            llm_runtime=llm_runtime,
            settings=settings,
        )
        result = await service.check_qdrant()

        assert result["status"] == "error"
        assert result["error"] == "TimeoutError"
        assert isinstance(result["latency_ms"], float)

    asyncio.run(run())


def test_check_qdrant_returns_error_on_connection_failure() -> None:
    async def run() -> None:
        (
            session_factory,
            neo4j_driver,
            qdrant_manager,
            llm_runtime,
            settings,
        ) = _mock_health_service_dependencies()
        qdrant_manager.health_check = AsyncMock(
            side_effect=ConnectionError("refused"),
        )
        service = HealthCheckService(
            session_factory=session_factory,
            neo4j_driver=neo4j_driver,
            qdrant_manager=qdrant_manager,
            llm_runtime=llm_runtime,
            settings=settings,
        )
        result = await service.check_qdrant()

        assert result["status"] == "error"
        assert result["error"] == "ConnectionError"
        assert isinstance(result["latency_ms"], float)

    asyncio.run(run())


def test_check_dependencies_marks_unhealthy_when_qdrant_fails() -> None:
    async def run() -> None:
        (
            session_factory,
            neo4j_driver,
            qdrant_manager,
            llm_runtime,
            settings,
        ) = _mock_health_service_dependencies()
        qdrant_manager.health_check = AsyncMock(
            side_effect=ConnectionError("refused"),
        )
        service = HealthCheckService(
            session_factory=session_factory,
            neo4j_driver=neo4j_driver,
            qdrant_manager=qdrant_manager,
            llm_runtime=llm_runtime,
            settings=settings,
        )
        report = await service.check_dependencies()

        assert report["status"] == "unhealthy"
        assert report["dependencies"]["vector_store"]["status"] == "error"
        assert report["dependencies"]["vector_store"]["error"] == "ConnectionError"

    asyncio.run(run())
