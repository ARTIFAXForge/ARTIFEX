"""Validate Evidence provenance without modifying PostgreSQL."""

from __future__ import annotations

import argparse
import asyncio
import json
import sys
from collections.abc import Sequence

from sqlalchemy import text

from artifex.core.settings import Settings
from artifex.storage.postgres.database import (
    create_postgres_engine,
    create_postgres_session_factory,
)
from artifex.storage.postgres.evidence_provenance import (
    validate_evidence_provenance,
)


if sys.platform == "win32":
    asyncio.set_event_loop_policy(asyncio.WindowsSelectorEventLoopPolicy())


def parse_args(argv: Sequence[str] | None = None) -> argparse.Namespace:
    parser = argparse.ArgumentParser(
        description="只读检查 Evidence -> Version -> Document -> Source provenance 链"
    )
    parser.add_argument("--workspace-id", help="待检查的 workspace；默认使用开发 workspace")
    parser.add_argument(
        "--version-id",
        action="append",
        dest="version_ids",
        help="只检查指定 Version；可重复传入，用于定向验收一批导入结果",
    )
    return parser.parse_args(argv)


async def run(workspace_id: str, version_ids: list[str] | None = None) -> int:
    settings = Settings()
    engine = create_postgres_engine(settings)
    session_factory = create_postgres_session_factory(
        engine,
        workspace_id=workspace_id,
    )
    try:
        async with session_factory() as session:
            async with session.begin():
                await session.execute(text("SET TRANSACTION READ ONLY"))
                report = await validate_evidence_provenance(
                    session,
                    workspace_id=workspace_id,
                    version_ids=version_ids,
                )
        print(json.dumps(report.as_dict(), ensure_ascii=False, indent=2, sort_keys=True))
        return 0 if report.broken == 0 else 1
    finally:
        await engine.dispose()


def main(argv: Sequence[str] | None = None) -> int:
    args = parse_args(argv)
    settings = Settings()
    return asyncio.run(
        run(args.workspace_id or settings.auth_dev_workspace_id, args.version_ids)
    )


if __name__ == "__main__":
    raise SystemExit(main())
