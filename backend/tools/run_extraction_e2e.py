"""统一运行岗位或简历抽取 E2E。

可用输入格式：岗位 ``.jsonl``、``.json``；简历 ``.pdf``、``.docx``、``.txt``、``.md``、``.markdown``。

运行真实的 ARTIFEX 导入到图谱流程，并导出两个数据库。

该工具会验证公开 HTTP 契约，同时让应用中的真实 ImportWorker 和 GraphSyncWorker
在 FastAPI 生命周期中运行：

DataSource -> 原始 JD 导入 -> LLM 抽取并直接生效 ->
事务型 Outbox -> Neo4j 投影 -> PostgreSQL/Neo4j 导出。

使用方法（在 ``backend/`` 目录执行，以加载常规 ``.env``）::

    # 使用新版 JSONL；每行一个直接包含 JD 文本的 JSON 对象
    uv run python tools/run_extraction_e2e.py pipeline -y --input input_jobs.jsonl \
        --source-license CC-BY-4.0 --source-trust-level medium

    # 兼容 JSON 单对象或 JSON 数组
    uv run python tools/run_extraction_e2e.py pipeline -y --input input_jobs.json

每次运行都会在目标确认后、创建 DataSource 前依次执行：

1. 复用 ``clear_graph.py`` 清空 Neo4j 业务图；
2. 复用 ``clear_database.py`` 清空 PostgreSQL 业务表；
3. 重建默认 Organization/Workspace 根记录，并重新写入代码中
   硬编码的 31 个领域，再开始完整 E2E。

清理会保留两库的 Schema、约束、索引和 migration 记录，但会删除既有业务数据。
脚本在 ``production`` 和 ``prod`` 环境中硬阻断，只应用于独占的开发/测试数据库。
每次导出仍写入新的唯一目录，不会覆盖旧文件。

终端、``report.json``、Neo4j ``manifest.json`` 和图谱网页会展示最终失败率、
平均每条处理时间、技能总数和技能复用率。技能复用率按“重复技能引用次数 /
技能引用总次数”计算；每个唯一技能的首次引用不计为复用，导入失败项不会进入
技能统计。输入只允许来自本地 JSONL 或旧版 JSON 文件，不会从 Label Studio 获取。
任意本地输入默认不声明许可证且标为低可信；只有确认数据来源后，才应通过
``--source-license`` 和 ``--source-trust-level`` 显式填写来源元数据。
失败率按“最终失败条数 / 原始输入条数”计算；平均时间按“导入阶段
墙钟时间 / 原始输入条数”计算，包含失败项重试及重试等待时间。
"""

from __future__ import annotations

import argparse
import asyncio
import base64
from collections.abc import Mapping, Sequence
from dataclasses import asdict, dataclass
from datetime import date, datetime, time as datetime_time
from decimal import Decimal
from enum import Enum
from hashlib import sha256
import importlib.util
import json
from pathlib import Path
import sys
import time
import traceback
from types import ModuleType
from typing import Any
from uuid import UUID, uuid4

from fastapi.testclient import TestClient
from psycopg import OperationalError as PsycopgOperationalError
from sqlalchemy import select, text
from sqlalchemy.exc import OperationalError as SQLAlchemyOperationalError
from sqlalchemy.ext.asyncio import AsyncConnection, AsyncEngine

import artifex.models  # noqa: F401 - register every ORM table on Base.metadata
from artifex.core.settings import Settings
from artifex.main import create_app
from artifex.models.base import DEFAULT_ORGANIZATION_ID, DEFAULT_WORKSPACE_ID
from artifex.models.data_source import Base
from artifex.models.extraction import ExtractionRun
from artifex.models.import_task import ImportTaskItem
from artifex.models.job import Job, JobVersion, JobVersionSkill, JobVersionSource
from artifex.models.outbox import OutboxEvent, OutboxEventType
from artifex.models.skill import Skill
from artifex.storage.neo4j import create_neo4j_driver
from artifex.storage.neo4j.graph import Neo4jGraphRepository
from artifex.storage.neo4j.migrations import Neo4jMigrationManager
from artifex.storage.neo4j.queries import load_cypher_query
from artifex.storage.postgres import (
    create_postgres_engine,
    create_postgres_session_factory,
)


REPOSITORY_ROOT = Path(__file__).resolve().parents[2]
DEFAULT_OUTPUT_ROOT = REPOSITORY_ROOT / "outputs" / "pipeline-e2e"
GRAPH_HTML_TEMPLATE = Path(__file__).resolve().parent / "templates" / "neo4j_graph.html"
GRAPH_HTML_DATA_MARKER = "__ARTIFEX_NEO4J_GRAPH_DATA__"
TERMINAL_IMPORT_STATUSES = frozenset({"succeeded", "failed", "cancelled"})
PRODUCTION_ENVIRONMENTS = frozenset({"production", "prod"})
IMPORT_ITEM_PAGE_SIZE = 100
IMPORT_GET_RETRY_MAX_SECONDS = 30.0
TRANSIENT_POSTGRES_SQLSTATES = frozenset({"57P01", "57P02", "57P03"})
TRANSIENT_POSTGRES_ERROR_MARKERS = (
    "connection failed",
    "connection is closed",
    "connection reset by peer",
    "could not connect to server",
    "could not receive data from server",
    "network is unreachable",
    "server closed the connection unexpectedly",
    "ssl connection has been closed unexpectedly",
    "ssl syscall error",
    "terminating connection due to administrator command",
    "the connection is lost",
)
GRAPH_SYNC_EVENT_TYPES = (
    OutboxEventType.EXTRACTION_REVISION_CHANGED.value,
    OutboxEventType.JOB_PUBLISHED.value,
    OutboxEventType.JOB_ARCHIVED.value,
    OutboxEventType.SKILL_PUBLISHED.value,
    OutboxEventType.SKILL_ARCHIVED.value,
    OutboxEventType.SKILL_MERGED.value,
)
INPUT_TEXT_FIELDS = ("raw_text", "annotation_text", "jd_text", "text")
OPTIONAL_JOB_FIELDS = ("url", "published_at")
class PipelineE2EError(RuntimeError):
    """A user-actionable end-to-end validation failure."""


@dataclass(frozen=True, slots=True)
class ResourceState:
    resource_id: str
    status: str
    name: str


@dataclass(frozen=True, slots=True)
class RunEntities:
    external_id: str
    raw_posting_id: str
    extraction_ids: tuple[str, ...]
    job_id: str
    job_version_id: str
    job_version_number: int
    job_current_version: int
    job_status: str
    skills: tuple[ResourceState, ...]

    @property
    def is_current_job_version(self) -> bool:
        return self.job_version_number == self.job_current_version


@dataclass(frozen=True, slots=True)
class ImportRunResult:
    entities: tuple[RunEntities, ...]
    attempts: tuple[dict[str, Any], ...]
    failed_external_ids: tuple[str, ...]
    successful_tasks: tuple[tuple[str, int], ...]


@dataclass(frozen=True, slots=True)
class FieldSeedResult:
    created: int
    updated: int
    unchanged: int
    published: int
    database_total: int


class ApiRecorder:
    """Call TestClient and retain a redaction-safe HTTP transcript."""

    def __init__(self, client: TestClient) -> None:
        self._client = client
        self.records: list[dict[str, Any]] = []

    def request(
        self,
        method: str,
        path: str,
        *,
        json_body: dict[str, Any] | None = None,
        accepted_statuses: set[int] | None = None,
    ) -> dict[str, Any]:
        response = self._client.request(method, path, json=json_body)
        try:
            payload = response.json()
        except ValueError as error:
            payload = {"raw_body": response.text}
            self.records.append(
                {
                    "method": method,
                    "path": path,
                    "status_code": response.status_code,
                    "request": json_body,
                    "response": payload,
                }
            )
            raise PipelineE2EError(f"{method} {path} 返回了非 JSON 响应") from error

        self.records.append(
            {
                "method": method,
                "path": path,
                "status_code": response.status_code,
                "request": json_body,
                "response": payload,
            }
        )
        expected = accepted_statuses or {200}
        if response.status_code not in expected:
            raise PipelineE2EError(
                f"{method} {path} HTTP {response.status_code}: "
                f"{_api_error_message(payload)}"
            )
        if not isinstance(payload, dict) or payload.get("success") is not True:
            raise PipelineE2EError(
                f"{method} {path} 业务响应失败: {_api_error_message(payload)}"
            )
        data = payload.get("data")
        if not isinstance(data, dict):
            raise PipelineE2EError(f"{method} {path} 响应缺少 data 对象")
        return data

    def record_retryable_get_error(
        self,
        path: str,
        error: BaseException,
        *,
        consecutive_failures: int,
        retry_in_seconds: float,
    ) -> None:
        """Retain retry diagnostics without replaying non-idempotent requests."""
        self.records.append(
            {
                "method": "GET",
                "path": path,
                "status_code": None,
                "request": None,
                "response": {
                    "retryable_transport_error": {
                        "type": type(error).__name__,
                        "message": _single_line_error(error),
                        "consecutive_failures": consecutive_failures,
                        "retry_in_seconds": round(retry_in_seconds, 3),
                    }
                },
            }
        )


def _api_error_message(payload: Any) -> str:
    if isinstance(payload, dict):
        error = payload.get("error")
        if isinstance(error, dict):
            code = error.get("code")
            message = error.get("message")
            return f"{code}: {message}"
    return str(payload)


def _single_line_error(error: BaseException, *, limit: int = 500) -> str:
    message = " ".join(str(error).split())
    if len(message) <= limit:
        return message
    return f"{message[: limit - 3]}..."


def _is_transient_postgres_operational_error(error: BaseException) -> bool:
    """Recognize connection-level PostgreSQL failures safe for an idempotent GET."""
    if isinstance(error, SQLAlchemyOperationalError):
        if error.connection_invalidated:
            return True
        original: BaseException = error.orig
    elif isinstance(error, PsycopgOperationalError):
        original = error
    else:
        return False

    sqlstate = getattr(original, "sqlstate", None) or getattr(original, "pgcode", None)
    if isinstance(sqlstate, str) and (
        sqlstate.startswith("08") or sqlstate in TRANSIENT_POSTGRES_SQLSTATES
    ):
        return True

    message = str(original).casefold()
    return any(marker in message for marker in TRANSIENT_POSTGRES_ERROR_MARKERS)


def make_run_id(now: datetime | None = None) -> str:
    timestamp = (now or datetime.now().astimezone()).strftime("%Y%m%dT%H%M%S")
    return f"{timestamp}-{uuid4().hex[:8]}"


def assert_non_production(environment: str) -> None:
    normalized = environment.strip().lower()
    if normalized in PRODUCTION_ENVIRONMENTS:
        raise PipelineE2EError(
            "拒绝执行：该脚本会清空业务数据并写入测试数据，不能在生产环境运行"
        )


def _load_sibling_tool(
    filename: str,
    *,
    module_name: str,
    purpose: str,
) -> ModuleType:
    path = Path(__file__).with_name(filename)
    spec = importlib.util.spec_from_file_location(
        module_name,
        path,
    )
    if spec is None or spec.loader is None:
        raise PipelineE2EError(f"无法加载{purpose}: {path}")
    module = importlib.util.module_from_spec(spec)
    sys.modules[spec.name] = module
    spec.loader.exec_module(module)
    return module


def _load_seed_tool() -> ModuleType:
    return _load_sibling_tool(
        "seed_occupation_fields.py",
        module_name="artifex_pipeline_e2e_seed_fields",
        purpose="领域写入工具",
    )


def _load_cleanup_tools() -> tuple[ModuleType, ModuleType]:
    clear_database_tool = _load_sibling_tool(
        "clear_database.py",
        module_name="artifex_pipeline_e2e_clear_database",
        purpose="PostgreSQL 清库工具",
    )
    clear_graph_tool = _load_sibling_tool(
        "clear_graph.py",
        module_name="artifex_pipeline_e2e_clear_graph",
        purpose="Neo4j 清库工具",
    )
    return clear_database_tool, clear_graph_tool


def _require_string(
    payload: Mapping[str, Any],
    key: str,
    *,
    required: bool = True,
) -> str | None:
    value = payload.get(key)
    if value is None and not required:
        return None
    if not isinstance(value, str) or not value.strip():
        raise PipelineE2EError(f"输入字段 {key!r} 必须是非空字符串")
    return value.strip()


def _optional_string(
    payload: Mapping[str, Any],
    key: str,
) -> str | None:
    value = payload.get(key)
    if value is None:
        return None
    if not isinstance(value, str) or not value.strip():
        raise PipelineE2EError(f"输入字段 {key!r} 必须是非空字符串")
    return value.strip()


def _first_text(
    payload: Mapping[str, Any],
    keys: Sequence[str],
) -> str | None:
    for key in keys:
        value = payload.get(key)
        if isinstance(value, str) and value.strip():
            return value.strip()
    return None


def _derived_title(raw_text: str, fallback: str) -> str:
    title = next(
        (line.strip() for line in raw_text.splitlines() if line.strip()),
        fallback,
    )
    return title[:300]


def _split_derived_title_and_body(raw_text: str, fallback: str) -> tuple[str, str]:
    lines = [line.strip() for line in raw_text.splitlines() if line.strip()]
    title = _derived_title(raw_text, fallback)
    body = "\n".join(lines[1:]).strip()
    return title, body or raw_text


def normalize_job_input(
    item: Mapping[str, Any],
    *,
    run_id: str,
    index: int,
) -> dict[str, Any]:
    """Normalize one direct JSON object read from a JSONL input file."""
    raw_jd = _optional_string(item, "raw_jd")
    raw_text = _first_text(item, INPUT_TEXT_FIELDS)
    if raw_jd is None and raw_text is None:
        raise PipelineE2EError(
            "输入缺少非空 JD 文本；支持 raw_text、annotation_text、jd_text、text"
        )

    if raw_jd is None:
        title = _optional_string(item, "title")
        if title is None:
            title, raw_text = _split_derived_title_and_body(
                raw_text,
                f"ARTIFEX E2E JD {index + 1}",
            )
        elif len(title) > 300:
            title = title[:300]
        raw_jd = f"{title}\n{raw_text}"

    external_id = f"artifex-pipeline-e2e-{run_id}-{index + 1:04d}"

    result: dict[str, Any] = {
        "external_id": external_id,
        "raw_jd": raw_jd,
    }
    for key in OPTIONAL_JOB_FIELDS:
        value = _optional_string(item, key)
        if value is not None:
            result[key] = value
    return result


def read_jsonl_items(input_path: Path) -> list[Mapping[str, Any]]:
    """Read one direct JSON object per non-empty line from a JSONL file."""
    if input_path.suffix.lower() != ".jsonl":
        raise PipelineE2EError(f"E2E 输入只能是 .jsonl 文件，实际为: {input_path.name}")

    items: list[Mapping[str, Any]] = []
    try:
        with input_path.expanduser().open(encoding="utf-8") as handle:
            for line_number, line in enumerate(handle, start=1):
                if not line.strip():
                    continue
                try:
                    item = json.loads(line)
                except json.JSONDecodeError as error:
                    raise PipelineE2EError(
                        f"JSONL 第 {line_number} 行不是有效 JSON: {error.msg}"
                    ) from error
                if not isinstance(item, Mapping):
                    raise PipelineE2EError(
                        f"JSONL 第 {line_number} 行必须是 JSON 对象，"
                        f"不能是 {type(item).__name__}"
                    )
                items.append(item)
    except PipelineE2EError:
        raise
    except OSError as error:
        raise PipelineE2EError(f"无法读取输入 JSONL: {error}") from error

    if not items:
        raise PipelineE2EError("JSONL 输入不能为空，至少需要一条 JD 记录")
    return items


def read_legacy_json_items(input_path: Path) -> list[Mapping[str, Any]]:
    """Read the pre-JSONL single-object or array input format."""
    try:
        loaded = json.loads(input_path.expanduser().read_text(encoding="utf-8"))
    except (OSError, json.JSONDecodeError) as error:
        raise PipelineE2EError(f"无法读取旧版 JSON 输入: {error}") from error

    if isinstance(loaded, Mapping):
        items: Any = [loaded]
    elif isinstance(loaded, list):
        items = loaded
    else:
        raise PipelineE2EError("旧版 JSON 输入必须是 JD 对象或非空 JD 数组")
    if not items:
        raise PipelineE2EError("旧版 JSON 输入不能为空，至少需要一条 JD 记录")
    if not all(isinstance(item, Mapping) for item in items):
        raise PipelineE2EError("旧版 JSON 中的每条 JD 都必须是 JSON 对象")
    return list(items)


def read_input_items(input_path: Path) -> tuple[list[Mapping[str, Any]], str]:
    """Read either the current JSONL input or the legacy JSON input."""
    suffix = input_path.suffix.lower()
    if suffix == ".jsonl":
        return read_jsonl_items(input_path), "jsonl"
    if suffix == ".json":
        return read_legacy_json_items(input_path), "legacy_json"
    raise PipelineE2EError(
        f"E2E 输入只能是 .jsonl 或旧版 .json 文件，实际为: {input_path.name}"
    )


def build_job_inputs(
    run_id: str,
    input_path: Path,
) -> tuple[list[dict[str, Any]], dict[str, Any]]:
    """Read local JSONL or legacy JSON records without changing JD content."""
    raw_items, input_kind = read_input_items(input_path)
    jobs = [
        normalize_job_input(
            item,
            run_id=run_id,
            index=index,
        )
        for index, item in enumerate(raw_items)
    ]
    external_ids = [item["external_id"] for item in jobs]
    if len(set(external_ids)) != len(external_ids):
        raise PipelineE2EError("--input 生成了重复 external_id")
    metadata = {
        "kind": input_kind,
        "path": str(input_path.expanduser().resolve()),
        "line_count": len(raw_items),
        "selected_count": len(jobs),
    }
    return jobs, metadata


def resolve_job_inputs(
    args: argparse.Namespace,
    run_id: str,
) -> tuple[list[dict[str, Any]], dict[str, Any]]:
    input_path = getattr(args, "input", None)
    if not isinstance(input_path, Path):
        raise PipelineE2EError("E2E 必须通过 --input 提供本地 JSONL 或旧版 JSON 文件")
    return build_job_inputs(run_id, input_path)


def create_output_directory(output_root: Path, run_id: str) -> Path:
    output_dir = output_root.expanduser().resolve() / run_id
    try:
        output_dir.mkdir(parents=True, exist_ok=False)
    except FileExistsError as error:
        raise PipelineE2EError(f"输出目录已存在，拒绝覆盖: {output_dir}") from error
    return output_dir


def confirm_targets(settings: Settings, *, job_count_hint: int) -> bool:
    token = f"{settings.postgres_db}/{settings.neo4j_db}"
    print(
        "本次测试会先清空目标 PostgreSQL 业务表和 Neo4j 业务图，"
        f"再写入并发布 {job_count_hint} 条真实 JD，最后导出两库。"
    )
    print("Schema、约束、索引和 migration 记录会保留；现有业务数据会被删除。")
    print(
        "目标："
        f"PostgreSQL {settings.postgres_host}:{settings.postgres_port}/"
        f"{settings.postgres_db}；Neo4j database={settings.neo4j_db}"
    )
    return input(f"请输入“{token}”确认：").strip() == token


async def clear_test_datastores(settings: Settings) -> dict[str, Any]:
    """Clear both test datastores and verify that no business data remains."""
    assert_non_production(settings.environment)
    clear_database_tool, clear_graph_tool = _load_cleanup_tools()

    graph_driver = create_neo4j_driver(settings)
    try:
        await graph_driver.verify_connectivity()
        (
            graph_nodes_before,
            graph_relationships_before,
        ) = await clear_graph_tool.get_graph_counts(
            graph_driver,
            settings.neo4j_db,
        )
        if graph_nodes_before or graph_relationships_before:
            await clear_graph_tool.clear_graph(
                graph_driver,
                settings.neo4j_db,
            )
        (
            graph_nodes_after,
            graph_relationships_after,
        ) = await clear_graph_tool.get_graph_counts(
            graph_driver,
            settings.neo4j_db,
        )
        if graph_nodes_after or graph_relationships_after:
            raise PipelineE2EError(
                "Neo4j 清库校验失败："
                f"仍有 {graph_nodes_after} 个业务节点和 "
                f"{graph_relationships_after} 条业务关系"
            )
    finally:
        await graph_driver.close()

    postgres_schema = str(clear_database_tool.DEFAULT_SCHEMA)
    postgres_engine = create_postgres_engine(settings)
    try:
        (
            postgres_database,
            table_names,
        ) = await clear_database_tool.get_database_information(
            postgres_engine,
            postgres_schema,
        )
        postgres_rows_before = await clear_database_tool.count_table_rows(
            postgres_engine,
            postgres_schema,
            table_names,
        )
        if table_names:
            await clear_database_tool.truncate_tables(
                postgres_engine,
                postgres_schema,
                table_names,
                cascade=False,
            )
        postgres_rows_after = await clear_database_tool.count_table_rows(
            postgres_engine,
            postgres_schema,
            table_names,
        )
        remaining_postgres_rows = sum(postgres_rows_after.values())
        if remaining_postgres_rows:
            raise PipelineE2EError(
                f"PostgreSQL 清库校验失败：仍有 {remaining_postgres_rows} 行业务数据"
            )
    finally:
        await postgres_engine.dispose()

    return {
        "order": ["neo4j", "postgres"],
        "neo4j": {
            "database": settings.neo4j_db,
            "nodes_before": graph_nodes_before,
            "relationships_before": graph_relationships_before,
            "nodes_after": graph_nodes_after,
            "relationships_after": graph_relationships_after,
            "preserved": ["constraints", "indexes", "ArtifexMigration"],
        },
        "postgres": {
            "database": str(postgres_database),
            "schema": postgres_schema,
            "table_count": len(table_names),
            "rows_before": sum(postgres_rows_before.values()),
            "rows_after": remaining_postgres_rows,
            "preserved": ["schema", "constraints", "indexes", "alembic_version"],
        },
    }


async def prepare_datastores(settings: Settings) -> dict[str, Any]:
    """Restore identity roots, seed fields, and verify migrations before workers."""
    seed_tool = _load_seed_tool()
    seed_tool.validate_hardcoded_catalog()

    engine = create_postgres_engine(settings)
    session_factory = create_postgres_session_factory(
        engine,
        workspace_id=DEFAULT_WORKSPACE_ID,
    )
    try:
        database_name = await seed_tool.get_database_name(engine)
        identity_root = await _ensure_default_workspace_root(engine)
        summary = await seed_tool.seed_transaction(
            session_factory,
            rollback=False,
        )
        published, database_total = await seed_tool.verify_seed(session_factory)
        field_result = FieldSeedResult(
            created=summary.created,
            updated=summary.updated,
            unchanged=summary.unchanged,
            published=published,
            database_total=database_total,
        )
        async with engine.connect() as connection:
            revisions = (
                (
                    await connection.execute(
                        text(
                            "SELECT version_num FROM alembic_version ORDER BY version_num"
                        )
                    )
                )
                .scalars()
                .all()
            )
    finally:
        await engine.dispose()

    neo4j_driver = create_neo4j_driver(settings)
    try:
        await neo4j_driver.verify_connectivity()
        migration_manager = Neo4jMigrationManager(
            neo4j_driver,
            settings.neo4j_db,
        )
        await migration_manager.check()
        neo4j_revision = await migration_manager.current()
    finally:
        await neo4j_driver.close()

    return {
        "postgres_database": database_name,
        "postgres_revisions": [str(value) for value in revisions],
        "identity_root": identity_root,
        "field_seed": asdict(field_result),
        "neo4j_database": settings.neo4j_db,
        "neo4j_revision": neo4j_revision,
    }


async def _ensure_default_workspace_root(engine: AsyncEngine) -> dict[str, str]:
    """Recreate migration-seeded identity parents removed by the E2E truncate."""
    async with engine.begin() as connection:
        await connection.execute(
            text(
                """
                INSERT INTO organizations (organization_id, name, slug)
                VALUES (:organization_id, 'ARTIFEX', 'default')
                ON CONFLICT (organization_id) DO NOTHING
                """
            ),
            {"organization_id": DEFAULT_ORGANIZATION_ID},
        )
        await connection.execute(
            text(
                """
                INSERT INTO workspaces (
                    workspace_id,
                    organization_id,
                    name,
                    slug
                )
                VALUES (
                    :workspace_id,
                    :organization_id,
                    'Default Workspace',
                    'default'
                )
                ON CONFLICT (workspace_id) DO NOTHING
                """
            ),
            {
                "workspace_id": DEFAULT_WORKSPACE_ID,
                "organization_id": DEFAULT_ORGANIZATION_ID,
            },
        )
        root = (
            (
                await connection.execute(
                    text(
                        """
                        SELECT
                            organization.organization_id,
                            workspace.workspace_id
                        FROM organizations AS organization
                        JOIN workspaces AS workspace
                          ON workspace.organization_id = organization.organization_id
                        WHERE organization.organization_id = :organization_id
                          AND workspace.workspace_id = :workspace_id
                        """
                    ),
                    {
                        "organization_id": DEFAULT_ORGANIZATION_ID,
                        "workspace_id": DEFAULT_WORKSPACE_ID,
                    },
                )
            )
            .mappings()
            .one_or_none()
        )
    if root is None:
        raise PipelineE2EError("清库后无法重建默认 Organization/Workspace 根记录")
    return {
        "organization_id": str(root["organization_id"]),
        "workspace_id": str(root["workspace_id"]),
    }


def require_pipeline_dependencies(health: dict[str, Any]) -> None:
    dependencies = health.get("dependencies")
    if not isinstance(dependencies, dict):
        raise PipelineE2EError("依赖健康响应缺少 dependencies")
    failures = []
    for name in ("postgres", "neo4j", "llm"):
        status = dependencies.get(name)
        if not isinstance(status, dict) or status.get("status") != "ok":
            failures.append(f"{name}={status}")
    if failures:
        raise PipelineE2EError("端到端链路依赖不可用: " + "; ".join(failures))


def wait_for_import(
    api: ApiRecorder,
    task_id: str,
    *,
    timeout_seconds: float,
    poll_interval: float,
) -> tuple[dict[str, Any], dict[str, Any]]:
    deadline = time.monotonic() + timeout_seconds
    latest: dict[str, Any] = {}
    last_reported: tuple[Any, Any] | None = None

    def request_get(path: str) -> dict[str, Any]:
        consecutive_failures = 0
        outage_started: float | None = None
        while True:
            now = time.monotonic()
            if now >= deadline:
                raise PipelineE2EError(
                    f"等待导入任务超时（{timeout_seconds:g}s），最后状态={latest}"
                )
            try:
                result = api.request("GET", path)
            except (SQLAlchemyOperationalError, PsycopgOperationalError) as error:
                if not _is_transient_postgres_operational_error(error):
                    raise
                now = time.monotonic()
                if outage_started is None:
                    outage_started = now
                consecutive_failures += 1
                remaining = max(deadline - now, 0.0)
                retry_delay = min(
                    poll_interval * (2 ** min(consecutive_failures - 1, 4)),
                    IMPORT_GET_RETRY_MAX_SECONDS,
                    remaining,
                )
                error_message = _single_line_error(error)
                print(
                    f"[import] task={task_id} GET {path} 遇到瞬态 PostgreSQL "
                    f"故障，连续失败={consecutive_failures}，"
                    f"{retry_delay:.3f}s 后重试：{error_message}"
                )
                if isinstance(api, ApiRecorder):
                    api.record_retryable_get_error(
                        path,
                        error,
                        consecutive_failures=consecutive_failures,
                        retry_in_seconds=retry_delay,
                    )
                if remaining <= 0:
                    raise PipelineE2EError(
                        f"等待导入任务超时（{timeout_seconds:g}s），"
                        f"连续瞬态 PostgreSQL 故障={consecutive_failures}，"
                        f"最后状态={latest}"
                    ) from error
                time.sleep(retry_delay)
                continue

            if consecutive_failures:
                assert outage_started is not None
                outage_seconds = max(time.monotonic() - outage_started, 0.0)
                print(
                    f"[import] task={task_id} GET {path} PostgreSQL 连接已恢复；"
                    f"连续失败={consecutive_failures}，故障持续={outage_seconds:.3f}s"
                )
            return result

    while time.monotonic() < deadline:
        latest = request_get(f"/api/v1/imports/{task_id}")
        status = latest.get("status")
        progress = latest.get("progress")
        state = (status, progress)
        if state != last_reported:
            last_reported = state
            print(f"[import] task={task_id} status={status} progress={progress}")
        if status in TERMINAL_IMPORT_STATUSES:
            all_items: list[dict[str, Any]] = []
            seen_item_ids: set[int] = set()
            expected_total: int | None = None
            page = 1
            while True:
                item_page = request_get(
                    f"/api/v1/imports/{task_id}/items?"
                    f"page={page}&page_size={IMPORT_ITEM_PAGE_SIZE}",
                )
                returned_page = item_page.get("page")
                returned_page_size = item_page.get("page_size")
                total = item_page.get("total")
                has_next = item_page.get("has_next")
                raw_items = item_page.get("items")
                if returned_page != page:
                    raise PipelineE2EError(
                        f"导入任务 {task_id} 明细分页没有前进："
                        f"requested_page={page}, returned_page={returned_page}"
                    )
                if returned_page_size != IMPORT_ITEM_PAGE_SIZE:
                    raise PipelineE2EError(
                        f"导入任务 {task_id} 明细 page_size 不符合预期："
                        f"expected={IMPORT_ITEM_PAGE_SIZE}, actual={returned_page_size}"
                    )
                if isinstance(total, bool) or not isinstance(total, int) or total < 0:
                    raise PipelineE2EError(
                        f"导入任务 {task_id} 明细 total 不合法：{total!r}"
                    )
                if not isinstance(has_next, bool):
                    raise PipelineE2EError(
                        f"导入任务 {task_id} 明细 has_next 不合法：{has_next!r}"
                    )
                if not isinstance(raw_items, list):
                    raise PipelineE2EError(
                        f"导入任务 {task_id} 明细响应缺少 items 数组"
                    )
                if expected_total is None:
                    expected_total = total
                elif total != expected_total:
                    raise PipelineE2EError(
                        f"导入任务 {task_id} 明细 total 在分页期间变化："
                        f"expected={expected_total}, actual={total}"
                    )
                if has_next and not raw_items:
                    raise PipelineE2EError(
                        f"导入任务 {task_id} 明细分页没有前进："
                        f"page={page} 为空但 has_next=true"
                    )
                for item in raw_items:
                    if not isinstance(item, dict):
                        raise PipelineE2EError(
                            f"导入任务 {task_id} 明细 page={page} 包含非对象条目"
                        )
                    item_id = item.get("item_id")
                    if (
                        isinstance(item_id, bool)
                        or not isinstance(item_id, int)
                        or item_id < 1
                    ):
                        raise PipelineE2EError(
                            f"导入任务 {task_id} 明细 item_id 不合法：{item_id!r}"
                        )
                    if item_id in seen_item_ids:
                        raise PipelineE2EError(
                            f"导入任务 {task_id} 明细分页出现重复 item_id={item_id}"
                        )
                    seen_item_ids.add(item_id)
                    all_items.append(item)
                assert expected_total is not None
                if len(all_items) > expected_total:
                    raise PipelineE2EError(
                        f"导入任务 {task_id} 明细数量超过 total："
                        f"loaded={len(all_items)}, total={expected_total}"
                    )
                expected_has_next = len(all_items) < expected_total
                if has_next != expected_has_next:
                    raise PipelineE2EError(
                        f"导入任务 {task_id} 明细 has_next 与 total 不一致："
                        f"page={page}, loaded={len(all_items)}, "
                        f"total={expected_total}, has_next={has_next}"
                    )
                if not has_next:
                    items = {
                        "items": all_items,
                        "page": 1,
                        "page_size": IMPORT_ITEM_PAGE_SIZE,
                        "total": expected_total,
                        "has_next": False,
                        "pages_fetched": page,
                    }
                    break
                page += 1
            if status == "cancelled":
                raise PipelineE2EError(
                    "导入任务被取消："
                    f"{latest.get('message')}; items={items.get('items')}"
                )
            return latest, items
        time.sleep(poll_interval)
    raise PipelineE2EError(
        f"等待导入任务超时（{timeout_seconds:g}s），最后状态={latest}"
    )


async def load_run_entities(
    settings: Settings,
    successful_tasks: Sequence[tuple[str, int]],
) -> tuple[RunEntities, ...]:
    """Load one final entity snapshot after every attempt has stabilized."""
    engine = create_postgres_engine(settings)
    session_factory = create_postgres_session_factory(
        engine,
        workspace_id=DEFAULT_WORKSPACE_ID,
    )
    try:
        async with session_factory() as session:
            entities: list[RunEntities] = []
            for task_id, expected_count in successful_tasks:
                item_rows = (
                    await session.execute(
                        select(
                            ImportTaskItem.external_id,
                            ImportTaskItem.raw_posting_id,
                        )
                        .where(
                            ImportTaskItem.task_id == task_id,
                            ImportTaskItem.status == "succeeded",
                            ImportTaskItem.raw_posting_id.is_not(None),
                        )
                        .order_by(ImportTaskItem.item_id)
                    )
                ).all()
                if len(item_rows) != expected_count:
                    raise PipelineE2EError(
                        f"任务 {task_id} 应产生 {expected_count} 条成功 raw posting，"
                        f"实际={len(item_rows)}"
                    )
                for item_row in item_rows:
                    if item_row.raw_posting_id is None:
                        raise PipelineE2EError(
                            f"任务条目 {item_row.external_id} 缺少 raw_posting_id"
                        )
                    raw_posting_id = str(item_row.raw_posting_id)
                    version_row = (
                        await session.execute(
                            select(JobVersion, Job)
                            .join(
                                JobVersionSource,
                                JobVersionSource.job_version_id
                                == JobVersion.job_version_id,
                            )
                            .join(Job, Job.job_id == JobVersion.job_id)
                            .where(JobVersionSource.raw_posting_id == raw_posting_id)
                            .order_by(
                                JobVersion.created_at.desc(),
                                JobVersion.version.desc(),
                            )
                            .limit(1)
                        )
                    ).one_or_none()
                    if version_row is None:
                        raise PipelineE2EError(
                            f"raw posting {raw_posting_id} 未关联 JobVersion"
                        )
                    version, job = version_row

                    extraction_ids = tuple(
                        (
                            await session.scalars(
                                select(ExtractionRun.extraction_id)
                                .where(
                                    ExtractionRun.job_version_id
                                    == version.job_version_id
                                )
                                .order_by(ExtractionRun.created_at)
                            )
                        ).all()
                    )
                    skill_rows = (
                        await session.execute(
                            select(Skill.skill_id, Skill.status, Skill.name)
                            .join(
                                JobVersionSkill,
                                JobVersionSkill.skill_id == Skill.skill_id,
                            )
                            .where(
                                JobVersionSkill.job_version_id == version.job_version_id
                            )
                            .order_by(Skill.skill_id)
                        )
                    ).all()
                    if not skill_rows:
                        raise PipelineE2EError(
                            f"JobVersion {version.job_version_id} 没有技能关系"
                        )
                    entities.append(
                        RunEntities(
                            external_id=str(item_row.external_id),
                            raw_posting_id=raw_posting_id,
                            extraction_ids=tuple(
                                str(value) for value in extraction_ids
                            ),
                            job_id=str(job.job_id),
                            job_version_id=str(version.job_version_id),
                            job_version_number=int(version.version),
                            job_current_version=int(job.current_version),
                            job_status=str(version.review_status),
                            skills=tuple(
                                ResourceState(
                                    resource_id=str(row.skill_id),
                                    status=str(row.status),
                                    name=str(row.name),
                                )
                                for row in skill_rows
                            ),
                        )
                    )
            return tuple(entities)
    finally:
        await engine.dispose()


async def wait_for_skill_resolution_outbox(
    settings: Settings,
    task_id: str,
    *,
    timeout_seconds: float,
    poll_interval: float,
) -> dict[str, Any]:
    """Wait until automatic skill repair has stabilized this task's skills."""
    deadline = time.monotonic() + timeout_seconds
    engine = create_postgres_engine(settings)
    session_factory = create_postgres_session_factory(
        engine,
        workspace_id=DEFAULT_WORKSPACE_ID,
    )
    latest: OutboxEvent | None = None
    reported: tuple[str, int] | None = None
    try:
        while time.monotonic() < deadline:
            async with session_factory() as session:
                latest = await session.scalar(
                    select(OutboxEvent)
                    .where(
                        OutboxEvent.event_type
                        == OutboxEventType.SKILL_RESOLUTION_REQUESTED.value,
                        OutboxEvent.aggregate_type == "import_task",
                        OutboxEvent.aggregate_id == task_id,
                    )
                    .order_by(OutboxEvent.created_at.desc())
                    .limit(1)
                )
                if latest is not None:
                    state = (str(latest.status), int(latest.retry_count))
                    if reported != state:
                        reported = state
                        print(
                            f"[skill-resolution] task={task_id} "
                            f"event={latest.event_id} status={latest.status} "
                            f"retry_count={latest.retry_count}"
                        )
                    if str(latest.status) == "processed":
                        return _outbox_to_dict(latest)
                    if str(latest.status) == "failed":
                        raise PipelineE2EError(
                            f"技能自动解析事件失败（{task_id}）: "
                            f"{latest.last_error or 'unknown error'}"
                        )
            await asyncio.sleep(poll_interval)
    finally:
        await engine.dispose()
    raise PipelineE2EError(
        f"等待 skill.resolution.requested outbox 超时"
        f"（task={task_id}, {timeout_seconds:g}s），"
        f"最后状态={str(latest.status) if latest is not None else 'missing'}"
    )


def run_import_attempts(
    api: ApiRecorder,
    settings: Settings,
    *,
    source_id: str,
    job_inputs: Sequence[dict[str, Any]],
    max_attempts: int,
    timeout_seconds: float,
    poll_interval: float,
) -> ImportRunResult:
    """Retry failed items and return without waiting for skill resolution."""
    pending = {str(item["external_id"]): dict(item) for item in job_inputs}
    # Keep task identities so the caller can observe auto-publication first,
    # then wait for background skill resolution and reload canonical skills.
    successful_tasks: list[tuple[str, int]] = []
    attempts: list[dict[str, Any]] = []
    for attempt in range(1, max_attempts + 1):
        attempt_started = time.monotonic()
        submitted_to_original: dict[str, str] = {}
        submitted: list[dict[str, Any]] = []
        for original_external_id, item in pending.items():
            sent = dict(item)
            sent_external_id = (
                original_external_id
                if attempt == 1
                else f"{original_external_id}-retry-{attempt}"
            )
            sent["external_id"] = sent_external_id
            submitted_to_original[sent_external_id] = original_external_id
            submitted.append(sent)

        accepted = api.request(
            "POST",
            "/api/v1/imports/job-postings",
            json_body={"source_id": source_id, "items": submitted},
            accepted_statuses={202},
        )
        if (
            accepted.get("accepted_count") != len(submitted)
            or accepted.get("rejected_count") != 0
        ):
            raise PipelineE2EError(
                "导入受理数量不符合预期："
                f"expected={len(submitted)}, response={accepted}"
            )
        task_id = str(accepted["task_id"])
        print(
            f"[import] attempt={attempt}/{max_attempts} "
            f"accepted={len(submitted)} task_id={task_id}"
        )
        task, task_items = wait_for_import(
            api,
            task_id,
            timeout_seconds=timeout_seconds,
            poll_interval=poll_interval,
        )
        skill_resolution = {
            "task_id": task_id,
            "status": "background_pending",
        }
        raw_details = task_items.get("items")
        if not isinstance(raw_details, list):
            raise PipelineE2EError(f"导入任务 {task_id} 响应缺少 items 数组")
        succeeded_sent = {
            str(item.get("external_id"))
            for item in raw_details
            if isinstance(item, Mapping)
            and item.get("status") == "succeeded"
            and str(item.get("external_id")) in submitted_to_original
        }
        if succeeded_sent:
            successful_tasks.append((task_id, len(succeeded_sent)))
        attempts.append(
            {
                "attempt": attempt,
                "submitted_count": len(submitted),
                "succeeded_count": len(succeeded_sent),
                "failed_count": len(submitted) - len(succeeded_sent),
                "duration_seconds": round(
                    time.monotonic() - attempt_started,
                    3,
                ),
                "task": task,
                "items": task_items,
                "skill_resolution": skill_resolution,
            }
        )

        next_pending: dict[str, dict[str, Any]] = {}
        for sent_external_id, original_external_id in submitted_to_original.items():
            if sent_external_id not in succeeded_sent:
                next_pending[original_external_id] = pending[original_external_id]
        pending = next_pending
        if not pending:
            break
        if attempt < max_attempts:
            print(
                f"[import] {len(pending)} 条失败，"
                f"将在 attempt={attempt + 1} 仅重试失败项"
            )
            time.sleep(min(2**attempt, 8))

    entities = (
        asyncio.run(load_run_entities(settings, tuple(successful_tasks)))
        if successful_tasks
        else ()
    )
    return ImportRunResult(
        entities=entities,
        attempts=tuple(attempts),
        failed_external_ids=tuple(sorted(pending)),
        successful_tasks=tuple(successful_tasks),
    )


async def wait_for_skill_resolution_tasks(
    settings: Settings,
    successful_tasks: Sequence[tuple[str, int]],
    *,
    timeout_seconds: float,
    poll_interval: float,
) -> dict[str, dict[str, Any]]:
    results: dict[str, dict[str, Any]] = {}
    for task_id, _expected_count in successful_tasks:
        results[task_id] = await wait_for_skill_resolution_outbox(
            settings,
            task_id,
            timeout_seconds=timeout_seconds,
            poll_interval=poll_interval,
        )
    return results


async def wait_for_graph_outbox_drain(
    settings: Settings,
    *,
    timeout_seconds: float,
    poll_interval: float,
) -> dict[str, int | str]:
    """Wait for graph events emitted before and during background resolution."""
    deadline = time.monotonic() + timeout_seconds
    engine = create_postgres_engine(settings)
    session_factory = create_postgres_session_factory(
        engine,
        workspace_id=DEFAULT_WORKSPACE_ID,
    )
    try:
        while time.monotonic() < deadline:
            async with session_factory() as session:
                events = tuple(
                    (
                        await session.scalars(
                            select(OutboxEvent)
                            .where(
                                OutboxEvent.event_type.in_(
                                    GRAPH_SYNC_EVENT_TYPES
                                ),
                                OutboxEvent.status.in_(("pending", "failed")),
                            )
                            .order_by(OutboxEvent.created_at, OutboxEvent.event_id)
                        )
                    ).all()
                )
            failed = [event for event in events if event.status == "failed"]
            if failed:
                details = "; ".join(
                    f"{event.event_id}: {event.last_error or 'unknown error'}"
                    for event in failed
                )
                raise PipelineE2EError(f"图同步 Outbox 失败: {details}")
            if not events:
                return {"status": "processed", "pending_count": 0}
            await asyncio.sleep(poll_interval)
    finally:
        await engine.dispose()
    raise PipelineE2EError(
        f"等待图同步 Outbox 清空超时（{timeout_seconds:g}s）"
    )


def build_processing_metrics(
    *,
    total_items: int,
    succeeded_items: int,
    import_duration_seconds: float,
    attempts: Sequence[Mapping[str, Any]],
) -> dict[str, Any]:
    """Build stable batch metrics from unique inputs and import wall time."""
    if total_items < 0:
        raise PipelineE2EError("处理统计的总条数不能小于 0")
    if succeeded_items < 0 or succeeded_items > total_items:
        raise PipelineE2EError(
            "处理统计的成功条数不合法："
            f"succeeded={succeeded_items}, total={total_items}"
        )
    if import_duration_seconds < 0:
        raise PipelineE2EError("处理统计的导入耗时不能小于 0")

    attempted_items = sum(
        max(0, int(attempt.get("submitted_count", 0))) for attempt in attempts
    )
    failed_items = total_items - succeeded_items
    failure_rate = failed_items / total_items if total_items else 0.0
    average_seconds = import_duration_seconds / total_items if total_items else 0.0
    return {
        "total_items": total_items,
        "succeeded_items": succeeded_items,
        "failed_items": failed_items,
        "failure_rate": round(failure_rate, 6),
        "failure_rate_percent": round(failure_rate * 100, 3),
        "import_duration_seconds": round(import_duration_seconds, 3),
        "average_processing_seconds_per_item": round(average_seconds, 3),
        "attempt_count": len(attempts),
        "attempted_items_including_retries": attempted_items,
        "retried_items": max(0, attempted_items - total_items),
        "failure_rate_basis": "final_unique_input_items",
        "average_time_basis": (
            "import_wall_clock_seconds_per_original_item_including_retries"
        ),
    }


def format_processing_metrics(metrics: Mapping[str, Any]) -> str:
    """Format the two user-facing processing metrics consistently."""
    return (
        f"成功 {int(metrics['succeeded_items'])} 条，"
        f"失败 {int(metrics['failed_items'])} 条，"
        f"最终失败率 {float(metrics['failure_rate_percent']):.2f}%；"
        f"导入耗时 {float(metrics['import_duration_seconds']):.3f} 秒，"
        "平均 "
        f"{float(metrics['average_processing_seconds_per_item']):.3f} 秒/条"
    )


def build_skill_metrics(entities: Sequence[RunEntities]) -> dict[str, Any]:
    """Calculate unique skills and the batch-level skill reuse rate.

    A skill's first occurrence is the dictionary entry; every later
    job-skill occurrence is counted as a reused mention. This keeps the
    denominator tied to the published job-skill relations rather than to
    the number of jobs.
    """
    skill_ids = {skill.resource_id for entity in entities for skill in entity.skills}
    total_skill_mentions = sum(len(entity.skills) for entity in entities)
    reused_skill_mentions = max(0, total_skill_mentions - len(skill_ids))
    reuse_rate = (
        reused_skill_mentions / total_skill_mentions if total_skill_mentions else 0.0
    )
    return {
        "total_skills": len(skill_ids),
        "total_skill_mentions": total_skill_mentions,
        "reused_skill_mentions": reused_skill_mentions,
        "skill_reuse_rate": round(reuse_rate, 6),
        "skill_reuse_rate_percent": round(reuse_rate * 100, 3),
        "reuse_rate_basis": (
            "reused_skill_mentions / total_skill_mentions; "
            "each unique skill's first occurrence is excluded"
        ),
    }


def format_skill_metrics(metrics: Mapping[str, Any]) -> str:
    """Format the skill count and reuse rate for the E2E terminal output."""
    return (
        f"技能总数 {int(metrics['total_skills'])}，"
        f"技能引用 {int(metrics['total_skill_mentions'])} 次，"
        f"复用引用 {int(metrics['reused_skill_mentions'])} 次，"
        f"技能复用率 {float(metrics['skill_reuse_rate_percent']):.2f}%"
    )


def select_publish_entities(
    entities: Sequence[RunEntities],
) -> tuple[tuple[RunEntities, ...], tuple[RunEntities, ...]]:
    """Keep one current version per Job and report superseded run versions."""
    current_by_job: dict[str, RunEntities] = {}
    superseded: list[RunEntities] = []
    for entity in entities:
        if not entity.is_current_job_version:
            superseded.append(entity)
            continue
        existing = current_by_job.get(entity.job_id)
        if existing is not None and existing.job_version_id != entity.job_version_id:
            raise PipelineE2EError(
                f"岗位 {entity.job_id} 同时出现多个 current JobVersion"
            )
        current_by_job.setdefault(entity.job_id, entity)
    current = tuple(current_by_job[job_id] for job_id in sorted(current_by_job))
    if not current:
        raise PipelineE2EError("本次导入没有可发布的 current JobVersion")
    return current, tuple(superseded)


def verify_import_job_identities(
    entities: Sequence[RunEntities],
) -> dict[str, int]:
    """Reject source postings that were collapsed into versions of one Job."""
    versions_by_job: dict[str, set[str]] = {}
    sources_by_version: dict[tuple[str, str], set[str]] = {}
    for entity in entities:
        versions_by_job.setdefault(entity.job_id, set()).add(entity.job_version_id)
        sources_by_version.setdefault(
            (entity.job_id, entity.job_version_id),
            set(),
        ).add(entity.raw_posting_id)

    collisions = {
        job_id: sorted(version_ids)
        for job_id, version_ids in versions_by_job.items()
        if len(version_ids) > 1
    }
    if collisions:
        raise PipelineE2EError(
            "不同来源岗位被错误合并为同一个 Job："
            + "; ".join(
                f"{job_id}={version_ids}"
                for job_id, version_ids in sorted(collisions.items())
            )
        )

    return {
        "input_entities": len(entities),
        "distinct_job_ids": len(versions_by_job),
        "content_deduplicated_sources": sum(
            max(0, len(raw_posting_ids) - 1)
            for raw_posting_ids in sources_by_version.values()
        ),
        "cross_posting_job_collisions": 0,
    }


def collect_unique_skills(
    entities: Sequence[RunEntities],
) -> tuple[ResourceState, ...]:
    skills: dict[str, ResourceState] = {}
    for entity in entities:
        for skill in entity.skills:
            existing = skills.get(skill.resource_id)
            if existing is not None and existing.status != skill.status:
                raise PipelineE2EError(
                    f"技能 {skill.resource_id} 出现冲突状态："
                    f"{existing.status} / {skill.status}"
                )
            skills.setdefault(skill.resource_id, skill)
    return tuple(skills[skill_id] for skill_id in sorted(skills))


def verify_extraction_auto_published(
    entities: Sequence[RunEntities],
) -> dict[str, int]:
    unpublished_jobs = [
        entity.job_version_id
        for entity in entities
        if entity.job_status != "published"
    ]
    unpublished_skills = sorted(
        {
            skill.resource_id
            for entity in entities
            for skill in entity.skills
            if skill.status != "published"
        }
    )
    if unpublished_jobs or unpublished_skills:
        raise PipelineE2EError(
            "抽取结果未直接发布："
            f"job_versions={unpublished_jobs}, skills={unpublished_skills}"
        )
    return {
        "published_job_versions": len(entities),
        "published_skills": len(
            {skill.resource_id for entity in entities for skill in entity.skills}
        ),
    }
async def wait_for_job_outboxes(
    settings: Settings,
    job_ids: Sequence[str],
    *,
    timeout_seconds: float,
    poll_interval: float,
) -> dict[str, dict[str, Any]]:
    target_ids = frozenset(job_ids)
    if not target_ids:
        return {}
    deadline = time.monotonic() + timeout_seconds
    engine = create_postgres_engine(settings)
    session_factory = create_postgres_session_factory(
        engine,
        workspace_id=DEFAULT_WORKSPACE_ID,
    )
    latest_by_id: dict[str, OutboxEvent] = {}
    reported: dict[str, tuple[str, int]] = {}
    try:
        while time.monotonic() < deadline:
            async with session_factory() as session:
                events = (
                    await session.scalars(
                        select(OutboxEvent)
                        .where(
                            OutboxEvent.event_type
                            == OutboxEventType.JOB_PUBLISHED.value,
                            OutboxEvent.aggregate_type == "job",
                            OutboxEvent.aggregate_id.in_(target_ids),
                        )
                        .order_by(OutboxEvent.created_at.desc())
                    )
                ).all()
                latest_by_id = {}
                for event in events:
                    aggregate_id = str(event.aggregate_id)
                    latest_by_id.setdefault(aggregate_id, event)
                for aggregate_id, latest in latest_by_id.items():
                    status = str(latest.status)
                    state = (status, int(latest.retry_count))
                    if reported.get(aggregate_id) != state:
                        reported[aggregate_id] = state
                        print(
                            f"[outbox] job={aggregate_id} "
                            f"event={latest.event_id} status={status} "
                            f"retry_count={latest.retry_count}"
                        )
                    if status == "failed":
                        raise PipelineE2EError(
                            f"Neo4j 同步事件失败（{aggregate_id}）: "
                            f"{latest.last_error or 'unknown error'}"
                        )
                if target_ids.issubset(
                    {
                        aggregate_id
                        for aggregate_id, event in latest_by_id.items()
                        if str(event.status) == "processed"
                    }
                ):
                    return {
                        aggregate_id: _outbox_to_dict(latest_by_id[aggregate_id])
                        for aggregate_id in sorted(target_ids)
                    }
            await asyncio.sleep(poll_interval)
    finally:
        await engine.dispose()
    pending = sorted(target_ids - set(latest_by_id))
    raise PipelineE2EError(
        f"等待 {len(target_ids)} 个 job.published outbox 超时"
        f"（{timeout_seconds:g}s），无事件={pending}，"
        f"最后状态="
        f"{ {key: str(value.status) for key, value in latest_by_id.items()} }"
    )


async def wait_for_job_outbox(
    settings: Settings,
    job_id: str,
    *,
    timeout_seconds: float,
    poll_interval: float,
) -> dict[str, Any]:
    """Wait for one job aggregate's ``job.published`` event."""
    results = await wait_for_job_outboxes(
        settings,
        [job_id],
        timeout_seconds=timeout_seconds,
        poll_interval=poll_interval,
    )
    return results[job_id]


def _outbox_to_dict(event: OutboxEvent | None) -> dict[str, Any]:
    if event is None:
        return {}
    return {
        "event_id": event.event_id,
        "event_type": event.event_type,
        "aggregate_type": event.aggregate_type,
        "aggregate_id": event.aggregate_id,
        "payload": event.payload,
        "status": event.status,
        "retry_count": event.retry_count,
        "available_at": event.available_at,
        "processed_at": event.processed_at,
        "last_error": event.last_error,
        "created_at": event.created_at,
    }


def to_json_value(value: Any) -> Any:
    if value is None or isinstance(value, (str, int, float, bool)):
        return value
    if isinstance(value, Decimal):
        return str(value)
    if isinstance(value, (datetime, date, datetime_time)):
        return value.isoformat()
    if isinstance(value, Enum):
        return to_json_value(value.value)
    if isinstance(value, UUID):
        return str(value)
    if isinstance(value, bytes):
        return {
            "$encoding": "base64",
            "$value": base64.b64encode(value).decode("ascii"),
        }
    if isinstance(value, Mapping):
        return {str(key): to_json_value(item) for key, item in value.items()}
    if isinstance(value, (list, tuple)):
        return [to_json_value(item) for item in value]
    if isinstance(value, (set, frozenset)):
        return sorted((to_json_value(item) for item in value), key=str)
    if hasattr(value, "isoformat"):
        return value.isoformat()
    return str(value)


def write_json(path: Path, value: Any) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    temporary = path.with_name(f".{path.name}.{uuid4().hex}.part")
    try:
        temporary.write_text(
            json.dumps(
                to_json_value(value),
                ensure_ascii=False,
                indent=2,
                sort_keys=True,
            )
            + "\n",
            encoding="utf-8",
        )
        temporary.replace(path)
    finally:
        temporary.unlink(missing_ok=True)


def write_jsonl(path: Path, values: Sequence[Mapping[str, Any]]) -> None:
    """Write one JSON object per line using the same safe replacement pattern."""
    path.parent.mkdir(parents=True, exist_ok=True)
    temporary = path.with_name(f".{path.name}.{uuid4().hex}.part")
    try:
        with temporary.open("w", encoding="utf-8") as handle:
            for value in values:
                handle.write(
                    json.dumps(
                        to_json_value(value),
                        ensure_ascii=False,
                        sort_keys=True,
                        separators=(",", ":"),
                    )
                    + "\n"
                )
        temporary.replace(path)
    finally:
        temporary.unlink(missing_ok=True)


def write_text(path: Path, value: str) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    temporary = path.with_name(f".{path.name}.{uuid4().hex}.part")
    try:
        temporary.write_text(value, encoding="utf-8")
        temporary.replace(path)
    finally:
        temporary.unlink(missing_ok=True)


def _json_for_html(value: Any) -> str:
    """Serialize JSON safely inside a non-executable HTML script element."""
    return (
        json.dumps(
            to_json_value(value),
            ensure_ascii=False,
            separators=(",", ":"),
            sort_keys=True,
        )
        .replace("&", "\\u0026")
        .replace("<", "\\u003c")
        .replace(">", "\\u003e")
        .replace("\u2028", "\\u2028")
        .replace("\u2029", "\\u2029")
    )


def build_graph_visualization_payload(
    *,
    nodes: Sequence[Mapping[str, Any]],
    edges: Sequence[Mapping[str, Any]],
    stats: Mapping[str, Any],
    database: str,
    exported_at: datetime,
    processing_metrics: Mapping[str, Any] | None = None,
    skill_metrics: Mapping[str, Any] | None = None,
) -> dict[str, Any]:
    node_ids: set[str] = set()
    normalized_nodes: list[dict[str, Any]] = []
    for node in nodes:
        element_id = str(node.get("element_id") or "").strip()
        if not element_id:
            raise PipelineE2EError("Neo4j 可视化节点缺少 element_id")
        if element_id in node_ids:
            raise PipelineE2EError(f"Neo4j 可视化节点 ID 重复：{element_id}")
        node_ids.add(element_id)
        normalized_nodes.append(
            {
                "element_id": element_id,
                "labels": list(node.get("labels") or []),
                "properties": dict(node.get("properties") or {}),
            }
        )

    normalized_edges: list[dict[str, Any]] = []
    orphan_relationships: list[str] = []
    for edge in edges:
        source_id = str(edge.get("source_element_id") or "")
        target_id = str(edge.get("target_element_id") or "")
        relationship_id = str(edge.get("relationship_id") or "")
        if source_id not in node_ids or target_id not in node_ids:
            orphan_relationships.append(relationship_id or "<unknown>")
            continue
        normalized_edges.append(
            {
                "source_element_id": source_id,
                "target_element_id": target_id,
                "relationship_id": relationship_id,
                "rel_type": str(edge.get("rel_type") or "RELATED_TO"),
                "properties": dict(edge.get("properties") or {}),
            }
        )
    if orphan_relationships:
        raise PipelineE2EError(
            f"Neo4j 可视化关系存在缺失端点：{orphan_relationships[:10]}"
        )

    return {
        "format": "artifex-neo4j-visualization-v1",
        "database": database,
        "exported_at": exported_at,
        "stats": dict(stats),
        "processing_metrics": dict(processing_metrics or {}),
        "skill_metrics": dict(skill_metrics or {}),
        "nodes": normalized_nodes,
        "edges": normalized_edges,
    }


def render_graph_html(payload: Mapping[str, Any]) -> str:
    try:
        template = GRAPH_HTML_TEMPLATE.read_text(encoding="utf-8")
    except OSError as error:
        raise PipelineE2EError(
            f"无法读取 Neo4j HTML 模板：{GRAPH_HTML_TEMPLATE}"
        ) from error
    if template.count(GRAPH_HTML_DATA_MARKER) != 1:
        raise PipelineE2EError("Neo4j HTML 模板必须且只能包含一个图数据占位符")
    return template.replace(GRAPH_HTML_DATA_MARKER, _json_for_html(payload))


async def read_visualization_nodes(
    transaction: Any,
    *,
    workspace_id: str = DEFAULT_WORKSPACE_ID,
) -> list[dict[str, Any]]:
    result = await transaction.run(
        load_cypher_query("read_all_nodes"),
        parameters={"workspace_id": workspace_id},
    )
    nodes: list[dict[str, Any]] = []
    async for record in result:
        nodes.append(
            {
                "element_id": str(record["element_id"]),
                "labels": list(record["labels"]),
                "properties": dict(record["properties"]),
            }
        )
    return nodes


async def _export_statement_jsonl(
    connection: AsyncConnection,
    statement: Any,
    columns: Sequence[Any],
    output_path: Path,
) -> dict[str, Any]:
    temporary = output_path.with_name(f".{output_path.name}.{uuid4().hex}.part")
    digest = sha256()
    count = 0
    try:
        with temporary.open("wb") as handle:
            async with connection.stream(statement) as result:
                async for row in result:
                    mapping = row._mapping
                    payload: dict[str, Any] = {}
                    for column in columns:
                        name = column if isinstance(column, str) else column.name
                        key = column if column in mapping else name
                        payload[name] = to_json_value(mapping[key])
                    line = (
                        json.dumps(
                            payload,
                            ensure_ascii=False,
                            sort_keys=True,
                            separators=(",", ":"),
                        ).encode("utf-8")
                        + b"\n"
                    )
                    handle.write(line)
                    digest.update(line)
                    count += 1
        temporary.replace(output_path)
    finally:
        temporary.unlink(missing_ok=True)
    return {
        "file": output_path.name,
        "row_count": count,
        "sha256": digest.hexdigest(),
    }


async def export_postgres(
    settings: Settings,
    output_dir: Path,
) -> dict[str, Any]:
    postgres_dir = output_dir / "postgres"
    postgres_dir.mkdir(parents=True, exist_ok=True)
    engine = create_postgres_engine(settings)
    tables: dict[str, Any] = {}
    try:
        async with engine.connect() as connection:
            for table in sorted(
                Base.metadata.tables.values(),
                key=lambda item: item.name,
            ):
                order_columns = tuple(table.primary_key.columns)
                statement = select(table)
                if order_columns:
                    statement = statement.order_by(*order_columns)
                tables[table.name] = await _export_statement_jsonl(
                    connection,
                    statement,
                    tuple(table.columns),
                    postgres_dir / f"{table.name}.jsonl",
                )

            tables["alembic_version"] = await _export_statement_jsonl(
                connection,
                text("SELECT version_num FROM alembic_version ORDER BY version_num"),
                ("version_num",),
                postgres_dir / "alembic_version.jsonl",
            )
    finally:
        await engine.dispose()

    manifest = {
        "format": "artifex-postgres-jsonl-v1",
        "database": settings.postgres_db,
        "exported_at": datetime.now().astimezone(),
        "table_count": len(tables),
        "total_rows": sum(item["row_count"] for item in tables.values()),
        "tables": tables,
    }
    write_json(postgres_dir / "manifest.json", manifest)
    return manifest


async def export_neo4j(
    settings: Settings,
    output_dir: Path,
    *,
    job_ids: Sequence[str],
    processing_metrics: Mapping[str, Any],
    skill_metrics: Mapping[str, Any],
) -> dict[str, Any]:
    neo4j_dir = output_dir / "neo4j"
    neo4j_dir.mkdir(parents=True, exist_ok=True)
    driver = create_neo4j_driver(settings)
    try:
        await driver.verify_connectivity()
        async with driver.session(database=settings.neo4j_db) as session:

            async def read_full(transaction: Any) -> dict[str, Any]:
                return await Neo4jGraphRepository(transaction).read_full_graph(
                    workspace_id=DEFAULT_WORKSPACE_ID
                )

            full_graph = await session.execute_read(read_full)
            visualization_nodes = await session.execute_read(
                read_visualization_nodes,
                workspace_id=DEFAULT_WORKSPACE_ID,
            )
            job_graphs: dict[str, dict[str, Any]] = {}
            for job_id in sorted(set(job_ids)):

                async def read_job(
                    transaction: Any,
                    current_job_id: str = job_id,
                ) -> dict[str, Any]:
                    return await Neo4jGraphRepository(transaction).read_job_graph(
                        current_job_id,
                        workspace_id=DEFAULT_WORKSPACE_ID,
                    )

                job_graphs[job_id] = await session.execute_read(read_job)
    finally:
        await driver.close()

    write_json(neo4j_dir / "full_graph.json", full_graph)
    write_json(neo4j_dir / "job_graphs.json", job_graphs)
    exported_at = datetime.now().astimezone()
    visualization_payload = build_graph_visualization_payload(
        nodes=visualization_nodes,
        edges=full_graph.get("edges", []),
        stats=full_graph.get("stats", {}),
        database=settings.neo4j_db,
        exported_at=exported_at,
        processing_metrics=processing_metrics,
        skill_metrics=skill_metrics,
    )
    graph_html = render_graph_html(visualization_payload)
    write_text(neo4j_dir / "graph.html", graph_html)
    manifest = {
        "format": "artifex-neo4j-json-v1",
        "database": settings.neo4j_db,
        "exported_at": exported_at,
        "files": {
            "full_graph": "full_graph.json",
            "job_graphs": "job_graphs.json",
            "graph_html": "graph.html",
        },
        "graph_html_sha256": sha256(graph_html.encode("utf-8")).hexdigest(),
        "graph_html_self_contained": True,
        "job_graph_count": len(job_graphs),
        "stats": full_graph.get("stats", {}),
        "processing_metrics": dict(processing_metrics),
        "skill_metrics": dict(skill_metrics),
        "node_count": len(full_graph.get("nodes", [])),
        "edge_count": len(full_graph.get("edges", [])),
    }
    write_json(neo4j_dir / "manifest.json", manifest)
    return {"manifest": manifest, "job_graphs": job_graphs}


def verify_job_graph(
    job_graph: Mapping[str, Any] | None,
    entities: RunEntities,
) -> dict[str, int]:
    if not isinstance(job_graph, Mapping):
        raise PipelineE2EError("Neo4j 未返回本次岗位图")
    job = job_graph.get("job")
    if not isinstance(job, Mapping) or job.get("job_id") != entities.job_id:
        raise PipelineE2EError(
            f"Neo4j 岗位节点不匹配: expected={entities.job_id}, actual={job}"
        )
    if job.get("status") != "published":
        raise PipelineE2EError(f"Neo4j 岗位状态不是 published: {job}")
    field = job_graph.get("field")
    skills = job_graph.get("skills")
    evidences = job_graph.get("evidences")
    if not isinstance(field, Mapping):
        raise PipelineE2EError("Neo4j 岗位缺少 BELONGS_TO 领域")
    if not isinstance(skills, list) or not skills:
        raise PipelineE2EError("Neo4j 岗位缺少技能关系")
    expected_skill_ids = {skill.resource_id for skill in entities.skills}
    actual_skill_ids = {
        item.get("skill", {}).get("skill_id")
        for item in skills
        if isinstance(item, Mapping) and isinstance(item.get("skill"), Mapping)
    }
    if expected_skill_ids != actual_skill_ids:
        raise PipelineE2EError(
            "Neo4j 技能集合与 PostgreSQL 不一致: "
            f"expected={sorted(expected_skill_ids)}, "
            f"actual={sorted(str(value) for value in actual_skill_ids)}"
        )
    if not isinstance(evidences, list) or not evidences:
        raise PipelineE2EError("Neo4j 岗位缺少证据节点")
    return {
        "skills": len(skills),
        "evidences": len(evidences),
        "fields": 1,
    }


def verify_job_graphs(
    job_graphs: Mapping[str, Mapping[str, Any]],
    entities: Sequence[RunEntities],
) -> dict[str, Any]:
    per_job: dict[str, dict[str, int]] = {}
    for entity in entities:
        graph = job_graphs.get(entity.job_id)
        per_job[entity.job_id] = verify_job_graph(graph, entity)
    return {
        "job_count": len(per_job),
        "skills": sum(item["skills"] for item in per_job.values()),
        "evidences": sum(item["evidences"] for item in per_job.values()),
        "fields": sum(item["fields"] for item in per_job.values()),
        "per_job": per_job,
    }


def parse_args(argv: Sequence[str] | None = None) -> argparse.Namespace:
    parser = argparse.ArgumentParser(
        description=(
            "全自动执行 DataSource→JD 导入→LLM 抽取→审核发布→"
            "Neo4j 同步，并导出 PostgreSQL 与 Neo4j 内容。"
        )
    )
    parser.add_argument(
        "--input",
        type=Path,
        required=True,
        help=(
            "必填的本地 JSONL 或旧版 JSON 文件；JSONL 每个非空行是一个 JSON 对象，"
            "旧版 JSON 支持单对象/数组；文本支持 raw_text/annotation_text/jd_text/text。"
        ),
    )
    parser.add_argument(
        "--output-root",
        type=Path,
        default=DEFAULT_OUTPUT_ROOT,
        help=(f"输出根目录；脚本会在其下创建唯一运行目录。默认 {DEFAULT_OUTPUT_ROOT}"),
    )
    parser.add_argument(
        "--timeout-seconds",
        type=float,
        default=3600.0,
        help="分别等待批量导入和图同步的超时秒数，默认 3600。",
    )
    parser.add_argument(
        "--poll-interval",
        type=float,
        default=1.0,
        help="任务和 outbox 轮询间隔秒数，默认 1。",
    )
    parser.add_argument(
        "--max-import-attempts",
        type=int,
        default=3,
        help="仅重试失败 JD 的最大导入次数，默认 3。",
    )
    parser.add_argument(
        "--source-license",
        help=(
            "输入数据的许可证或使用授权，最多 100 个字符；"
            "默认不填写，避免把来源未知的数据误标为内部测试数据。"
        ),
    )
    parser.add_argument(
        "--source-trust-level",
        choices=("low", "medium", "high"),
        default="low",
        help="输入数据的可信级别，默认 low；确认来源后可显式提高。",
    )
    parser.add_argument(
        "-y",
        "--yes",
        action="store_true",
        help="跳过清库及写入目标确认，仅用于独占的开发/测试数据库。",
    )
    args = parser.parse_args(argv)
    if args.input.suffix.lower() not in {".jsonl", ".json"}:
        parser.error("--input 只能指向 .jsonl 或旧版 .json 文件")
    if args.timeout_seconds <= 0:
        parser.error("--timeout-seconds 必须大于 0")
    if args.poll_interval <= 0:
        parser.error("--poll-interval 必须大于 0")
    if args.max_import_attempts <= 0:
        parser.error("--max-import-attempts 必须大于 0")
    if args.source_license is not None:
        args.source_license = args.source_license.strip()
        if not args.source_license:
            parser.error("--source-license 不能是空白字符串")
        if len(args.source_license) > 100:
            parser.error("--source-license 不能超过 100 个字符")
    return args


def run_pipeline(
    args: argparse.Namespace,
    settings: Settings,
    run_id: str,
    output_dir: Path,
    job_inputs: Sequence[dict[str, Any]],
    input_source: Mapping[str, Any],
) -> dict[str, Any]:
    started = time.monotonic()
    report: dict[str, Any] = {
        "format": "artifex-pipeline-e2e-report-v3",
        "run_id": run_id,
        "status": "running",
        "started_at": datetime.now().astimezone(),
        "environment": settings.environment,
        "input": {
            **dict(input_source),
            "selected_count": len(job_inputs),
            "file": "input_jobs.jsonl",
        },
        "targets": {
            "postgres": {
                "host": settings.postgres_host,
                "port": settings.postgres_port,
                "database": settings.postgres_db,
            },
            "neo4j": {"database": settings.neo4j_db},
            "llm": {"model": settings.llm_profile("job_extraction").model},
        },
    }
    write_json(output_dir / "report.json", report)
    write_jsonl(output_dir / "input_jobs.jsonl", job_inputs)

    cleanup = asyncio.run(clear_test_datastores(settings))
    report["cleanup"] = cleanup
    write_json(output_dir / "report.json", report)
    print(
        "[cleanup] Neo4j "
        f"{cleanup['neo4j']['nodes_before']} nodes/"
        f"{cleanup['neo4j']['relationships_before']} relationships；"
        "PostgreSQL "
        f"{cleanup['postgres']['table_count']} tables/"
        f"{cleanup['postgres']['rows_before']} rows 已清空"
    )

    entities: tuple[RunEntities, ...] = ()
    publish_entities: tuple[RunEntities, ...] = ()
    processing_metrics: dict[str, Any] = {}
    skill_metrics: dict[str, Any] = {}
    api: ApiRecorder | None = None

    # The migration-created default Organization/Workspace rows are business
    # data and are removed by the truncate above. Restore them before entering
    # the application lifespan: OwnerBootstrapService requires these parents,
    # while occupation_fields also references the default Workspace.
    preflight = asyncio.run(prepare_datastores(settings))
    report["preflight"] = preflight
    write_json(output_dir / "report.json", report)
    print(
        "[preflight] PostgreSQL/Neo4j migration 通过；"
        f"31 个领域 published={preflight['field_seed']['published']}"
    )

    # TestClient defaults its ASGI peer name to ``testclient``. Use an
    # explicit loopback peer so the configured development-only auto-login
    # follows the same restriction as a local browser and no bootstrap secret
    # needs to enter the E2E transcript.
    with TestClient(
        create_app(),
        client=("127.0.0.1", 50000),
    ) as client:
        api = ApiRecorder(client)
        health = api.request(
            "GET",
            "/api/v1/health/dependencies",
            accepted_statuses={200, 503},
        )
        require_pipeline_dependencies(health)
        report["health"] = health

        source = api.request(
            "POST",
            "/api/v1/data-sources",
            json_body={
                "name": f"ARTIFEX Pipeline E2E {run_id}",
                "source_type": "manual",
                "license": args.source_license,
                "trust_level": args.source_trust_level,
                "description": (
                    "run_pipeline_e2e.py 自动创建；"
                    f"run_id={run_id}；"
                    f"input_kind={input_source.get('kind', 'unknown')}；"
                    f"jd_count={len(job_inputs)}"
                ),
            },
            accepted_statuses={201},
        )
        source_id = str(source["source_id"])
        print(f"[datasource] created source_id={source_id}")

        import_started = time.monotonic()
        import_result = run_import_attempts(
            api,
            settings,
            source_id=source_id,
            job_inputs=job_inputs,
            max_attempts=args.max_import_attempts,
            timeout_seconds=args.timeout_seconds,
            poll_interval=args.poll_interval,
        )
        import_duration_seconds = time.monotonic() - import_started
        entities = import_result.entities
        processing_metrics = build_processing_metrics(
            total_items=len(job_inputs),
            succeeded_items=len(entities),
            import_duration_seconds=import_duration_seconds,
            attempts=import_result.attempts,
        )
        report.update(
            {
                "import_attempts": import_result.attempts,
                "entities_after_extraction": [asdict(entity) for entity in entities],
                "processing_metrics": processing_metrics,
            }
        )
        write_json(output_dir / "report.json", report)
        print(f"[metrics] {format_processing_metrics(processing_metrics)}")
        if import_result.failed_external_ids:
            raise PipelineE2EError(
                f"{len(import_result.failed_external_ids)} 条 JD 在 "
                f"{args.max_import_attempts} 次导入后仍失败："
                f"{list(import_result.failed_external_ids)}"
            )
        if len(entities) != len(job_inputs):
            raise PipelineE2EError(
                f"最终成功实体数不匹配：expected={len(job_inputs)}, "
                f"actual={len(entities)}"
            )
        identity_verification = verify_import_job_identities(entities)
        publish_entities, superseded_entities = select_publish_entities(entities)
        unique_skills = collect_unique_skills(publish_entities)
        auto_publication = verify_extraction_auto_published(publish_entities)
        skill_metrics = build_skill_metrics(publish_entities)
        report["identity_verification"] = identity_verification
        report["skill_metrics"] = skill_metrics
        report["auto_publication"] = auto_publication
        report["publish_selection"] = {
            "imported_entities": len(entities),
            "distinct_current_jobs": len(publish_entities),
            "unique_skills": len(unique_skills),
            "superseded_entities": [asdict(entity) for entity in superseded_entities],
        }
        write_json(output_dir / "report.json", report)
        print(f"[skills] {format_skill_metrics(skill_metrics)}")
        print(
            "[publish] JD 抽取事务已直接发布 "
            f"jobs={auto_publication['published_job_versions']} "
            f"skills={auto_publication['published_skills']}"
        )
        outboxes = asyncio.run(
            wait_for_job_outboxes(
                settings,
                [entity.job_id for entity in publish_entities],
                timeout_seconds=args.timeout_seconds,
                poll_interval=args.poll_interval,
            )
        )
        skill_resolution = asyncio.run(
            wait_for_skill_resolution_tasks(
                settings,
                import_result.successful_tasks,
                timeout_seconds=args.timeout_seconds,
                poll_interval=args.poll_interval,
            )
        )
        graph_outbox_drain = asyncio.run(
            wait_for_graph_outbox_drain(
                settings,
                timeout_seconds=args.timeout_seconds,
                poll_interval=args.poll_interval,
            )
        )
        entities = asyncio.run(
            load_run_entities(settings, import_result.successful_tasks)
        )
        identity_verification = verify_import_job_identities(entities)
        publish_entities, superseded_entities = select_publish_entities(entities)
        unique_skills = collect_unique_skills(publish_entities)
        verify_extraction_auto_published(publish_entities)
        skill_metrics = build_skill_metrics(publish_entities)
        report.update(
            {
                "source": source,
                "effective_state": {
                    "skill_ids": [skill.resource_id for skill in unique_skills],
                    "job_ids": [entity.job_id for entity in publish_entities],
                    "review_required": False,
                },
                "outboxes": outboxes,
                "skill_resolution": skill_resolution,
                "graph_outbox_drain": graph_outbox_drain,
                "entities_after_skill_resolution": [
                    asdict(entity) for entity in entities
                ],
                "identity_verification": identity_verification,
                "skill_metrics": skill_metrics,
                "publish_selection": {
                    "imported_entities": len(entities),
                    "distinct_current_jobs": len(publish_entities),
                    "unique_skills": len(unique_skills),
                    "superseded_entities": [
                        asdict(entity) for entity in superseded_entities
                    ],
                },
            }
        )
        # Persist the completed HTTP/worker phase before database export. This
        # keeps its durable evidence available if a later export is retried.
        write_json(output_dir / "report.json", report)

    assert api is not None and entities and publish_entities
    report["api_transcript_file"] = "api_transcript.json"
    write_json(output_dir / "api_transcript.json", api.records)

    postgres_manifest = asyncio.run(export_postgres(settings, output_dir))
    neo4j_export = asyncio.run(
        export_neo4j(
            settings,
            output_dir,
            job_ids=[entity.job_id for entity in publish_entities],
            processing_metrics=processing_metrics,
            skill_metrics=skill_metrics,
        )
    )
    graph_verification = verify_job_graphs(
        neo4j_export["job_graphs"],
        publish_entities,
    )
    report.update(
        {
            "postgres_export": postgres_manifest,
            "neo4j_export": neo4j_export["manifest"],
            "graph_verification": graph_verification,
            "status": "succeeded",
            "finished_at": datetime.now().astimezone(),
            "duration_seconds": round(time.monotonic() - started, 3),
        }
    )
    write_json(output_dir / "report.json", report)
    return report


def pipeline_main(argv: Sequence[str] | None = None) -> int:
    args = parse_args(argv)
    run_id = make_run_id()
    output_dir: Path | None = None
    report: dict[str, Any] = {}
    try:
        settings = Settings()
        assert_non_production(settings.environment)
        job_inputs, input_source = resolve_job_inputs(args, run_id)
        print(f"[input] kind={input_source.get('kind')} selected={len(job_inputs)}")
        if not args.yes and not confirm_targets(
            settings,
            job_count_hint=len(job_inputs),
        ):
            print("目标确认不匹配，操作已取消。", file=sys.stderr)
            return 1
        output_dir = create_output_directory(args.output_root, run_id)
        print(f"[output] {output_dir}")
        report = run_pipeline(
            args,
            settings,
            run_id,
            output_dir,
            job_inputs,
            input_source,
        )
    except Exception as error:
        if output_dir is not None:
            existing_report_path = output_dir / "report.json"
            if existing_report_path.is_file():
                try:
                    loaded_report = json.loads(
                        existing_report_path.read_text(encoding="utf-8")
                    )
                except (OSError, json.JSONDecodeError):
                    loaded_report = {}
                if isinstance(loaded_report, dict):
                    report = loaded_report
            failure_report = {
                **report,
                "format": "artifex-pipeline-e2e-report-v3",
                "run_id": run_id,
                "status": "failed",
                "finished_at": datetime.now().astimezone(),
                "error": {
                    "type": type(error).__name__,
                    "message": str(error),
                    "traceback": traceback.format_exc(),
                },
            }
            write_json(output_dir / "report.json", failure_report)
        print(
            f"端到端测试失败：{type(error).__name__}: {error}",
            file=sys.stderr,
        )
        if output_dir is not None:
            print(f"诊断报告：{output_dir / 'report.json'}", file=sys.stderr)
        return 1

    print(
        "端到端测试通过："
        f"导入 {report['input']['selected_count']} 条 JD，"
        f"发布 {report['graph_verification']['job_count']} 个岗位图；"
        f"PostgreSQL 导出 {report['postgres_export']['total_rows']} 行，"
        f"Neo4j 导出 {report['neo4j_export']['node_count']} 个节点、"
        f"{report['neo4j_export']['edge_count']} 条关系。"
    )
    print(f"处理统计：{format_processing_metrics(report['processing_metrics'])}。")
    print(f"图谱网页：{output_dir / 'neo4j' / 'graph.html'}")
    print(f"完整报告：{output_dir / 'report.json'}")
    return 0


def _resume_operator_name(value: str) -> str:
    value = "-".join(value.strip().split())
    value = "".join(c for c in value if c.isalnum() or c in "._-")
    return value[:80] or "unknown-operator"


def _resume_parse_args(argv: Sequence[str]) -> argparse.Namespace:
    """Parse resume-mode options; PDF/DOCX/TXT/MD/Markdown are supported."""
    parser = argparse.ArgumentParser(description="上传简历并等待 ResumeWorker 完成解析")
    parser.add_argument("--input", type=Path, required=True)
    parser.add_argument(
        "--output-root", type=Path, default=REPOSITORY_ROOT / "outputs" / "resume-e2e"
    )
    parser.add_argument("--timeout-seconds", type=float, default=300.0)
    parser.add_argument("--poll-interval", type=float, default=1.0)
    parser.add_argument("--operator", default="operator")
    args = parser.parse_args(list(argv))
    args.input = args.input.expanduser().resolve()
    if not args.input.is_file():
        parser.error(f"--input 文件不存在：{args.input}")
    if args.input.suffix.lower() not in {".pdf", ".docx", ".txt", ".md", ".markdown"}:
        parser.error("--input 仅支持 PDF、DOCX、TXT、MD 和 Markdown")
    if args.timeout_seconds <= 0 or args.poll_interval <= 0:
        parser.error("超时时间和轮询间隔必须大于 0")
    if not args.operator.strip():
        parser.error("--operator 不能为空")
    return args


def _resume_write_json(path: Path, value: Any) -> None:
    path.write_text(
        json.dumps(value, ensure_ascii=False, indent=2, default=str) + "\n",
        encoding="utf-8",
    )


def _resume_error_message(payload: Any) -> str:
    if isinstance(payload, dict) and isinstance(payload.get("error"), dict):
        error = payload["error"]
        return f"{error.get('code')}: {error.get('message')}"
    return str(payload)


def resume_main(argv: Sequence[str]) -> int:
    args = _resume_parse_args(argv)
    suffix = args.input.suffix.lower()
    media_types = {
        ".pdf": "application/pdf",
        ".docx": "application/vnd.openxmlformats-officedocument.wordprocessingml.document",
        ".txt": "text/plain",
        ".md": "text/markdown",
        ".markdown": "text/markdown",
    }
    run_id = (
        datetime.now().astimezone().strftime("%Y%m%dT%H%M%S")
        + f"-{_resume_operator_name(args.operator)}-{uuid4().hex[:8]}"
    )
    output_dir = args.output_root.expanduser().resolve() / run_id
    output_dir.mkdir(parents=True, exist_ok=False)
    print(f"[output] {output_dir}")
    try:
        from artifex.main import create_app

        started = time.monotonic()
        with TestClient(create_app()) as client:
            response = client.post(
                "/api/v1/resumes/parse",
                files={
                    "file": (
                        args.input.name,
                        args.input.read_bytes(),
                        media_types[suffix],
                    )
                },
            )
            payload = response.json()
            if response.status_code != 202 or payload.get("success") is not True:
                raise RuntimeError(
                    f"简历上传失败 HTTP {response.status_code}: {_resume_error_message(payload)}"
                )
            resume_id = payload["data"]["resume_id"]
            deadline = time.monotonic() + args.timeout_seconds
            detail: dict[str, Any] | None = None
            while time.monotonic() < deadline:
                response = client.get(f"/api/v1/resumes/{resume_id}")
                payload = response.json()
                if response.status_code != 200 or payload.get("success") is not True:
                    raise RuntimeError(
                        f"简历查询失败 HTTP {response.status_code}: {_resume_error_message(payload)}"
                    )
                detail = payload["data"]
                if detail.get("parse_status") in {"succeeded", "failed", "cancelled"}:
                    break
                time.sleep(args.poll_interval)
            if detail is None or detail.get("parse_status") not in {
                "succeeded",
                "failed",
                "cancelled",
            }:
                raise RuntimeError(f"简历解析超时：resume_id={resume_id}")
            _resume_write_json(output_dir / "result.json", detail)
            report = {
                "format": "artifex-resume-e2e-report-v1",
                "run_id": run_id,
                "resume_id": resume_id,
                "status": detail.get("parse_status"),
                "result": detail,
                "duration_seconds": round(time.monotonic() - started, 3),
                "finished_at": datetime.now().astimezone(),
            }
            _resume_write_json(output_dir / "report.json", report)
            if detail.get("parse_status") != "succeeded":
                raise RuntimeError(
                    f"简历解析失败：{_resume_error_message(detail.get('failure'))}"
                )
        print(f"简历 E2E 测试通过：resume_id={resume_id}")
        print(f"结果：{output_dir / 'result.json'}")
        print(f"报告：{output_dir / 'report.json'}")
        return 0
    except Exception as error:
        _resume_write_json(
            output_dir / "report.json",
            {
                "format": "artifex-resume-e2e-report-v1",
                "run_id": run_id,
                "status": "failed",
                "finished_at": datetime.now().astimezone(),
                "error": {"type": type(error).__name__, "message": str(error)},
            },
        )
        print(f"简历 E2E 测试失败：{error}", file=sys.stderr)
        return 1


def main(argv: Sequence[str] | None = None) -> int:
    arguments = list(sys.argv[1:] if argv is None else argv)
    if not arguments or arguments[0] in {"-h", "--help"}:
        print(__doc__)
        print("用法：run_extraction_e2e.py pipeline|resume [参数]")
        return 0 if arguments else 2
    mode, *rest = arguments
    if mode == "pipeline":
        return pipeline_main(rest)
    if mode == "resume":
        return resume_main(rest)
    print(f"未知模式：{mode}；可选模式：pipeline、resume", file=sys.stderr)
    return 2


if __name__ == "__main__":
    raise SystemExit(main())
