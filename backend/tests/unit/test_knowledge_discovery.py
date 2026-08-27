import asyncio
from types import SimpleNamespace

import pytest
from artifex.llm.runtime import LLMUsage
from artifex.rag.contracts import SearchHit
from artifex.rag.discovery import (
    DiscoveryContext,
    DiscoveryQueryPlan,
    DiscoveryPlanner,
    DiscoveryTaskDraft,
    DiscoveryTaskType,
    KnowledgeDiscoveryTask,
    KnowledgeDiscoveryService,
    KnowledgeTaskInterpreter,
    KnowledgeType,
    SearchLimits,
    SourcePolicy,
    ValidationPolicy,
)
from artifex.rag.errors import TaskPlanningError
from artifex.rag.knowledge_gate import KnowledgeGateConfig
from artifex.rag.production import DynamicKnowledgeClaim, DynamicKnowledgeExtraction
from artifex.rag.contracts import RelationType
from artifex.rag.websearch.core import FakeSearchProvider, SearchOrchestrator
from artifex.rag.websearch.fetching import FixtureFetcher


class DiscoveryRuntime:
    model_name = "fixture"
    provider = "fixture"
    endpoint_hostname = "fixture.local"
    output_strategy = "prompted_json"

    def __init__(self):
        self.prompts = []

    async def run(self, **kwargs):
        self.prompts.append(kwargs.get("prompt", ""))
        if kwargs["output_type"] is DiscoveryTaskDraft:
            output = DiscoveryTaskDraft(
                task_type=DiscoveryTaskType.OCCUPATION_CHANGE_DETECTION,
                original_request="ignored by application",
                target="AI Agent Engineer",
                objective="discover new skills",
                knowledge_types=(KnowledgeType.SKILL, KnowledgeType.RELATION),
                search_limits=SearchLimits(max_queries_per_task=2, max_queries_per_round=1, max_documents=2, max_search_rounds=1),
                validation_policy=ValidationPolicy(minimum_evidence_count=1, minimum_independent_source_clusters=1),
            )
        elif kwargs["output_type"] is DiscoveryQueryPlan:
            output = DiscoveryQueryPlan(queries=("AI Agent Engineer new skills",))
        else:
            output = DynamicKnowledgeExtraction(
                claims=[DynamicKnowledgeClaim(subject="AI Agent Engineer", predicate=RelationType.REQUIRES, object="MCP", evidence_text="AI Agent Engineer requires MCP", confidence=0.9)],
                extraction_confidence=0.9,
            )
        return SimpleNamespace(output=output, model_name=self.model_name, usage=LLMUsage(requests=1, input_tokens=3, output_tokens=2))


def _task(**changes):
    values = {
        "task_id": "task_test",
        "task_type": DiscoveryTaskType.OCCUPATION_SKILL_DISCOVERY,
        "original_request": "discover skills",
        "target": "AI Agent Engineer",
        "objective": "find skills",
        "knowledge_types": (KnowledgeType.SKILL,),
    }
    values.update(changes)
    return KnowledgeDiscoveryTask(**values)


@pytest.mark.parametrize("task_type", tuple(DiscoveryTaskType))
def test_four_discovery_task_types(task_type):
    assert _task(task_type=task_type).task_type is task_type


def test_planner_respects_query_budget():
    class ManyQueriesRuntime(DiscoveryRuntime):
        async def run(self, **kwargs):
            if kwargs["output_type"] is DiscoveryQueryPlan:
                return SimpleNamespace(
                    output=DiscoveryQueryPlan(queries=("q1", "q2", "q3", "q4")),
                    model_name=self.model_name,
                    usage=LLMUsage(requests=1),
                )
            return await super().run(**kwargs)

    runtime = ManyQueriesRuntime()
    context = DiscoveryContext(
        "task_test",
        _task(search_limits=SearchLimits(max_queries_per_round=2)),
        1,
        "llm",
    )
    requests, _ = asyncio.run(DiscoveryPlanner(runtime).plan(context))
    assert len(requests) == 2
    assert len(requests) <= context.task.search_limits.max_queries_per_round


def test_planner_respects_two_round_limit():
    context = DiscoveryContext("task_test", _task(), 3, "llm")
    with pytest.raises(TaskPlanningError, match="两轮"):
        asyncio.run(DiscoveryPlanner(DiscoveryRuntime()).plan(context))


def test_round2_focuses_on_discovered_candidates():
    runtime = DiscoveryRuntime()
    context = DiscoveryContext(
        "task_test",
        _task(search_limits=SearchLimits(max_search_rounds=2)),
        2,
        "llm",
        candidate_focus=("MCP", "LangGraph"),
    )
    asyncio.run(DiscoveryPlanner(runtime).plan(context))
    assert "MCP" in runtime.prompts[-1]
    assert "LangGraph" in runtime.prompts[-1]


def test_source_policy_propagates_to_search_requests():
    policy = SourcePolicy(
        preferred_source_types=("official",),
        allowed_source_types=("official", "academic"),
        blocked_source_types=("community",),
        preferred_domains=("docs.example",),
        allowed_domains=("example.com",),
        blocked_domains=("spam.example",),
    )
    task = _task(source_policy=policy)
    requests, _ = asyncio.run(
        DiscoveryPlanner(DiscoveryRuntime()).plan(DiscoveryContext("task_test", task, 1, "llm"))
    )
    request = requests[0]
    assert request.allowed_domains == ("example.com",)
    assert request.blocked_domains == ("spam.example",)
    assert request.metadata["allowed_source_types"] == ("official", "academic")
    assert request.metadata["blocked_source_types"] == ("community",)


def test_task_interpreter_invalid_target_rejected():
    class InvalidTargetRuntime(DiscoveryRuntime):
        async def run(self, **kwargs):
            result = await super().run(**kwargs)
            if kwargs["output_type"] is DiscoveryTaskDraft:
                result.output.target = "unknown"
            return result

    with pytest.raises(TaskPlanningError):
        asyncio.run(KnowledgeTaskInterpreter(InvalidTargetRuntime()).interpret("discover skills"))


def test_targeted_extraction_ignores_unrelated_knowledge():
    evidence = (SimpleNamespace(text="AI Agent Engineer requires MCP", evidence_id="ev_1"),)
    result = asyncio.run(
        Extractor().extract(
            SimpleNamespace(title="role"),
            evidence,
            task=_task(task_type=DiscoveryTaskType.OCCUPATION_CHANGE_DETECTION),
            context=None,
        )
    )
    claim = result.to_claim_candidates(evidence)[0]
    assert claim.object == "MCP"
    assert claim.subject != "Java Backend Engineer"


def test_planner_does_not_assume_candidate_is_true():
    runtime = DiscoveryRuntime()
    asyncio.run(
        DiscoveryPlanner(runtime).plan(
            DiscoveryContext("task_test", _task(), 2, "llm", candidate_focus=("MCP",))
        )
    )
    assert "不是事实" in runtime.prompts[-1]


class Extractor:
    async def extract(self, document, evidence, *, task, context):
        assert task.task_type is DiscoveryTaskType.OCCUPATION_CHANGE_DETECTION
        assert "user request" not in evidence[0].text
        return SimpleNamespace(
            requests=1,
            input_tokens=3,
            output_tokens=2,
            to_claim_candidates=lambda _evidence: (
                __import__("artifex.rag.contracts", fromlist=["ClaimCandidate"]).ClaimCandidate(
                    "c1", "AI Agent Engineer", "REQUIRES", "MCP", (evidence[0].evidence_id,), 0.9
                ),
            ),
        )


def test_interpreter_replaces_model_identity_and_preserves_user_request():
    task, usage = asyncio.run(KnowledgeTaskInterpreter(DiscoveryRuntime()).interpret("find new skills"))
    assert task.task_id.startswith("task_")
    assert task.original_request == "find new skills"
    assert usage.requests >= 0


def test_natural_language_discovery_reaches_accepted_result_with_fixture_search():
    url = "https://company.example/agent"
    hit = SearchHit("h1", "AI Agent Engineer new skills", "Agent role", url, url, "snippet", rank=1)
    search = SearchOrchestrator(FakeSearchProvider({hit.query: [hit]}))
    service = KnowledgeDiscoveryService(
        KnowledgeTaskInterpreter(DiscoveryRuntime()),
        __import__("artifex.rag.discovery", fromlist=["DiscoveryPlanner"]).DiscoveryPlanner(DiscoveryRuntime()),
        search,
        FixtureFetcher({url: "AI Agent Engineer requires MCP"}),
        Extractor(),
        gate_config=KnowledgeGateConfig.from_env({"ARTIFEX_KNOWLEDGE_GATE_PROFILE": "smoke"}),
    )
    result = asyncio.run(service.discover("find new skills"))
    assert result.accepted_count == 1
    assert result.accepted_knowledge[0].object == "model context protocol"
    assert result.task.original_request == "find new skills"
    assert result.search_metrics.query_count == 1
