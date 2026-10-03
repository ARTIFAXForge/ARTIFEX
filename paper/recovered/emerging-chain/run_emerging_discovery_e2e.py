"""在真实开发库上对"新兴岗位发现"运行 HTTP E2E 冒烟验证。

工具面向本地开发库（默认 ``ARTIFEX_AUTH_MODE=dev_auto_login`` + 回环 TestClient），
用它验证三条只读/写入端点的 HTTP 契约与工作区作用域：

- ``POST /api/v1/emerging-jobs/analyze``：触发一轮分析，返回运行摘要
- ``GET  /api/v1/emerging-jobs/candidates``：分页读取候选
- ``GET  /api/v1/emerging-jobs/candidates/{candidate_id}``：读取单个候选详情

它依据已发布岗位数据运行真实算法；空库也会合法返回 ``listed_count=0``，
因此工具同时验证了空库路径的契约。脚本会在 ``finally`` 里按本次
``discovery_run_id`` 精确清理由其写入的 ``emerging_role_*`` 数据并验证零残留，
从不清库、不用模糊名匹配删除。

运行（在 ``backend/`` 目录，连接到已迁移且已播种领域的开发库）::

    uv run python tools/run_emerging_discovery_e2e.py -y

报告输出到 ``outputs/emerging-discovery-e2e/<run_id>/report.json``；报告不包含
任何账号口令、Cookie、令牌的明文。
"""

from __future__ import annotations

import argparse
from collections.abc import Mapping, Sequence
from contextlib import redirect_stderr, redirect_stdout
from dataclasses import asdict, dataclass, field
from datetime import datetime
import io
import json
import os
from pathlib import Path
import sys
import time
from typing import Any
from uuid import uuid4

from alembic.config import Config as AlembicConfig
from alembic.script import ScriptDirectory
from fastapi.testclient import TestClient
import psycopg
from psycopg import sql

from artifex.core.settings import Settings

BACKEND_ROOT = Path(__file__).resolve().parents[1]
REPOSITORY_ROOT = BACKEND_ROOT.parent
DEFAULT_OUTPUT_ROOT = REPOSITORY_ROOT / "outputs" / "emerging-discovery-e2e"
PRODUCTION_ENVIRONMENTS = frozenset({"production", "prod"})
LOCAL_POSTGRES_HOSTS = frozenset({"127.0.0.1", "::1", "localhost"})
TEST_DATABASE_MARKERS = ("e2e", "test")


@dataclass(frozen=True, slots=True)
class CheckResult:
    operation: str
    method: str
    path: str
    status_code: int
    expected_status: int
    outcome: str


@dataclass(frozen=True, slots=True)
class DatabaseState:
    migration_revision: str
    listed_jobs: int
    emerging_runs: int


@dataclass(slots=True)
class RunArtifacts:
    run_id: str
    discovery_run_id: str | None = None
    candidate_ids: set[str] = field(default_factory=set)
    checks: list[CheckResult] = field(default_factory=list)


class EmergingDiscoveryE2EError(RuntimeError):
    """A user-actionable, redaction-safe emerging discovery E2E failure."""


def make_run_id(now: datetime | None = None) -> str:
    timestamp = (now or datetime.now().astimezone()).strftime("%Y%m%dT%H%M%S")
    return f"{timestamp}-{uuid4().hex[:8]}"


def parse_args(argv: Sequence[str] | None = None) -> argparse.Namespace:
    parser = argparse.ArgumentParser(
        description="运行新兴岗位发现 HTTP E2E（开发库冒烟）"
    )
    parser.add_argument(
        "--output-root",
        type=Path,
        default=DEFAULT_OUTPUT_ROOT,
        help="报告输出根目录；每次运行创建唯一子目录",
    )
    parser.add_argument(
        "-y",
        "--yes",
        action="store_true",
        help="跳过目标微调确认；仍保留生产/远程/迁移安全检查",
    )
    parser.add_argument(
        "--allow-non-test-database",
        action="store_true",
        help="允许数据库名不含 test/e2e 的已有非生产开发库",
    )
    parser.add_argument(
        "--allow-remote-postgres",
        action="store_true",
        help="允许连接远程非生产 PostgreSQL（默认拒绝）",
    )
    return parser.parse_args(argv)


def create_output_directory(output_root: Path, run_id: str) -> Path:
    output_dir = output_root.expanduser().resolve() / run_id
    try:
        output_dir.mkdir(parents=True, exist_ok=False)
    except FileExistsError as error:
        raise EmergingDiscoveryE2EError(
            f"输出目录已存在，拒绝覆盖: {output_dir}"
        ) from error
    return output_dir


def write_json(path: Path, payload: Mapping[str, Any]) -> None:
    path.write_text(
        json.dumps(payload, ensure_ascii=False, indent=2, default=str) + "\n",
        encoding="utf-8",
    )


def expected_migration_heads() -> frozenset[str]:
    config = AlembicConfig(str(BACKEND_ROOT / "alembic.ini"))
    heads = ScriptDirectory.from_config(config).get_heads()
    if not heads:
        raise EmergingDiscoveryE2EError("Alembic 没有可用的 migration head")
    return frozenset(heads)


def inspect_database(settings: Settings) -> DatabaseState:
    try:
        with psycopg.connect(
            host=settings.postgres_host,
            port=settings.postgres_port,
            dbname=settings.postgres_db,
            user=settings.postgres_user,
            password=settings.postgres_password.get_secret_value(),
        ) as connection:
            with connection.cursor() as cursor:
                cursor.execute("SELECT version_num FROM alembic_version")
                revision_row = cursor.fetchone()
                if revision_row is None:
                    raise EmergingDiscoveryE2EError(
                        "目标数据库没有 Alembic revision"
                    )
                cursor.execute(
                    "SELECT to_regclass('emerging_role_discovery_runs')"
                )
                if cursor.fetchone()[0] is None:
                    raise EmergingDiscoveryE2EError(
                        "数据库缺少 emerging_role_discovery_runs 表；"
                        "请先对目标库执行 alembic upgrade head"
                    )
                cursor.execute("SELECT count(*) FROM jobs")
                listed_jobs = int(cursor.fetchone()[0])
                cursor.execute(
                    "SELECT count(*) FROM emerging_role_discovery_runs"
                )
                emerging_runs = int(cursor.fetchone()[0])
    except EmergingDiscoveryE2EError:
        raise
    except Exception as error:
        raise EmergingDiscoveryE2EError(
            "无法读取目标 PostgreSQL；请确认已创建并迁移数据库"
        ) from error
    return DatabaseState(
        migration_revision=str(revision_row[0]),
        listed_jobs=listed_jobs,
        emerging_runs=emerging_runs,
    )


def assert_safe_target(
    settings: Settings,
    *,
    allow_non_test_database: bool,
    allow_remote_postgres: bool,
) -> None:
    environment = settings.environment.strip().lower()
    if environment in PRODUCTION_ENVIRONMENTS:
        raise EmergingDiscoveryE2EError("拒绝在生产环境运行新兴岗位 E2E")
    postgres_host = settings.postgres_host.strip().casefold()
    if postgres_host not in LOCAL_POSTGRES_HOSTS and not allow_remote_postgres:
        raise EmergingDiscoveryE2EError(
            "默认拒绝连接远程 PostgreSQL；确认目标后需显式传入 "
            "--allow-remote-postgres"
        )
    database_name = settings.postgres_db.casefold()
    if (
        not any(marker in database_name for marker in TEST_DATABASE_MARKERS)
        and not allow_non_test_database
    ):
        raise EmergingDiscoveryE2EError(
            "目标数据库名称不含 test/e2e；已有开发库需显式传入 "
            "--allow-non-test-database"
        )


def assert_existing_database_ready(
    settings: Settings,
    state: DatabaseState,
) -> None:
    heads = expected_migration_heads()
    if state.migration_revision not in heads:
        raise EmergingDiscoveryE2EError(
            f"数据库 revision={state.migration_revision}，"
            f"不在代码 migration head={sorted(heads)} 中"
        )


def confirm_target(settings: Settings) -> bool:
    token = (
        f"{settings.postgres_host}:{settings.postgres_port}/"
        f"{settings.postgres_db}"
    )
    print("本次 E2E 会调用分析与候选读取端点，并精确清理写入的 emerging_role 数据。")
    print("无论成功或失败，脚本都会按本次 discovery_run_id 精确清理；不会清库。")
    return input(f"请输入“{token}”确认：").strip() == token


def _check(
    artifacts: RunArtifacts,
    operation: str,
    method: str,
    path: str,
    status_code: int,
    expected_status: int,
) -> None:
    outcome = "passed" if status_code == expected_status else "failed"
    artifacts.checks.append(
        CheckResult(
            operation=operation,
            method=method,
            path=path,
            status_code=status_code,
            expected_status=expected_status,
            outcome=outcome,
        )
    )
    if outcome != "passed":
        raise EmergingDiscoveryE2EError(
            f"{operation} HTTP {status_code}，期望 {expected_status}"
        )


def _success_data(payload: Mapping[str, Any] | None, *, operation: str) -> Any:
    if payload is None or payload.get("success") is not True:
        raise EmergingDiscoveryE2EError(f"{operation} 缺少成功响应")
    if not isinstance(payload.get("data"), Mapping):
        raise EmergingDiscoveryE2EError(f"{operation} 的 data 不是对象")
    return payload["data"]


def _workspace_headers(settings: Settings) -> dict[str, str]:
    workspace_id = settings.auth_dev_workspace_id
    return {"X-Workspace-ID": workspace_id}


def run_http_e2e(
    settings: Settings,
    *,
    run_id: str,
    artifacts: RunArtifacts,
) -> dict[str, Any]:
    captured_logs = io.StringIO()
    with redirect_stdout(captured_logs), redirect_stderr(captured_logs):
        from artifex.main import create_app

        client = TestClient(create_app(), client=("127.0.0.1", 50000))
        try:
            client.cookies.clear()
            response = client.post(
                "/api/v1/emerging-jobs/analyze",
                headers=_workspace_headers(settings),
                json={},
            )
            _check(
                artifacts,
                "analyze emerging roles",
                "POST",
                "/api/v1/emerging-jobs/analyze",
                response.status_code,
                200,
            )
            payload = response.json()
            data = _success_data(payload, operation="analyze emerging roles")
            discovery_run_id = str(data["discovery_run_id"])
            artifacts.discovery_run_id = discovery_run_id

            response = client.get(
                "/api/v1/emerging-jobs/candidates",
                headers=_workspace_headers(settings),
                params={"page": 1, "page_size": 20},
            )
            _check(
                artifacts,
                "list emerging role candidates",
                "GET",
                "/api/v1/emerging-jobs/candidates",
                response.status_code,
                200,
            )
            candidates = _success_data(
                response.json(),
                operation="list emerging role candidates",
            )
            items = candidates.get("items")
            if not isinstance(items, list):
                raise EmergingDiscoveryE2EError(
                    "candidates 响应缺少 items 数组"
                )
            for item in items:
                if not isinstance(item, Mapping) or not item.get("candidate_id"):
                    raise EmergingDiscoveryE2EError(
                        "candidates 项缺少 candidate_id"
                    )
                candidate_id = str(item["candidate_id"])
                artifacts.candidate_ids.add(candidate_id)
                detail = client.get(
                    f"/api/v1/emerging-jobs/candidates/{candidate_id}",
                    headers=_workspace_headers(settings),
                )
                _check(
                    artifacts,
                    f"get candidate {candidate_id}",
                    "GET",
                    f"/api/v1/emerging-jobs/candidates/{candidate_id}",
                    detail.status_code,
                    200,
                )
                _success_data(
                    detail.json(),
                    operation=f"get candidate {candidate_id}",
                )

            client.cookies.clear()
        finally:
            client.close()

    return {
        "discovery_run_id": artifacts.discovery_run_id or "",
        "candidate_count": len(artifacts.candidate_ids),
        "checks": [asdict(check) for check in artifacts.checks],
    }


def cleanup_run(
    settings: Settings,
    artifacts: RunArtifacts,
) -> dict[str, int]:
    deleted = 0
    if artifacts.discovery_run_id is None:
        raise EmergingDiscoveryE2EError("缺少本次 discovery_run_id，拒绝清理")
    try:
        with psycopg.connect(
            host=settings.postgres_host,
            port=settings.postgres_port,
            dbname=settings.postgres_db,
            user=settings.postgres_user,
            password=settings.postgres_password.get_secret_value(),
        ) as connection:
            with connection.cursor() as cursor:
                cursor.execute(
                    sql.SQL(
                        "DELETE FROM emerging_role_discovery_runs "
                        "WHERE discovery_run_id = %s"
                    ),
                    (artifacts.discovery_run_id,),
                )
                deleted = max(cursor.rowcount, 0)
                cursor.execute(
                    "SELECT count(*) FROM emerging_role_discovery_runs "
                    "WHERE discovery_run_id = %s",
                    (artifacts.discovery_run_id,),
                )
                residue = int(cursor.fetchone()[0])
                if residue:
                    raise EmergingDiscoveryE2EError(
                        "清理后仍有本次 discovery_run_id 残留"
                    )
    except EmergingDiscoveryE2EError:
        raise
    except Exception as error:
        raise EmergingDiscoveryE2EError(
            "本次 E2E 精确清理失败；事务已回滚，请按报告中的 "
            "discovery_run_id 排查"
        ) from error
    return {"deleted_runs": deleted}


def main(argv: Sequence[str] | None = None) -> int:
    args = parse_args(argv)
    run_id = make_run_id()
    artifacts = RunArtifacts(run_id=run_id)
    output_dir: Path | None = None
    http_result: dict[str, Any] | None = None
    run_error: BaseException | None = None
    cleanup_error: BaseException | None = None
    interrupted = False
    report: dict[str, Any] = {
        "run_id": run_id,
        "status": "running",
        "started_at": datetime.now().astimezone(),
        "format": "artifex-emerging-discovery-e2e-report-v1",
    }
    started = time.monotonic()
    try:
        output_dir = create_output_directory(args.output_root, run_id)
        os.environ["ARTIFEX_AUTH_MODE"] = "dev_auto_login"
        os.environ["ARTIFEX_EMBEDDED_WORKERS_ENABLED"] = "false"
        os.environ["ARTIFEX_LOG_FILE_ENABLED"] = "false"
        settings = Settings()
        assert_safe_target(
            settings,
            allow_non_test_database=args.allow_non_test_database,
            allow_remote_postgres=args.allow_remote_postgres,
        )
        before = inspect_database(settings)
        assert_existing_database_ready(settings, before)
        report["target"] = {
            "environment": settings.environment,
            "postgres_host": settings.postgres_host,
            "postgres_port": settings.postgres_port,
            "postgres_db": settings.postgres_db,
        }
        report["database_before"] = asdict(before)
        if not args.yes and not confirm_target(settings):
            raise EmergingDiscoveryE2EError("目标确认不匹配，操作已取消")
        http_result = run_http_e2e(
            settings,
            run_id=run_id,
            artifacts=artifacts,
        )
        report.update(http_result)
        report["database_after_http"] = asdict(inspect_database(settings))
    except KeyboardInterrupt as error:
        interrupted = True
        run_error = error
    except Exception as error:
        run_error = error
    finally:
        if settings is not None:
            try:
                report["cleanup"] = cleanup_run(settings, artifacts)
                report["database_after_cleanup"] = asdict(
                    inspect_database(settings)
                )
            except Exception as error:
                cleanup_error = error
                report["cleanup"] = {
                    "status": "failed",
                    "verified_zero_residue": False,
                    "error": {
                        "type": type(error).__name__,
                        "message": str(error),
                    },
                }

    report["finished_at"] = datetime.now().astimezone()
    report["duration_seconds"] = round(time.monotonic() - started, 3)
    if run_error is None and cleanup_error is None:
        report["status"] = "succeeded"
    else:
        report["status"] = "failed"
        if run_error is not None:
            report["error"] = {
                "type": type(run_error).__name__,
                "message": str(run_error) or "操作被中断",
            }
        if cleanup_error is not None:
            report["cleanup_error"] = {
                "type": type(cleanup_error).__name__,
                "message": str(cleanup_error),
            }

    if output_dir is not None:
        write_json(output_dir / "report.json", report)
    if report["status"] == "succeeded" and http_result is not None:
        print(
            "新兴岗位发现 E2E 通过且已清理："
            f"http_checks={len(http_result['checks'])}, "
            f"candidates={http_result['candidate_count']}"
        )
        if output_dir is not None:
            print(f"报告：{output_dir / 'report.json'}")
        return 0

    if output_dir is not None:
        print(f"失败报告：{output_dir / 'report.json'}", file=sys.stderr)
    failure = cleanup_error or run_error
    print(f"新兴岗位发现 E2E 失败：{failure}", file=sys.stderr)
    return 130 if interrupted else 1


if __name__ == "__main__":
    raise SystemExit(main())