from types import SimpleNamespace

from artifex.ingestion.job_quality_worker import _revision_extraction_outcome


def _source_snapshot() -> SimpleNamespace:
    return SimpleNamespace(base_run=None, evidences=())


def _payload(*, skills: list[dict]) -> dict:
    return {
        "title": "平台工程师",
        "field": "software_engineering",
        "level": "intermediate",
        "definition": {"text": "负责平台建设", "confidence": 0.9},
        "responsibilities": [],
        "application_scenarios": [],
        "skills": skills,
        "overall_confidence": 0.9,
        "warnings": [],
    }


def test_explicitly_empty_skill_list_does_not_reuse_base_skills() -> None:
    outcome = _revision_extraction_outcome(
        _payload(skills=[]),
        source=_source_snapshot(),
    )

    assert outcome is None


def test_published_revision_payload_becomes_scorable_extraction() -> None:
    outcome = _revision_extraction_outcome(
        _payload(
            skills=[
                {
                    "name": "Python",
                    "category": "programming_language",
                    "required": True,
                    "weight": 1.0,
                    "confidence": 0.9,
                    "evidence_ids": [],
                }
            ]
        ),
        source=_source_snapshot(),
    )

    assert outcome is not None
    assert [skill.name for skill in outcome.result.skills] == ["Python"]
