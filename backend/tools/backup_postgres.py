"""创建并校验 ARTIFEX PostgreSQL 全库逻辑备份。

备份使用 PostgreSQL custom archive 格式。数据库密码仅通过子进程环境变量
``PGPASSWORD`` 传递，不会出现在命令行、日志或备份元数据中。
"""

from __future__ import annotations

import argparse
from collections.abc import Callable, Sequence
from dataclasses import asdict, dataclass
from datetime import datetime, timedelta, timezone
import hashlib
import json
import os
from pathlib import Path
import re
import shutil
import subprocess
import sys
from typing import Final, Literal

import psycopg
from pydantic import Field, SecretStr
from pydantic_settings import BaseSettings, SettingsConfigDict


DEFAULT_TIMEOUT_SECONDS: Final = 7200
DEFAULT_BACKUP_DIRECTORY: Final = (
    Path(__file__).resolve().parents[2].parent / "backups" / "postgres"
)
SAFE_NAME_PATTERN: Final = re.compile(r"[^A-Za-z0-9._-]+")
VERSION_PATTERN: Final = re.compile(r"(?:PostgreSQL\)?\s+)(\d+)(?:\.\d+)?")


class BackupError(RuntimeError):
    """数据库备份失败。"""


class BackupSettings(BaseSettings):
    """备份所需的最小 PostgreSQL 配置。"""

    model_config = SettingsConfigDict(
        env_prefix="ARTIFEX_",
        env_file=".env",
        env_file_encoding="utf-8",
        extra="ignore",
    )

    postgres_host: str = "localhost"
    postgres_port: int = Field(default=5432, ge=1, le=65535)
    postgres_user: str
    postgres_password: SecretStr
    postgres_db: str
    backup_dir: Path | None = None
    postgres_docker_image: str | None = None


@dataclass(frozen=True)
class DatabaseInformation:
    """写入备份元数据的数据库信息。"""

    server_version: str
    server_major: int
    alembic_revisions: tuple[str, ...]


@dataclass(frozen=True)
class ToolSelection:
    """用于执行 pg_dump 和 pg_restore 的工具。"""

    mode: Literal["native", "docker"]
    description: str
    docker_image: str | None = None


@dataclass(frozen=True)
class BackupResult:
    """成功备份的产物路径。"""

    archive_path: Path
    checksum_path: Path
    metadata_path: Path
    deleted_archives: tuple[Path, ...]


ProcessRunner = Callable[..., subprocess.CompletedProcess[bytes]]


def parse_args(argv: Sequence[str] | None = None) -> argparse.Namespace:
    parser = argparse.ArgumentParser(
        description="创建、校验并记录 ARTIFEX PostgreSQL 全库备份",
    )
    parser.add_argument(
        "--env-file",
        type=Path,
        help="环境变量文件；未指定时读取当前目录的 .env（如存在）和进程环境",
    )
    parser.add_argument(
        "--output-dir",
        type=Path,
        help=(
            "备份输出目录；默认读取 ARTIFEX_BACKUP_DIR，"
            f"否则使用 {DEFAULT_BACKUP_DIRECTORY}"
        ),
    )
    parser.add_argument(
        "--reason",
        help="备份原因，会经过安全化处理后写入文件名和元数据",
    )
    parser.add_argument(
        "--tool",
        choices=("auto", "native", "docker"),
        default="auto",
        help="客户端执行方式，默认优先使用本机工具，缺失时使用 Docker",
    )
    parser.add_argument(
        "--docker-image",
        help="Docker 模式使用的 PostgreSQL 镜像，默认匹配服务器主版本",
    )
    parser.add_argument(
        "--retention-days",
        type=positive_integer,
        help="成功后删除超过指定天数的同库备份；默认不自动删除",
    )
    parser.add_argument(
        "--timeout-seconds",
        type=positive_integer,
        default=DEFAULT_TIMEOUT_SECONDS,
        help=f"单个外部命令超时秒数，默认 {DEFAULT_TIMEOUT_SECONDS}",
    )
    return parser.parse_args(argv)


def positive_integer(value: str) -> int:
    parsed = int(value)
    if parsed <= 0:
        raise argparse.ArgumentTypeError("必须是正整数")
    return parsed


def safe_name(value: str, *, fallback: str) -> str:
    sanitized = SAFE_NAME_PATTERN.sub("-", value.strip()).strip("-._")
    return sanitized[:80] or fallback


def load_settings(env_file: Path | None) -> BackupSettings:
    if env_file is not None and not env_file.is_file():
        raise BackupError(f"环境变量文件不存在：{env_file}")
    selected_env_file = env_file
    if selected_env_file is None and Path(".env").is_file():
        selected_env_file = Path(".env")
    try:
        return BackupSettings(_env_file=selected_env_file)
    except Exception as exc:
        raise BackupError(f"PostgreSQL 配置无效：{exc}") from exc


def inspect_database(settings: BackupSettings) -> DatabaseInformation:
    """连接目标库，获取服务器版本和当前 Alembic revision。"""
    try:
        with psycopg.connect(
            host=settings.postgres_host,
            port=settings.postgres_port,
            user=settings.postgres_user,
            password=settings.postgres_password.get_secret_value(),
            dbname=settings.postgres_db,
            connect_timeout=10,
            application_name="artifex_postgres_backup",
        ) as connection:
            with connection.cursor() as cursor:
                cursor.execute("SHOW server_version")
                server_version = str(cursor.fetchone()[0])
                cursor.execute("SHOW server_version_num")
                server_major = int(str(cursor.fetchone()[0])) // 10000
                cursor.execute(
                    "SELECT to_regclass('public.alembic_version') IS NOT NULL"
                )
                has_alembic_table = bool(cursor.fetchone()[0])
                revisions: tuple[str, ...] = ()
                if has_alembic_table:
                    cursor.execute(
                        "SELECT version_num FROM alembic_version "
                        "ORDER BY version_num"
                    )
                    revisions = tuple(str(row[0]) for row in cursor.fetchall())
    except Exception as exc:
        raise BackupError(
            "无法连接目标 PostgreSQL 或读取数据库信息："
            f"{type(exc).__name__}: {exc}"
        ) from exc

    return DatabaseInformation(
        server_version=server_version,
        server_major=server_major,
        alembic_revisions=revisions,
    )


def run_process(
    command: Sequence[str],
    *,
    env: dict[str, str],
    timeout_seconds: int,
    stdout: object | None = None,
    stdin: object | None = None,
) -> subprocess.CompletedProcess[bytes]:
    try:
        return subprocess.run(
            list(command),
            check=False,
            env=env,
            stdin=stdin,
            stdout=stdout if stdout is not None else subprocess.PIPE,
            stderr=subprocess.PIPE,
            timeout=timeout_seconds,
        )
    except subprocess.TimeoutExpired as exc:
        raise BackupError(f"外部命令执行超时（{timeout_seconds} 秒）") from exc
    except OSError as exc:
        raise BackupError(f"无法启动外部命令：{exc}") from exc


def resolve_tool(
    requested_mode: str,
    database_info: DatabaseInformation,
    docker_image: str | None,
    *,
    runner: ProcessRunner = run_process,
    timeout_seconds: int = 30,
) -> ToolSelection:
    pg_dump = shutil.which("pg_dump")
    pg_restore = shutil.which("pg_restore")
    native_available = pg_dump is not None and pg_restore is not None

    if requested_mode in {"auto", "native"} and native_available:
        completed = runner(
            [pg_dump, "--version"],
            env=os.environ.copy(),
            timeout_seconds=timeout_seconds,
        )
        if completed.returncode == 0:
            output = completed.stdout.decode("utf-8", errors="replace")
            match = VERSION_PATTERN.search(output)
            client_major = int(match.group(1)) if match is not None else 0
            if client_major >= database_info.server_major:
                return ToolSelection(
                    mode="native",
                    description=f"pg_dump {client_major}（本机）",
                )
            if requested_mode == "native" and match is None:
                raise BackupError(
                    f"无法解析 pg_dump 版本：{output.strip()}"
                )
            if requested_mode == "native":
                raise BackupError(
                    f"pg_dump 主版本 {client_major} 低于服务器主版本 "
                    f"{database_info.server_major}"
                )
        elif requested_mode == "native":
            raise BackupError("无法读取本机 pg_dump 版本")

    if requested_mode == "native":
        raise BackupError("未找到 pg_dump 和 pg_restore，请安装 PostgreSQL 客户端")

    docker = shutil.which("docker")
    if docker is None:
        raise BackupError(
            "未找到 PostgreSQL 客户端或 Docker，无法执行备份"
        )
    image = docker_image or f"postgres:{database_info.server_major}"
    completed = runner(
        [docker, "version", "--format", "{{.Server.Version}}"],
        env=os.environ.copy(),
        timeout_seconds=timeout_seconds,
    )
    if completed.returncode != 0:
        raise BackupError("Docker 服务不可用，无法运行 PostgreSQL 客户端")
    return ToolSelection(
        mode="docker",
        description=f"PostgreSQL Docker 客户端（{image}）",
        docker_image=image,
    )


def postgres_arguments(
    settings: BackupSettings,
    tool: ToolSelection,
) -> list[str]:
    host = settings.postgres_host
    if tool.mode == "docker" and host.lower() in {"localhost", "127.0.0.1"}:
        host = "host.docker.internal"
    return [
        "--host",
        host,
        "--port",
        str(settings.postgres_port),
        "--username",
        settings.postgres_user,
        "--dbname",
        settings.postgres_db,
        "--no-password",
    ]


def tool_command(tool: ToolSelection, executable: str) -> list[str]:
    if tool.mode == "native":
        path = shutil.which(executable)
        if path is None:
            raise BackupError(f"执行期间找不到 {executable}")
        return [path]
    docker = shutil.which("docker")
    if docker is None or tool.docker_image is None:
        raise BackupError("执行期间找不到 Docker 或 Docker 镜像配置")
    return [
        docker,
        "run",
        "--rm",
        "--interactive",
        "--add-host",
        "host.docker.internal:host-gateway",
        "--env",
        "PGPASSWORD",
        tool.docker_image,
        executable,
    ]


def execute_checked(
    command: Sequence[str],
    *,
    env: dict[str, str],
    timeout_seconds: int,
    runner: ProcessRunner,
    stdout: object | None = None,
    stdin: object | None = None,
) -> None:
    completed = runner(
        command,
        env=env,
        timeout_seconds=timeout_seconds,
        stdout=stdout,
        stdin=stdin,
    )
    if completed.returncode == 0:
        return
    message = completed.stderr.decode("utf-8", errors="replace").strip()
    raise BackupError(message or f"外部命令退出码：{completed.returncode}")


def sha256_file(path: Path) -> str:
    digest = hashlib.sha256()
    with path.open("rb") as source:
        for chunk in iter(lambda: source.read(1024 * 1024), b""):
            digest.update(chunk)
    return digest.hexdigest()


def write_text_atomic(path: Path, content: str) -> None:
    temporary_path = path.with_name(f".{path.name}.{os.getpid()}.part")
    try:
        temporary_path.write_text(content, encoding="utf-8", newline="\n")
        os.replace(temporary_path, path)
    finally:
        temporary_path.unlink(missing_ok=True)


def prune_old_backups(
    output_dir: Path,
    database_slug: str,
    retention_days: int,
    now: datetime,
) -> tuple[Path, ...]:
    cutoff = now - timedelta(days=retention_days)
    deleted: list[Path] = []
    for archive in output_dir.glob(f"{database_slug}_*.dump"):
        modified_at = datetime.fromtimestamp(
            archive.stat().st_mtime,
            tz=timezone.utc,
        )
        if modified_at >= cutoff:
            continue
        archive.unlink()
        deleted.append(archive)
        archive.with_suffix(".dump.sha256").unlink(missing_ok=True)
        archive.with_suffix(".json").unlink(missing_ok=True)
    return tuple(sorted(deleted))


def create_backup(
    settings: BackupSettings,
    database_info: DatabaseInformation,
    tool: ToolSelection,
    *,
    output_dir: Path,
    reason: str | None,
    retention_days: int | None,
    timeout_seconds: int,
    now: datetime | None = None,
    runner: ProcessRunner = run_process,
) -> BackupResult:
    started_at = now or datetime.now(timezone.utc)
    output_dir.mkdir(parents=True, exist_ok=True)
    database_slug = safe_name(settings.postgres_db, fallback="database")
    reason_slug = safe_name(reason, fallback="manual") if reason else None
    timestamp = started_at.strftime("%Y%m%dT%H%M%S%fZ")
    stem = f"{database_slug}_{timestamp}"
    if reason_slug:
        stem += f"_{reason_slug}"

    archive_path = output_dir / f"{stem}.dump"
    checksum_path = output_dir / f"{stem}.dump.sha256"
    metadata_path = output_dir / f"{stem}.json"
    temporary_archive = output_dir / f".{stem}.{os.getpid()}.part"
    process_env = os.environ.copy()
    process_env["PGPASSWORD"] = settings.postgres_password.get_secret_value()
    pg_args = postgres_arguments(settings, tool)

    try:
        dump_command = tool_command(tool, "pg_dump") + [
            *pg_args,
            "--format=custom",
            "--no-owner",
            "--no-acl",
            "--file=-",
        ]
        with temporary_archive.open("wb") as destination:
            execute_checked(
                dump_command,
                env=process_env,
                timeout_seconds=timeout_seconds,
                runner=runner,
                stdout=destination,
            )
        if temporary_archive.stat().st_size == 0:
            raise BackupError("pg_dump 成功退出，但备份文件为空")

        restore_command = tool_command(tool, "pg_restore") + ["--list"]
        with temporary_archive.open("rb") as source:
            execute_checked(
                restore_command,
                env=process_env,
                timeout_seconds=timeout_seconds,
                runner=runner,
                stdout=subprocess.DEVNULL,
                stdin=source,
            )

        checksum = sha256_file(temporary_archive)
        completed_at = datetime.now(timezone.utc)
        metadata = {
            "format_version": 1,
            "database": settings.postgres_db,
            "host": settings.postgres_host,
            "port": settings.postgres_port,
            "created_at": started_at.isoformat(),
            "completed_at": completed_at.isoformat(),
            "reason": reason,
            "archive": archive_path.name,
            "archive_format": "postgresql_custom",
            "archive_size_bytes": temporary_archive.stat().st_size,
            "sha256": checksum,
            "database_information": asdict(database_info),
            "tool": asdict(tool),
        }
        os.replace(temporary_archive, archive_path)
        write_text_atomic(
            checksum_path,
            f"{checksum}  {archive_path.name}\n",
        )
        write_text_atomic(
            metadata_path,
            json.dumps(metadata, ensure_ascii=False, indent=2) + "\n",
        )
    except Exception:
        temporary_archive.unlink(missing_ok=True)
        archive_path.unlink(missing_ok=True)
        checksum_path.unlink(missing_ok=True)
        metadata_path.unlink(missing_ok=True)
        raise
    finally:
        process_env.pop("PGPASSWORD", None)

    deleted_archives: tuple[Path, ...] = ()
    if retention_days is not None:
        deleted_archives = prune_old_backups(
            output_dir,
            database_slug,
            retention_days,
            started_at,
        )
    return BackupResult(
        archive_path=archive_path,
        checksum_path=checksum_path,
        metadata_path=metadata_path,
        deleted_archives=deleted_archives,
    )


def run(args: argparse.Namespace) -> int:
    try:
        env_file = args.env_file.resolve() if args.env_file is not None else None
        settings = load_settings(env_file)
        database_info = inspect_database(settings)
        docker_image = (
            args.docker_image or settings.postgres_docker_image
        )
        tool = resolve_tool(
            args.tool,
            database_info,
            docker_image,
        )
        output_dir = (
            args.output_dir
            or settings.backup_dir
            or DEFAULT_BACKUP_DIRECTORY
        ).resolve()
        print(
            f"正在备份 PostgreSQL 数据库 {settings.postgres_db!r} "
            f"({settings.postgres_host}:{settings.postgres_port})"
        )
        print(f"备份工具：{tool.description}")
        print(f"输出目录：{output_dir}")
        result = create_backup(
            settings,
            database_info,
            tool,
            output_dir=output_dir,
            reason=args.reason,
            retention_days=args.retention_days,
            timeout_seconds=args.timeout_seconds,
        )
    except BackupError as exc:
        print(f"备份失败：{exc}", file=sys.stderr)
        return 1
    except Exception as exc:
        print(
            f"备份失败：{type(exc).__name__}: {exc}",
            file=sys.stderr,
        )
        return 1

    print("备份及归档结构校验成功。")
    print(f"备份文件：{result.archive_path}")
    print(f"校验文件：{result.checksum_path}")
    print(f"元数据文件：{result.metadata_path}")
    if result.deleted_archives:
        print(f"已按保留策略删除 {len(result.deleted_archives)} 份旧备份。")
    return 0


def main() -> None:
    raise SystemExit(run(parse_args()))


if __name__ == "__main__":
    main()
