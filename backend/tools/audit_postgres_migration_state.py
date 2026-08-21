"""Audit configured PostgreSQL migration drift without mutating the live DB.

Run from ``backend/``::

    uv run python tools/audit_postgres_migration_state.py
    uv run python tools/audit_postgres_migration_state.py --require-current
    uv run python tools/audit_postgres_migration_state.py --isolated-roundtrip

The default transaction is read-only. ``--isolated-roundtrip`` creates a
uniquely named temporary database, upgrades it to the local head, downgrades
one revision, upgrades again, and always drops that temporary database.
"""

from __future__ import annotations

import argparse
from collections.abc import Sequence
from dataclasses import asdict, dataclass
import json
import os
from pathlib import Path
import re
import subprocess
import sys
from typing import Any
from uuid import uuid4

from alembic.config import Config
from alembic.script import ScriptDirectory
import psycopg
from psycopg import sql

from artifex.core.settings import Settings
from artifex.storage.postgres import create_postgres_conninfo


BACKEND_ROOT = Path(__file__).resolve().parents[1]
ALEMBIC_CONFIG = BACKEND_ROOT / "alembic.ini"
REQUIRED_HEAD_TABLES = frozenset({
    "learning_path_steps",
    "learning_paths",
    "recommendation_items",
    "recommendations",
})
_TEMP_DATABASE_PATTERN = re.compile(r"^artifex_migration_audit_[0-9a-f]{12}$")


@dataclass(frozen=True, slots=True)
class MigrationState:
    status: str
    current: bool
    local_heads: tuple[str, ...]
    database_revisions: tuple[str, ...]
    unknown_database_revisions: tuple[str, ...]
    missing_required_tables: tuple[str, ...]
    transaction: str = "read_only"


def classify_migration_state(
    *,
    local_heads: Sequence[str],
    known_revisions: set[str],
    database_revisions: Sequence[str],
    present_tables: set[str],
    required_tables: set[str] | frozenset[str] = REQUIRED_HEAD_TABLES,
) -> MigrationState:
    heads = tuple(sorted(local_heads))
    database = tuple(sorted(database_revisions))
    unknown = tuple(sorted(set(database) - known_revisions))
    missing = tuple(sorted(set(required_tables) - present_tables))
    current = set(database) == set(heads) and not unknown and not missing
    if current:
        status = "current"
    elif unknown:
        status = "database_has_unknown_revision"
    elif set(database) != set(heads):
        status = "database_not_at_local_head"
    else:
        status = "local_head_schema_incomplete"
    return MigrationState(
        status=status,
        current=current,
        local_heads=heads,
        database_revisions=database,
        unknown_database_revisions=unknown,
        missing_required_tables=missing,
    )


def local_migration_history() -> tuple[tuple[str, ...], set[str], str]:
    config = Config(str(ALEMBIC_CONFIG))
    scripts = ScriptDirectory.from_config(config)
    heads = tuple(sorted(scripts.get_heads()))
    known = {revision.revision for revision in scripts.walk_revisions()}
    if len(heads) != 1:
        raise RuntimeError(f"expected one local migration head, found {len(heads)}")
    head = scripts.get_revision(heads[0])
    parent = head.down_revision
    if not isinstance(parent, str):
        raise RuntimeError("local migration head must have one parent revision")
    return heads, known, parent


def _settings() -> Settings:
    return Settings(_env_file=BACKEND_ROOT / ".env")


def inspect_database(
    settings: Settings,
) -> tuple[tuple[str, ...], set[str]]:
    with psycopg.connect(create_postgres_conninfo(settings)) as connection:
        connection.execute("SET TRANSACTION READ ONLY")
        revisions = tuple(
            row[0]
            for row in connection.execute(
                "SELECT version_num FROM alembic_version ORDER BY version_num"
            ).fetchall()
        )
        tables = {
            row[0]
            for row in connection.execute(
                """
                SELECT table_name
                FROM information_schema.tables
                WHERE table_schema = current_schema()
                  AND table_name = ANY(%s)
                ORDER BY table_name
                """,
                (list(REQUIRED_HEAD_TABLES),),
            ).fetchall()
        }
    return revisions, tables


def _run_alembic(database_name: str, *arguments: str) -> None:
    environment = os.environ.copy()
    environment["ARTIFEX_POSTGRES_DB"] = database_name
    environment["ARTIFEX_LOG_FILE_ENABLED"] = "false"
    result = subprocess.run(
        [sys.executable, "-m", "alembic", "-c", str(ALEMBIC_CONFIG), *arguments],
        cwd=BACKEND_ROOT,
        env=environment,
        capture_output=True,
        text=True,
        check=False,
    )
    if result.returncode != 0:
        raise RuntimeError(
            f"Alembic {' '.join(arguments)} failed with exit code "
            f"{result.returncode}"
        )


def _create_temporary_database(settings: Settings, database_name: str) -> None:
    if not _TEMP_DATABASE_PATTERN.fullmatch(database_name):
        raise ValueError("refusing to create an unexpected database name")
    with psycopg.connect(
        create_postgres_conninfo(settings),
        autocommit=True,
    ) as connection:
        exists = connection.execute(
            "SELECT 1 FROM pg_database WHERE datname = %s",
            (database_name,),
        ).fetchone()
        if exists is not None:
            raise RuntimeError("generated temporary database already exists")
        connection.execute(
            sql.SQL("CREATE DATABASE {}").format(sql.Identifier(database_name))
        )


def _drop_temporary_database(settings: Settings, database_name: str) -> None:
    if not _TEMP_DATABASE_PATTERN.fullmatch(database_name):
        raise ValueError("refusing to drop an unexpected database name")
    with psycopg.connect(
        create_postgres_conninfo(settings),
        autocommit=True,
    ) as connection:
        connection.execute(
            """
            SELECT pg_terminate_backend(pid)
            FROM pg_stat_activity
            WHERE datname = %s AND pid <> pg_backend_pid()
            """,
            (database_name,),
        )
        connection.execute(
            sql.SQL("DROP DATABASE IF EXISTS {}").format(
                sql.Identifier(database_name)
            )
        )


def isolated_roundtrip(
    settings: Settings,
    *,
    local_heads: tuple[str, ...],
    known_revisions: set[str],
    parent_revision: str,
) -> dict[str, Any]:
    database_name = f"artifex_migration_audit_{uuid4().hex[:12]}"
    _create_temporary_database(settings, database_name)
    temporary_settings = settings.model_copy(update={"postgres_db": database_name})
    try:
        _run_alembic(database_name, "upgrade", "head")
        upgraded_revisions, upgraded_tables = inspect_database(temporary_settings)
        upgraded = classify_migration_state(
            local_heads=local_heads,
            known_revisions=known_revisions,
            database_revisions=upgraded_revisions,
            present_tables=upgraded_tables,
        )
        if not upgraded.current:
            raise RuntimeError("isolated database did not reach the local head")

        _run_alembic(database_name, "downgrade", parent_revision)
        downgraded_revisions, downgraded_tables = inspect_database(
            temporary_settings
        )
        if tuple(downgraded_revisions) != (parent_revision,):
            raise RuntimeError("isolated downgrade did not reach the head parent")
        removed_parent_tables = {
            "recommendations",
            "learning_paths",
        } - downgraded_tables
        if removed_parent_tables != {"recommendations", "learning_paths"}:
            raise RuntimeError("isolated downgrade left aggregate parent tables")

        _run_alembic(database_name, "upgrade", "head")
        final_revisions, final_tables = inspect_database(temporary_settings)
        final = classify_migration_state(
            local_heads=local_heads,
            known_revisions=known_revisions,
            database_revisions=final_revisions,
            present_tables=final_tables,
        )
        if not final.current:
            raise RuntimeError("isolated re-upgrade did not return to local head")
        return {
            "passed": True,
            "temporary_database": "created_and_dropped",
            "upgrade_head": local_heads[0],
            "downgrade_target": parent_revision,
            "required_tables": sorted(final_tables),
        }
    finally:
        _drop_temporary_database(settings, database_name)


def parse_args(argv: Sequence[str] | None = None) -> argparse.Namespace:
    parser = argparse.ArgumentParser(
        description="只读检查 PostgreSQL 迁移漂移，可选隔离临时库往返验证",
    )
    parser.add_argument(
        "--require-current",
        action="store_true",
        help="配置库不是本地 head 时返回非零",
    )
    parser.add_argument(
        "--isolated-roundtrip",
        action="store_true",
        help="在自动删除的临时数据库执行 upgrade/downgrade/upgrade",
    )
    return parser.parse_args(argv)


def main(argv: Sequence[str] | None = None) -> int:
    args = parse_args(argv)
    settings = _settings()
    local_heads, known_revisions, parent_revision = local_migration_history()
    database_revisions, present_tables = inspect_database(settings)
    configured = classify_migration_state(
        local_heads=local_heads,
        known_revisions=known_revisions,
        database_revisions=database_revisions,
        present_tables=present_tables,
    )
    report: dict[str, Any] = {"configured_database": asdict(configured)}
    exit_code = 1 if args.require_current and not configured.current else 0
    if args.isolated_roundtrip:
        try:
            report["isolated_roundtrip"] = isolated_roundtrip(
                settings,
                local_heads=local_heads,
                known_revisions=known_revisions,
                parent_revision=parent_revision,
            )
        except Exception as error:
            report["isolated_roundtrip"] = {
                "passed": False,
                "error_type": type(error).__name__,
            }
            exit_code = 1
    print(json.dumps(report, ensure_ascii=False, indent=2, sort_keys=True))
    return exit_code


if __name__ == "__main__":
    raise SystemExit(main())
