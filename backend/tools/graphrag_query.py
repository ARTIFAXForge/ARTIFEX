"""Run one real GraphRAG query with bounded timing and JSON output."""

from __future__ import annotations

import argparse
import asyncio
import json
import os
import sys
from time import perf_counter

from dotenv import load_dotenv

from artifex.core.settings import Settings
from artifex.ioc.container import create_container
from artifex.rag.graphrag.retriever import GraphRAGRetriever
from artifex.storage.postgres.workspace_scope import set_workspace_scope
from sqlalchemy.ext.asyncio import AsyncSession


if sys.platform == "win32":
    # psycopg's async driver requires the selector loop on Windows.  The
    # normal application entrypoint sets this policy, but this standalone
    # acceptance CLI does not import artifex.main.
    asyncio.set_event_loop_policy(asyncio.WindowsSelectorEventLoopPolicy())


async def run(args: argparse.Namespace) -> dict[str, object]:
    os.environ["ARTIFEX_GRAPHRAG_QUERY_BACKEND"] = args.backend
    load_dotenv(".env", override=False)
    started = perf_counter()
    container = create_container()
    try:
        async with container() as request:
            settings = await request.get(Settings)
            workspace_id = args.workspace or settings.auth_dev_workspace_id
            session = await request.get(AsyncSession)
            set_workspace_scope(session, workspace_id)
            retriever = await request.get(GraphRAGRetriever)
            result = await asyncio.wait_for(retriever.local_search(workspace_id, args.query, generate_answer=not args.retrieval_only), timeout=args.call_timeout)
            context = result.context
            metadata = dict(result.metadata)
            metadata["request_total_ms"] = round((perf_counter() - started) * 1000, 2)
            return {"answer": result.answer, "context": context, "metadata": metadata, "fallback_used": metadata.get("fallback_used", False), "fallback_reason": metadata.get("fallback_reason")}
    finally:
        await container.close()


def main() -> int:
    parser = argparse.ArgumentParser()
    parser.add_argument("--backend", choices=("artifex", "microsoft"), required=True)
    parser.add_argument("--workspace", default="ws_default")
    parser.add_argument("--query", required=True)
    parser.add_argument("--retrieval-only", action="store_true")
    parser.add_argument("--summary", action="store_true")
    parser.add_argument("--call-timeout", type=float, default=120.0)
    args = parser.parse_args()
    try:
        result = asyncio.run(run(args))
        context = result.get("context")
        if args.summary and context is not None:
            result["context"] = {"evidence_count": len(getattr(context, "direct_evidence", ())), "entity_count": len(getattr(context, "graph_entities", ())), "relationship_count": len(getattr(context, "graph_relationships", ())), "provenance_count": len(getattr(context, "provenance", ())), "timing": getattr(context, "timing", {})}
        print(json.dumps(result, ensure_ascii=False, default=str))
        return 0
    except Exception as error:
        print(json.dumps({"success": False, "error": f"{type(error).__name__}: {error}"}, ensure_ascii=False))
        return 1


if __name__ == "__main__":
    raise SystemExit(main())
