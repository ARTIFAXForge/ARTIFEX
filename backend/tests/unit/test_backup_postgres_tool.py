from __future__ import annotations

import argparse
import importlib.util
from pathlib import Path
import subprocess
import sys

from pydantic import SecretStr


ROOT = Path(__file__).resolve().parents[2]


def _load_tool():
    path = ROOT / "tools/backup_postgres.py"
    spec = importlib.util.spec_from_file_location("backup_postgres_tool", path)
    assert spec is not None
    assert spec.loader is not None
    module = importlib.util.module_from_spec(spec)
    sys.modules[spec.name] = module
    spec.loader.exec_module(module)
    return module


class FakeSettings:
    postgres_host = "db.internal"
    postgres_port = 5433
    postgres_user = "artifex_user"
    postgres_password = SecretStr("postgres-secret")
    postgres_db = "artifex_db"


def _args(output_dir: Path, filename: str = "backup.dump") -> argparse.Namespace:
    return argparse.Namespace(
        output_dir=output_dir,
        filename=filename,
        verbose=False,
    )


def test_run_creates_custom_format_backup(monkeypatch, tmp_path: Path) -> None:
    tool = _load_tool()
    monkeypatch.chdir(tmp_path)
    monkeypatch.setattr(tool, "PostgresBackupSettings", FakeSettings)
    captured: dict[str, object] = {}

    def fake_run(command, *, check, env, shell):
        captured.update(
            command=command,
            check=check,
            env=env,
            shell=shell,
        )
        Path(command[command.index("--file") + 1]).write_bytes(b"backup")

    monkeypatch.setattr(tool.subprocess, "run", fake_run)

    result = tool.run(_args(Path("backups/postgres")))

    assert result == 0
    assert Path("backups/postgres/backup.dump").read_bytes() == b"backup"
    assert captured["check"] is True
    assert captured["shell"] is False
    assert captured["env"]["PGPASSWORD"] == "postgres-secret"
    command = captured["command"]
    assert command[0] == "pg_dump"
    assert "--format=custom" in command
    assert "postgres-secret" not in command
    assert command[-2:] == ["--dbname", "artifex_db"]


def test_run_rejects_absolute_output_directory(
    monkeypatch,
    tmp_path: Path,
    capsys,
) -> None:
    tool = _load_tool()
    monkeypatch.setattr(tool, "PostgresBackupSettings", FakeSettings)

    result = tool.run(_args(tmp_path))

    assert result == 1
    assert "--output-dir 必须是相对路径" in capsys.readouterr().err


def test_run_removes_partial_file_when_pg_dump_fails(
    monkeypatch,
    tmp_path: Path,
) -> None:
    tool = _load_tool()
    monkeypatch.chdir(tmp_path)
    monkeypatch.setattr(tool, "PostgresBackupSettings", FakeSettings)

    def failing_run(command, **_kwargs):
        Path(command[command.index("--file") + 1]).write_bytes(b"partial")
        raise subprocess.CalledProcessError(2, command)

    monkeypatch.setattr(tool.subprocess, "run", failing_run)

    result = tool.run(_args(Path("backups/postgres")))

    assert result == 1
    assert not Path("backups/postgres/.backup.dump.part").exists()
    assert not Path("backups/postgres/backup.dump").exists()


def test_settings_do_not_require_llm_or_neo4j(
    monkeypatch,
    tmp_path: Path,
) -> None:
    tool = _load_tool()
    monkeypatch.chdir(tmp_path)
    monkeypatch.setenv("ARTIFEX_POSTGRES_USER", "artifex_user")
    monkeypatch.setenv("ARTIFEX_POSTGRES_PASSWORD", "postgres-secret")
    monkeypatch.setenv("ARTIFEX_POSTGRES_DB", "artifex_db")

    settings = tool.PostgresBackupSettings()

    assert settings.postgres_user == "artifex_user"
    assert settings.postgres_db == "artifex_db"


def test_run_reports_missing_postgres_settings(
    monkeypatch,
    tmp_path: Path,
    capsys,
) -> None:
    tool = _load_tool()
    monkeypatch.chdir(tmp_path)
    for key in (
        "ARTIFEX_POSTGRES_USER",
        "ARTIFEX_POSTGRES_PASSWORD",
        "ARTIFEX_POSTGRES_DB",
    ):
        monkeypatch.delenv(key, raising=False)

    result = tool.run(_args(Path("backups/postgres")))

    assert result == 1
    error = capsys.readouterr().err
    assert "缺少 PostgreSQL 配置" in error
    assert "ARTIFEX_POSTGRES_USER" in error
    assert "llm" not in error.lower()
    assert "neo4j" not in error.lower()
