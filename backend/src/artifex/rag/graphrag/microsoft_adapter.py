"""Microsoft GraphRAG 3.1.1 adapter.

The adapter owns all vendor API/CLI knowledge. It never reads ARTIFEX models
and never silently falls back to local JSONL retrieval.
"""

from __future__ import annotations

import asyncio
from dataclasses import dataclass
import json
import logging
import os
from pathlib import Path
import shutil
import subprocess
import sys
from time import perf_counter
from contextlib import suppress

from artifex.rag.graphrag.exceptions import (
    GraphRAGArtifactValidationError,
    GraphRAGConfigurationError,
    GraphRAGIndexError,
    GraphRAGQueryError,
)
from artifex.rag.graphrag.workspace import GraphRAGWorkspace
from artifex.core.settings import Settings

logger = logging.getLogger(__name__)
GRAPH_RAG_VERSION = "3.1.1"
_CORE_TABLES = ("entities", "relationships", "text_units", "communities", "community_reports")


@dataclass(frozen=True, slots=True)
class GraphRAGArtifacts:
    output_dir: Path
    tables: dict[str, Path]


@dataclass(frozen=True, slots=True)
class MicrosoftGraphRAGQueryResult:
    answer: str
    context: object
    metadata: dict[str, object]


class MicrosoftGraphRAGAdapter:
    def __init__(
        self,
        *,
        timeout_seconds: float = 3600,
        executable: str | None = None,
        show_progress: bool = True,
        progress_interval_seconds: float = 1.0,
        settings: Settings | None = None,
    ) -> None:
        self._timeout = timeout_seconds
        self._executable = executable or shutil.which("graphrag")
        if not self._executable:
            sibling = Path(sys.executable).with_name("graphrag.exe")
            if sibling.is_file():
                self._executable = str(sibling)
        self._show_progress = show_progress
        self._progress_interval = progress_interval_seconds
        self._settings = settings

    async def build(self, *, workspace: GraphRAGWorkspace) -> GraphRAGArtifacts:
        if not self._executable:
            raise GraphRAGConfigurationError("graphrag CLI 3.1.1 未找到；请在当前 uv 环境安装项目依赖")
        self._prepare_vendor_input(workspace)
        self._prepare_vendor_environment()
        started = perf_counter()
        logger.info("microsoft_graphrag_index_started", extra={"workspace_id": workspace.root.name, "backend": GRAPH_RAG_VERSION})
        command = self._index_command(workspace)
        progress_task = None
        try:
            progress_task = asyncio.create_task(
                self._show_wait_progress("Initial Index", self._timeout)
            )
            # The ARTIFEX Windows process uses SelectorEventLoop for psycopg,
            # which does not implement asyncio subprocess transports. Run the
            # vendor CLI synchronously in a worker thread so the selector loop
            # remains usable while progress output continues.
            completed = await asyncio.to_thread(
                subprocess.run,
                command,
                capture_output=True,
                timeout=self._timeout,
                check=False,
            )
        except subprocess.TimeoutExpired as exc:
            raise GraphRAGIndexError(f"GraphRAG index timeout workspace_id={workspace.root.name} timeout_seconds={self._timeout}") from exc
        except OSError as exc:
            raise GraphRAGIndexError(f"GraphRAG index process start failed workspace_id={workspace.root.name}: {exc}") from exc
        finally:
            if progress_task is not None:
                progress_task.cancel()
                with suppress(asyncio.CancelledError):
                    await progress_task
        if completed.returncode != 0:
            excerpt = completed.stderr.decode("utf-8", errors="replace")[-2000:]
            raise GraphRAGIndexError(f"GraphRAG index failed workspace_id={workspace.root.name} exit_code={completed.returncode} stderr={excerpt}")
        artifacts = validate_index_artifacts(workspace.output_dir)
        logger.info("microsoft_graphrag_index_completed", extra={"workspace_id": workspace.root.name, "duration_ms": round((perf_counter() - started) * 1000), "backend": GRAPH_RAG_VERSION})
        return artifacts

    async def local_search(self, *, workspace: GraphRAGWorkspace, query: str, community_level: int = 2, response_type: str = "Multiple Paragraphs") -> MicrosoftGraphRAGQueryResult:
        started = perf_counter()
        logger.info("microsoft_graphrag_query_started", extra={"workspace_id": workspace.root.name, "backend": GRAPH_RAG_VERSION})
        try:
            self._prepare_vendor_environment()
            # Register ARTIFEX's provider compatibility types before loading
            # the vendor config; the direct Python query API does not run the
            # compatibility CLI entrypoint used by indexing.
            from artifex.rag.graphrag import cli_compat  # noqa: F401
            from graphrag.api import local_search
            from graphrag.config.load_config import load_config
            from graphrag.data_model.data_reader import DataReader
            from graphrag_storage import create_storage
            from graphrag_storage.tables.table_provider_factory import create_table_provider

            config = load_config(workspace.root)
            provider = create_table_provider(config.table_provider, storage=create_storage(config.output_storage))
            reader = DataReader(provider)
            tables = {name: await getattr(reader, name)() for name in ("communities", "community_reports", "text_units", "relationships", "entities")}
            search_task = asyncio.create_task(local_search(
                config=config, entities=tables["entities"], communities=tables["communities"],
                community_reports=tables["community_reports"], text_units=tables["text_units"],
                relationships=tables["relationships"], covariates=None, community_level=community_level,
                response_type=response_type, query=query,
            ))
            progress_task = asyncio.create_task(
                self._show_wait_progress("Local Search", self._timeout)
            )
            try:
                response, context = await asyncio.wait_for(search_task, timeout=self._timeout)
            finally:
                progress_task.cancel()
                with suppress(asyncio.CancelledError):
                    await progress_task
            if not isinstance(response, str):
                response = json.dumps(response, ensure_ascii=False, default=str)
            metadata = {"backend": GRAPH_RAG_VERSION, "workspace_id": workspace.root.name, "duration_ms": round((perf_counter() - started) * 1000)}
            logger.info("microsoft_graphrag_query_completed", extra=metadata)
            return MicrosoftGraphRAGQueryResult(response, context, metadata)
        except Exception as exc:
            if isinstance(exc, GraphRAGQueryError):
                raise
            raise GraphRAGQueryError(f"GraphRAG local search failed workspace_id={workspace.root.name}: {type(exc).__name__}: {exc}") from exc

    async def _show_wait_progress(self, operation: str, timeout_seconds: float) -> None:
        if not self._show_progress:
            await asyncio.Future()
        started = perf_counter()
        width = 24
        try:
            while True:
                elapsed = perf_counter() - started
                ratio = min(elapsed / timeout_seconds, 1.0) if timeout_seconds > 0 else 0.0
                filled = int(width * ratio)
                bar = "=" * filled + ">" + " " * max(width - filled - 1, 0)
                sys.stderr.write(f"\rGraphRAG {operation:<12} [{bar}] {elapsed:6.1f}s")
                sys.stderr.flush()
                await asyncio.sleep(self._progress_interval)
        except asyncio.CancelledError:
            elapsed = perf_counter() - started
            sys.stderr.write(f"\rGraphRAG {operation:<12} finished ({elapsed:.1f}s)\n")
            sys.stderr.flush()
            raise

    @staticmethod
    def _prepare_vendor_input(workspace: GraphRAGWorkspace) -> None:
        try:
            documents = [json.loads(line) for line in workspace.documents_path.read_text(encoding="utf-8").splitlines() if line.strip()]
        except (OSError, ValueError) as exc:
            raise GraphRAGConfigurationError(f"无法读取 ARTIFEX JSONL input: {workspace.documents_path}") from exc
        for old_file in workspace.vendor_input_dir.glob("*.txt"):
            old_file.unlink()
        for index, document in enumerate(documents):
            safe_id = f"{index:06d}_{document['id'].replace(':', '_')}"
            (workspace.vendor_input_dir / f"{safe_id}.txt").write_text(f"{document['title']}\n\n{document['text']}", encoding="utf-8")

    def _prepare_vendor_environment(self) -> None:
        """Bridge existing ARTIFEX config names without persisting secrets."""
        settings = self._settings
        profile_resolver = getattr(settings, "llm_profile", None) if settings else None
        profile = profile_resolver("agent_planner") if callable(profile_resolver) else None
        legacy_model = getattr(settings, "llm_model", None) if settings else None
        legacy_key = getattr(settings, "llm_api_key", None) if settings else None
        legacy_base = getattr(settings, "llm_base_url", None) if settings else None
        values = {
            "ARTIFEX_LLM_MODEL": (
                profile.model
                if profile is not None
                else os.getenv("ARTIFEX_LLM_MODEL") or legacy_model
            ),
            "ARTIFEX_LLM_API_KEY": (
                profile.api_key.get_secret_value()
                if profile is not None
                else os.getenv("ARTIFEX_LLM_API_KEY")
                or (legacy_key.get_secret_value() if legacy_key else None)
            ),
            "ARTIFEX_LLM_BASE_URL": (
                profile.base_url
                if profile is not None
                else os.getenv("ARTIFEX_LLM_BASE_URL") or legacy_base
            ),
        }
        missing = [name for name, value in values.items() if not value]
        if missing:
            raise GraphRAGConfigurationError(f"GraphRAG 缺少 ARTIFEX LLM 配置: {', '.join(missing)}")
        for name, value in values.items():
            if profile is not None:
                os.environ[name] = str(value)
            else:
                os.environ.setdefault(name, value)
        embedding_key = os.getenv("ARTIFEX_EMBEDDING_API_KEY") or (
            settings.embedding_api_key.get_secret_value() if settings and settings.embedding_api_key else values["ARTIFEX_LLM_API_KEY"]
        )
        os.environ.setdefault("ARTIFEX_EMBEDDING_MODEL", os.getenv("ARTIFEX_EMBEDDING_MODEL") or (settings.embedding_model if settings else "text-embedding-v4"))
        os.environ.setdefault("ARTIFEX_EMBEDDING_API_KEY", embedding_key)
        os.environ.setdefault("ARTIFEX_EMBEDDING_BASE_URL", os.getenv("ARTIFEX_EMBEDDING_BASE_URL") or (settings.embedding_base_url if settings else values["ARTIFEX_LLM_BASE_URL"]))
        # The workspace config uses a separate structured-output profile.  It
        # is intentionally optional in Settings, so inherit the default LLM
        # profile when the deployment does not define a dedicated one.
        dedicated_model = getattr(settings, "qwen_structured_model", None) if settings else None
        dedicated_key = getattr(settings, "qwen_structured_api_key", None) if settings else None
        dedicated_base = getattr(settings, "qwen_structured_base_url", None) if settings else None
        structured_model = (
            profile.model
            if profile is not None
            else os.getenv("QWEN_STRUCTURED_MODEL")
            or dedicated_model
            or values["ARTIFEX_LLM_MODEL"]
        )
        structured_key = (
            profile.api_key.get_secret_value()
            if profile is not None
            else os.getenv("QWEN_STRUCTURED_API_KEY")
            or (dedicated_key.get_secret_value() if dedicated_key else None)
            or values["ARTIFEX_LLM_API_KEY"]
        )
        structured_base = (
            profile.base_url
            if profile is not None
            else os.getenv("QWEN_STRUCTURED_BASE_URL")
            or dedicated_base
            or values["ARTIFEX_LLM_BASE_URL"]
        )
        if structured_base == "${ARTIFEX_LLM_BASE_URL}":
            structured_base = values["ARTIFEX_LLM_BASE_URL"]
        if profile is not None:
            os.environ["QWEN_STRUCTURED_MODEL"] = str(structured_model)
            os.environ["QWEN_STRUCTURED_API_KEY"] = str(structured_key)
            os.environ["QWEN_STRUCTURED_BASE_URL"] = str(structured_base)
        else:
            os.environ.setdefault("QWEN_STRUCTURED_MODEL", structured_model)
            os.environ.setdefault("QWEN_STRUCTURED_API_KEY", structured_key)
            os.environ.setdefault("QWEN_STRUCTURED_BASE_URL", structured_base)

    @staticmethod
    def _index_command(workspace: GraphRAGWorkspace) -> list[str]:
        """Run GraphRAG through the ARTIFEX provider-registration entrypoint.

        The stock CLI cannot register provider-specific completion types before
        it loads the workspace config. The compatibility entrypoint registers
        the Qwen JSON-object adapter and then delegates to the normal CLI.
        """
        return [
            sys.executable,
            "-m",
            "artifex.rag.graphrag.cli_compat",
            "index",
            "--root",
            str(workspace.root),
            "--method",
            "standard",
        ]


def validate_index_artifacts(output_dir: Path) -> GraphRAGArtifacts:
    tables: dict[str, Path] = {}
    for name in _CORE_TABLES:
        matches = sorted(output_dir.glob(f"{name}.*"))
        if not matches:
            raise GraphRAGArtifactValidationError(f"GraphRAG output 缺少核心 artifact table={name} output_dir={output_dir}")
        tables[name] = matches[0]
    return GraphRAGArtifacts(output_dir, tables)


__all__ = ["GRAPH_RAG_VERSION", "GraphRAGArtifacts", "MicrosoftGraphRAGAdapter", "MicrosoftGraphRAGQueryResult", "validate_index_artifacts"]
