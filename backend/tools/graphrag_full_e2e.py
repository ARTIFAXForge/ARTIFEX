"""Run the real ARTIFEX -> Microsoft GraphRAG demo chain in one command.

Run from ``backend`` on Windows PowerShell:

    uv run python -u tools/graphrag_full_e2e.py --workspace ws_default --query "哪些技能与数据工程相关？"

The script deliberately does not clear PostgreSQL or Neo4j. It reuses the
real web-search/dynamic-knowledge E2E, projects only current accepted facts,
builds Microsoft GraphRAG artifacts, executes local search, and writes a
human-readable report in the repository root.
"""

from __future__ import annotations

import argparse
import asyncio
import json
import os
import sys
import traceback
from dataclasses import asdict, is_dataclass
from datetime import date, datetime
from pathlib import Path
from time import perf_counter
from typing import Any

from dotenv import dotenv_values, load_dotenv

from artifex.core.settings import Settings
from artifex.rag.graphrag import (
    DynamicKnowledgeProjectionProvider,
    GraphRAGIndexer,
    GraphRAGWorkspace,
    MicrosoftGraphRAGAdapter,
)
from artifex.storage.postgres import (
    KnowledgeStoreRepository,
    create_postgres_engine,
    create_postgres_session_factory,
)

REPOSITORY_ROOT = Path(__file__).resolve().parents[2]
ENV_PATH = REPOSITORY_ROOT / "backend" / ".env"

# Settings reads env_file itself, while the Microsoft GraphRAG adapter reads
# os.environ directly. Load the same backend configuration for both paths.
load_dotenv(ENV_PATH, override=False)
for _name, _value in dotenv_values(ENV_PATH).items():
    if _value and not os.environ.get(_name):
        os.environ[_name] = _value


# Psycopg async requires a selector-based loop on Windows.  This standalone
# CLI does not go through artifex.main, so apply the policy at its entry point.
if sys.platform == "win32":
    asyncio.set_event_loop_policy(asyncio.WindowsSelectorEventLoopPolicy())


def jsonable(value: Any) -> Any:
    if is_dataclass(value):
        return {key: jsonable(item) for key, item in asdict(value).items()}
    if hasattr(value, "model_dump"):
        return jsonable(value.model_dump(mode="json"))
    if isinstance(value, dict):
        return {str(key): jsonable(item) for key, item in value.items()}
    if isinstance(value, (list, tuple, set)):
        return [jsonable(item) for item in value]
    if isinstance(value, (datetime, date)):
        return value.isoformat()
    if hasattr(value, "value"):
        return value.value
    return value


def stage(
    report: dict[str, Any], name: str, started: float, status: str, **details: Any
) -> None:
    report["stages"][name] = {
        "status": status,
        "duration_ms": round((perf_counter() - started) * 1000),
        **jsonable(details),
    }


class SnapshotProjectionProvider:
    """Serve the already-read projection after PostgreSQL is released."""

    def __init__(self, documents: list[Any]) -> None:
        self._documents = documents

    async def list_documents(self, workspace_id: str | None = None) -> list[Any]:
        return self._documents


async def run(args: argparse.Namespace) -> dict[str, Any]:
    started = perf_counter()
    settings = Settings()
    workspace_id = args.workspace or settings.auth_dev_workspace_id
    root = Path(args.root).resolve()
    report: dict[str, Any] = {
        "workspace_id": workspace_id,
        "workspace_root": str(root),
        "query": args.query,
        "stages": {},
        "errors": [],
        "frontend_url": "http://127.0.0.1:5173/app/graphrag",
    }

    discovery_report: dict[str, Any] | None = None
    if not args.skip_discovery:
        current = perf_counter()
        try:
            print(
                "[1/4] Dynamic Knowledge 抽取、Knowledge Gate、PostgreSQL...",
                flush=True,
            )
            from tools.real_websearch_dynamic_knowledge_e2e import run as run_discovery

            discovery_report = await run_discovery()
            report["dynamic_knowledge"] = discovery_report
            failed = discovery_report.get("fatal_error")
            discovery_status = "FAIL" if failed else "PASS"
            stage(
                report,
                "DYNAMIC_KNOWLEDGE_EXTRACTION",
                current,
                discovery_status,
                fatal_error=failed,
            )
            if failed:
                report["errors"].append(str(failed))
                return finish(report, started)
        except Exception as exc:
            report["errors"].append(f"dynamic discovery: {type(exc).__name__}: {exc}")
            stage(
                report, "DYNAMIC_KNOWLEDGE_EXTRACTION", current, "FAIL", error=str(exc)
            )
            return finish(report, started)
    else:
        stage(report, "DYNAMIC_KNOWLEDGE_EXTRACTION", started, "SKIPPED")

    engine = create_postgres_engine(settings)
    session_factory = create_postgres_session_factory(engine, workspace_id=workspace_id)
    async with session_factory() as session:
        try:
            repository = KnowledgeStoreRepository(session)
            provider = DynamicKnowledgeProjectionProvider(repository)

            current = perf_counter()
            print(
                "[2/4] 读取 PostgreSQL accepted knowledge，生成 GraphRAG Projection...",
                flush=True,
            )
            documents = await provider.list_documents(workspace_id)
            stage(
                report,
                "KNOWLEDGE_GATE_POSTGRES_READ",
                current,
                "PASS" if documents else "FAIL",
                accepted_document_count=len(documents),
                evidence_ids=sorted(
                    {
                        evidence_id
                        for document in documents
                        for evidence_id in document.evidence_ids
                    }
                ),
            )
            if not documents:
                report["errors"].append(
                    "PostgreSQL 中没有 current accepted knowledge，无法进行 GraphRAG Projection"
                )
                return finish(report, started)

            # Release PostgreSQL before the long-running external GraphRAG
            # index; the database connection must not span LLM waits.
            await session.close()
            await engine.dispose()
            provider = SnapshotProjectionProvider(documents)

            current = perf_counter()
            print(
                "[3/4] 执行 Microsoft GraphRAG Index（可能需要较长时间）...", flush=True
            )
            workspace = GraphRAGWorkspace(
                root / workspace_id,
                llm_profile=settings.llm_profile("agent_planner"),
            )
            microsoft = MicrosoftGraphRAGAdapter(settings=settings)
            indexer = GraphRAGIndexer(
                provider,
                lambda _: workspace,
                adapter=microsoft,
            )
            index_result = await indexer.build(workspace_id)
            stage(
                report,
                "GRAPHRAG_PROJECTION_AND_INDEX",
                current,
                "PASS",
                document_count=index_result.document_count,
                input_path=index_result.input_path,
                artifacts=sorted(getattr(index_result.artifacts, "tables", ())),
            )

            current = perf_counter()
            print("[4/4] 执行 Microsoft GraphRAG Local Search...", flush=True)
            retrieval = await microsoft.local_search(
                workspace=workspace,
                query=args.query,
            )
            stage(
                report,
                "LOCAL_SEARCH",
                current,
                "PASS" if retrieval.answer or retrieval.context else "EMPTY",
                answer=retrieval.answer,
                metadata=retrieval.metadata,
            )
            report["artifacts"] = {
                "entities": str(workspace.output_dir / "entities.parquet"),
                "relationships": str(workspace.output_dir / "relationships.parquet"),
                "communities": str(workspace.output_dir / "communities.parquet"),
                "text_units": str(workspace.output_dir / "text_units.parquet"),
                "metadata": str(workspace.metadata_dir / "document_metadata.jsonl"),
            }
            report["visualization"] = {
                "url": report["frontend_url"],
                "graph_api": f"/api/v1/dev/graphrag/{workspace_id}/graph",
                "evidence_api": f"/api/v1/dev/evidence/{workspace_id}/{{evidence_id}}",
                "evidence_ids": sorted(
                    {
                        evidence_id
                        for document in documents
                        for evidence_id in document.evidence_ids
                    }
                ),
            }
        except Exception as exc:
            report["errors"].append(f"GraphRAG: {type(exc).__name__}: {exc}")
            stage(
                report,
                "GRAPHRAG_PROJECTION_AND_INDEX",
                current,
                "FAIL",
                error=f"{type(exc).__name__}: {exc}",
                traceback=traceback.format_exc(),
            )
        finally:
            await engine.dispose()
    return finish(report, started)


def finish(report: dict[str, Any], started: float) -> dict[str, Any]:
    report["total_duration_ms"] = round((perf_counter() - started) * 1000)
    report["status"] = (
        "PASS"
        if not report["errors"]
        and all(
            item["status"] in {"PASS", "SKIPPED", "EMPTY"}
            for item in report["stages"].values()
        )
        else "FAIL"
    )
    return report


def write_report(report: dict[str, Any]) -> None:
    json_path = REPOSITORY_ROOT / "graphrag_full_e2e.json"
    markdown_path = REPOSITORY_ROOT / "graphrag_full_e2e.md"
    json_path.write_text(
        json.dumps(jsonable(report), ensure_ascii=False, indent=2) + "\n",
        encoding="utf-8",
    )
    lines = [
        "# ARTIFEX GraphRAG Full E2E",
        "",
        f"- Status: **{report['status']}**",
        f"- Workspace: `{report['workspace_id']}`",
        f"- Query: {report['query']}",
        "",
        "## Stages",
        "",
    ]
    for name, item in report["stages"].items():
        lines.append(f"- {name}: **{item['status']}** ({item['duration_ms']} ms)")
        if item.get("error"):
            lines.append(f"  - {item['error']}")
    lines += ["", "## Visualization", "", f"- URL: {report['frontend_url']}"]
    if report.get("errors"):
        lines += ["", "## Errors", ""] + [f"- {error}" for error in report["errors"]]
    markdown_path.write_text("\n".join(lines) + "\n", encoding="utf-8")
    print(
        json.dumps(
            {
                "status": report["status"],
                "report": str(markdown_path),
                "json": str(json_path),
            },
            ensure_ascii=False,
        )
    )


def main() -> int:
    parser = argparse.ArgumentParser(
        description="ARTIFEX real Dynamic Knowledge -> GraphRAG full E2E"
    )
    parser.add_argument("--workspace", default=None)
    parser.add_argument("--root", default="runtime/graphrag")
    parser.add_argument("--query", required=True)
    parser.add_argument(
        "--skip-discovery",
        action="store_true",
        help="reuse existing PostgreSQL accepted knowledge",
    )
    args = parser.parse_args()
    report = asyncio.run(run(args))
    write_report(report)
    return 0 if report["status"] == "PASS" else 1


if __name__ == "__main__":
    sys.exit(main())
