from __future__ import annotations

import asyncio
from pathlib import Path

from artifex.evaluation.matching_judge import (
    MatchingJudge,
    MatchingJudgeCase,
    MatchingJudgeEvidence,
    MatchingJudgeOutputReview,
    MatchingJudgeRequirement,
    MatchingJudgeReferenceOutput,
    MatchingJudgeRunner,
    _subject_contract_audit,
    _policy_match_level,
    _validate_reference_output,
    _validate_review_output,
)
from artifex.evaluation.matching_judge_dataset import build_matching_judge_cases
from tests.fakes import FakeStructuredLLMRuntime


def _case(case_id: str = "match_001") -> MatchingJudgeCase:
    return MatchingJudgeCase(
        case_id=case_id,
        job_title="Java 后端工程师",
        requirements=(
            MatchingJudgeRequirement(
                requirement_id="req_1",
                category="skill",
                necessity="required",
                statement="必备技能：Java",
                job_evidence_segment_ids=("job_1",),
            ),
            MatchingJudgeRequirement(
                requirement_id="req_2",
                category="responsibility",
                necessity="core",
                statement="职责：设计后端接口",
                job_evidence_segment_ids=("job_2",),
            ),
        ),
        job_evidence=(
            MatchingJudgeEvidence(
                evidence_segment_id="job_1",
                source="job",
                text="必备技能：Java",
            ),
            MatchingJudgeEvidence(
                evidence_segment_id="job_2",
                source="job",
                text="职责：设计后端接口",
            ),
        ),
        candidate_evidence=(
            MatchingJudgeEvidence(
                evidence_segment_id="candidate_1",
                source="candidate",
                text="工作经历：使用 Java 设计后端接口",
            ),
        ),
        subject_output={
            "match_level": "excellent",
            "overall_score": 0.91,
            "evidence_segment_ids": ["candidate_1"],
        },
    )


def _reference(*, evidence_id: str = "candidate_1") -> dict[str, object]:
    return {
        "case_id": "match_001",
        "match_level": "excellent",
        "overall_score": 0.9,
        "requirement_judgments": [
            {
                "requirement_id": "req_1",
                "verdict": "direct",
                "confidence": 0.95,
                "evidence_segment_ids": [evidence_id],
                "rationale": "有实际 Java 使用证据",
                "unknowns": [],
            },
            {
                "requirement_id": "req_2",
                "verdict": "direct",
                "confidence": 0.9,
                "evidence_segment_ids": [evidence_id],
                "rationale": "有接口设计动作证据",
                "unknowns": [],
            },
        ],
        "rationale": "核心技能和职责均有直接证据",
        "uncertainty": "low",
    }


def _review() -> dict[str, object]:
    return {
        "case_id": "match_001",
        "evidence_grounding": "grounded",
        "level_consistent": True,
        "score_consistency": "consistent",
        "quality_score": 5,
        "requirement_reviews": [
            {
                "requirement_id": "req_1",
                "decision": "correct",
                "observed_verdict": "direct",
                "cited_evidence_segment_ids": ["candidate_1"],
                "reason": "系统引用了对应经历",
            },
            {
                "requirement_id": "req_2",
                "decision": "correct",
                "observed_verdict": "direct",
                "cited_evidence_segment_ids": ["candidate_1"],
                "reason": "系统结论与经历一致",
            },
        ],
        "unsupported_claims": [],
        "missing_critical_requirements": [],
        "rationale": "输出有证据支撑且等级一致",
    }


def test_judge_uses_two_independent_prompts() -> None:
    case = _case().model_copy(
        update={"metadata": {"scoring_policy": {"name": "contract"}}}
    )
    runtime = FakeStructuredLLMRuntime(responses=[_reference(), _review()])
    result = asyncio.run(MatchingJudge(runtime).evaluate_case(case))

    assert result.status == "succeeded"
    assert result.passed is True
    assert len(runtime.calls) == 2
    assert "subject_output" not in runtime.calls[0]["prompt"]
    assert "subject_output" in runtime.calls[1]["prompt"]
    assert "scoring_policy" in runtime.calls[0]["prompt"]
    assert "scoring_policy" in runtime.calls[1]["prompt"]


def test_invalid_reference_evidence_fails_the_case() -> None:
    runtime = FakeStructuredLLMRuntime(
        responses=[_reference(evidence_id="candidate_not_in_input")]
    )
    result = asyncio.run(MatchingJudge(runtime).evaluate_case(_case()))

    assert result.status == "failed"
    assert result.passed is False
    assert result.failure_type == "ValueError"


def test_duplicate_evidence_citations_are_normalized_but_unknown_ids_fail() -> None:
    duplicated = _reference()
    duplicated["requirement_judgments"][0]["evidence_segment_ids"] = [
        "candidate_1",
        "candidate_1",
    ]
    normalized = _validate_reference_output(
        MatchingJudgeReferenceOutput.model_validate(duplicated), _case()
    )
    assert normalized.requirement_judgments[0].evidence_segment_ids == (
        "candidate_1",
    )

    review = _review()
    review["requirement_reviews"][0]["cited_evidence_segment_ids"] = [
        "candidate_1",
        "candidate_1",
    ]
    normalized_review = _validate_review_output(
        MatchingJudgeOutputReview.model_validate(review),
        _case(),
    )
    assert normalized_review.requirement_reviews[0].cited_evidence_segment_ids == (
        "candidate_1",
    )


def test_invalid_subject_evidence_is_recorded_and_blocks_grounding() -> None:
    case = _case()
    case = case.model_copy(
        update={
            "subject_output": {
                "match_level": "excellent",
                "overall_score": 0.91,
                "evidence_segment_ids": ["candidate_1", "not-an-input-id"],
            }
        }
    )
    runtime = FakeStructuredLLMRuntime(responses=[_reference(), _review()])
    result = asyncio.run(MatchingJudge(runtime).evaluate_case(case))

    assert result.status == "succeeded"
    assert result.subject_invalid_evidence_ids == ("not-an-input-id",)
    assert result.evidence_grounded is False
    assert result.passed is False


def test_failed_judge_call_stays_in_the_denominator() -> None:
    second_case = _case("match_002")
    runtime = FakeStructuredLLMRuntime(
        responses=[_reference(), _review(), RuntimeError("provider down")]
    )
    judge = MatchingJudge(runtime)
    summary, results = asyncio.run(
        MatchingJudgeRunner(judge, concurrency=1).run((_case(), second_case))
    )

    assert [item.case_id for item in results] == ["match_001", "match_002"]
    assert summary.total_cases == 2
    assert summary.succeeded_cases == 1
    assert summary.failed_cases == 1
    assert summary.judge_level_accuracy == 0.5
    assert summary.passed is False


def test_dataset_builder_redacts_contact_data_and_has_no_gold_payload() -> None:
    dataset_dir = Path("../data/gold/competition_acceptance_v1")
    prediction_path = (
        dataset_dir
        / "examples"
        / "semantic_equivalent_predictions"
        / "matching_predictions.jsonl"
    )
    case = build_matching_judge_cases(dataset_dir, prediction_path, limit=1)[0]
    rendered_text = "\n".join(item.text for item in case.candidate_evidence)

    assert "expected" not in rendered_text.casefold()
    assert case.metadata["subject_prediction_present"] is True
    assert "expected" not in case.subject_output


def test_dataset_builder_uses_matching_job_contract_not_positional_jd() -> None:
    dataset_dir = Path("../data/gold/competition_acceptance_v1")
    prediction_path = (
        dataset_dir
        / "examples"
        / "semantic_equivalent_predictions"
        / "matching_predictions.jsonl"
    )
    cases = build_matching_judge_cases(dataset_dir, prediction_path, limit=5)
    case = cases[-1]

    assert case.case_id == "match_005"
    assert case.metadata["job_input_source"] == "target_job_contract"
    assert case.job_title == "大模型应用工程师"
    statements = {item.statement for item in case.requirements}
    assert "必备技能：大语言模型" in statements
    assert "必备技能：检索增强生成" in statements
    # 位置对应的 jd_005 是「Java后端工程师」（SpringBoot / MySQL / RESTful API）；
    # 契约里的 Java 是目标岗位自己的必备锚点，不能拿它当「误用位置 JD」的证据。
    assert not any("SpringBoot" in item or "MySQL" in item for item in statements)
    level_map = case.metadata["scoring_policy"]["required_skill_level_map"]
    assert level_map == {
        "4": "excellent",
        "3": "excellent",
        "2": "good",
        "1": "fair",
        "0": "poor",
    }


def test_policy_level_is_derived_from_reference_requirement_verdicts() -> None:
    case = _case().model_copy(
        update={
            "requirements": tuple(
                MatchingJudgeRequirement(
                    requirement_id=f"req_{index}",
                    category="skill",
                    necessity="required",
                    statement=f"技能 {index}",
                    job_evidence_segment_ids=("job_1",),
                )
                for index in range(1, 5)
            ),
            "metadata": {
                "scoring_policy": {
                    "name": "required_skill_coverage_plus_project_scenario",
                    "required_skill_level_map": {
                        "4": "excellent",
                        "3": "good",
                        "2": "fair",
                        "0-1": "poor",
                    },
                }
            },
        }
    )
    reference = MatchingJudgeReferenceOutput.model_validate(
        {
            "case_id": case.case_id,
            "match_level": "fair",
            "overall_score": 0.45,
            "requirement_judgments": [
                {
                    "requirement_id": f"req_{index}",
                    "verdict": "direct" if index == 1 else "no_evidence",
                    "confidence": 0.9,
                    "evidence_segment_ids": ["candidate_1"] if index == 1 else [],
                    "rationale": "有证据" if index == 1 else "无证据",
                    "unknowns": [],
                }
                for index in range(1, 5)
            ],
            "rationale": "按契约覆盖一项",
            "uncertainty": "low",
        }
    )

    assert _policy_match_level(case, reference) == "poor"


def test_subject_contract_audit_accepts_aliases_and_raw_candidate_evidence() -> None:
    dataset_dir = Path("../data/gold/competition_acceptance_v1")
    prediction_path = (
        dataset_dir
        / "examples"
        / "semantic_equivalent_predictions"
        / "matching_predictions.jsonl"
    )
    case = build_matching_judge_cases(dataset_dir, prediction_path, limit=2)[1]

    assert _subject_contract_audit(case) == (True, ())


def test_short_skill_tokens_keep_boundaries_before_normalization() -> None:
    dataset_dir = Path("../data/gold/competition_acceptance_v1")
    prediction_path = (
        dataset_dir
        / "examples"
        / "semantic_equivalent_predictions"
        / "matching_predictions.jsonl"
    )
    cases = build_matching_judge_cases(dataset_dir, prediction_path, limit=10)

    assert _subject_contract_audit(cases[-1]) == (True, ())
