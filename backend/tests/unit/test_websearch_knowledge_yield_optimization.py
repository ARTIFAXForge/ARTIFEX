from artifex.rag.contracts import ClaimCandidate, SearchHit
from artifex.rag.candidate_pool import CandidatePool
from artifex.rag.discovery import (
    DiscoveryContext,
    DiscoveryPlanner,
    DiscoveryTaskType,
    KnowledgeDiscoveryTask,
    KnowledgeType,
    SearchLimits,
    _claim_allowed,
)
from artifex.rag.production import DynamicKnowledgeClaim
from artifex.rag.websearch.relevance import FetchabilityStats, rank_search_hits, score_search_hit
from artifex.rag.contracts import RelationType
from artifex.rag.contracts import ChangeType
from artifex.rag.evidence import source_type_for
from artifex.rag.websearch.fetching import clean_content

from test_knowledge_discovery import DiscoveryRuntime


def _task(**changes) -> KnowledgeDiscoveryTask:
    values = {
        "task_id": "optimization-test",
        "task_type": DiscoveryTaskType.OCCUPATION_SKILL_DISCOVERY,
        "original_request": "discover skills",
        "target": "AI Agent Engineer",
        "objective": "new technical skills",
        "knowledge_types": (KnowledgeType.SKILL, KnowledgeType.TECHNOLOGY),
        "search_limits": SearchLimits(max_search_rounds=2, max_queries_per_round=3),
    }
    values.update(changes)
    return KnowledgeDiscoveryTask(**values)


def test_query_families_and_candidate_verification_metadata():
    task = _task()
    runtime = DiscoveryRuntime()
    requests, _ = __import__("asyncio").run(
        DiscoveryPlanner(runtime).plan(DiscoveryContext("optimization-test", task, 1, "llm"))
    )
    assert {item.metadata["query_family"] for item in requests} == {"job_requirements"}
    assert all(item.metadata["purpose"] == "candidate_discovery" for item in requests)

    requests, _ = __import__("asyncio").run(
        DiscoveryPlanner(runtime).plan(
            DiscoveryContext("optimization-test", task, 2, "llm", ("MCP",))
        )
    )
    assert requests[0].metadata["purpose"] == "candidate_verification"
    assert requests[0].metadata["candidate_name"] == "MCP"
    assert requests[0].metadata["candidate_id"]
    assert "mcp" in requests[0].query.casefold()
    assert "ai agent engineer" in requests[0].query.casefold()


def test_occupation_subject_is_canonicalized_and_first_seen_is_temporal_safe():
    from artifex.rag.discovery import _apply_temporal_semantics, _canonicalize_claim_candidates

    claim = ClaimCandidate("c", "AI Agent Developer", "REQUIRES", "MCP", (), 0.9)
    canonical = _canonicalize_claim_candidates((claim,), _task())[0]
    assert canonical.subject == "AI Agent Engineer"
    candidate = __import__("artifex.rag.dynamicknowledge.pipeline", fromlist=["resolve_claims"]).resolve_claims((canonical,))[0]
    safe = _apply_temporal_semantics(candidate, _task(task_type=DiscoveryTaskType.OCCUPATION_CHANGE_DETECTION, time_range="90d"))
    assert safe.observation_window == "90d"
    assert safe.change_type is ChangeType.FIRST_SEEN
    assert safe.metadata["baseline_required_for_added"] is True


def test_recruitment_and_dynamic_jd_content_are_classified_and_extracted():
    assert source_type_for("https://m.ncss.cn/student/jobs/abc/detail.html")[0].value == "recruitment"
    raw = '<script>window.__DATA__={"jobDescription":"<p>Responsibilities: build AI Agent system with Python and RAG skills</p>","description":"Requirements: design workflow and tool calling for production agents</p>"}</script><nav>navigation</nav>'
    content = clean_content(raw, url="https://jobs.bytedance.com/campus/position/1/detail")
    assert "Responsibilities" in content
    assert "Requirements" in content
    assert "navigation" not in content


def test_relevance_lowers_unrelated_role_and_fetch_failures():
    relevant = SearchHit("1", "AI Agent Engineer skills", "AI Agent Engineer requires MCP", "https://jobs.example/a", "https://jobs.example/a", rank=1)
    unrelated = SearchHit("2", "Physical Design Engineer", "Physical Design and hardware verification", "https://media.example/b", "https://media.example/b", rank=1)
    assert score_search_hit(relevant, target_role="AI Agent Engineer", objective="new technical skills")["final_relevance_score"] > score_search_hit(unrelated, target_role="AI Agent Engineer", objective="new technical skills")["final_relevance_score"]
    lowered = score_search_hit(
        relevant,
        target_role="AI Agent Engineer",
        objective="new technical skills",
        fetch_stats={"jobs.example": FetchabilityStats(failure_count=3, failure_types=("HTTP_451",))},
    )
    assert lowered["fetchability_score"] == 0
    assert rank_search_hits((unrelated, relevant), target_role="AI Agent Engineer", objective="skills")[0].id == "1"


def test_candidate_pool_merges_aliases_and_claim_evidence():
    pool = CandidatePool()
    pool.add(
        (
            ClaimCandidate("a", "AI Agent Engineer", "REQUIRES", "Model Context Protocol", ("e1",), 0.8),
            ClaimCandidate("b", "ai-agent-engineer", "REQUIRES", "MCP", ("e2",), 0.9),
        )
    )
    candidates = pool.candidates()
    assert len(candidates) == 1
    assert candidates[0].object == "model context protocol"
    assert set(candidates[0].evidence_ids) == {"e1", "e2"}


def test_task_constrained_extraction_rejects_unrelated_company_claim():
    task = _task()
    unrelated = DynamicKnowledgeClaim(
        subject="AI Agent Engineer",
        predicate=RelationType.RELATED_TO,
        object="Acme Corp",
        object_type="COMPANY",
        evidence_text="Acme Corp is hiring",
        confidence=0.8,
    )
    allowed = DynamicKnowledgeClaim(
        subject="AI Agent Engineer",
        predicate=RelationType.REQUIRES,
        object="MCP",
        object_type="SKILL",
        evidence_text="requires MCP",
        confidence=0.9,
    )
    assert not _claim_allowed(task, unrelated)
    assert _claim_allowed(task, allowed)
