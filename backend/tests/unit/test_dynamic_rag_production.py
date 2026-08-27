import asyncio
from types import SimpleNamespace

from artifex.llm.runtime import LLMUsage
from artifex.rag.contracts import (
    EvidenceSpan,
    FetchedDocument,
    KnowledgeCandidate,
    KnowledgeStatus,
    RelationType,
    SourceType,
)
from artifex.rag.production import (
    DynamicKnowledgeClaim,
    DynamicKnowledgeExtraction,
    DynamicKnowledgeLLMExtractor,
    PostgresVersionedKnowledgeStore,
)


def _document(name: str = "https://company.example/jd") -> FetchedDocument:
    content = "AI Agent Engineer requires Model Context Protocol."
    return FetchedDocument(
        "doc_1",
        name,
        name,
        "AI Agent Engineer",
        content,
        content,
        None,
        __import__("datetime").datetime.now(__import__("datetime").UTC),
        "text/plain",
        "en",
        200,
        "a" * 64,
        {"source_type": "company"},
    )


def _evidence(count: int = 3) -> tuple[EvidenceSpan, ...]:
    return tuple(
        EvidenceSpan(
            f"ev_{index}",
            f"doc_{index}",
            f"https://company-{index}.example/jd",
            "AI Agent Engineer requires Model Context Protocol.",
            0,
            53,
            None,
            None,
            __import__("datetime").datetime.now(__import__("datetime").UTC),
            SourceType.COMPANY,
            0.8,
            f"{index:064x}",
            {"source_cluster": f"src_{index}"},
        )
        for index in range(count)
    )


class FakeRuntime:
    model_name = "fixture-model"
    provider = "fixture"
    endpoint_hostname = "fixture.local"
    output_strategy = "prompted_json"

    async def run(self, **kwargs):
        assert kwargs["output_type"] is DynamicKnowledgeExtraction
        evidence_text = "AI Agent Engineer requires Model Context Protocol."
        return SimpleNamespace(
            output=DynamicKnowledgeExtraction(
                claims=[
                    DynamicKnowledgeClaim(
                        subject="AI Agent Engineer",
                        predicate=RelationType.REQUIRES,
                        object="MCP",
                        evidence_text=evidence_text,
                        confidence=0.9,
                    )
                ],
                extraction_confidence=0.9,
            ),
            model_name=self.model_name,
            usage=LLMUsage(requests=1, input_tokens=20, output_tokens=10),
        )


def test_llm_extractor_uses_structured_runtime_and_binds_evidence():
    evidence = _evidence(1)
    result = asyncio.run(
        DynamicKnowledgeLLMExtractor(FakeRuntime()).extract(_document(), evidence)
    )
    claims = result.to_claim_candidates(evidence)
    assert result.requests == 1
    assert claims[0].evidence_ids == ("ev_0",)
    assert claims[0].object == "MCP"


def test_llm_claim_without_matching_evidence_is_rejected():
    class BadRuntime(FakeRuntime):
        async def run(self, **kwargs):
            result = await super().run(**kwargs)
            result.output.claims[0].evidence_text = "not in source"
            return result

    try:
        asyncio.run(
            DynamicKnowledgeLLMExtractor(BadRuntime()).extract(
                _document(), _evidence(1)
            )
        )
    except Exception as exc:
        assert "Evidence" in str(exc)
    else:
        raise AssertionError("未绑定 Evidence 的 claim 不应通过")


class MemoryRepository:
    def __init__(self):
        self.documents = {}
        self.sources = {}
        self.versions = {}
        self.entities = {}
        self.relations = []
        self.evidence = []

    async def get_document_by_url(
        self, *, workspace_id, canonical_url, for_update=False
    ):
        return self.documents.get(canonical_url)

    async def get_source(self, *, workspace_id, source_id):
        return self.sources.get(source_id)

    async def get_current_version(self, *, workspace_id, document_id, for_update=False):
        rows = [v for v in self.versions.get(document_id, []) if v.status == "active"]
        return rows[-1] if rows else None

    async def get_entity(
        self, *, workspace_id, canonical_name, entity_type, for_update=False
    ):
        return self.entities.get((canonical_name, entity_type))

    async def get_current_relation(self, **kwargs):
        rows = [
            r
            for r in self.relations
            if r.valid_to is None
            and r.source_entity_id == kwargs["source_entity_id"]
            and r.target_entity_id == kwargs["target_entity_id"]
            and r.relation_type == kwargs["relation_type"]
        ]
        return rows[-1] if rows else None

    def add_document(self, value):
        self.documents[value.canonical_url] = value

    def add_source(self, value):
        self.sources[value.source_id] = value

    def add_version(self, value):
        self.versions.setdefault(value.document_id, []).append(value)

    def add_entity(self, value):
        self.entities[(value.canonical_name, value.entity_type)] = value

    def add_relation(self, value):
        self.relations.append(value)

    def add_evidence(self, value):
        self.evidence.append(value)

    async def flush(self):
        return None


class MemoryOutbox:
    def __init__(self):
        self.events = []

    async def enqueue_knowledge_projection_required(self, **kwargs):
        self.events.append(("graph", kwargs))

    async def enqueue_evidence_projection_required(self, **kwargs):
        self.events.append(("evidence", kwargs))

    async def flush(self):
        return None


def _accepted() -> KnowledgeCandidate:
    return KnowledgeCandidate(
        "candidate",
        "ai agent engineer",
        "REQUIRES",
        "model context protocol",
        tuple(f"ev_{i}" for i in range(3)),
        status=KnowledgeStatus.ACCEPTED,
        evidence_count=3,
        source_score=0.8,
        evidence_quality_score=1,
        recency_score=1,
        final_confidence=0.86,
    )


def test_postgres_adapter_reuses_entities_and_closes_previous_version():
    repository = MemoryRepository()
    outbox = MemoryOutbox()
    store = PostgresVersionedKnowledgeStore(repository, outbox)
    first = asyncio.run(
        store.persist(workspace_id="ws", candidate=_accepted(), evidence=_evidence())
    )
    second = asyncio.run(
        store.persist(workspace_id="ws", candidate=_accepted(), evidence=_evidence())
    )
    assert first.entities[0].entity_id == second.entities[0].entity_id
    assert first.entities[1].entity_id == second.entities[1].entity_id
    assert first.version.version_no == 1
    assert second.version.version_no == 2
    assert first.version.valid_to is not None
    assert first.relation.valid_to is not None
    assert len(repository.entities) == 2
    source_id = next(iter(repository.sources))
    assert source_id.startswith("src_rag_")
    assert repository.sources[source_id].status == "active"
    assert repository.documents[next(iter(repository.documents))].source_id == source_id
    assert len([r for r in repository.relations if r.valid_to is None]) == 1
    assert len(repository.evidence) == 6
    assert len(outbox.events) == 4
    assert [kind for kind, _ in outbox.events] == [
        "graph",
        "evidence",
        "graph",
        "evidence",
    ]


def test_unaccepted_candidate_is_not_persisted_or_published():
    candidate = _accepted()
    candidate = candidate.__class__(
        **{
            field.name: (
                KnowledgeStatus.REVIEW_REQUIRED
                if field.name == "status"
                else getattr(candidate, field.name)
            )
            for field in __import__("dataclasses").fields(candidate)
        }
    )
    repository, outbox = MemoryRepository(), MemoryOutbox()
    try:
        asyncio.run(
            PostgresVersionedKnowledgeStore(repository, outbox).persist(
                workspace_id="ws", candidate=candidate, evidence=_evidence()
            )
        )
    except Exception as exc:
        assert "ACCEPTED" in str(exc)
    else:
        raise AssertionError("未接受候选不应写入")
    assert not repository.documents
    assert not outbox.events
