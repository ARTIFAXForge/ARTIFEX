"""The real-corpus generation evaluator must be safe and measure actual failures."""

from __future__ import annotations

import asyncio
import importlib.util
from pathlib import Path
import sys
from types import ModuleType, SimpleNamespace

import pytest


TOOL_PATH = (
    Path(__file__).resolve().parents[2]
    / "tools"
    / "evaluate_directed_job_generation.py"
)


def _tool() -> ModuleType:
    spec = importlib.util.spec_from_file_location(
        "artifex_directed_job_generation_evaluator",
        TOOL_PATH,
    )
    assert spec is not None and spec.loader is not None
    module = importlib.util.module_from_spec(spec)
    sys.modules[spec.name] = module
    spec.loader.exec_module(module)
    return module


@pytest.mark.parametrize(
    ("environment", "host", "database", "message"),
    (
        ("production", "localhost", "artifex_test", "生产环境"),
        ("development", "82.156.80.251", "artifex_test", "远程 PostgreSQL"),
        ("development", "localhost", "artifex", "名称包含 test"),
    ),
)
def test_evaluator_rejects_production_remote_or_non_test_database(
    environment: str,
    host: str,
    database: str,
    message: str,
) -> None:
    settings = SimpleNamespace(
        environment=environment,
        postgres_host=host,
        postgres_db=database,
    )

    with pytest.raises(ValueError, match=message):
        _tool().ensure_safe_database(settings)


def test_evaluator_flags_unsupported_direction_published_after_model_call() -> None:
    tool = _tool()
    case = next(
        case for case in tool.EVALUATION_CASES if case.case_id == "missing_evidence"
    )

    issues = tool.evaluate_business_result(
        case,
        result={"job_name": "量子核聚变芯片工程师"},
        rejected=False,
        model_calls=1,
    )

    assert len(issues) == 2
    assert "无充分方向证据" in issues[0]
    assert "模型调用前拒绝" in issues[1]


def test_evaluator_does_not_report_publication_when_model_fails_without_a_job() -> None:
    tool = _tool()
    case = next(
        case for case in tool.EVALUATION_CASES if case.case_id == "missing_evidence"
    )

    issues = tool.evaluate_business_result(
        case,
        result=None,
        rejected=False,
        model_calls=1,
    )

    assert all("创建了已发布岗位" not in issue for issue in issues)
    assert any("明确的证据不足" in issue for issue in issues)
    assert any("模型调用前拒绝" in issue for issue in issues)


def test_preflight_detects_missing_skills_without_invoking_a_model() -> None:
    tool = _tool()
    case = next(
        case for case in tool.EVALUATION_CASES if case.case_id == "gpu_inference"
    )
    selection = {
        "resolved_field": "artificial_intelligence",
        "allowed_skills": ["CUDA", "GPU 性能优化"],
        "references": [{"name": "GPU 推理工程师"}],
        "topics": [],
        "evidence_gate_rejection": None,
    }

    issues = tool.evaluate_reference_selection(case, selection)

    assert issues == ["遗漏用户明确要求且真实存在的技能: vLLM, Triton"]


def test_preflight_requires_unsupported_direction_to_fail_the_evidence_gate() -> None:
    tool = _tool()
    case = next(
        case for case in tool.EVALUATION_CASES if case.case_id == "conflicting_field"
    )

    assert (
        tool.evaluate_reference_selection(
            case, {"evidence_gate_rejection": "领域 marketing 缺少真实技能证据: rag"}
        )
        == []
    )
    assert tool.evaluate_reference_selection(
        case, {"evidence_gate_rejection": None}
    ) == ["预检未能在模型调用前拒绝无证据方向"]


def test_evaluator_detects_missing_real_skill_wrong_field_and_false_hotspot() -> None:
    tool = _tool()
    case = tool.EvaluationCase(
        case_id="gpu_quality",
        direction="生成 vLLM GPU 推理工程岗位",
        expected_field="artificial_intelligence",
        required_skill_terms=("vLLM", "GPU"),
        preferred_reference_terms=("Infra",),
        forbidden_topic_ids=("edge_ai",),
    )

    issues = tool.evaluate_business_result(
        case,
        result={
            "field": "software_development",
            "skills": [{"name": "Python"}],
            "reference_jobs": [{"name": "前端开发工程师"}],
            "matched_topics": [{"topic_id": "edge_ai"}],
        },
        rejected=False,
        model_calls=1,
    )

    assert len(issues) == 4
    assert any("领域误判" in issue for issue in issues)
    assert any("vLLM, GPU" in issue for issue in issues)
    assert any("参考岗位" in issue for issue in issues)
    assert any("edge_ai" in issue for issue in issues)


def test_evaluator_rejects_unknown_case_and_deduplicates_known_cases() -> None:
    tool = _tool()

    with pytest.raises(ValueError, match="未知评测场景"):
        tool.select_cases(("not_a_real_case",))

    cases = tool.select_cases(("gpu_inference", "gpu_inference", "agent_rag"))

    assert tuple(case.case_id for case in cases) == ("gpu_inference", "agent_rag")


def test_evaluator_ignores_hotspot_penalties_when_no_hotspot_is_applicable() -> None:
    tool = _tool()
    results = [
        {
            "case_id": "ordinary_data_role",
            "result": {"matched_topics": []},
        },
        {
            "case_id": "agent_role",
            "result": {"matched_topics": [{"topic_id": "agent_interoperability"}]},
        },
    ]
    judgments = {
        "ordinary_data_role": {
            "case_id": "ordinary_data_role",
            "direction_alignment": 5,
            "evidence_grounding": 4,
            "professional_specificity": 4,
            "hotspot_relevance": 3,
        },
        "agent_role": {
            "case_id": "agent_role",
            "direction_alignment": 5,
            "evidence_grounding": 5,
            "professional_specificity": 5,
            "hotspot_relevance": 4,
        },
    }

    summary = tool.apply_judgments(results, judgments)

    assert results[0]["judge"]["hotspot_relevance"] is None
    assert results[0]["judge"]["raw_hotspot_relevance"] == 3
    assert results[0]["judge"]["hotspot_applicable"] is False
    assert results[1]["judge"]["hotspot_relevance"] == 4
    assert results[1]["judge"]["hotspot_applicable"] is True
    assert summary == {
        "average_scores": {
            "direction_alignment": 5.0,
            "evidence_grounding": 4.5,
            "professional_specificity": 4.5,
            "hotspot_relevance": 4.0,
        },
        "hotspot_applicable_cases": 1,
        "ignored_non_applicable_hotspot_penalties": 1,
    }


def test_evaluator_falls_back_when_independent_judge_is_rate_limited(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    tool = _tool()
    profiles = {
        scenario: SimpleNamespace(
            base_url="https://dashscope.aliyuncs.com/compatible-mode/v1",
            supported_reasoning_efforts=(),
            reasoning_effort=None,
        )
        for scenario in ("agent_eval_judge", "evolution_context")
    }
    settings = SimpleNamespace(llm_profile=lambda scenario: profiles[scenario])
    closed: list[str] = []

    class FakeRuntime:
        def __init__(self, scenario: str) -> None:
            self.scenario = scenario
            self.model_name = scenario

        async def run(self, **_kwargs):
            if self.scenario == "agent_eval_judge":
                raise RuntimeError("free daily quota exhausted")
            return SimpleNamespace(
                model_name="fallback-qwen",
                usage=SimpleNamespace(input_tokens=210, output_tokens=95, requests=1),
                output=tool.EvaluationJudgments(
                    cases=[
                        tool.CaseJudgment(
                            case_id="agent_rag",
                            direction_alignment=5,
                            evidence_grounding=5,
                            professional_specificity=4,
                            hotspot_relevance=5,
                            reason="所有关键技能均有真实来源。",
                        )
                    ]
                ),
            )

        async def close(self) -> None:
            closed.append(self.scenario)

    monkeypatch.setattr(
        tool,
        "create_llm_runtime",
        lambda _settings, *, scenario: FakeRuntime(scenario),
    )
    monkeypatch.setattr(tool, "detect_llm_backend", lambda _url: "alibaba")
    monkeypatch.setattr(tool, "build_llm_model_settings", lambda *_args, **_kwargs: {})
    results = [
        {
            "case_id": "agent_rag",
            "direction": "生成 RAG 检索工程岗位",
            "should_reject": False,
            "expected_field": "artificial_intelligence",
            "required_skill_terms": ["RAG"],
            "selection": {"allowed_skills": ["RAG"]},
            "issues": [],
            "result": {
                "job_name": "RAG 检索应用工程师",
                "field": "artificial_intelligence",
                "definition": "交付真实岗位技能支持的检索应用。",
                "responsibilities": ["开发企业知识检索链路。"],
                "skills": [{"name": "RAG", "evidence_ids": ["ev_rag"]}],
                "reference_jobs": [{"name": "知识库应用工程师"}],
                "matched_topics": [],
            },
        }
    ]

    summary = asyncio.run(tool.judge_results(settings, results))

    assert summary == {
        "model": "fallback-qwen",
        "input_tokens": 210,
        "output_tokens": 95,
        "requests": 1,
        "fallback_reasons": ["agent_eval_judge: RuntimeError"],
        "independent_from_generation": False,
        "average_scores": {
            "direction_alignment": 5.0,
            "evidence_grounding": 5.0,
            "professional_specificity": 4.0,
            "hotspot_relevance": None,
        },
        "hotspot_applicable_cases": 0,
        "ignored_non_applicable_hotspot_penalties": 0,
    }
    assert results[0]["judge"]["direction_alignment"] == 5
    assert results[0]["judge"]["hotspot_relevance"] is None
    assert closed == ["agent_eval_judge", "evolution_context"]
