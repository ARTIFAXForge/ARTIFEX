from __future__ import annotations

import io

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
