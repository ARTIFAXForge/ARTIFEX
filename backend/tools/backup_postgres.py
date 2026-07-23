"""Back up the configured ARTIFEX PostgreSQL database with ``pg_dump``.

使用方法（在 ``backend/`` 目录执行）：

    uv run python tools/backup_postgres.py
    uv run python tools/backup_postgres.py --output-dir backups/postgres
    uv run python tools/backup_postgres.py --filename artifex_manual.dump
    uv run python tools/backup_postgres.py --verbose

默认在相对目录 ``backups/postgres/`` 中创建 PostgreSQL custom 格式备份，
文件名包含数据库名和 UTC 时间。输出目录和文件名均不得使用绝对路径。
恢复示例：

    pg_restore --clean --if-exists --dbname artifex backups/postgres/备份文件.dump

连接参数从 ``.env`` 中的 ``ARTIFEX_POSTGRES_*`` 配置读取。至少需要配置：
``ARTIFEX_POSTGRES_USER``、``ARTIFEX_POSTGRES_PASSWORD`` 和
``ARTIFEX_POSTGRES_DB``。系统还需要已安装 ``pg_dump``，且其版本不低于
目标 PostgreSQL 服务端版本。
"""

from __future__ import annotations

import argparse
from datetime import UTC, datetime
import os
from pathlib import Path
import secrets
import subprocess
import sys
from typing import Sequence

from pydantic import SecretStr, ValidationError
from pydantic_settings import BaseSettings, SettingsConfigDict

DEFAULT_OUTPUT_DIR = Path("backups/postgres")


class PostgresBackupSettings(BaseSettings):
    """PostgreSQL-only settings required by this maintenance tool."""

    model_config = SettingsConfigDict(
        env_prefix="ARTIFEX_",
        env_file=".env",
        env_file_encoding="utf-8",
        extra="ignore",
    )

    postgres_host: str = "localhost"
    postgres_port: int = 5432
    postgres_user: str
    postgres_password: SecretStr
    postgres_db: str


def parse_args(argv: Sequence[str] | None = None) -> argparse.Namespace:
    parser = argparse.ArgumentParser(
        description="使用 pg_dump 备份 ARTIFEX PostgreSQL 数据库",
    )
    parser.add_argument(
        "--output-dir",
        type=Path,
        default=DEFAULT_OUTPUT_DIR,
        help="备份输出目录（相对路径，默认：backups/postgres）",
    )
    parser.add_argument(
        "--filename",
        help="备份文件名（不得包含目录；默认由数据库名和 UTC 时间生成）",
    )
    parser.add_argument(
        "--verbose",
        action="store_true",
        help="显示 pg_dump 的详细进度",
    )
    return parser.parse_args(argv)


def _validate_output_path(output_dir: Path, filename: str) -> Path:
    if output_dir.is_absolute():
        raise ValueError("--output-dir 必须是相对路径")
    if filename in {"", ".", ".."}:
        raise ValueError("--filename 不是有效的文件名")

    filename_path = Path(filename)
    if filename_path.is_absolute() or filename_path.name != filename:
        raise ValueError("--filename 不得包含目录")

    output_path = output_dir / filename
    if output_path.exists():
        raise FileExistsError(f"备份文件已存在：{output_path}")
    return output_path


def _default_filename(database: str, now: datetime | None = None) -> str:
    timestamp = (now or datetime.now(UTC)).strftime("%Y%m%dT%H%M%SZ")
    safe_database = "".join(
        character if character.isalnum() or character in {"-", "_"} else "_"
        for character in database
    )
    return f"{safe_database}_{timestamp}.dump"


def _build_command(
    settings: PostgresBackupSettings,
    output_path: Path,
    *,
    verbose: bool,
) -> list[str]:
    command = [
        "pg_dump",
        "--format=custom",
        "--no-password",
        "--host",
        settings.postgres_host,
        "--port",
        str(settings.postgres_port),
        "--username",
        settings.postgres_user,
        "--file",
        os.fspath(output_path),
    ]
    if verbose:
        command.append("--verbose")
    command.extend(["--dbname", settings.postgres_db])
    return command


def _create_partial_path(output_path: Path) -> Path:
    """Atomically reserve a unique temporary file beside the final backup."""
    for _attempt in range(100):
        token = secrets.token_hex(8)
        partial_path = output_path.with_name(
            f".{output_path.name}.{token}.part",
        )
        try:
            descriptor = os.open(
                partial_path,
                os.O_WRONLY | os.O_CREAT | os.O_EXCL,
                0o600,
            )
        except FileExistsError:
            continue
        os.close(descriptor)
        return partial_path
    raise FileExistsError("无法分配唯一的备份临时文件")


def _publish_backup(partial_path: Path, output_path: Path) -> None:
    """Atomically publish a completed backup without replacing a target."""
    try:
        os.link(partial_path, output_path)
    except FileExistsError:
        raise FileExistsError(f"备份文件已存在：{output_path}") from None


def _cleanup_partial(partial_path: Path) -> None:
    try:
        partial_path.unlink(missing_ok=True)
    except OSError as error:
        print(
            f"警告：无法清理临时文件 {partial_path}：{error}",
            file=sys.stderr,
        )


def _load_settings() -> PostgresBackupSettings | None:
    try:
        return PostgresBackupSettings()
    except ValidationError as error:
        missing = [
            f"ARTIFEX_{str(issue['loc'][0]).upper()}"
            for issue in error.errors()
            if issue["type"] == "missing"
        ]
        if missing:
            print(
                f"缺少 PostgreSQL 配置：{', '.join(missing)}",
                file=sys.stderr,
            )
            print(
                "请在 backend/.env 中配置对应的 ARTIFEX_POSTGRES_* 变量。",
                file=sys.stderr,
            )
        else:
            details = "; ".join(
                f"ARTIFEX_{str(issue['loc'][0]).upper()}: {issue['msg']}"
                for issue in error.errors()
            )
            print(f"PostgreSQL 配置无效：{details}", file=sys.stderr)
        return None


def run(args: argparse.Namespace) -> int:
    settings = _load_settings()
    if settings is None:
        return 1
    filename = args.filename or _default_filename(settings.postgres_db)

    try:
        output_path = _validate_output_path(args.output_dir, filename)
        output_path.parent.mkdir(parents=True, exist_ok=True)
    except (FileExistsError, OSError, ValueError) as error:
        print(f"无法创建备份：{error}", file=sys.stderr)
        return 1

    try:
        partial_path = _create_partial_path(output_path)
    except OSError as error:
        print(f"无法创建备份临时文件：{error}", file=sys.stderr)
        return 1

    environment = os.environ.copy()
    environment["PGPASSWORD"] = settings.postgres_password.get_secret_value()
    command = _build_command(settings, partial_path, verbose=args.verbose)

    try:
        subprocess.run(command, check=True, env=environment, shell=False)
        _publish_backup(partial_path, output_path)
    except FileExistsError as error:
        print(f"备份失败：{error}", file=sys.stderr)
        return 1
    except FileNotFoundError:
        print("备份失败：找不到 pg_dump，请先安装 PostgreSQL 客户端工具", file=sys.stderr)
        return 1
    except subprocess.CalledProcessError as error:
        print(f"备份失败：pg_dump 退出码为 {error.returncode}", file=sys.stderr)
        return 1
    except OSError as error:
        print(f"备份失败：{error}", file=sys.stderr)
        return 1
    finally:
        _cleanup_partial(partial_path)

    print(f"PostgreSQL 备份完成：{output_path}")
    return 0


def main() -> None:
    raise SystemExit(run(parse_args()))


if __name__ == "__main__":
    main()
