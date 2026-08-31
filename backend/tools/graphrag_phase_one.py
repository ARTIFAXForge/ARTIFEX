"""Manual Microsoft GraphRAG phase-one operations.

Both commands are intentionally outside the application query path.  ``build``
and ``query`` can invoke completion models through Microsoft GraphRAG; running
this module is the explicit operator opt-in.
"""

from __future__ import annotations

import argparse
import asyncio
import json
import os
from pathlib import Path

from artifex.core.settings import Settings
from artifex.rag.graphrag.microsoft_adapter import MicrosoftGraphRAGAdapter
from artifex.rag.graphrag.workspace import GraphRAGWorkspace


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    subparsers = parser.add_subparsers(dest="command", required=True)
    build = subparsers.add_parser("build")
    build.add_argument("--workspace", required=True)
    build.add_argument("--root", type=Path, default=Path("runtime/graphrag"))
    query = subparsers.add_parser("query")
    query.add_argument("--workspace", required=True)
    query.add_argument("--query", required=True)
    query.add_argument("--root", type=Path, default=Path("runtime/graphrag"))
    args = parser.parse_args()

    configured_settings = (
        Settings()
        if os.getenv("ARTIFEX_LLM_CONFIG_FILE") or Path(".env").is_file()
        else None
    )
    llm_profile = (
        configured_settings.llm_profile("agent_planner")
        if configured_settings is not None
        else None
    )

    def factory(workspace_id: str) -> GraphRAGWorkspace:
        return GraphRAGWorkspace(args.root / workspace_id, llm_profile=llm_profile)

    adapter = MicrosoftGraphRAGAdapter(settings=configured_settings)
    if args.command == "build":
        workspace = factory(args.workspace)
        workspace.prepare()
        artifacts = asyncio.run(adapter.build(workspace=workspace))
        print(
            json.dumps(
                {"workspace_id": args.workspace, "artifacts": sorted(artifacts.tables)},
                ensure_ascii=False,
            )
        )
    else:
        result = asyncio.run(
            adapter.local_search(
                workspace=factory(args.workspace),
                query=args.query,
            )
        )
        print(
            json.dumps(
                {
                    "query": args.query,
                    "answer": result.answer,
                    "metadata": result.metadata,
                },
                ensure_ascii=False,
                default=str,
            )
        )
    return 0


if __name__ == "__main__":
    main()
