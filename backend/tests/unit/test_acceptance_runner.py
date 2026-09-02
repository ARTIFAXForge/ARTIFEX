from __future__ import annotations

import io

import pytest

from tools import run_xh202621_acceptance
from tools.run_xh202621_acceptance import TaxonomyProjector, _positive_resume_skills


def test_configure_utf8_stdout_reconfigures_supported_streams(monkeypatch) -> None:
    stdout = io.TextIOWrapper(io.BytesIO(), encoding="ascii")
    stderr = io.TextIOWrapper(io.BytesIO(), encoding="ascii")
    monkeypatch.setattr(run_xh202621_acceptance.sys, "stdout", stdout)
    monkeypatch.setattr(run_xh202621_acceptance.sys, "stderr", stderr)

    run_xh202621_acceptance._configure_utf8_stdout()

    assert stdout.encoding.lower().replace("-", "") == "utf8"
    assert stderr.encoding.lower().replace("-", "") == "utf8"


def test_resume_skills_can_use_evidence_from_non_skills_sections() -> None:
    projector = TaxonomyProjector(
        {
            "concepts": {
                "skill": [
                    {
                        "id": "skill_python",
                        "label": "Python",
                        "aliases": ["python"],
                    }
                ]
            }
        }
    )

    skills = _positive_resume_skills(
        {
            "skills": [
                {
                    "name": "Python",
                    "resolution_status": "needs_review",
                    "evidence_segment_ids": ["seg_research"],
                }
            ]
        },
        {"seg_research": "research"},
        projector,
    )

    assert skills[0]["concept_id"] == "skill_python"


def test_resume_skills_reject_unknown_evidence_ids() -> None:
    projector = TaxonomyProjector(
        {"concepts": {"skill": [{"id": "skill_python", "label": "Python"}]}}
    )

    skills = _positive_resume_skills(
        {
            "skills": [
                {
                    "name": "Python",
                    "resolution_status": "resolved",
                    "evidence_segment_ids": ["seg_missing"],
                }
            ]
        },
        {"seg_research": "research"},
        projector,
    )

    assert skills == []


def _projector() -> TaxonomyProjector:
    return TaxonomyProjector(
        {
            "concepts": {
                "level": [
                    {"id": "intermediate", "label": "中级", "aliases": ["intermediate"]},
                    {"id": "senior", "label": "高级", "aliases": ["资深", "senior"]},
                ],
                "skill": [
                    {"id": "skill_python", "label": "Python", "aliases": []},
                    {"id": "skill_sql", "label": "SQL", "aliases": []},
                ],
            }
        }
    )


def test_projector_only_maps_registered_surfaces() -> None:
    projector = _projector()

    assert projector.project("level", "高级") == "senior"
    assert projector.project("level", "资深") == "senior"
    assert projector.project("skill", {"name": "Python"}) == "skill_python"
    # 未登记表达不得被子串包含放行：级别不能再从「X工程师」里猜出来
    assert projector.project("level", "高级工程师") is None
    assert projector.project("level", "工程师") is None
    assert projector.project("skill", "Python 后端开发") is None


def test_matching_prediction_accepts_required_skill_ids_as_anchors() -> None:
    projector = _projector()
    resume_records = {
        "resume_1": {
            "status": "succeeded",
            "prediction": {"skills": [{"name": "Python"}]},
        }
    }
    case = {
        "case_id": "match_1",
        "resume_case_id": "resume_1",
        "target_job": {"required_skill_ids": ["skill_python", "skill_sql"]},
    }

    prediction = run_xh202621_acceptance._matching_prediction(case, resume_records, projector)

    assert [item["concept_id"] for item in prediction["matched_skills"]] == ["skill_python"]
    assert [item["concept_id"] for item in prediction["missing_skills"]] == ["skill_sql"]
    assert prediction["match_level"] == run_xh202621_acceptance._MATCH_LEVEL_BY_COUNT[1]


def test_matching_prediction_fails_loudly_without_anchor_keys() -> None:
    projector = _projector()
    resume_records = {
        "resume_1": {"status": "succeeded", "prediction": {"skills": []}},
    }
    case = {
        "case_id": "match_1",
        "resume_case_id": "resume_1",
        "target_job": {"job_name": "后端开发"},
    }

    with pytest.raises(ValueError, match="anchor_skill_ids"):
        run_xh202621_acceptance._matching_prediction(case, resume_records, projector)
