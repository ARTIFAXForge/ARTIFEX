"""对新兴岗位发现 E2E 工具脚本的可复现纯逻辑做单测。

不需要真实数据库/网络；只加载工具模块并对安全守卫、解析、报告结构等
确定性逻辑做断言，与仓库中其他 ``test_*_e2e*.py`` 一致。
"""

from __future__ import annotations

from datetime import datetime, timezone
import importlib.util
from pathlib import Path
import sys
from types import ModuleType
from typing import Any
from unittest.mock import patch

import pytest


ROOT = Path(__file__).resolve().parents[3]
TOOL_PATH = ROOT / "backend" / "tools" / "run_emerging_discovery_e2e.py"


def load_tool() -> ModuleType:
    spec = importlib.util.spec_from_file_location(
        "run_emerging_discovery_e2e_tool",
        TOOL_PATH,
    )
    assert spec is not None and spec.loader is not None
    module = importlib.util.module_from_spec(spec)
    sys.modules[spec.name] = module
    spec.loader.exec_module(module)
    return module


def test_module_header_documents_usage_and_safety() -> None:
    tool = load_tool()
    assert tool.__doc__ is not None
    assert "新兴岗位发现" in tool.__doc__
    assert "dev_auto_login" in tool.__doc__
    assert "从不清库" in tool.__doc__
    assert "零残留" in tool.__doc__


@pytest.mark.parametrize(
    ("environment", "allow", "should_raise"),
    [
        ("production", False, True),
        (" PROD ", False, True),
        ("Production", True, True),
        ("development", False, False),
        ("test", False, False),
    ],
)
def test_assert_safe_target_rejects_production(
    environment: str,
    allow: bool,
    should_raise: bool,
) -> None:
    tool = load_tool()
    settings = type(
        "Settings",
        (),
        {
            "environment": environment,
            "postgres_host": "127.0.0.1",
            "postgres_db": "artifex_e2e",
        },
    )()
    if should_raise:
        with pytest.raises(tool.EmergingDiscoveryE2EError, match="生产环境"):
            tool.assert_safe_target(
                settings,
                allow_non_test_database=allow,
                allow_remote_postgres=False,
            )
    else:
        tool.assert_safe_target(
            settings,
            allow_non_test_database=True,
            allow_remote_postgres=False,
        )


def test_assert_safe_target_rejects_remote_postgres_by_default() -> None:
    tool = load_tool()
    settings = type(
        "Settings",
        (),
        {
            "environment": "development",
            "postgres_host": "10.0.0.8",
            "postgres_db": "artifex_e2e",
        },
    )()
    with pytest.raises(tool.EmergingDiscoveryE2EError, match="远程 PostgreSQL"):
        tool.assert_safe_target(
            settings,
            allow_non_test_database=True,
            allow_remote_postgres=False,
        )
    tool.assert_safe_target(
        settings,
        allow_non_test_database=True,
        allow_remote_postgres=True,
    )


def test_assert_safe_target_requires_test_database_marker_unless_allowed() -> None:
    tool = load_tool()
    settings = type(
        "Settings",
        (),
        {
            "environment": "development",
            "postgres_host": "127.0.0.1",
            "postgres_db": "artifex_main",
        },
    )()
    with pytest.raises(tool.EmergingDiscoveryE2EError, match="数据库名称不含"):
        tool.assert_safe_target(
            settings,
            allow_non_test_database=False,
            allow_remote_postgres=False,
        )
    tool.assert_safe_target(
        settings,
        allow_non_test_database=True,
        allow_remote_postgres=False,
    )


def test_make_run_id_is_timestamp_prefixed_and_sortable() -> None:
    tool = load_tool()
    stamp = datetime(2026, 8, 20, 3, 4, 5, tzinfo=timezone.utc)
    value = tool.make_run_id(stamp)
    parts = value.split("-")
    assert parts[0] == "20260820T030405"
    assert tool.make_run_id(stamp) != tool.make_run_id(stamp)


def test_output_directory_is_unique_and_never_overwritten(tmp_path: Path) -> None:
    tool = load_tool()
    output = tool.create_output_directory(tmp_path, "run-001")
    (output / "existing.txt").write_text("preserve", encoding="utf-8")

    with pytest.raises(tool.EmergingDiscoveryE2EError, match="拒绝覆盖"):
        tool.create_output_directory(tmp_path, "run-001")
    assert (output / "existing.txt").read_text(encoding="utf-8") == "preserve"


def test_check_records_passed_and_raises_on_failure() -> None:
    tool = load_tool()
    artifacts = tool.RunArtifacts(run_id="run-001")

    tool._check(
        artifacts,
        "analyze",
        "POST",
        "/api/v1/emerging-jobs/analyze",
        200,
        200,
    )
    assert artifacts.checks == [
        tool.CheckResult(
            operation="analyze",
            method="POST",
            path="/api/v1/emerging-jobs/analyze",
            status_code=200,
            expected_status=200,
            outcome="passed",
        )
    ]

    with pytest.raises(tool.EmergingDiscoveryE2EError, match="期望 200"):
        tool._check(
            artifacts,
            "other",
            "GET",
            "/x",
            500,
            200,
        )


def test_success_data_requires_true_envelope() -> None:
    tool = load_tool()
    assert tool._success_data(
        {"success": True, "data": {"k": "v"}},
        operation="op",
    ) == {"k": "v"}

    with pytest.raises(tool.EmergingDiscoveryE2EError, match="缺少成功响应"):
        tool._success_data({"success": False}, operation="op")
    with pytest.raises(tool.EmergingDiscoveryE2EError, match="不是对象"):
        tool._success_data({"success": True, "data": [1]}, operation="op")


def test_expected_migration_head_is_defined() -> None:
    tool = load_tool()
    heads = tool.expected_migration_heads()
    assert isinstance(heads, frozenset)
    assert heads, "Alembic 必须至少有一个 migration head"
    # 合并后包含多条迁移线：动态能力信号(0057) + 抽取历史对齐(0065/0066)
    assert heads >= frozenset({"20260824_0057", "20260824_0066"})


def test_assert_existing_database_ready_accepts_head() -> None:
    tool = load_tool()
    current_head = next(iter(tool.expected_migration_heads()))
    state = tool.DatabaseState(
        migration_revision=current_head,
        listed_jobs=0,
        emerging_runs=0,
    )
    # rev 是任一 head 时通过；伪造一个不在 head 的 revision 时报错
    if state.migration_revision in tool.expected_migration_heads():
        tool.assert_existing_database_ready(object(), state)
    bogus = tool.DatabaseState("not-a-real-head", 0, 0)
    with pytest.raises(tool.EmergingDiscoveryE2EError, match="不在代码 migration"):
        tool.assert_existing_database_ready(object(), bogus)


def test_cleanup_requires_knowing_run_id() -> None:
    tool = load_tool()
    artifacts = tool.RunArtifacts(run_id="run-001", discovery_run_id=None)
    settings = object()
    with pytest.raises(tool.EmergingDiscoveryE2EError, match="discovery_run_id"):
        tool.cleanup_run(settings, artifacts)


def test_run_http_e2e_validates_candidate_details(
    tmp_path: Path,
) -> None:
    tool = load_tool()
    artifacts = tool.RunArtifacts(run_id="run-001")
    run_id = "run-001"

    class FakeResponse:
        def __init__(self, status_code: int, payload: dict[str, Any]) -> None:
            self.status_code = status_code
            self._payload = payload

        def json(self) -> dict[str, object]:
            return self._payload

    class FakeClient:
        def __init__(self) -> None:
            self.calls: list[tuple[str, str]] = []
            self.closed = False
            self.cookies: dict[str, str] = {}

        def close(self) -> None:
            self.closed = True

        def post(self, path: str, **kwargs: object) -> FakeResponse:
            return self.request("POST", path, **kwargs)

        def get(self, path: str, **kwargs: object) -> FakeResponse:
            return self.request("GET", path, **kwargs)

        def request(
            self,
            method: str,
            path: str,
            **kwargs: object,
        ) -> FakeResponse:
            self.calls.append((method, path))
            if method == "POST" and path.endswith("/emerging-jobs/analyze"):
                return FakeResponse(
                    200,
                    {
                        "success": True,
                        "data": {
                            "discovery_run_id": "run_abc",
                            "analysis_version": "v1",
                            "candidate_count": 1,
                        },
                    },
                )
            if path.endswith("/emerging-jobs/candidates"):
                return FakeResponse(
                    200,
                    {
                        "success": True,
                        "data": {
                            "items": [
                                {
                                    "candidate_id": "emr_1",
                                    "name": "RAG 工程师",
                                }
                            ],
                            "page": 1,
                            "page_size": 20,
                            "total": 1,
                            "has_next": False,
                        },
                    },
                )
            if path.endswith("/candidates/emr_1"):
                return FakeResponse(
                    200,
                    {"success": True, "data": {"candidate_id": "emr_1"}},
                )
            raise AssertionError(f"未预期调用: {method} {path}")

    client = FakeClient()
    with (
        patch.object(tool, "TestClient", return_value=client),
        patch("artifex.main.create_app", return_value=object()),
    ):
        settings = type("Settings", (), {"auth_dev_workspace_id": "ws_default"})()
        result = tool.run_http_e2e(
            settings,
            run_id=run_id,
            artifacts=artifacts,
        )

    assert artifacts.discovery_run_id == "run_abc"
    assert artifacts.candidate_ids == {"emr_1"}
    assert client.closed is True
    assert result["candidate_count"] == 1
    assert len(result["checks"]) == 3
    assert all(check["outcome"] == "passed" for check in result["checks"])
    assert [path for _method, path in client.calls] == [
        "/api/v1/emerging-jobs/analyze",
        "/api/v1/emerging-jobs/candidates",
        "/api/v1/emerging-jobs/candidates/emr_1",
    ]


def test_parse_args_defaults() -> None:
    tool = load_tool()
    args = tool.parse_args([])
    assert args.yes is False
    assert args.allow_non_test_database is False
    assert args.output_root == tool.DEFAULT_OUTPUT_ROOT
    accepted = tool.parse_args(
        ["-y", "--allow-non-test-database", "--allow-remote-postgres"]
    )
    assert accepted.yes is True
    assert accepted.allow_non_test_database is True
    assert accepted.allow_remote_postgres is True
