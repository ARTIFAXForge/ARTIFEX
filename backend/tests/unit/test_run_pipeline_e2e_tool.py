from __future__ import annotations

import asyncio
import ast
from datetime import UTC, datetime
from decimal import Decimal
import importlib.util
import json
from pathlib import Path
import sys
from types import ModuleType, SimpleNamespace
from unittest.mock import AsyncMock

import pytest


ROOT = Path(__file__).resolve().parents[3]
TOOL_PATH = ROOT / "backend" / "tools" / "run_extraction_e2e.py"


def load_tool() -> ModuleType:
    spec = importlib.util.spec_from_file_location(
        "run_pipeline_e2e_tool",
        TOOL_PATH,
    )
    assert spec is not None and spec.loader is not None
    module = importlib.util.module_from_spec(spec)
    sys.modules[spec.name] = module
    spec.loader.exec_module(module)
    return module


def test_module_header_documents_usage_and_automatic_cleanup() -> None:
    tool = load_tool()

    assert tool.__doc__ is not None
    assert "使用方法" in tool.__doc__
    assert "clear_graph.py" in tool.__doc__
    assert "clear_database.py" in tool.__doc__
    assert "会删除既有业务数据" in tool.__doc__
    assert "最终失败率" in tool.__doc__
    assert "平均每条处理时间" in tool.__doc__
    assert "JSONL" in tool.__doc__
    assert "不会从 Label Studio 获取" in tool.__doc__
    assert "--source-license" in tool.__doc__
    assert "默认不声明许可证且标为低可信" in tool.__doc__


@pytest.mark.parametrize(
    "filename,command",
    [
        ("clear_database.py", "uv run python tools/clear_database.py"),
        ("clear_graph.py", "uv run python tools/clear_graph.py"),
    ],
)
def test_cleanup_script_headers_document_usage(
    filename: str,
    command: str,
) -> None:
    source = (TOOL_PATH.parent / filename).read_text(encoding="utf-8")
    module_doc = ast.get_docstring(ast.parse(source))

    assert module_doc is not None
    assert "使用方法" in module_doc
    assert command in module_doc
    assert "run_pipeline_e2e.py" in module_doc


def test_pipeline_e2e_has_no_review_transition_helper() -> None:
    tool = load_tool()

    assert not hasattr(tool, "actions_to_publish")
    assert not hasattr(tool, "publish_resource")


@pytest.mark.parametrize("environment", ["production", " PROD ", "Production"])
def test_production_guard_rejects_write_test(environment: str) -> None:
    tool = load_tool()

    with pytest.raises(tool.PipelineE2EError, match="不能在生产环境"):
        tool.assert_non_production(environment)


def test_clear_test_datastores_clears_graph_before_postgres(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    tool = load_tool()
    events: list[str] = []
    graph_counts = iter(((608, 1012), (0, 0)))
    postgres_counts = iter(
        (
            {"jobs": 50, "skills": 292},
            {"jobs": 0, "skills": 0},
        )
    )

    class FakeGraphDriver:
        async def verify_connectivity(self) -> None:
            events.append("graph.verify")

        async def close(self) -> None:
            events.append("graph.close")

    class FakePostgresEngine:
        async def dispose(self) -> None:
            events.append("postgres.dispose")

    async def get_graph_counts(
        _driver: object,
        database: str,
    ) -> tuple[int, int]:
        assert database == "neo4j-test"
        events.append("graph.count")
        return next(graph_counts)

    async def clear_graph(_driver: object, database: str) -> None:
        assert database == "neo4j-test"
        events.append("graph.clear")

    async def get_database_information(
        _engine: object,
        schema: str,
    ) -> tuple[str, list[str]]:
        assert schema == "public"
        events.append("postgres.info")
        return "artifex_test", ["jobs", "skills"]

    async def count_table_rows(
        _engine: object,
        schema: str,
        table_names: list[str],
    ) -> dict[str, int]:
        assert schema == "public"
        assert table_names == ["jobs", "skills"]
        events.append("postgres.count")
        return next(postgres_counts)

    async def truncate_tables(
        _engine: object,
        schema: str,
        table_names: list[str],
        *,
        cascade: bool,
    ) -> None:
        assert schema == "public"
        assert table_names == ["jobs", "skills"]
        assert cascade is False
        events.append("postgres.truncate")

    clear_database_tool = SimpleNamespace(
        DEFAULT_SCHEMA="public",
        count_table_rows=count_table_rows,
        get_database_information=get_database_information,
        truncate_tables=truncate_tables,
    )
    clear_graph_tool = SimpleNamespace(
        clear_graph=clear_graph,
        get_graph_counts=get_graph_counts,
    )
    monkeypatch.setattr(
        tool,
        "_load_cleanup_tools",
        lambda: (clear_database_tool, clear_graph_tool),
    )
    monkeypatch.setattr(
        tool,
        "create_neo4j_driver",
        lambda _settings: FakeGraphDriver(),
    )
    monkeypatch.setattr(
        tool,
        "create_postgres_engine",
        lambda _settings: FakePostgresEngine(),
    )

    result = asyncio.run(
        tool.clear_test_datastores(
            SimpleNamespace(
                environment="test",
                neo4j_db="neo4j-test",
            )
        )
    )

    assert events == [
        "graph.verify",
        "graph.count",
        "graph.clear",
        "graph.count",
        "graph.close",
        "postgres.info",
        "postgres.count",
        "postgres.truncate",
        "postgres.count",
        "postgres.dispose",
    ]
    assert result["order"] == ["neo4j", "postgres"]
    assert result["neo4j"]["nodes_before"] == 608
    assert result["neo4j"]["nodes_after"] == 0
    assert result["postgres"]["rows_before"] == 342
    assert result["postgres"]["rows_after"] == 0


def test_clear_test_datastores_stops_when_graph_cleanup_is_incomplete(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    tool = load_tool()
    graph_counts = iter(((3, 4), (1, 0)))

    class FakeGraphDriver:
        async def verify_connectivity(self) -> None:
            return None

        async def close(self) -> None:
            return None

    async def get_graph_counts(
        _driver: object,
        _database: str,
    ) -> tuple[int, int]:
        return next(graph_counts)

    async def clear_graph(_driver: object, _database: str) -> None:
        return None

    monkeypatch.setattr(
        tool,
        "_load_cleanup_tools",
        lambda: (
            SimpleNamespace(),
            SimpleNamespace(
                clear_graph=clear_graph,
                get_graph_counts=get_graph_counts,
            ),
        ),
    )
    monkeypatch.setattr(
        tool,
        "create_neo4j_driver",
        lambda _settings: FakeGraphDriver(),
    )
    monkeypatch.setattr(
        tool,
        "create_postgres_engine",
        lambda _settings: pytest.fail("Neo4j 清库未通过时不应开始清理 PostgreSQL"),
    )

    with pytest.raises(tool.PipelineE2EError, match="Neo4j 清库校验失败"):
        asyncio.run(
            tool.clear_test_datastores(
                SimpleNamespace(
                    environment="test",
                    neo4j_db="neo4j-test",
                )
            )
        )


def test_normalize_jsonl_record_uses_annotation_text_unchanged() -> None:
    tool = load_tool()

    item = tool.normalize_job_input(
        {
            "annotation_text": "GIS开发工程师\n负责 GIS 系统开发。",
            "company": "Example",
        },
        run_id="run-001",
        index=0,
    )

    assert item == {
        "external_id": "artifex-pipeline-e2e-run-001-0001",
        "raw_jd": "GIS开发工程师\n负责 GIS 系统开发。",
    }


def test_build_job_from_jsonl_keeps_supported_fields_and_original_text(
    tmp_path: Path,
) -> None:
    tool = load_tool()
    input_path = tmp_path / "job.jsonl"
    input_path.write_text(
        json.dumps(
            {
                "external_id": "caller-value",
                "title": "数据工程师",
                "raw_text": "使用 Python 构建数据管道。",
                "company": "Example",
                "location": "Shanghai",
                "ignored": "not forwarded",
            },
            ensure_ascii=False,
        )
        + "\n",
        encoding="utf-8",
    )

    items, metadata = tool.build_job_inputs("run-002", input_path)

    assert items == [
        {
            "external_id": "artifex-pipeline-e2e-run-002-0001",
            "raw_jd": "数据工程师\n使用 Python 构建数据管道。",
        }
    ]
    assert metadata["kind"] == "jsonl"
    assert metadata["line_count"] == 1
    assert metadata["selected_count"] == 1


def test_build_job_inputs_supports_legacy_json_and_validates_jsonl_records(
    tmp_path: Path,
) -> None:
    tool = load_tool()
    legacy_path = tmp_path / "jobs.json"
    legacy_path.write_text(
        json.dumps(
            [
                {"raw_text": "旧版数据工程师\n负责数据管道"},
                {"raw_text": "旧版后端工程师\n负责 API 开发"},
            ],
            ensure_ascii=False,
        ),
        encoding="utf-8",
    )

    items, metadata = tool.build_job_inputs("run-003", legacy_path)

    assert [item["raw_jd"] for item in items] == [
        "旧版数据工程师\n负责数据管道",
        "旧版后端工程师\n负责 API 开发",
    ]
    assert metadata["kind"] == "legacy_json"
    assert metadata["line_count"] == 2

    input_path = tmp_path / "jobs.jsonl"
    input_path.write_text(
        "[{}]\n",
        encoding="utf-8",
    )

    with pytest.raises(tool.PipelineE2EError, match="第 1 行必须是 JSON 对象"):
        tool.build_job_inputs("run-003", input_path)

    input_path.write_text("not-json\n", encoding="utf-8")
    with pytest.raises(tool.PipelineE2EError, match="第 1 行不是有效 JSON"):
        tool.build_job_inputs("run-003", input_path)

    unsupported_path = tmp_path / "jobs.txt"
    unsupported_path.write_text("{}\n", encoding="utf-8")
    with pytest.raises(tool.PipelineE2EError, match=r"只能是 \.jsonl 或旧版 \.json"):
        tool.build_job_inputs("run-003", unsupported_path)


def test_output_directory_is_unique_and_never_overwritten(
    tmp_path: Path,
) -> None:
    tool = load_tool()

    output = tool.create_output_directory(tmp_path, "run-001")
    (output / "existing.txt").write_text("preserve", encoding="utf-8")

    with pytest.raises(tool.PipelineE2EError, match="拒绝覆盖"):
        tool.create_output_directory(tmp_path, "run-001")
    assert (output / "existing.txt").read_text(encoding="utf-8") == "preserve"


def test_pipeline_restores_identity_and_fields_before_app_and_import(
    monkeypatch: pytest.MonkeyPatch,
    tmp_path: Path,
) -> None:
    tool = load_tool()
    events: list[str] = []
    source_request: dict[str, object] = {}
    expected_preflight = {
        "postgres_database": "artifex_e2e",
        "postgres_revisions": ["head"],
        "identity_root": {
            "organization_id": "org_default",
            "workspace_id": "ws_default",
        },
        "field_seed": {"published": 31},
        "neo4j_database": "neo4j-e2e",
        "neo4j_revision": "head",
    }

    class StopAfterImportSubmission(RuntimeError):
        pass

    async def fake_clear(_settings: object) -> dict[str, object]:
        events.append("clear")
        return {
            "neo4j": {
                "nodes_before": 0,
                "relationships_before": 0,
            },
            "postgres": {"table_count": 1, "rows_before": 0},
        }

    async def fake_prepare(_settings: object) -> dict[str, object]:
        events.append("prepare-and-seed")
        return expected_preflight

    def fake_create_app() -> object:
        events.append("app-created")
        return object()

    class FakeTestClient:
        def __init__(
            self,
            _app: object,
            *,
            client: tuple[str, int],
        ) -> None:
            assert client == ("127.0.0.1", 50000)
            events.append("client-created")

        def __enter__(self) -> object:
            events.append("app-lifespan-entered")
            return object()

        def __exit__(self, *_args: object) -> None:
            events.append("app-lifespan-exited")

    class FakeApiRecorder:
        def __init__(self, _client: object) -> None:
            self.records: list[dict[str, object]] = []

        def request(
            self,
            method: str,
            path: str,
            **kwargs: object,
        ) -> dict[str, object]:
            if path == "/api/v1/health/dependencies":
                events.append("health")
                return {
                    "dependencies": {
                        name: {"status": "ok"} for name in ("postgres", "neo4j", "llm")
                    }
                }
            assert method == "POST"
            assert path == "/api/v1/data-sources"
            source_request.update(kwargs["json_body"])
            events.append("source-created")
            return {"source_id": "source-e2e"}

    def fake_run_import_attempts(*_args: object, **_kwargs: object) -> object:
        events.append("import-submitted")
        raise StopAfterImportSubmission

    monkeypatch.setattr(tool, "clear_test_datastores", fake_clear)
    monkeypatch.setattr(tool, "prepare_datastores", fake_prepare)
    monkeypatch.setattr(tool, "create_app", fake_create_app)
    monkeypatch.setattr(tool, "TestClient", FakeTestClient)
    monkeypatch.setattr(tool, "ApiRecorder", FakeApiRecorder)
    monkeypatch.setattr(tool, "run_import_attempts", fake_run_import_attempts)
    settings = SimpleNamespace(
        environment="development",
        postgres_host="localhost",
        postgres_port=5432,
        postgres_db="artifex_e2e",
        neo4j_db="neo4j-e2e",
        llm_profile=lambda _scenario: SimpleNamespace(model="test-model"),
    )
    args = SimpleNamespace(
        max_import_attempts=1,
        timeout_seconds=10.0,
        poll_interval=0.1,
        source_license="CC-BY-4.0",
        source_trust_level="medium",
    )

    with pytest.raises(StopAfterImportSubmission):
        tool.run_pipeline(
            args,
            settings,
            "run-order",
            tmp_path,
            [{"external_id": "job-1", "title": "A", "raw_text": "A"}],
            {"kind": "jsonl", "selected_count": 1},
        )

    assert events == [
        "clear",
        "prepare-and-seed",
        "app-created",
        "client-created",
        "app-lifespan-entered",
        "health",
        "source-created",
        "import-submitted",
        "app-lifespan-exited",
    ]
    report = json.loads((tmp_path / "report.json").read_text(encoding="utf-8"))
    assert report["preflight"] == expected_preflight
    assert source_request["license"] == "CC-BY-4.0"
    assert source_request["trust_level"] == "medium"


def test_default_workspace_root_is_recreated_before_field_seed() -> None:
    tool = load_tool()
    statements: list[str] = []

    class FakeMappings:
        @staticmethod
        def one_or_none() -> dict[str, str]:
            return {
                "organization_id": "org_default",
                "workspace_id": "ws_default",
            }

    class FakeResult:
        @staticmethod
        def mappings() -> FakeMappings:
            return FakeMappings()

    class FakeConnection:
        async def execute(
            self,
            statement: object,
            parameters: dict[str, str],
        ) -> FakeResult:
            statements.append(" ".join(str(statement).split()))
            assert parameters
            return FakeResult()

    class FakeTransaction:
        async def __aenter__(self) -> FakeConnection:
            return FakeConnection()

        async def __aexit__(self, *_args: object) -> None:
            return None

    class FakeEngine:
        @staticmethod
        def begin() -> FakeTransaction:
            return FakeTransaction()

    result = asyncio.run(tool._ensure_default_workspace_root(FakeEngine()))

    assert result == {
        "organization_id": "org_default",
        "workspace_id": "ws_default",
    }
    assert len(statements) == 3
    assert statements[0].startswith("INSERT INTO organizations")
    assert statements[1].startswith("INSERT INTO workspaces")
    assert statements[2].startswith("SELECT organization.organization_id")


def test_json_conversion_preserves_precision_and_binary_data() -> None:
    tool = load_tool()

    value = tool.to_json_value(
        {
            "decimal": Decimal("0.123400"),
            "timestamp": datetime(2026, 7, 29, 12, 0, tzinfo=UTC),
            "binary": b"\x00\xff",
        }
    )

    assert value == {
        "decimal": "0.123400",
        "timestamp": "2026-07-29T12:00:00+00:00",
        "binary": {"$encoding": "base64", "$value": "AP8="},
    }


def test_visualization_export_scopes_read_all_nodes_to_workspace() -> None:
    tool = load_tool()

    class FakeResult:
        def __aiter__(self) -> FakeResult:
            return self

        async def __anext__(self) -> object:
            raise StopAsyncIteration

    class FakeTransaction:
        def __init__(self) -> None:
            self.query: str | None = None
            self.parameters: dict[str, str] | None = None

        async def run(
            self,
            query: str,
            *,
            parameters: dict[str, str],
        ) -> FakeResult:
            self.query = query
            self.parameters = parameters
            return FakeResult()

    transaction = FakeTransaction()

    nodes = asyncio.run(
        tool.read_visualization_nodes(
            transaction,
            workspace_id="ws_e2e",
        )
    )

    assert nodes == []
    assert transaction.query is not None
    assert "$workspace_id" in transaction.query
    assert transaction.parameters == {"workspace_id": "ws_e2e"}


def test_processing_metrics_report_failure_rate_and_average_time() -> None:
    tool = load_tool()

    metrics = tool.build_processing_metrics(
        total_items=4,
        succeeded_items=3,
        import_duration_seconds=10.0,
        attempts=[
            {"submitted_count": 4},
            {"submitted_count": 1},
        ],
    )

    assert metrics == {
        "total_items": 4,
        "succeeded_items": 3,
        "failed_items": 1,
        "failure_rate": 0.25,
        "failure_rate_percent": 25.0,
        "import_duration_seconds": 10.0,
        "average_processing_seconds_per_item": 2.5,
        "attempt_count": 2,
        "attempted_items_including_retries": 5,
        "retried_items": 1,
        "failure_rate_basis": "final_unique_input_items",
        "average_time_basis": (
            "import_wall_clock_seconds_per_original_item_including_retries"
        ),
    }
    assert tool.format_processing_metrics(metrics) == (
        "成功 3 条，失败 1 条，最终失败率 25.00%；导入耗时 10.000 秒，平均 2.500 秒/条"
    )

    with pytest.raises(tool.PipelineE2EError, match="成功条数不合法"):
        tool.build_processing_metrics(
            total_items=4,
            succeeded_items=5,
            import_duration_seconds=10.0,
            attempts=[],
        )


def test_wait_for_import_loads_all_500_terminal_items() -> None:
    tool = load_tool()

    class FakeApi:
        def __init__(self) -> None:
            self.item_pages: list[int] = []

        def request(self, method: str, path: str) -> dict[str, object]:
            assert method == "GET"
            if path == "/api/v1/imports/task_500":
                return {"status": "succeeded", "progress": 1.0}
            prefix = "/api/v1/imports/task_500/items?page="
            assert path.startswith(prefix)
            page = int(path.removeprefix(prefix).split("&", maxsplit=1)[0])
            assert path.endswith("&page_size=100")
            self.item_pages.append(page)
            start = (page - 1) * 100
            stop = min(start + 100, 500)
            return {
                "items": [
                    {
                        "item_id": index + 1,
                        "external_id": f"job-{index + 1}",
                        "status": "succeeded",
                    }
                    for index in range(start, stop)
                ],
                "page": page,
                "page_size": 100,
                "total": 500,
                "has_next": stop < 500,
            }

    api = FakeApi()

    task, items = tool.wait_for_import(
        api,
        "task_500",
        timeout_seconds=10,
        poll_interval=0.1,
    )

    assert task["status"] == "succeeded"
    assert api.item_pages == [1, 2, 3, 4, 5]
    assert items["total"] == 500
    assert items["pages_fetched"] == 5
    assert len(items["items"]) == 500
    assert items["items"][0]["item_id"] == 1
    assert items["items"][-1]["item_id"] == 500


def test_wait_for_import_recovers_from_transient_postgres_get_failures(
    monkeypatch: pytest.MonkeyPatch,
    capsys: pytest.CaptureFixture[str],
) -> None:
    tool = load_tool()
    transient_errors = [
        tool.SQLAlchemyOperationalError(
            "SELECT import_task",
            {},
            tool.PsycopgOperationalError(
                "server closed the connection unexpectedly"
            ),
            connection_invalidated=False,
        ),
        tool.PsycopgOperationalError("connection failed: network is unreachable"),
    ]

    class FakeResponse:
        status_code = 200
        text = ""

        def __init__(self, data: dict[str, object]) -> None:
            self._data = data

        def json(self) -> dict[str, object]:
            return {"success": True, "data": self._data}

    class FakeClient:
        def __init__(self) -> None:
            self.calls: list[tuple[str, str]] = []

        def request(
            self,
            method: str,
            path: str,
            *,
            json: object,
        ) -> FakeResponse:
            del json
            self.calls.append((method, path))
            if transient_errors:
                raise transient_errors.pop(0)
            if path.endswith("/items?page=1&page_size=100"):
                return FakeResponse(
                    {
                        "items": [
                            {
                                "item_id": 1,
                                "external_id": "job-1",
                                "status": "succeeded",
                            }
                        ],
                        "page": 1,
                        "page_size": 100,
                        "total": 1,
                        "has_next": False,
                    }
                )
            return FakeResponse({"status": "succeeded", "progress": 1.0})

    sleeps: list[float] = []
    monkeypatch.setattr(tool.time, "sleep", sleeps.append)
    client = FakeClient()
    api = tool.ApiRecorder(client)

    task, items = tool.wait_for_import(
        api,
        "task_recovery",
        timeout_seconds=10,
        poll_interval=0.25,
    )

    assert task["status"] == "succeeded"
    assert items["total"] == 1
    assert sleeps == [0.25, 0.5]
    assert [method for method, _path in client.calls] == ["GET"] * 4
    retry_records = [
        record
        for record in api.records
        if record["response"].get("retryable_transport_error") is not None
    ]
    assert len(retry_records) == 2
    assert retry_records[-1]["response"]["retryable_transport_error"][
        "consecutive_failures"
    ] == 2
    output = capsys.readouterr().out
    assert "连续失败=1" in output
    assert "连续失败=2" in output
    assert "PostgreSQL 连接已恢复" in output


def test_wait_for_import_does_not_retry_non_connection_operational_error(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    tool = load_tool()
    error = tool.SQLAlchemyOperationalError(
        "SELECT import_task",
        {},
        tool.PsycopgOperationalError("disk full"),
        connection_invalidated=False,
    )

    class FakeApi:
        calls = 0

        def request(self, method: str, path: str) -> dict[str, object]:
            del method, path
            self.calls += 1
            raise error

    sleeps: list[float] = []
    monkeypatch.setattr(tool.time, "sleep", sleeps.append)
    api = FakeApi()

    with pytest.raises(tool.SQLAlchemyOperationalError) as raised:
        tool.wait_for_import(
            api,
            "task_non_transient",
            timeout_seconds=10,
            poll_interval=0.25,
        )

    assert raised.value is error
    assert api.calls == 1
    assert sleeps == []


@pytest.mark.parametrize("error_type", [ValueError, RuntimeError])
def test_wait_for_import_does_not_swallow_business_or_schema_errors(
    error_type: type[Exception],
) -> None:
    tool = load_tool()
    error = error_type("invalid import response")

    class FakeApi:
        calls = 0

        def request(self, method: str, path: str) -> dict[str, object]:
            del method, path
            self.calls += 1
            raise error

    api = FakeApi()

    with pytest.raises(error_type) as raised:
        tool.wait_for_import(
            api,
            "task_invalid_response",
            timeout_seconds=10,
            poll_interval=0.25,
        )

    assert raised.value is error
    assert api.calls == 1


def test_wait_for_import_transient_retries_do_not_extend_overall_timeout(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    tool = load_tool()
    error = tool.PsycopgOperationalError(
        "connection failed: server closed the connection unexpectedly"
    )

    class FakeApi:
        calls = 0

        def request(self, method: str, path: str) -> dict[str, object]:
            del method, path
            self.calls += 1
            raise error

    clock = {"now": 0.0}
    sleeps: list[float] = []

    def advance(delay: float) -> None:
        sleeps.append(delay)
        clock["now"] += delay

    monkeypatch.setattr(tool.time, "monotonic", lambda: clock["now"])
    monkeypatch.setattr(tool.time, "sleep", advance)
    api = FakeApi()

    with pytest.raises(tool.PipelineE2EError, match="等待导入任务超时"):
        tool.wait_for_import(
            api,
            "task_timeout",
            timeout_seconds=2,
            poll_interval=1,
        )

    assert api.calls == 2
    assert sleeps == [1, 1]
    assert clock["now"] == 2


@pytest.mark.parametrize("error_type", [KeyboardInterrupt, asyncio.CancelledError])
def test_wait_for_import_propagates_interrupts(
    error_type: type[BaseException],
) -> None:
    tool = load_tool()
    error = error_type()

    class FakeApi:
        calls = 0

        def request(self, method: str, path: str) -> dict[str, object]:
            del method, path
            self.calls += 1
            raise error

    api = FakeApi()

    with pytest.raises(error_type) as raised:
        tool.wait_for_import(
            api,
            "task_interrupted",
            timeout_seconds=10,
            poll_interval=0.25,
        )

    assert raised.value is error
    assert api.calls == 1


def test_api_recorder_never_replays_post_after_operational_error() -> None:
    tool = load_tool()
    error = tool.PsycopgOperationalError(
        "connection failed: server closed the connection unexpectedly"
    )

    class FakeClient:
        calls = 0

        def request(
            self,
            method: str,
            path: str,
            *,
            json: object,
        ) -> None:
            del method, path, json
            self.calls += 1
            raise error

    client = FakeClient()
    api = tool.ApiRecorder(client)

    with pytest.raises(tool.PsycopgOperationalError) as raised:
        api.request("POST", "/api/v1/imports", json_body={"items": []})

    assert raised.value is error
    assert client.calls == 1
    assert api.records == []


@pytest.mark.parametrize(
    ("second_page", "error_match"),
    [
        (
            {
                "items": [
                    {"item_id": 100, "external_id": "duplicate", "status": "succeeded"}
                ],
                "page": 2,
                "page_size": 100,
                "total": 101,
                "has_next": False,
            },
            "重复 item_id=100",
        ),
        (
            {
                "items": [],
                "page": 1,
                "page_size": 100,
                "total": 101,
                "has_next": True,
            },
            "分页没有前进",
        ),
        (
            {
                "items": [
                    {"item_id": 101, "external_id": "job-101", "status": "succeeded"}
                ],
                "page": 2,
                "page_size": 100,
                "total": 102,
                "has_next": True,
            },
            "total 在分页期间变化",
        ),
    ],
)
def test_wait_for_import_rejects_broken_item_pagination(
    second_page: dict[str, object],
    error_match: str,
) -> None:
    tool = load_tool()

    class FakeApi:
        def request(self, method: str, path: str) -> dict[str, object]:
            assert method == "GET"
            if path == "/api/v1/imports/task_broken":
                return {"status": "succeeded", "progress": 1.0}
            if "page=1&" in path:
                return {
                    "items": [
                        {
                            "item_id": index + 1,
                            "external_id": f"job-{index + 1}",
                            "status": "succeeded",
                        }
                        for index in range(100)
                    ],
                    "page": 1,
                    "page_size": 100,
                    "total": 101,
                    "has_next": True,
                }
            return second_page

    with pytest.raises(tool.PipelineE2EError, match=error_match):
        tool.wait_for_import(
            FakeApi(),
            "task_broken",
            timeout_seconds=10,
            poll_interval=0.1,
        )


def test_skill_metrics_report_total_and_reuse_rate() -> None:
    tool = load_tool()
    skill_python = tool.ResourceState("skill-python", "published", "Python")
    skill_sql = tool.ResourceState("skill-sql", "published", "SQL")

    metrics = tool.build_skill_metrics(
        [
            SimpleNamespace(skills=(skill_python, skill_sql)),
            SimpleNamespace(skills=(skill_python,)),
        ]
    )

    assert metrics == {
        "total_skills": 2,
        "total_skill_mentions": 3,
        "reused_skill_mentions": 1,
        "skill_reuse_rate": 0.333333,
        "skill_reuse_rate_percent": 33.333,
        "reuse_rate_basis": (
            "reused_skill_mentions / total_skill_mentions; "
            "each unique skill's first occurrence is excluded"
        ),
    }
    assert tool.format_skill_metrics(metrics) == (
        "技能总数 2，技能引用 3 次，复用引用 1 次，技能复用率 33.33%"
    )


def test_graph_visualization_payload_requires_resolvable_relationships() -> None:
    tool = load_tool()
    exported_at = datetime(2026, 7, 30, 1, 0, tzinfo=UTC)
    payload = tool.build_graph_visualization_payload(
        nodes=[
            {
                "element_id": "node-job",
                "labels": ["Job"],
                "properties": {"job_id": "job_1", "name": "数据工程师"},
            },
            {
                "element_id": "node-skill",
                "labels": ["Skill"],
                "properties": {"skill_id": "skill_1", "name": "Python"},
            },
        ],
        edges=[
            {
                "source_element_id": "node-job",
                "target_element_id": "node-skill",
                "relationship_id": "rel-1",
                "rel_type": "REQUIRES",
                "properties": {"confidence": 0.9},
            }
        ],
        stats={"job_count": 1, "skill_count": 1},
        database="neo4j",
        exported_at=exported_at,
        processing_metrics={
            "failure_rate_percent": 25.0,
            "average_processing_seconds_per_item": 2.5,
        },
        skill_metrics={
            "total_skills": 2,
            "skill_reuse_rate_percent": 33.333,
        },
    )

    assert payload["format"] == "artifex-neo4j-visualization-v1"
    assert payload["nodes"][0]["element_id"] == "node-job"
    assert payload["edges"][0]["rel_type"] == "REQUIRES"
    assert payload["processing_metrics"]["failure_rate_percent"] == 25.0
    assert payload["skill_metrics"]["total_skills"] == 2

    with pytest.raises(tool.PipelineE2EError, match="缺失端点"):
        tool.build_graph_visualization_payload(
            nodes=payload["nodes"],
            edges=[
                {
                    "source_element_id": "node-job",
                    "target_element_id": "missing-node",
                    "relationship_id": "rel-missing",
                }
            ],
            stats={},
            database="neo4j",
            exported_at=exported_at,
        )


def test_render_graph_html_is_self_contained_and_script_safe() -> None:
    tool = load_tool()
    payload = {
        "format": "artifex-neo4j-visualization-v1",
        "database": "neo4j",
        "exported_at": "2026-07-30T01:00:00+08:00",
        "stats": {"job_count": 1, "skill_count": 1},
        "processing_metrics": {
            "failure_rate_percent": 25.0,
            "average_processing_seconds_per_item": 2.5,
        },
        "skill_metrics": {
            "total_skills": 2,
            "skill_reuse_rate_percent": 33.333,
        },
        "nodes": [
            {
                "element_id": "node-job",
                "labels": ["Job"],
                "properties": {
                    "job_id": "job_1",
                    "name": "</script><script>alert(1)</script>",
                },
            }
        ],
        "edges": [],
    }

    html = tool.render_graph_html(payload)

    assert "<!doctype html>" in html.lower()
    assert "ARTIFEX Neo4j 图谱" in html
    assert tool.GRAPH_HTML_DATA_MARKER not in html
    assert "</script><script>alert(1)</script>" not in html
    assert "\\u003c/script\\u003e" in html
    assert 'src="http' not in html
    assert 'href="http' not in html
    assert "切换表格视图" in html
    assert 'id="header-failure-rate"' in html
    assert 'id="header-average-processing-time"' in html
    assert 'id="header-skill-total"' in html
    assert 'id="header-skill-reuse-rate"' in html
    assert '"failure_rate_percent":25.0' in html
    assert '"total_skills":2' in html


def test_verify_job_graph_compares_postgres_skill_set() -> None:
    tool = load_tool()
    entities = tool.RunEntities(
        external_id="ls-p7-task-1",
        raw_posting_id="raw_1",
        extraction_ids=("ext_1",),
        job_id="job_1",
        job_version_id="jobv_1",
        job_version_number=1,
        job_current_version=1,
        job_status="draft",
        skills=(
            tool.ResourceState("skill_1", "draft", "Python"),
            tool.ResourceState("skill_2", "published", "PostgreSQL"),
        ),
    )
    graph = {
        "job": {"job_id": "job_1", "status": "published"},
        "field": {"code": "software_development"},
        "skills": [
            {"skill": {"skill_id": "skill_1"}},
            {"skill": {"skill_id": "skill_2"}},
        ],
        "evidences": [{"evidence": {"evidence_id": "ev_1"}}],
    }

    assert tool.verify_job_graph(graph, entities) == {
        "skills": 2,
        "evidences": 1,
        "fields": 1,
    }

    graph["skills"] = [{"skill": {"skill_id": "skill_1"}}]
    with pytest.raises(tool.PipelineE2EError, match="技能集合"):
        tool.verify_job_graph(graph, entities)


def test_publish_selection_keeps_one_current_version_per_job() -> None:
    tool = load_tool()
    skill = tool.ResourceState("skill_1", "draft", "Python")
    old = tool.RunEntities(
        external_id="ls-p7-task-1",
        raw_posting_id="raw_1",
        extraction_ids=("ext_1",),
        job_id="job_1",
        job_version_id="jobv_1",
        job_version_number=1,
        job_current_version=2,
        job_status="draft",
        skills=(skill,),
    )
    current = tool.RunEntities(
        external_id="ls-p7-task-2",
        raw_posting_id="raw_2",
        extraction_ids=("ext_2",),
        job_id="job_1",
        job_version_id="jobv_2",
        job_version_number=2,
        job_current_version=2,
        job_status="draft",
        skills=(skill,),
    )
    duplicate_source = tool.RunEntities(
        external_id="ls-p7-task-3",
        raw_posting_id="raw_3",
        extraction_ids=("ext_2",),
        job_id="job_1",
        job_version_id="jobv_2",
        job_version_number=2,
        job_current_version=2,
        job_status="draft",
        skills=(skill,),
    )

    selected, superseded = tool.select_publish_entities(
        [old, current, duplicate_source]
    )

    assert selected == (current,)
    assert superseded == (old,)
    assert tool.collect_unique_skills(selected) == (skill,)


def test_import_identity_rejects_cross_posting_version_collision() -> None:
    tool = load_tool()
    skill = tool.ResourceState("skill_1", "draft", "Python")
    first = tool.RunEntities(
        external_id="ls-p7-task-1",
        raw_posting_id="raw_1",
        extraction_ids=("ext_1",),
        job_id="job_shared",
        job_version_id="jobv_1",
        job_version_number=1,
        job_current_version=2,
        job_status="draft",
        skills=(skill,),
    )
    second = tool.RunEntities(
        external_id="ls-p7-task-2",
        raw_posting_id="raw_2",
        extraction_ids=("ext_2",),
        job_id="job_shared",
        job_version_id="jobv_2",
        job_version_number=2,
        job_current_version=2,
        job_status="draft",
        skills=(skill,),
    )
    exact_content_duplicate = tool.RunEntities(
        external_id="ls-p7-task-3",
        raw_posting_id="raw_3",
        extraction_ids=("ext_2",),
        job_id="job_shared",
        job_version_id="jobv_2",
        job_version_number=2,
        job_current_version=2,
        job_status="draft",
        skills=(skill,),
    )

    with pytest.raises(tool.PipelineE2EError, match="错误合并"):
        tool.verify_import_job_identities([first, second])

    assert tool.verify_import_job_identities([second, exact_content_duplicate]) == {
        "input_entities": 2,
        "distinct_job_ids": 1,
        "content_deduplicated_sources": 1,
        "cross_posting_job_collisions": 0,
    }


def _patch_skill_resolution_outbox_session(
    tool: ModuleType,
    monkeypatch: pytest.MonkeyPatch,
    event: object,
) -> AsyncMock:
    class FakeSession:
        scalar = AsyncMock(return_value=event)

        async def __aenter__(self):
            return self

        async def __aexit__(self, *_args):
            return None

    dispose = AsyncMock()
    engine = SimpleNamespace(dispose=dispose)
    monkeypatch.setattr(tool, "create_postgres_engine", lambda _settings: engine)
    monkeypatch.setattr(
        tool,
        "create_postgres_session_factory",
        lambda _engine, **_kwargs: FakeSession,
    )
    return dispose


def test_wait_for_job_outboxes_uses_job_aggregate_contract(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    tool = load_tool()
    event = SimpleNamespace(
        event_id="evt_job_1",
        event_type="job.published",
        aggregate_type="job",
        aggregate_id="job_1",
        payload={"job_id": "job_1", "job_version_id": "jobv_1"},
        status="processed",
        retry_count=0,
        available_at=datetime.now(UTC),
        processed_at=datetime.now(UTC),
        last_error=None,
        created_at=datetime.now(UTC),
    )

    class FakeScalars:
        @staticmethod
        def all() -> list[object]:
            return [event]

    class FakeSession:
        async def __aenter__(self):
            return self

        async def __aexit__(self, *_args):
            return None

        async def scalars(self, statement: object) -> FakeScalars:
            compiled = str(statement.compile(compile_kwargs={"literal_binds": True}))
            assert "outbox_events.aggregate_type = 'job'" in compiled
            assert "outbox_events.aggregate_id IN ('job_1')" in compiled
            assert "job_version" not in compiled
            return FakeScalars()

    dispose = AsyncMock()
    engine = SimpleNamespace(dispose=dispose)
    monkeypatch.setattr(tool, "create_postgres_engine", lambda _settings: engine)
    monkeypatch.setattr(
        tool,
        "create_postgres_session_factory",
        lambda _engine, **_kwargs: FakeSession,
    )

    result = asyncio.run(
        tool.wait_for_job_outboxes(
            object(),
            ["job_1"],
            timeout_seconds=1,
            poll_interval=0.01,
        )
    )

    assert set(result) == {"job_1"}
    assert result["job_1"]["aggregate_type"] == "job"
    assert result["job_1"]["aggregate_id"] == "job_1"
    assert result["job_1"]["payload"]["job_version_id"] == "jobv_1"
    dispose.assert_awaited_once_with()


def test_wait_for_job_outbox_passes_job_id_to_batch_waiter(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    tool = load_tool()
    settings = object()
    wait = AsyncMock(
        return_value={"job_1": {"aggregate_type": "job", "aggregate_id": "job_1"}}
    )
    monkeypatch.setattr(tool, "wait_for_job_outboxes", wait)

    result = asyncio.run(
        tool.wait_for_job_outbox(
            settings,
            "job_1",
            timeout_seconds=10,
            poll_interval=0.1,
        )
    )

    assert result == {"aggregate_type": "job", "aggregate_id": "job_1"}
    wait.assert_awaited_once_with(
        settings,
        ["job_1"],
        timeout_seconds=10,
        poll_interval=0.1,
    )


def test_wait_for_skill_resolution_outbox_returns_processed_event(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    tool = load_tool()
    event = SimpleNamespace(
        event_id="evt_resolution_1",
        event_type="skill.resolution.requested",
        aggregate_type="import_task",
        aggregate_id="task_1",
        payload={"task_id": "task_1"},
        status="processed",
        retry_count=0,
        available_at=datetime.now(UTC),
        processed_at=datetime.now(UTC),
        last_error=None,
        created_at=datetime.now(UTC),
    )
    dispose = _patch_skill_resolution_outbox_session(tool, monkeypatch, event)

    result = asyncio.run(
        tool.wait_for_skill_resolution_outbox(
            object(),
            "task_1",
            timeout_seconds=1,
            poll_interval=0.01,
        )
    )

    assert result["event_id"] == "evt_resolution_1"
    assert result["status"] == "processed"
    dispose.assert_awaited_once_with()


def test_wait_for_skill_resolution_outbox_rejects_failed_event(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    tool = load_tool()
    event = SimpleNamespace(
        event_id="evt_resolution_failed",
        event_type="skill.resolution.requested",
        aggregate_type="import_task",
        aggregate_id="task_failed",
        payload={"task_id": "task_failed"},
        status="failed",
        retry_count=10,
        last_error="resolution failed",
    )
    dispose = _patch_skill_resolution_outbox_session(tool, monkeypatch, event)

    with pytest.raises(tool.PipelineE2EError, match="resolution failed"):
        asyncio.run(
            tool.wait_for_skill_resolution_outbox(
                object(),
                "task_failed",
                timeout_seconds=1,
                poll_interval=0.01,
            )
        )

    dispose.assert_awaited_once_with()


def test_wait_for_skill_resolution_outbox_reports_missing_timeout(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    tool = load_tool()
    dispose = _patch_skill_resolution_outbox_session(tool, monkeypatch, None)

    with pytest.raises(tool.PipelineE2EError, match="missing"):
        asyncio.run(
            tool.wait_for_skill_resolution_outbox(
                object(),
                "task_missing",
                timeout_seconds=0,
                poll_interval=0.01,
            )
        )

    dispose.assert_awaited_once_with()


def test_wait_for_graph_outbox_drain_waits_for_skill_merge(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    tool = load_tool()
    pending = SimpleNamespace(
        event_id="evt_merge_1",
        event_type="skill.merged",
        status="pending",
        last_error=None,
    )
    responses = [(pending,), ()]

    class FakeScalars:
        def __init__(self, rows: tuple[object, ...]) -> None:
            self._rows = rows

        def all(self) -> tuple[object, ...]:
            return self._rows

    class FakeSession:
        async def __aenter__(self):
            return self

        async def __aexit__(self, *_args):
            return None

        async def scalars(self, statement: object) -> FakeScalars:
            compiled = str(statement.compile(compile_kwargs={"literal_binds": True}))
            assert "skill.merged" in compiled
            assert "outbox_events.status IN ('pending', 'failed')" in compiled
            return FakeScalars(responses.pop(0))

    dispose = AsyncMock()
    engine = SimpleNamespace(dispose=dispose)
    monkeypatch.setattr(tool, "create_postgres_engine", lambda _settings: engine)
    monkeypatch.setattr(
        tool,
        "create_postgres_session_factory",
        lambda _engine, **_kwargs: FakeSession,
    )

    result = asyncio.run(
        tool.wait_for_graph_outbox_drain(
            object(),
            timeout_seconds=1,
            poll_interval=0,
        )
    )

    assert result == {"status": "processed", "pending_count": 0}
    assert responses == []
    dispose.assert_awaited_once_with()


def test_import_attempts_retry_only_failed_items(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    tool = load_tool()

    class FakeApi:
        def __init__(self) -> None:
            self.submissions: list[list[dict[str, object]]] = []

        def request(
            self,
            method: str,
            path: str,
            *,
            json_body: dict[str, object],
            accepted_statuses: set[int],
        ) -> dict[str, object]:
            assert method == "POST"
            assert path == "/api/v1/imports/job-postings"
            assert accepted_statuses == {202}
            items = json_body["items"]
            assert isinstance(items, list)
            self.submissions.append(items)
            return {
                "task_id": f"task_{len(self.submissions)}",
                "accepted_count": len(items),
                "rejected_count": 0,
            }

    def fake_wait(
        _api: object,
        task_id: str,
        *,
        timeout_seconds: float,
        poll_interval: float,
    ) -> tuple[dict[str, object], dict[str, object]]:
        assert timeout_seconds == 10
        assert poll_interval == 0.1
        if task_id == "task_1":
            return (
                {"task_id": task_id, "status": "failed"},
                {
                    "items": [
                        {"external_id": "job-1", "status": "succeeded"},
                        {"external_id": "job-2", "status": "failed"},
                    ]
                },
            )
        return (
            {"task_id": task_id, "status": "succeeded"},
            {
                "items": [
                    {
                        "external_id": "job-2-retry-2",
                        "status": "succeeded",
                    }
                ]
            },
        )

    load_calls = 0
    resolution_calls: list[str] = []

    async def fake_wait_for_skill_resolution(
        _settings: object,
        task_id: str,
        *,
        timeout_seconds: float,
        poll_interval: float,
    ) -> dict[str, object]:
        assert timeout_seconds == 10
        assert poll_interval == 0.1
        resolution_calls.append(task_id)
        return {"aggregate_id": task_id, "status": "processed"}

    async def fake_load(
        _settings: object,
        successful_tasks: tuple[tuple[str, int], ...],
    ) -> tuple[object, ...]:
        nonlocal load_calls
        load_calls += 1
        assert successful_tasks == (("task_1", 1), ("task_2", 1))
        assert resolution_calls == []
        return ("task_1-entity", "task_2-entity")

    monkeypatch.setattr(tool, "wait_for_import", fake_wait)
    monkeypatch.setattr(
        tool,
        "wait_for_skill_resolution_outbox",
        fake_wait_for_skill_resolution,
    )
    monkeypatch.setattr(tool, "load_run_entities", fake_load)
    monkeypatch.setattr(tool.time, "sleep", lambda _seconds: None)
    api = FakeApi()

    result = tool.run_import_attempts(
        api,
        object(),
        source_id="source-1",
        job_inputs=[
            {"external_id": "job-1", "title": "A", "raw_text": "A"},
            {"external_id": "job-2", "title": "B", "raw_text": "B"},
        ],
        max_attempts=3,
        timeout_seconds=10,
        poll_interval=0.1,
    )

    assert result.entities == ("task_1-entity", "task_2-entity")
    assert result.failed_external_ids == ()
    assert [len(items) for items in api.submissions] == [2, 1]
    assert api.submissions[1][0]["external_id"] == "job-2-retry-2"
    assert [item["failed_count"] for item in result.attempts] == [1, 0]
    assert all(item["duration_seconds"] >= 0 for item in result.attempts)
    assert load_calls == 1
    assert resolution_calls == []
    assert result.successful_tasks == (("task_1", 1), ("task_2", 1))
    assert [item["skill_resolution"]["status"] for item in result.attempts] == [
        "background_pending",
        "background_pending",
    ]


def test_import_returns_published_entities_before_background_skill_merge(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    tool = load_tool()
    source_skill = tool.ResourceState(
        "skill_source",
        "published",
        "沟通表达能力",
    )
    target_skill = tool.ResourceState(
        "skill_target",
        "published",
        "沟通能力",
    )
    current_skills = {"job_1": (source_skill,), "job_2": (target_skill,)}
    current_statuses = {source_skill.resource_id: "draft"}
    merged_into: dict[str, str] = {}
    resolution_calls: list[str] = []
    load_calls: list[tuple[tuple[str, int], ...]] = []

    class FakeImportApi:
        def __init__(self) -> None:
            self.submissions = 0

        def request(
            self,
            method: str,
            path: str,
            *,
            json_body: dict[str, object],
            accepted_statuses: set[int],
        ) -> dict[str, object]:
            assert method == "POST"
            assert path == "/api/v1/imports/job-postings"
            assert accepted_statuses == {202}
            self.submissions += 1
            items = json_body["items"]
            assert isinstance(items, list)
            return {
                "task_id": f"task_{self.submissions}",
                "accepted_count": len(items),
                "rejected_count": 0,
            }

    def fake_wait_for_import(
        _api: object,
        task_id: str,
        **_kwargs: object,
    ) -> tuple[dict[str, object], dict[str, object]]:
        if task_id == "task_1":
            return (
                {"task_id": task_id, "status": "succeeded"},
                {
                    "items": [
                        {"external_id": "job-1", "status": "succeeded"},
                        {"external_id": "job-2", "status": "failed"},
                    ]
                },
            )
        return (
            {"task_id": task_id, "status": "succeeded"},
            {"items": [{"external_id": "job-2-retry-2", "status": "succeeded"}]},
        )

    async def fake_wait_for_skill_resolution(
        _settings: object,
        task_id: str,
        **_kwargs: object,
    ) -> dict[str, object]:
        resolution_calls.append(task_id)
        if task_id == "task_2":
            current_statuses[source_skill.resource_id] = "archived"
            merged_into[source_skill.resource_id] = target_skill.resource_id
            current_skills["job_1"] = (target_skill,)
        return {"aggregate_id": task_id, "status": "processed"}

    async def fake_load(
        _settings: object,
        successful_tasks: tuple[tuple[str, int], ...],
    ) -> tuple[object, ...]:
        load_calls.append(successful_tasks)
        assert resolution_calls == (
            [] if len(load_calls) == 1 else ["task_1", "task_2"]
        )
        return tuple(
            tool.RunEntities(
                external_id=f"external_{index}",
                raw_posting_id=f"raw_{index}",
                extraction_ids=(f"ext_{index}",),
                job_id=job_id,
                job_version_id=f"jobv_{index}",
                job_version_number=1,
                job_current_version=1,
                job_status="published",
                skills=current_skills[job_id],
            )
            for index, job_id in enumerate(("job_1", "job_2"), start=1)
        )

    monkeypatch.setattr(tool, "wait_for_import", fake_wait_for_import)
    monkeypatch.setattr(
        tool,
        "wait_for_skill_resolution_outbox",
        fake_wait_for_skill_resolution,
    )
    monkeypatch.setattr(tool, "load_run_entities", fake_load)
    monkeypatch.setattr(tool.time, "sleep", lambda _seconds: None)

    result = tool.run_import_attempts(
        FakeImportApi(),
        object(),
        source_id="source-1",
        job_inputs=[
            {"external_id": "job-1", "title": "A", "raw_text": "A"},
            {"external_id": "job-2", "title": "B", "raw_text": "B"},
        ],
        max_attempts=2,
        timeout_seconds=10,
        poll_interval=0.1,
    )

    assert load_calls == [(("task_1", 1), ("task_2", 1))]
    assert resolution_calls == []
    assert result.entities[0].skills == (source_skill,)
    assert tool.verify_extraction_auto_published(result.entities) == {
        "published_job_versions": 2,
        "published_skills": 2,
    }

    resolution = asyncio.run(
        tool.wait_for_skill_resolution_tasks(
            object(),
            result.successful_tasks,
            timeout_seconds=10,
            poll_interval=0.1,
        )
    )
    final_entities = asyncio.run(
        fake_load(object(), result.successful_tasks)
    )

    assert set(resolution) == {"task_1", "task_2"}
    assert load_calls == [
        (("task_1", 1), ("task_2", 1)),
        (("task_1", 1), ("task_2", 1)),
    ]
    assert current_statuses[source_skill.resource_id] == "archived"
    assert merged_into[source_skill.resource_id] == target_skill.resource_id
    assert all(entity.skills == (target_skill,) for entity in final_entities)
    publish_entities, _ = tool.select_publish_entities(final_entities)
    unique_skills = tool.collect_unique_skills(publish_entities)
    assert unique_skills == (target_skill,)
    assert tool.build_skill_metrics(publish_entities) == {
        "total_skills": 1,
        "total_skill_mentions": 2,
        "reused_skill_mentions": 1,
        "skill_reuse_rate": 0.5,
        "skill_reuse_rate_percent": 50.0,
        "reuse_rate_basis": (
            "reused_skill_mentions / total_skill_mentions; "
            "each unique skill's first occurrence is excluded"
        ),
    }



def test_import_attempts_preserve_failures_when_retries_are_exhausted(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    tool = load_tool()

    class FakeApi:
        def request(
            self,
            method: str,
            path: str,
            *,
            json_body: dict[str, object],
            accepted_statuses: set[int],
        ) -> dict[str, object]:
            assert method == "POST"
            assert path == "/api/v1/imports/job-postings"
            assert accepted_statuses == {202}
            return {
                "task_id": "task_failed",
                "accepted_count": len(json_body["items"]),
                "rejected_count": 0,
            }

    monkeypatch.setattr(
        tool,
        "wait_for_import",
        lambda *_args, **_kwargs: (
            {"task_id": "task_failed", "status": "failed"},
            {"items": [{"external_id": "job-1", "status": "failed"}]},
        ),
    )
    monkeypatch.setattr(
        tool,
        "wait_for_skill_resolution_outbox",
        AsyncMock(return_value={"status": "processed"}),
    )

    result = tool.run_import_attempts(
        FakeApi(),
        object(),
        source_id="source-1",
        job_inputs=[
            {"external_id": "job-1", "title": "A", "raw_text": "A"},
        ],
        max_attempts=1,
        timeout_seconds=10,
        poll_interval=0.1,
    )
    metrics = tool.build_processing_metrics(
        total_items=1,
        succeeded_items=len(result.entities),
        import_duration_seconds=6.0,
        attempts=result.attempts,
    )

    assert result.entities == ()
    assert result.failed_external_ids == ("job-1",)
    assert metrics["failed_items"] == 1
    assert metrics["failure_rate_percent"] == 100.0
    assert metrics["average_processing_seconds_per_item"] == 6.0


def test_parse_args_validates_timeouts() -> None:
    tool = load_tool()

    args = tool.parse_args(
        [
            "-y",
            "--input",
            "jobs.jsonl",
            "--timeout-seconds",
            "10",
            "--poll-interval",
            "0.25",
        ]
    )
    assert args.yes is True
    assert args.input == Path("jobs.jsonl")
    assert args.timeout_seconds == 10
    assert args.poll_interval == 0.25
    assert args.max_import_attempts == 3
    assert args.source_license is None
    assert args.source_trust_level == "low"

    provenance_args = tool.parse_args(
        [
            "-y",
            "--input",
            "jobs.jsonl",
            "--source-license",
            "  CC-BY-4.0  ",
            "--source-trust-level",
            "high",
        ]
    )
    assert provenance_args.source_license == "CC-BY-4.0"
    assert provenance_args.source_trust_level == "high"

    with pytest.raises(SystemExit):
        tool.parse_args(["-y"])
    legacy_args = tool.parse_args(["-y", "--input", "jobs.json"])
    assert legacy_args.input == Path("jobs.json")
    with pytest.raises(SystemExit):
        tool.parse_args(["-y", "--input", "jobs.txt"])
    with pytest.raises(SystemExit):
        tool.parse_args(["--input", "jobs.jsonl", "--timeout-seconds", "0"])
    with pytest.raises(SystemExit):
        tool.parse_args(["--input", "jobs.jsonl", "--max-import-attempts", "0"])
    with pytest.raises(SystemExit):
        tool.parse_args(["--input", "jobs.jsonl", "--source-license", "   "])
    with pytest.raises(SystemExit):
        tool.parse_args(
            ["--input", "jobs.jsonl", "--source-license", "x" * 101]
        )
