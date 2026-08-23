"""执行一次有边界的真实 IQS → 动态知识 E2E 测试并生成报告。

使用方法（在 ``backend/`` 目录执行）：

    uv run python tools/real_websearch_dynamic_knowledge_e2e.py

运行前提：
    - 加载 ``backend/.env``，或导出所需的 ``ARTIFEX_*`` 和
      ``WEB_SEARCH_*`` 环境变量。
    - 配置真实的 IQS、LLM、Embedding 服务以及 PostgreSQL 连接。本脚本会
      发起真实网络请求，并通过现有持久化边界写入知识结果。
    - 如需验证当前搜索精度链路，请开启本地重排、文档相关性门控，并配置
      ``ARTIFEX_EMBEDDING_*`` 变量。

输出文件（写入仓库根目录）：
    - ``real_websearch_dynamic_knowledge_e2e.json``：完整结构化报告。
    - ``real_websearch_dynamic_knowledge_e2e.md``：便于阅读的摘要报告。

测试范围受 ``BoundedInterpreter`` 的限制，并使用本文件顶部的固定
``TASK``。脚本不会重建图谱。请先检查生成的报告，再将真实运行结果作为
Precision@K 评估依据。
"""

from __future__ import annotations

import asyncio
import json
import os
import sys
import traceback
from dataclasses import asdict, is_dataclass
from datetime import datetime
from decimal import Decimal
from pathlib import Path
from time import perf_counter
from typing import Any

import httpx2
from dotenv import dotenv_values, load_dotenv
from sqlalchemy import inspect as sqlalchemy_inspect
from sqlalchemy.exc import NoInspectionAvailable

from artifex.core.settings import Settings
from artifex.llm import OpenAIEmbeddingProvider, create_llm_runtime
from artifex.rag.contracts import SearchRequest
from artifex.rag.discovery import (
    DiscoveryPlanner,
    KnowledgeDiscoveryTask,
    KnowledgeTaskInterpreter,
    SearchLimits,
)
from artifex.rag.production import DynamicKnowledgeLLMExtractor, PostgresVersionedKnowledgeStore
from artifex.rag.knowledge_gate import KnowledgeGateConfig
from artifex.rag.websearch.core import SearchOrchestrator, SearchSettings, create_search_provider
from artifex.rag.websearch.fetching import Fetcher
from artifex.rag.discovery import KnowledgeDiscoveryService
from artifex.storage.postgres import (
    KnowledgeStoreRepository,
    create_postgres_engine,
    create_postgres_session_factory,
)
from artifex.storage.postgres.outbox import OutboxRepository


# Psycopg's async implementation does not support Windows' default
# ProactorEventLoop.  This standalone tool does not import artifex.main,
# where the API process applies the same policy, so configure it here before
# asyncio.run() creates the loop.
if sys.platform == "win32":
    asyncio.set_event_loop_policy(asyncio.WindowsSelectorEventLoopPolicy())


TASK = "查最近90天 AI Agent Engineer 新增了哪些技术技能，优先企业招聘官网和招聘平台，只保留多个独立来源支持的结果。"
ROOT = Path(__file__).resolve().parents[2]

# Settings uses pydantic-settings' env_file, while SearchSettings reads
# os.environ directly. Load the same backend .env explicitly so the real
# search provider configuration reaches both boundaries in PowerShell.
ENV_PATH = ROOT / "backend" / ".env"
load_dotenv(ENV_PATH, override=False)
for _name, _value in dotenv_values(ENV_PATH).items():
    if _value and not os.environ.get(_name):
        os.environ[_name] = _value


def _jsonable(value: Any) -> Any:
    if is_dataclass(value):
        return {key: _jsonable(item) for key, item in asdict(value).items()}
    if hasattr(value, "model_dump"):
        return _jsonable(value.model_dump(mode="json"))
    if isinstance(value, dict):
        return {str(key): _jsonable(item) for key, item in value.items()}
    if isinstance(value, (list, tuple)):
        return [_jsonable(item) for item in value]
    if isinstance(value, datetime):
        return value.isoformat()
    if isinstance(value, Decimal):
        return float(value)
    if hasattr(value, "value"):
        return value.value
    try:
        inspection = sqlalchemy_inspect(value)
    except (NoInspectionAvailable, TypeError):
        inspection = None
    if inspection is not None and hasattr(inspection, "mapper"):
        return {
            attribute.key: _jsonable(getattr(value, attribute.key))
            for attribute in inspection.mapper.column_attrs
        }
    return value


class BoundedInterpreter:
    def __init__(self, inner: KnowledgeTaskInterpreter) -> None:
        self.inner = inner
        self.last_task: KnowledgeDiscoveryTask | None = None
        self.last_usage = None

    async def interpret(self, request: str):
        task, usage = await self.inner.interpret(request)
        task = task.model_copy(
            update={
                "time_range": "90d",
                "search_limits": SearchLimits(
                    max_queries_per_task=3,
                    max_queries_per_round=3,
                    max_results_per_query=5,
                    max_total_results=15,
                    max_documents=10,
                    max_search_rounds=2,
                    # 网页正文可能包含脚本、导航和推荐流；限制送入 LLM 的证据窗口，避免抽取请求超时。
                    max_fetch_content_length=4_000,
                    max_llm_requests=20,
                )
            }
        )
        self.last_task, self.last_usage = task, usage
        return task, usage


class RecordingProvider:
    def __init__(self, inner) -> None:
        self.inner = inner
        self.name = inner.name
        self.requests: list[dict[str, Any]] = []
        self.responses: list[dict[str, Any]] = []

    async def search(self, request: SearchRequest):
        started = perf_counter()
        response = await self.inner.search(request)
        self.requests.append({"request": request, "latency_ms": round((perf_counter() - started) * 1000)})
        self.responses.append({"response": response})
        return response


class RecordingFetcher:
    def __init__(self, inner) -> None:
        self.inner = inner
        self.documents = []
        self.errors: list[str] = []

    async def fetch(self, hit):
        started = perf_counter()
        try:
            document = await self.inner.fetch(hit)
        except Exception as exc:
            self.errors.append(f"{hit.url}: {type(exc).__name__}: {exc}")
            raise
        self.documents.append({"document": document, "latency_ms": round((perf_counter() - started) * 1000)})
        return document


class RecordingExtractor:
    def __init__(self, inner) -> None:
        self.inner = inner
        self.calls: list[dict[str, Any]] = []
        self.errors: list[dict[str, Any]] = []

    async def extract(self, document, evidence, **kwargs):
        started = perf_counter()
        try:
            result = await self.inner.extract(document, evidence, **kwargs)
        except Exception as exc:
            self.errors.append({
                "url": document.url,
                "error_type": type(exc).__name__,
                "error": str(exc),
                "latency_ms": round((perf_counter() - started) * 1000),
            })
            raise
        claims = result.to_claim_candidates(evidence)
        self.calls.append({"document": document, "evidence": evidence, "claims": claims, "result": result, "latency_ms": round((perf_counter() - started) * 1000)})
        return result


class RecordingStore:
    def __init__(self, inner) -> None:
        self.inner = inner
        self.persisted = []

    async def persist(self, **kwargs):
        result = await self.inner.persist(**kwargs)
        self.persisted.append(result)
        return result


def _stage(status: str, started: float, *, error: str | None = None, details: Any = None) -> dict[str, Any]:
    value = {"status": status, "latency_ms": round((perf_counter() - started) * 1000)}
    if error:
        value["error"] = error
    if details is not None:
        value["details"] = _jsonable(details)
    return value


def _value(item: Any, name: str, default: Any = "") -> Any:
    if isinstance(item, dict):
        return item.get(name, default)
    return getattr(item, name, default)


async def _await_with_progress(awaitable: Any, label: str) -> Any:
    """Keep long external LLM/search waits visible in a terminal."""
    task = asyncio.ensure_future(awaitable)
    started = perf_counter()
    while not task.done():
        await asyncio.sleep(5)
        if not task.done():
            print(
                f"{label} 仍在等待外部服务：{perf_counter() - started:.0f}s",
                flush=True,
            )
    return await task


async def run() -> dict[str, Any]:
    started = perf_counter()
    report: dict[str, Any] = {
        "task": TASK,
        "constraints": {"max_search_rounds": 2, "max_queries": 3, "max_results_per_query": 5, "max_documents": 10, "llm_concurrency": 1},
        "graph_rebuild": "NOT_RUN",
        "gate_profile": "production",
        "stages": {},
        "search_urls": [],
        "fetched_documents": [],
        "evidence": [],
        "claims": [],
        "accepted": [],
        "review_required": [],
        "rejected": [],
        "errors": [],
    }
    engine = None
    session = None
    embedding_provider = None
    runtime = None
    search_client = None
    current_stage = "INITIALIZATION"
    try:
        settings = Settings()
        gate_config = KnowledgeGateConfig.from_env()
        report["gate_profile"] = gate_config.name
        search_settings = SearchSettings.from_env()
        search_client = httpx2.AsyncClient(follow_redirects=True)
        runtime = create_llm_runtime(settings.llm_profile("job"))
        if settings.embedding_enabled:
            embedding_provider = OpenAIEmbeddingProvider(
                base_url=settings.embedding_base_url,
                api_key=(settings.embedding_api_key.get_secret_value() if settings.embedding_api_key else None),
                model=settings.embedding_model,
                dimension=settings.embedding_dimension,
                timeout_seconds=settings.embedding_timeout_seconds,
            )
        provider = RecordingProvider(create_search_provider(search_settings, search_client))
        orchestrator = SearchOrchestrator(provider, settings=search_settings)
        interpreter = BoundedInterpreter(KnowledgeTaskInterpreter(runtime, retries=1))
        planner = DiscoveryPlanner(runtime, retries=1)
        extractor = RecordingExtractor(DynamicKnowledgeLLMExtractor(runtime, retries=1, timeout_seconds=settings.llm_profile("job").timeout_seconds))
        fetcher = RecordingFetcher(Fetcher(search_client, timeout=search_settings.timeout, max_response_size=500_000, retry_limit=2))

        engine = create_postgres_engine(settings)
        workspace_id = settings.auth_dev_workspace_id or "default"
        session_factory = create_postgres_session_factory(engine, workspace_id=workspace_id)
        session = session_factory()
        store = RecordingStore(PostgresVersionedKnowledgeStore(KnowledgeStoreRepository(session), OutboxRepository(session)))
        service = KnowledgeDiscoveryService(
            interpreter,
            planner,
            orchestrator,
            fetcher,
            extractor,
            store,
            embedding_provider,
            gate_config=gate_config,
        )

        stage_started = perf_counter()
        print("[动态知识] 开始任务理解、搜索、抓取、抽取和 Knowledge Gate...", flush=True)
        current_stage = "DISCOVERY_AND_PERSISTENCE"
        result = await _await_with_progress(
            service.discover(TASK, workspace_id=workspace_id),
            "[动态知识]",
        )
        report["stages"]["TASK_UNDERSTANDING"] = _stage("PASS" if interpreter.last_task else "FAIL", stage_started, details={"task": interpreter.last_task, "llm_usage": interpreter.last_usage})
        report["stages"]["SEARCH_PLANNING"] = _stage("PASS", stage_started, details={"planned_queries": result.planned_queries})
        report["stages"]["IQS_SEARCH"] = _stage("PASS" if result.search_metrics.provider_calls else "FAIL", stage_started, details=result.search_metrics)
        report["stages"]["FETCH"] = _stage("PASS" if result.search_metrics.fetch_success else "FAIL", stage_started, details={"success": result.search_metrics.fetch_success, "failed": result.search_metrics.fetch_failed})
        report["stages"]["EVIDENCE"] = _stage("PASS" if result.evidence_count else "FAIL", stage_started, details={"count": result.evidence_count})
        report["stages"]["LLM_EXTRACTION"] = _stage("PASS" if result.candidate_count else "FAIL", stage_started, details=result.llm_usage)
        report["stages"]["VALIDATION"] = _stage("PASS" if result.validated_count else "FAIL", stage_started, details={"validated": result.validated_count})
        report["stages"]["KNOWLEDGE_GATE"] = _stage("PASS", stage_started, details={"gate_profile": gate_config.name, "accepted": result.accepted_count, "review_required": result.review_required_count, "rejected": result.rejected_count})
        report["stages"]["POSTGRES_PERSISTENCE"] = _stage("PASS" if store.persisted else "NOT_REACHED", stage_started, details={"persisted": len(store.persisted)})
        report["stages"]["KNOWLEDGE_VERSION"] = _stage("PASS" if store.persisted else "NOT_REACHED", stage_started, details=[item.version for item in store.persisted])
        report["stages"]["OUTBOX"] = _stage("PASS" if store.persisted else "NOT_REACHED", stage_started, details=[item.outbox_event_id for item in store.persisted])
        report["search_urls"] = [hit.url for item in provider.responses for hit in item["response"].results]
        report["fetched_documents"] = [item for item in fetcher.documents]
        report["evidence"] = [evidence for item in extractor.calls for evidence in item["evidence"]]
        report["claims"] = [claim for item in extractor.calls for claim in item["claims"]]
        report["accepted"] = result.accepted_knowledge
        report["review_required"] = result.review_required_knowledge
        report["errors"] = list(result.errors)
        report["extraction_errors"] = extractor.errors
        report["llm_usage"] = result.llm_usage
        report["result"] = result
        if store.persisted:
            current_stage = "TRANSACTION_COMMIT"
            await session.commit()
        else:
            await session.rollback()
    except Exception as exc:
        report["errors"].append(f"{type(exc).__name__}: {exc}")
        report["fatal_error"] = {
            "type": type(exc).__name__,
            "message": str(exc),
            "stage": current_stage,
            "traceback": traceback.format_exc(),
        }
        stage_names = (
            "TASK_UNDERSTANDING",
            "SEARCH_PLANNING",
            "IQS_SEARCH",
            "FETCH",
            "EVIDENCE",
            "LLM_EXTRACTION",
            "VALIDATION",
            "KNOWLEDGE_GATE",
            "POSTGRES_PERSISTENCE",
            "KNOWLEDGE_VERSION",
            "OUTBOX",
        )
        report["stages"].setdefault(
            "TASK_UNDERSTANDING",
            _stage("FAIL", started, error=f"{type(exc).__name__}: {exc}"),
        )
        for name in stage_names[1:]:
            report["stages"].setdefault(name, {"status": "NOT_REACHED", "latency_ms": 0})
    finally:
        if session is not None:
            await session.close()
        if engine is not None:
            await engine.dispose()
        if runtime is not None:
            await runtime.close()
        if embedding_provider is not None:
            await embedding_provider.close()
        if search_client is not None:
            await search_client.aclose()
    report["total_latency_ms"] = round((perf_counter() - started) * 1000)
    return report


def write_reports(report: dict[str, Any]) -> None:
    markdown = ["# Real WebSearch -> Dynamic Knowledge E2E", "", f"任务：{report['task']}", "", "## 阶段结果", ""]
    for name, stage in report["stages"].items():
        markdown.append(f"- {name}: **{stage['status']}** ({stage['latency_ms']} ms)")
        if stage.get("error"):
            markdown.append(f"  - 错误：{stage['error']}")
    markdown.extend(["", "## 真实 Search URLs", ""] + [f"- {url}" for url in report["search_urls"]])
    markdown.extend(["", "## Fetched Documents", ""] + [f"- {item['document'].title}: {item['document'].url}" for item in report["fetched_documents"]])
    markdown.extend(["", "## Evidence", ""] + [f"- {_value(item, 'evidence_id')}: {_value(item, 'text')} ({_value(item, 'source_url')})" for item in report["evidence"]])
    markdown.extend(["", "## Claims", ""] + [f"- {_value(item, 'subject')} --{_value(item, 'predicate')}--> {_value(item, 'object')}; evidence={_value(item, 'evidence_ids')}" for item in report["claims"]])
    markdown.extend(["", "## Accepted / Review Required / Rejected", "", f"- Accepted: {len(report['accepted'])}", f"- Review Required: {len(report['review_required'])}", f"- Rejected: {len(report['rejected'])}", "", "## LLM Usage / Latency", "", f"- {json.dumps(_jsonable(report.get('llm_usage')), ensure_ascii=False)}", f"- total_latency_ms: {report['total_latency_ms']}", "", "## Errors", ""] + [f"- {error}" for error in report["errors"]])
    fatal_error = report.get("fatal_error")
    if fatal_error:
        markdown.extend([
            "",
            "## Fatal Error Details",
            "",
            f"- stage: {fatal_error.get('stage', 'unknown')}",
            f"- type: {fatal_error.get('type', 'unknown')}",
            f"- message: {fatal_error.get('message', '')}",
            "",
            "```text",
            fatal_error.get("traceback", ""),
            "```",
        ])
    (ROOT / "real_websearch_dynamic_knowledge_e2e.md").write_text("\n".join(markdown) + "\n", encoding="utf-8")
    (ROOT / "real_websearch_dynamic_knowledge_e2e.json").write_text(json.dumps(_jsonable(report), ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
    print(f"真实动态知识抽取完成：{report.get('fatal_error', {}).get('message', '请查看阶段报告')}", flush=True)
    for stage_name, stage in report.get("stages", {}).items():
        print(f"  {stage_name}: {stage.get('status')}", flush=True)


if __name__ == "__main__":
    _report = asyncio.run(run())
    write_reports(_report)
    sys.exit(1 if _report.get("fatal_error") else 0)
