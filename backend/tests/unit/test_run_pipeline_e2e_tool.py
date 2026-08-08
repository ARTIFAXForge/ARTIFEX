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


def test_actions_to_publish_cover_supported_review_states() -> None:
    tool = load_tool()

    assert tool.actions_to_publish("draft") == (
        ("submit", "draft"),
        ("approve", "needs_review"),
        ("publish", "approved"),
    )
    assert tool.actions_to_publish("needs_review")[-1] == (
        "publish",
        "approved",
    )
    assert tool.actions_to_publish("approved") == (("publish", "approved"),)
    assert tool.actions_to_publish("published") == ()

    with pytest.raises(tool.PipelineE2EError, match="无法自动发布"):
        tool.actions_to_publish("archived")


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
        "title": "GIS开发工程师",
        "raw_text": "GIS开发工程师\n负责 GIS 系统开发。",
        "company": "Example",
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
            "title": "数据工程师",
            "raw_text": "使用 Python 构建数据管道。",
            "company": "Example",
            "location": "Shanghai",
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

    assert [item["title"] for item in items] == [
        "旧版数据工程师",
        "旧版后端工程师",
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

    assert tool.verify_import_job_identities(
        [second, exact_content_duplicate]
    ) == {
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
        assert resolution_calls == ["task_1", "task_2"]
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
    assert resolution_calls == ["task_1", "task_2"]
    assert [item["skill_resolution"]["status"] for item in result.attempts] == [
        "processed",
        "processed",
    ]


def test_import_retry_refreshes_merged_skill_before_publish(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    tool = load_tool()
    source_skill = tool.ResourceState(
        "skill_source",
        "draft",
        "沟通表达能力",
    )
    target_skill = tool.ResourceState(
        "skill_target",
        "draft",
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
            {
                "items": [
                    {"external_id": "job-2-retry-2", "status": "succeeded"}
                ]
            },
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
        assert resolution_calls == ["task_1", "task_2"]
        return tuple(
            tool.RunEntities(
                external_id=f"external_{index}",
                raw_posting_id=f"raw_{index}",
                extraction_ids=(f"ext_{index}",),
                job_id=job_id,
                job_version_id=f"jobv_{index}",
                job_version_number=1,
                job_current_version=1,
                job_status="draft",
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
    assert current_statuses[source_skill.resource_id] == "archived"
    assert merged_into[source_skill.resource_id] == target_skill.resource_id
    assert all(entity.skills == (target_skill,) for entity in result.entities)
    publish_entities, _ = tool.select_publish_entities(result.entities)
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

    class FakeReviewApi:
        def __init__(self) -> None:
            self.paths: list[str] = []

        def request(
            self,
            method: str,
            path: str,
            *,
            json_body: dict[str, object],
        ) -> dict[str, object]:
            assert method == "POST"
            if source_skill.resource_id in path:
                raise tool.PipelineE2EError("REVIEW_STATUS_CONFLICT")
            assert target_skill.resource_id in path
            self.paths.append(path)
            return {"status": json_body["action"]}

    review_api = FakeReviewApi()
    for skill in unique_skills:
        tool.publish_resource(
            review_api,
            resource_type="skill",
            resource_id=skill.resource_id,
            initial_status=skill.status,
            actor_id="pipeline-e2e",
        )

    assert len(review_api.paths) == 3
    assert all(source_skill.resource_id not in path for path in review_api.paths)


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
