"""Readiness and idempotent bootstrap for the Phase 7 retrieval data plane.

The control plane (router/orchestrator) stays outside this module.  This
module only inspects and prepares derived retrieval data from the existing
PostgreSQL, Qdrant, and GraphRAG pipelines.
"""

from __future__ import annotations

from dataclasses import asdict, dataclass, field
from enum import StrEnum
from typing import Any, Protocol

from sqlalchemy import func, select

from artifex.models.knowledge_store import (
    EntityEvidence,
    KnowledgeDocument,
    KnowledgeSource,
    KnowledgeVersion,
)
from artifex.rag.graphrag.retriever import GraphRAGRetriever
from artifex.rag.graphrag.workspace import GraphRAGWorkspace
from artifex.rag.unified_retrieval import RetrievalRequest, SQLRetriever
from artifex.storage.postgres.database import AsyncSessionFactory
from artifex.storage.postgres.evidence_retrieval import EvidenceRetrievalRepository
from artifex.storage.qdrant import (
    COLLECTION_NAME,
    QdrantClientManager,
    validate_evidence_vector_index,
)
from artifex.llm import EmbeddingProvider


class ReadinessStatus(StrEnum):
    READY = "ready"
    EMPTY = "empty"
    PARTIAL = "partial"
    BROKEN = "broken"
    MISSING = "missing"
    NOT_READY = "not_ready"


class BootstrapCode(StrEnum):
    ALREADY_READY = "already_ready"
    EVIDENCE_SOURCE_DATA_MISSING = "evidence_source_data_missing"
    PROJECTION_MISSING = "projection_missing"
    PROJECTION_STALE = "projection_stale"
    GRAPH_SOURCE_DATA_MISSING = "graph_source_data_missing"
    WORKSPACE_MISSING = "workspace_missing"
    INDEX_MISSING = "index_missing"
    INDEX_FAILED = "index_failed"
    SEARCH_FAILED = "search_failed"
    PERMISSION_DENIED = "permission_denied"
    UNSUPPORTED_VERSION_FILTER = "unsupported_version_filter"
    OFFLINE_GRAPH_INDEX_DISABLED = "offline_graph_index_disabled"


@dataclass(frozen=True, slots=True)
class SQLReadiness:
    status: str
    published_job_count: int = 0
    error: str | None = None


@dataclass(frozen=True, slots=True)
class EvidenceReadiness:
    status: str
    postgres_evidence_count: int = 0
    valid_evidence_count: int = 0
    broken_provenance: int = 0
    inactive_evidence: int = 0
    wrong_version: int = 0
    inactive_document: int = 0
    inactive_source: int = 0
    sparse_ready: bool = False
    sparse_match_count: int = 0
    qdrant_point_count: int = 0
    qdrant_expected_count: int = 0
    missing: tuple[str, ...] = ()
    orphan: tuple[str, ...] = ()
    stale: tuple[str, ...] = ()
    dense_ready: bool = False
    dense_match_count: int = 0
    hybrid_ready: bool = False
    errors: tuple[str, ...] = ()


@dataclass(frozen=True, slots=True)
class GraphReadiness:
    status: str
    workspace_exists: bool = False
    input_ready: bool = False
    index_ready: bool = False
    search_ready: bool = False
    document_count: int = 0
    missing_artifacts: tuple[str, ...] = ()
    errors: tuple[str, ...] = ()
    version_filter_supported: bool = False


@dataclass(frozen=True, slots=True)
class WorkspaceRetrievalReadiness:
    workspace_id: str
    sql: SQLReadiness
    evidence: EvidenceReadiness
    graph: GraphReadiness
    overall: str
    version_id: str | None = None

    def to_dict(self) -> dict[str, Any]:
        return asdict(self)


class EvidenceProjector(Protocol):
    async def project_workspace(
        self,
        *,
        workspace_id: str,
        version_id: str | None = None,
        recreate: bool = False,
        dry_run: bool = False,
    ) -> Any: ...


class GraphIndexer(Protocol):
    async def build(self, workspace_id: str) -> Any: ...


@dataclass(frozen=True, slots=True)
class BootstrapAction:
    code: str
    status: str
    detail: dict[str, Any] = field(default_factory=dict)


@dataclass(frozen=True, slots=True)
class WorkspaceRetrievalBootstrapResult:
    workspace_id: str
    before: WorkspaceRetrievalReadiness
    after: WorkspaceRetrievalReadiness
    actions: tuple[BootstrapAction, ...]
    errors: tuple[str, ...] = ()

    def to_dict(self) -> dict[str, Any]:
        return asdict(self)


class WorkspaceRetrievalReadinessService:
    """Inspect authoritative data and derived projections without mutation."""

    def __init__(
        self,
        session_factory: AsyncSessionFactory,
        *,
        qdrant_manager: QdrantClientManager,
        embedding_provider: EmbeddingProvider,
        embedding_model: str,
        embedding_dimension: int,
        graph_workspace_factory,
        graph_retriever: GraphRAGRetriever | None = None,
        evidence_collection_name: str = COLLECTION_NAME,
    ) -> None:
        self._session_factory = session_factory
        self._qdrant = qdrant_manager
        self._embedding_provider = embedding_provider
        self._embedding_model = embedding_model
        self._embedding_dimension = embedding_dimension
        self._evidence_collection_name = evidence_collection_name
        self._graph_workspace_factory = graph_workspace_factory
        self._graph_retriever = graph_retriever

    async def check(
        self, *, workspace_id: str, version_id: str | None = None
    ) -> WorkspaceRetrievalReadiness:
        sql = await self._check_sql(workspace_id=workspace_id, version_id=version_id)
        evidence = await self._check_evidence(
            workspace_id=workspace_id, version_id=version_id
        )
        graph = await self._check_graph(
            workspace_id=workspace_id,
            version_id=version_id,
        )
        components = (
            sql.status == ReadinessStatus.READY.value,
            evidence.status == ReadinessStatus.READY.value,
            graph.status == ReadinessStatus.READY.value,
        )
        overall = (
            ReadinessStatus.READY.value
            if all(components)
            else ReadinessStatus.PARTIAL.value
            if any(components)
            else ReadinessStatus.NOT_READY.value
        )
        return WorkspaceRetrievalReadiness(
            workspace_id, sql, evidence, graph, overall, version_id
        )

    async def _check_sql(
        self, *, workspace_id: str, version_id: str | None
    ) -> SQLReadiness:
        try:
            async with self._session_factory() as session:
                result = await SQLRetriever(session).retrieve(
                    RetrievalRequest("count jobs", workspace_id, 1, version_id)
                )
                return SQLReadiness(
                    ReadinessStatus.READY.value, int(result[0].metadata.get("count", 0))
                )
        except Exception as error:
            return SQLReadiness(
                ReadinessStatus.BROKEN.value, error=f"{type(error).__name__}: {error}"
            )

    async def _check_evidence(
        self, *, workspace_id: str, version_id: str | None
    ) -> EvidenceReadiness:
        errors: list[str] = []
        try:
            async with self._session_factory() as session:
                total = int(
                    await session.scalar(
                        select(func.count(EntityEvidence.evidence_id)).where(
                            EntityEvidence.workspace_id == workspace_id
                        )
                    )
                    or 0
                )
                valid_statement = (
                    select(func.count(EntityEvidence.evidence_id))
                    .join(
                        KnowledgeVersion,
                        KnowledgeVersion.version_id == EntityEvidence.version_id,
                    )
                    .join(
                        KnowledgeDocument,
                        KnowledgeDocument.document_id == KnowledgeVersion.document_id,
                    )
                    .join(
                        KnowledgeSource,
                        KnowledgeSource.source_id == KnowledgeDocument.source_id,
                    )
                    .where(
                        EntityEvidence.workspace_id == workspace_id,
                        KnowledgeVersion.workspace_id == workspace_id,
                        KnowledgeDocument.workspace_id == workspace_id,
                        KnowledgeSource.workspace_id == workspace_id,
                        KnowledgeVersion.status == "active",
                        KnowledgeDocument.status == "active",
                        KnowledgeSource.status == "active",
                    )
                )
                if version_id is not None:
                    valid_statement = valid_statement.where(
                        EntityEvidence.version_id == version_id
                    )
                valid = int(await session.scalar(valid_statement) or 0)
                repository = EvidenceRetrievalRepository(session)
                from artifex.storage.qdrant.evidence import (
                    SparseBm25EvidenceRetriever,
                )

                sparse_retriever = SparseBm25EvidenceRetriever(
                    repository,
                    self._qdrant,
                    collection_name=self._evidence_collection_name,
                )
                sparse_matches = 0
                sparse_ready = False
                for query in ("RAG", "Python", "检索"):
                    try:
                        sparse_matches += len(
                            await sparse_retriever.search(
                                workspace_id=workspace_id,
                                query=query,
                                top_k=5,
                                version_id=version_id,
                            )
                        )
                        sparse_ready = True
                    except Exception as error:
                        errors.append(f"sparse: {type(error).__name__}: {error}")
                broken = max(total - valid, 0)
        except Exception as error:
            return EvidenceReadiness(
                ReadinessStatus.BROKEN.value,
                errors=(f"postgres: {type(error).__name__}: {error}",),
            )

        missing: tuple[str, ...] = ()
        orphan: tuple[str, ...] = ()
        stale: tuple[str, ...] = ()
        point_count = expected_count = dense_matches = 0
        dense_ready = False
        try:
            consistency = await validate_evidence_vector_index(
                self._session_factory,
                self._qdrant,
                workspace_id=workspace_id,
                model=self._embedding_model,
                version_id=version_id,
                collection_name=self._evidence_collection_name,
            )
            expected_count = consistency.eligible_evidence
            point_count = consistency.qdrant_points
            missing, orphan, stale = (
                consistency.missing,
                consistency.orphan,
                consistency.stale,
            )
            dense_ready = (
                expected_count > 0 and not missing and not orphan and not stale
            )
        except Exception as error:
            errors.append(f"qdrant: {type(error).__name__}: {error}")

        if valid > 0 and dense_ready:
            try:
                async with self._session_factory() as session:
                    repository = EvidenceRetrievalRepository(session)
                    from artifex.storage.qdrant.evidence import DenseEvidenceRetriever

                    dense = DenseEvidenceRetriever(
                        repository,
                        self._qdrant,
                        self._embedding_provider,
                        model=self._embedding_model,
                        dimension=self._embedding_dimension,
                        collection_name=self._evidence_collection_name,
                    )
                    dense_matches = len(
                        await dense.search(
                            workspace_id=workspace_id,
                            query="RAG",
                            top_k=5,
                            version_id=version_id,
                        )
                    )
                    dense_ready = True
            except Exception as error:
                dense_ready = False
                errors.append(f"dense: {type(error).__name__}: {error}")
                diagnostics = getattr(
                    self._embedding_provider,
                    "circuit_diagnostics",
                    None,
                )
                if callable(diagnostics):
                    circuit = diagnostics()
                    errors.append(
                        "embedding_circuit: "
                        f"state={circuit.get('state')}, "
                        "consecutive_failures="
                        f"{circuit.get('consecutive_failures')}, "
                        "retry_after_seconds="
                        f"{circuit.get('retry_after_seconds')}"
                    )

        hybrid_ready = valid > 0 and sparse_ready and dense_ready
        status = _evidence_status(
            total=total,
            valid=valid,
            sparse_ready=sparse_ready,
            hybrid_ready=hybrid_ready,
        )
        return EvidenceReadiness(
            status,
            total,
            valid,
            broken,
            errors=tuple(errors),
            sparse_ready=sparse_ready,
            sparse_match_count=sparse_matches,
            qdrant_point_count=point_count,
            qdrant_expected_count=expected_count,
            missing=missing,
            orphan=orphan,
            stale=stale,
            dense_ready=dense_ready,
            dense_match_count=dense_matches,
            hybrid_ready=hybrid_ready,
        )

    async def _check_graph(
        self,
        *,
        workspace_id: str,
        version_id: str | None = None,
    ) -> GraphReadiness:
        try:
            workspace: GraphRAGWorkspace = self._graph_workspace_factory(workspace_id)
            exists = workspace.root.is_dir()
            input_ready = (
                workspace.documents_path.is_file()
                and workspace.documents_path.stat().st_size > 0
            )
            required = (
                workspace.output_dir / "entities.parquet",
                workspace.output_dir / "relationships.parquet",
                workspace.output_dir / "text_units.parquet",
            )
            missing = tuple(
                path.name
                for path in required
                if not path.is_file() or path.stat().st_size == 0
            )
            index_ready = exists and not missing
            document_count = (
                sum(
                    1
                    for line in workspace.documents_path.read_text(
                        encoding="utf-8"
                    ).splitlines()
                    if line.strip()
                )
                if input_ready
                else 0
            )
            search_ready = False
            errors: list[str] = []
            if self._graph_retriever is not None:
                try:
                    result = await self._graph_retriever.local_search(
                        workspace_id,
                        "RAG",
                        version_id=version_id,
                    )
                    context = result.context
                    search_ready = bool(context is not None and not context.is_empty)
                    if not search_ready:
                        errors.append("ARTIFEX graph retrieval returned empty")
                except Exception as error:
                    errors.append(f"search: {type(error).__name__}: {error}")
            status = (
                ReadinessStatus.READY.value
                if search_ready
                else ReadinessStatus.PARTIAL.value
                if exists or input_ready or index_ready
                else ReadinessStatus.MISSING.value
            )
            return GraphReadiness(
                status,
                exists,
                input_ready,
                index_ready,
                search_ready,
                document_count,
                missing,
                tuple(errors),
                version_filter_supported=self._graph_retriever is not None,
            )
        except Exception as error:
            return GraphReadiness(
                ReadinessStatus.BROKEN.value,
                errors=(f"{type(error).__name__}: {error}",),
            )


def _evidence_status(
    *,
    total: int,
    valid: int,
    sparse_ready: bool,
    hybrid_ready: bool,
) -> str:
    if valid == 0:
        return (
            ReadinessStatus.EMPTY.value if total == 0 else ReadinessStatus.BROKEN.value
        )
    if not sparse_ready:
        return ReadinessStatus.BROKEN.value
    if not hybrid_ready:
        return ReadinessStatus.PARTIAL.value
    return ReadinessStatus.READY.value


class WorkspaceRetrievalBootstrapService:
    """Idempotently prepare retrieval indexes without implicit LLM work."""

    def __init__(
        self,
        readiness: WorkspaceRetrievalReadinessService,
        *,
        evidence_projector: EvidenceProjector,
        graph_source_provider=None,
        graph_indexer: GraphIndexer | None = None,
        enable_offline_graph_index: bool = False,
    ) -> None:
        self._readiness = readiness
        self._evidence_projector = evidence_projector
        self._graph_indexer = graph_indexer
        self._graph_source_provider = graph_source_provider
        self._enable_offline_graph_index = enable_offline_graph_index

    async def bootstrap(
        self, *, workspace_id: str, version_id: str | None = None
    ) -> WorkspaceRetrievalBootstrapResult:
        before = await self._readiness.check(
            workspace_id=workspace_id, version_id=version_id
        )
        actions: list[BootstrapAction] = []
        errors: list[str] = []
        if before.overall == ReadinessStatus.READY.value and (
            not self._enable_offline_graph_index or before.graph.index_ready
        ):
            actions.append(
                BootstrapAction(BootstrapCode.ALREADY_READY.value, "skipped")
            )
            return WorkspaceRetrievalBootstrapResult(
                workspace_id, before, before, tuple(actions)
            )

        if before.evidence.valid_evidence_count == 0:
            actions.append(
                BootstrapAction(
                    BootstrapCode.EVIDENCE_SOURCE_DATA_MISSING.value,
                    "skipped",
                    {"count": before.evidence.postgres_evidence_count},
                )
            )
        elif (
            before.evidence.missing
            or before.evidence.orphan
            or before.evidence.stale
            or before.evidence.qdrant_expected_count == 0
        ):
            code = (
                BootstrapCode.PROJECTION_STALE.value
                if before.evidence.stale
                else BootstrapCode.PROJECTION_MISSING.value
            )
            try:
                result = await self._evidence_projector.project_workspace(
                    workspace_id=workspace_id, version_id=version_id
                )
                actions.append(BootstrapAction(code, "executed", _jsonable(result)))
            except PermissionError as error:
                actions.append(
                    BootstrapAction(
                        BootstrapCode.PERMISSION_DENIED.value,
                        "failed",
                        {"error": str(error)},
                    )
                )
                errors.append(str(error))
            except Exception as error:
                actions.append(
                    BootstrapAction(
                        "projection_failed",
                        "failed",
                        {"error": f"{type(error).__name__}: {error}"},
                    )
                )
                errors.append(str(error))
        else:
            actions.append(BootstrapAction("evidence_projection_ready", "skipped"))

        if not self._enable_offline_graph_index:
            actions.append(
                BootstrapAction(
                    BootstrapCode.OFFLINE_GRAPH_INDEX_DISABLED.value,
                    "skipped",
                    {
                        "reason": "requires explicit opt-in because the adapter may call an LLM"
                    },
                )
            )
        elif self._graph_indexer is None:
            actions.append(
                BootstrapAction(
                    BootstrapCode.OFFLINE_GRAPH_INDEX_DISABLED.value,
                    "failed",
                    {
                        "reason": "offline graph index requested without an explicit indexer"
                    },
                )
            )
            errors.append("offline graph index requested without an explicit indexer")
        elif self._graph_source_provider is None:
            actions.append(
                BootstrapAction(
                    BootstrapCode.GRAPH_SOURCE_DATA_MISSING.value,
                    "failed",
                    {
                        "reason": "offline graph index requested without a source provider"
                    },
                )
            )
            errors.append("offline graph index requested without a source provider")
        else:
            try:
                documents = await self._graph_source_provider.list_documents(
                    workspace_id
                )
            except Exception as error:
                documents = []
                errors.append(f"graph source: {type(error).__name__}: {error}")
            if not documents:
                actions.append(
                    BootstrapAction(
                        BootstrapCode.GRAPH_SOURCE_DATA_MISSING.value,
                        "skipped",
                    )
                )
            elif before.graph.index_ready:
                actions.append(BootstrapAction("offline_graph_index_ready", "skipped"))
            else:
                try:
                    result = await self._graph_indexer.build(workspace_id)
                    actions.append(
                        BootstrapAction("graph_index", "executed", _jsonable(result))
                    )
                except PermissionError as error:
                    actions.append(
                        BootstrapAction(
                            BootstrapCode.PERMISSION_DENIED.value,
                            "failed",
                            {"error": str(error)},
                        )
                    )
                    errors.append(str(error))
                except Exception as error:
                    actions.append(
                        BootstrapAction(
                            BootstrapCode.INDEX_FAILED.value,
                            "failed",
                            {"error": f"{type(error).__name__}: {error}"},
                        )
                    )
                    errors.append(str(error))

        after = await self._readiness.check(
            workspace_id=workspace_id, version_id=version_id
        )
        return WorkspaceRetrievalBootstrapResult(
            workspace_id, before, after, tuple(actions), tuple(errors)
        )


def _jsonable(value: Any) -> dict[str, Any]:
    if hasattr(value, "__dataclass_fields__"):
        return asdict(value)
    return {"result": str(value)}


__all__ = [
    "BootstrapAction",
    "BootstrapCode",
    "EvidenceReadiness",
    "GraphReadiness",
    "ReadinessStatus",
    "SQLReadiness",
    "WorkspaceRetrievalBootstrapResult",
    "WorkspaceRetrievalBootstrapService",
    "WorkspaceRetrievalReadiness",
    "WorkspaceRetrievalReadinessService",
]
