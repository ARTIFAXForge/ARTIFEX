from artifex.rag.contracts import KnowledgeCandidate
from artifex.rag.trend import derive_added_skill_candidates, detect_skill_emergence


def _candidate(predicate="REQUIRES", object_="MCP"):
    return KnowledgeCandidate("c1", "AI Agent Engineer", predicate, object_, ("e1",))


def test_emergence_requires_historical_window():
    decision = detect_skill_emergence(current_source_count=5, baseline_source_count=None)
    assert decision.status == "TREND_REVIEW_REQUIRED"


def test_emergence_promotes_only_new_skill_with_enough_sources():
    result = derive_added_skill_candidates(
        (_candidate(), _candidate(object_="Python")),
        {"MCP": {"current": 4, "baseline": 0}, "Python": {"current": 10, "baseline": 8}},
    )
    assert result[0].predicate == "ADDED_SKILL"
    assert result[1].predicate == "REQUIRES"


def test_extractor_claim_predicate_cannot_be_added_skill():
    from artifex.rag.discovery import _claim_allowed, DiscoveryTaskType, KnowledgeDiscoveryTask, KnowledgeType
    from artifex.rag.production import DynamicKnowledgeClaim
    from artifex.rag.contracts import RelationType

    task = KnowledgeDiscoveryTask(
        task_id="t",
        task_type=DiscoveryTaskType.OCCUPATION_SKILL_DISCOVERY,
        original_request="find skills",
        target="AI Agent Engineer",
        objective="job requirements",
        knowledge_types=(KnowledgeType.SKILL,),
    )
    claim = DynamicKnowledgeClaim(
        subject="AI Agent Engineer",
        predicate=RelationType.ADDED_SKILL,
        object="MCP",
        evidence_text="MCP",
        confidence=0.9,
    )
    assert not _claim_allowed(task, claim)
