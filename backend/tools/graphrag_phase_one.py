"""Manual GraphRAG phase-one entry-point documentation.

The service-facing command is intentionally kept explicit until the project
CLI is introduced.  Use the GraphRAGIndexer/GraphRAGRetriever APIs from a
configured application container; this module provides the supported command
surface and protects production databases from accidental full indexing.
"""

from __future__ import annotations

import argparse
import asyncio
import json
from pathlib import Path

from artifex.rag.graphrag.microsoft_adapter import MicrosoftGraphRAGAdapter
from artifex.rag.graphrag.retriever import GraphRAGRetriever
from artifex.rag.graphrag.workspace import GraphRAGWorkspace


def main() -> int:
    parser = argparse.ArgumentParser(description="ARTIFEX GraphRAG phase-one operations")
    subparsers = parser.add_subparsers(dest="command", required=True)
    build = subparsers.add_parser("build")
    build.add_argument("--workspace", required=True)
    build.add_argument("--root", type=Path, default=Path("runtime/graphrag"))
    query = subparsers.add_parser("query")
    query.add_argument("--workspace", required=True)
    query.add_argument("--query", required=True)
    query.add_argument("--root", type=Path, default=Path("runtime/graphrag"))
    args = parser.parse_args()
    def factory(workspace_id: str) -> GraphRAGWorkspace:
        return GraphRAGWorkspace(args.root / workspace_id)
    adapter = MicrosoftGraphRAGAdapter()
    if args.command == "build":
        workspace = factory(args.workspace)
        workspace.prepare()
        artifacts = asyncio.run(adapter.build(workspace=workspace))
        print(json.dumps({"workspace_id": args.workspace, "artifacts": sorted(artifacts.tables)}, ensure_ascii=False))
    else:
        result = asyncio.run(GraphRAGRetriever(factory, adapter=adapter).local_search(args.workspace, args.query))
        print(json.dumps({"query": result.query, "answer": result.answer, "metadata": result.metadata}, ensure_ascii=False, default=str))
    return 0


if __name__ == "__main__":
    main()
