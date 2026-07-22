from __future__ import annotations

import argparse
from datetime import datetime, timedelta, timezone
import importlib.util
import json
import os
from pathlib import Path
import subprocess
import sys
from typing import Any

import pytest
from pydantic import SecretStr


ROOT = Path(__file__).resolve().parents[3]
TOOL_PATH = ROOT / "backend" / "tools" / "backup_postgres.py"


def load_tool() -> Any:
    spec = importlib.util.spec_from_file_location(
        "backup_postgres_tool",
        TOOL_PATH,
    )
    assert spec is not None
    assert spec.loader is not None
    module = importlib.util.module_from_spec(spec)
    sys.modules[spec.name] = module
    spec.loader.exec_module(module)
    return module


def settings(tool: Any) -> Any:
    return tool.BackupSettings(
        _env_file=None,
        postgres_host="db.example.test",
        postgres_port=5432,
        postgres_user="artifex",
        postgres_password=SecretStr("do-not-leak"),
        postgres_db="artifex",
    )


def database_information(tool: Any) -> Any:
    return tool.DatabaseInformation(
        server_version="17.5",
        server_major=17,
        alembic_revisions=("20260721_0011",),
    )


def test_default_backup_directory_is_outside_repository() -> None:
    tool = load_tool()

    assert tool.DEFAULT_BACKUP_DIRECTORY == ROOT.parent / "backups" / "postgres"


def test_parse_args_rejects_non_positive_retention() -> None:
    tool = load_tool()

    with pytest.raises(SystemExit):
        tool.parse_args(["--retention-days", "0"])


def test_resolve_tool_rejects_older_native_client(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    tool = load_tool()
    monkeypatch.setattr(tool.shutil, "which", lambda name: f"/bin/{name}")

    def runner(*_args: object, **_kwargs: object) -> Any:
        return subprocess.CompletedProcess(
            args=[],
            returncode=0,
            stdout=b"pg_dump (PostgreSQL) 16.9\n",
            stderr=b"",
        )

    with pytest.raises(tool.BackupError, match="低于服务器主版本"):
        tool.resolve_tool(
            "native",
            database_information(tool),
            None,
            runner=runner,
        )


def test_resolve_tool_uses_matching_docker_image(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    tool = load_tool()

    def which(name: str) -> str | None:
        return "C:/docker.exe" if name == "docker" else None

    monkeypatch.setattr(tool.shutil, "which", which)

    def runner(*_args: object, **_kwargs: object) -> Any:
        return subprocess.CompletedProcess(
            args=[],
            returncode=0,
            stdout=b"28.0.0\n",
            stderr=b"",
        )

    selected = tool.resolve_tool(
        "auto",
        database_information(tool),
        None,
        runner=runner,
    )

    assert selected.mode == "docker"
    assert selected.docker_image == "postgres:17"


def test_docker_arguments_reach_a_database_on_the_host() -> None:
    tool = load_tool()
    local_settings = settings(tool).model_copy(
        update={"postgres_host": "localhost"}
    )

    arguments = tool.postgres_arguments(
        local_settings,
        tool.ToolSelection(
            mode="docker",
            description="PostgreSQL Docker client",
            docker_image="postgres:17",
        ),
    )

    assert arguments[arguments.index("--host") + 1] == "host.docker.internal"
    assert "do-not-leak" not in arguments


def test_create_backup_writes_verified_archive_and_sidecars(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    tool = load_tool()
    monkeypatch.setattr(tool.shutil, "which", lambda name: f"/bin/{name}")
    commands: list[list[str]] = []

    def runner(
        command: list[str],
        *,
        env: dict[str, str],
        timeout_seconds: int,
        stdout: Any = None,
        stdin: Any = None,
    ) -> Any:
        commands.append(command)
        assert timeout_seconds == 60
        assert env["PGPASSWORD"] == "do-not-leak"
        if command[0].endswith("pg_dump"):
            stdout.write(b"valid-custom-archive")
        else:
            assert stdin.read() == b"valid-custom-archive"
        return subprocess.CompletedProcess(
            args=command,
            returncode=0,
            stdout=b"",
            stderr=b"",
        )

    result = tool.create_backup(
        settings(tool),
        database_information(tool),
        tool.ToolSelection(mode="native", description="pg_dump 17"),
        output_dir=tmp_path,
        reason="before migration / release",
        retention_days=None,
        timeout_seconds=60,
        now=datetime(2026, 7, 22, 3, 0, tzinfo=timezone.utc),
        runner=runner,
    )

    assert result.archive_path.read_bytes() == b"valid-custom-archive"
    assert "before-migration-release" in result.archive_path.name
    checksum_line = result.checksum_path.read_text(encoding="utf-8")
    assert checksum_line.endswith(f"  {result.archive_path.name}\n")
    metadata = json.loads(result.metadata_path.read_text(encoding="utf-8"))
    assert metadata["database"] == "artifex"
    assert metadata["reason"] == "before migration / release"
    assert metadata["database_information"]["alembic_revisions"] == [
        "20260721_0011"
    ]
    serialized = json.dumps(metadata)
    assert "do-not-leak" not in serialized
    assert all("do-not-leak" not in part for command in commands for part in command)
    assert commands[0][-1] == "--file=-"
    assert commands[1][-1] == "--list"


def test_create_backup_removes_partial_files_when_validation_fails(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    tool = load_tool()
    monkeypatch.setattr(tool.shutil, "which", lambda name: f"/bin/{name}")

    def runner(
        command: list[str],
        *,
        stdout: Any = None,
        **_kwargs: object,
    ) -> Any:
        if command[0].endswith("pg_dump"):
            stdout.write(b"broken-archive")
            return subprocess.CompletedProcess(command, 0, b"", b"")
        return subprocess.CompletedProcess(command, 1, b"", b"invalid archive")

    with pytest.raises(tool.BackupError, match="invalid archive"):
        tool.create_backup(
            settings(tool),
            database_information(tool),
            tool.ToolSelection(mode="native", description="pg_dump 17"),
            output_dir=tmp_path,
            reason=None,
            retention_days=None,
            timeout_seconds=60,
            runner=runner,
        )

    assert list(tmp_path.iterdir()) == []


def test_prune_old_backups_only_deletes_matching_expired_archives(
    tmp_path: Path,
) -> None:
    tool = load_tool()
    now = datetime(2026, 7, 22, tzinfo=timezone.utc)
    old_archive = tmp_path / "artifex_20260601T000000Z.dump"
    recent_archive = tmp_path / "artifex_20260721T000000Z.dump"
    other_database = tmp_path / "other_20260601T000000Z.dump"
    for path in (old_archive, recent_archive, other_database):
        path.write_bytes(b"archive")
    old_archive.with_suffix(".dump.sha256").write_text("checksum")
    old_archive.with_suffix(".json").write_text("{}")
    old_time = (now - timedelta(days=60)).timestamp()
    recent_time = (now - timedelta(days=1)).timestamp()
    os.utime(old_archive, (old_time, old_time))
    os.utime(recent_archive, (recent_time, recent_time))
    os.utime(other_database, (old_time, old_time))

    deleted = tool.prune_old_backups(tmp_path, "artifex", 30, now)

    assert deleted == (old_archive,)
    assert not old_archive.exists()
    assert not old_archive.with_suffix(".dump.sha256").exists()
    assert not old_archive.with_suffix(".json").exists()
    assert recent_archive.exists()
    assert other_database.exists()


def test_run_reports_failure_without_traceback(
    monkeypatch: pytest.MonkeyPatch,
    capsys: pytest.CaptureFixture[str],
) -> None:
    tool = load_tool()
    monkeypatch.setattr(
        tool,
        "load_settings",
        lambda _path: (_ for _ in ()).throw(tool.BackupError("missing config")),
    )
    args = argparse.Namespace(
        env_file=Path(".env"),
        output_dir=None,
        reason=None,
        tool="auto",
        docker_image=None,
        retention_days=None,
        timeout_seconds=60,
    )

    assert tool.run(args) == 1
    assert "备份失败：missing config" in capsys.readouterr().err
