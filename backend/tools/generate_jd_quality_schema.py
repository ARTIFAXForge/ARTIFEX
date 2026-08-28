"""Generate the strict v3 JD quality data contract from its Pydantic model."""

from __future__ import annotations

import json
from datetime import UTC, datetime, timedelta
from pathlib import Path

from artifex.cleaning import JobPostingCleaner
from artifex.evaluation.job_comprehensive_quality import (
    ContentCorpusRecord,
    JobComprehensiveEvaluationResult,
    StatusObservationInput,
    assess_content_independence,
    compose_comprehensive_evaluation,
    evaluate_temporal_quality,
)
from artifex.evaluation.job_quality import (
    EVALUATOR_VERSION,
    JobQualityEvaluationResult,
)


ROOT = Path(__file__).resolve().parents[2]
TARGET = ROOT / "contracts/data/jd-quality-evaluation.schema.json"
FIXTURES = ROOT / "backend/tests/fixtures"


def main() -> None:
    generated = JobComprehensiveEvaluationResult.model_json_schema(
        mode="validation"
    )
    schema = {
        "$schema": "https://json-schema.org/draft/2020-12/schema",
        "$id": (
            "https://artifex.local/contracts/data/"
            "jd-quality-evaluation.schema.json"
        ),
        **generated,
    }
    TARGET.write_text(
        json.dumps(schema, ensure_ascii=False, indent=2) + "\n",
        encoding="utf-8",
    )
    _write_examples()


def _write_examples() -> None:
    score_as_of = datetime(2026, 8, 22, 8, tzinfo=UTC)
    static_result = JobQualityEvaluationResult.model_validate(
        json.loads((FIXTURES / "jd_quality_evaluation.json").read_text())
    )
    static_result = static_result.model_copy(
        update={
            "versions": static_result.versions.model_copy(
                update={"verifier_version": EVALUATOR_VERSION}
            )
        }
    )
    target = _record(
        "raw_job_001",
        "岗位职责：开发岗位数据接口。\n任职要求：熟悉 Python。",
        title="后端开发工程师",
        company="示例科技",
        published_at=score_as_of - timedelta(days=3),
        collected_at=score_as_of - timedelta(days=1),
    )
    unrelated = _record(
        "raw_job_other",
        "岗位职责：负责品牌视觉设计。\n任职要求：熟悉 Figma。",
        title="品牌设计师",
        company="设计公司",
        published_at=score_as_of - timedelta(days=4),
        collected_at=score_as_of - timedelta(days=3),
    )
    temporal = evaluate_temporal_quality(
        published_at=target.published_at,
        collected_at=target.collected_at,
        source_type="job_board",
        latest_observation=StatusObservationInput(
            observation_id="jobobs_001",
            observed_status="active",
            observed_at=score_as_of - timedelta(hours=2),
            confidence=0.94,
        ),
        score_as_of=score_as_of,
    )
    lexical = assess_content_independence(
        target,
        (target, unrelated),
        corpus_scope="workspace",
        corpus_snapshot_id="jdcorpus_lexical",
        assessed_at=score_as_of,
    )
    embedding = assess_content_independence(
        target,
        (target, unrelated),
        corpus_scope="workspace",
        corpus_snapshot_id="jdcorpus_embedding",
        assessed_at=score_as_of,
        semantic_candidates={},
        embedding_model="Qwen/Qwen3-Embedding-0.6B",
        embedding_dimension=1024,
    )
    scored = compose_comprehensive_evaluation(
        static_result=static_result,
        temporal=temporal,
        provenance=embedding,
        score_as_of=score_as_of,
        embedding_model_version="Qwen/Qwen3-Embedding-0.6B",
    )
    lexical_only = compose_comprehensive_evaluation(
        static_result=static_result,
        temporal=temporal,
        provenance=lexical,
        score_as_of=score_as_of,
    )

    no_time = _record(
        "raw_job_001",
        target.cleaning_result["normalized_text"],
        title=target.title,
        company=target.company or "示例科技",
        published_at=None,
        collected_at=None,
    )
    partial = compose_comprehensive_evaluation(
        static_result=static_result,
        temporal=evaluate_temporal_quality(
            published_at=None,
            collected_at=None,
            source_type="manual",
            latest_observation=None,
            score_as_of=score_as_of,
        ),
        provenance=assess_content_independence(
            no_time,
            (no_time, unrelated),
            corpus_scope="workspace",
            corpus_snapshot_id="jdcorpus_partial",
            assessed_at=score_as_of,
        ),
        score_as_of=score_as_of,
    )

    common = (
        "岗位职责：使用 Python、FastAPI 和 PostgreSQL 开发数据服务，"
        "编写自动化测试并维护容器化部署。\n"
        "任职要求：熟悉 Python、SQL、Docker 和 Linux。"
    )
    left = _record(
        "raw_job_left",
        common,
        title="后端开发工程师",
        company="甲公司",
        published_at=score_as_of - timedelta(days=2),
        collected_at=score_as_of - timedelta(days=1),
    )
    right = _record(
        "raw_job_right",
        common.replace("自动化测试", "单元测试"),
        title="后端开发工程师",
        company="乙公司",
        published_at=left.published_at,
        collected_at=left.collected_at,
    )
    inconclusive = compose_comprehensive_evaluation(
        static_result=static_result,
        temporal=temporal,
        provenance=assess_content_independence(
            left,
            (left, right),
            corpus_scope="workspace",
            corpus_snapshot_id="jdcorpus_inconclusive",
            assessed_at=score_as_of,
            lexical_threshold=0.70,
        ),
        score_as_of=score_as_of,
    )
    examples = {
        "jd_comprehensive_quality_scored.json": scored,
        "jd_comprehensive_quality_partial.json": partial,
        "jd_comprehensive_quality_expired.json": scored.as_of(
            score_as_of + timedelta(days=8)
        ),
        "jd_comprehensive_quality_lexical_only.json": lexical_only,
        "jd_comprehensive_quality_inconclusive.json": inconclusive,
    }
    for name, result in examples.items():
        (FIXTURES / name).write_text(
            json.dumps(
                result.model_dump(mode="json"),
                ensure_ascii=False,
                indent=2,
            )
            + "\n",
            encoding="utf-8",
        )


def _record(
    raw_posting_id: str,
    raw_text: str,
    *,
    title: str,
    company: str,
    published_at: datetime | None,
    collected_at: datetime | None,
) -> ContentCorpusRecord:
    cleaning = JobPostingCleaner().clean(title=title, raw_text=raw_text)
    return ContentCorpusRecord(
        raw_posting_id=raw_posting_id,
        source_id=f"source_{raw_posting_id}",
        title=title,
        company=company,
        location="上海",
        published_at=published_at,
        collected_at=collected_at,
        canonical_raw_posting_id=None,
        cleaned_content_hash=cleaning.content_hash,
        cleaning_result=cleaning.to_dict(),
    )


if __name__ == "__main__":
    main()
