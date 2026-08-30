"""Cancel Run IDs from a benchmark report in the isolated test database."""
from __future__ import annotations

import argparse
import asyncio
import json
from pathlib import Path
import selectors

from artifex.core.settings import Settings
from tools.run_agent_benchmark_v2 import OWNER, cancel


async def main(report_path: Path) -> None:
    report = json.loads(report_path.read_text(encoding="utf-8"))
    settings = Settings(_env_file=Path(".env"))
    run_ids = [item["run_id"] for item in report["cases"] if item.get("run_id")]
    for run_id in run_ids:
        try:
            await cancel(settings, run_id, OWNER)
        except Exception as error:  # keep cleaning the remaining test runs
            print(f"cancel_failed {run_id}: {type(error).__name__}: {error}")
    print(f"cancel_attempted={len(run_ids)}")


if __name__ == "__main__":
    parser = argparse.ArgumentParser()
    parser.add_argument("report", type=Path)
    args = parser.parse_args()
    raise SystemExit(asyncio.run(main(args.report), loop_factory=lambda: asyncio.SelectorEventLoop(selectors.SelectSelector())))
