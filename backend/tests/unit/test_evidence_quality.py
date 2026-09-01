from types import SimpleNamespace

from artifex.ontology.evidence_quality import build_server_evidence_quality_report


def _job() -> SimpleNamespace:
    required = SimpleNamespace(
        skill_id="skill_python",
        skill_name="Python",
        evidence_ids=["evidence_python"],
    )
    return SimpleNamespace(
        job_id="job_platform",
        job_version_id="job_version_1",
        job_name="平台工程师",
        normalized_name="平台工程师",
        field="software",
        field_name="软件工程",
        level="senior",
        status="published",
        published_at=None,
        updated_at=None,
        definition="建设平台服务。",
        core_responsibilities=[],
        application_scenarios=[],
        required_skills=[required],
        preferred_skills=[],
        quality_scores=None,
    )


def test_visible_evidence_is_audited_without_inventing_source_quality() -> None:
    report = build_server_evidence_quality_report(
        _job(),
        [
            {
                "claim_type": "skill",
                "text": "Python",
                "requirement_type": "required",
                "evidence": [
                    {
                        "evidence_id": "evidence_python",
                        "segment_id": "segment_python",
                        "text_span": "熟练使用 Python。",
                        "source_text": "岗位要求熟练使用 Python。",
                    }
                ],
            }
        ],
    )

    assert report["status"] == "insufficient_evidence"
    assert report["overall_score"] is None
    assert report["dimensions"]["noise"]["score"] is None
    assert report["dimensions"]["cross_source"]["unsupported_skill_count"] == 1
    assert report["dimensions"]["grounding"]["citation_coverage"] == 1
    assert report["evidence_excerpts"][0]["text_span"] == "熟练使用 Python。"
    assert report["sources"] == []


def test_missing_extraction_stays_unassessed() -> None:
    report = build_server_evidence_quality_report(_job(), [])

    grounding = report["dimensions"]["grounding"]
    assert grounding["assessment"] == "not_available"
    assert grounding["citation_coverage"] is None
    assert report["findings"][0]["severity"] == "critical"
