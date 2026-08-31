"""Run one real GraphRAG query with bounded timing and JSON output."""

from __future__ import annotations

import argparse
import asyncio
import json
import sys
from time import perf_counter

from dotenv import load_dotenv

from artifex.core.settings import Settings
from artifex.ioc.container import create_container
from artifex.rag.graphrag.microsoft_adapter import MicrosoftGraphRAGAdapter
from artifex.rag.graphrag.retriever import GraphRAGRetriever
from artifex.rag.graphrag.visualization import GraphRAGVisualizationService
from artifex.rag.graphrag.workspace import GraphRAGWorkspace
from artifex.storage.postgres.workspace_scope import set_workspace_scope
from sqlalchemy.ext.asyncio import AsyncSession


if sys.platform == "win32":
    # psycopg's async driver requires the selector loop on Windows.  The
    # normal application entrypoint sets this policy, but this standalone
    # acceptance CLI does not import artifex.main.
    asyncio.set_event_loop_policy(asyncio.WindowsSelectorEventLoopPolicy())


async def run(args: argparse.Namespace) -> dict[str, object]:
    load_dotenv(".env", override=False)
    started = perf_counter()
    container = create_container()
    try:
        async with container() as request:
            settings = await request.get(Settings)
            workspace_id = args.workspace or settings.auth_dev_workspace_id
            if args.backend == "microsoft":
                if args.retrieval_only:
                    raise ValueError(
                        "Microsoft GraphRAG query is generative; use --backend artifex for retrieval-only mode"
                    )
                if args.version_id is not None:
                    raise ValueError(
                        "Microsoft GraphRAG artifacts do not support exact version filtering"
                    )
                visualized_workspace = GraphRAGVisualizationService(
                    settings.graphrag_storage_path
                )._workspace(workspace_id)
                workspace = GraphRAGWorkspace(
                    visualized_workspace.root,
                    llm_profile=settings.llm_profile("agent_planner"),
                )
                workspace.prepare()
                result = await asyncio.wait_for(
                    MicrosoftGraphRAGAdapter(settings=settings).local_search(
                        workspace=workspace,
                        query=args.query,
                    ),
                    timeout=args.call_timeout,
                )
                metadata = {
                    **dict(result.metadata),
                    "mode": "explicit_microsoft_generation",
                    "completion_llm_used": True,
                }
                context = result.context
                answer = result.answer
            else:
                session = await request.get(AsyncSession)
                set_workspace_scope(session, workspace_id)
                retriever = await request.get(GraphRAGRetriever)
                result = await asyncio.wait_for(
                    retriever.local_search(
                        workspace_id,
                        args.query,
                        version_id=args.version_id,
                    ),
                    timeout=args.call_timeout,
                )
                context = result.context
                metadata = dict(result.metadata)
                answer = result.answer
            metadata["request_total_ms"] = round((perf_counter() - started) * 1000, 2)
            return {"answer": answer, "context": context, "metadata": metadata}
    finally:
        await container.close()


def main() -> int:
    parser = argparse.ArgumentParser()
    parser.add_argument(
        "--backend", choices=("artifex", "microsoft"), default="artifex"
    )
    parser.add_argument("--workspace", default="ws_default")
    parser.add_argument("--query", required=True)
    parser.add_argument("--version-id")
    parser.add_argument(
        "--retrieval-only",
        action="store_true",
        help="compatibility guard; ARTIFEX is always retrieval-only and Microsoft is rejected",
    )
    parser.add_argument("--summary", action="store_true")
    parser.add_argument("--call-timeout", type=float, default=120.0)
    args = parser.parse_args()
    try:
        result = asyncio.run(run(args))
        context = result.get("context")
        if args.summary and context is not None:
            result["context"] = {
                "evidence_count": len(getattr(context, "direct_evidence", ())),
                "entity_count": len(getattr(context, "graph_entities", ())),
                "relationship_count": len(getattr(context, "graph_relationships", ())),
                "provenance_count": len(getattr(context, "provenance", ())),
                "timing": getattr(context, "timing", {}),
            }
        print(json.dumps(result, ensure_ascii=False, default=str))
        return 0
    except Exception as error:
        print(
            json.dumps(
                {"success": False, "error": f"{type(error).__name__}: {error}"},
                ensure_ascii=False,
            )
        )
        return 1


if __name__ == "__main__":
    raise SystemExit(main())
