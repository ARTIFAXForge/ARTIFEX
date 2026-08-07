from __future__ import annotations

import importlib.util
from pathlib import Path
import sys
from types import ModuleType

import pytest


ROOT = Path(__file__).resolve().parents[3]
TOOLS = ROOT / "backend" / "tools"
COMMON_TOOL = TOOLS / "_resume_parse_e2e.py"


def load_module(path: Path, name: str) -> ModuleType:
    spec = importlib.util.spec_from_file_location(name, path)
    assert spec is not None and spec.loader is not None
    module = importlib.util.module_from_spec(spec)
    sys.modules[spec.name] = module
    spec.loader.exec_module(module)
    return module


def test_resume_e2e_entry_points_select_their_fixed_modes(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    common = load_module(COMMON_TOOL, "_resume_parse_e2e")
    calls: list[tuple[str, list[str] | None]] = []
    monkeypatch.setattr(
        common,
        "main",
        lambda mode, argv=None: calls.append((mode, argv)) or 0,
    )
    manual = load_module(
        TOOLS / "run_resume_manual_e2e.py",
        "run_resume_manual_e2e_test",
    )
    skip = load_module(
        TOOLS / "run_resume_skip_review_e2e.py",
        "run_resume_skip_review_e2e_test",
    )

    assert manual.main(["--input", "resume.pdf"]) == 0
    assert skip.main(["--input", "resume.pdf"]) == 0
    assert calls == [
        ("manual", ["--input", "resume.pdf"]),
        ("skip", ["--input", "resume.pdf"]),
    ]


def test_skip_verification_rejects_review_side_effects() -> None:
    tool = load_module(COMMON_TOOL, "resume_parse_e2e_skip_test")
    result = {
        "candidate_profile": {
            "skills": [
                {
                    "skill_name": "LangGraph",
                    "resolution_status": "unresolved",
                }
            ]
        }
    }

    verification = tool.verify_review_mode(
        review_mode="skip",
        result=result,
        candidates=[],
    )

    assert verification["passed"] is True
    assert verification["review_candidate_count"] == 0
    with pytest.raises(tool.ResumeE2EError, match="创建了审核候选"):
        tool.verify_review_mode(
            review_mode="skip",
            result=result,
            candidates=[{"candidate_id": "rscand_001"}],
        )


def test_manual_verification_requires_queue_candidate_for_pending_skill() -> None:
    tool = load_module(COMMON_TOOL, "resume_parse_e2e_manual_test")
    result = {
        "candidate_profile": {
            "skills": [
                {
                    "skill_name": "Lang Graph",
                    "resolution_status": "needs_review",
                }
            ]
        }
    }

    verification = tool.verify_review_mode(
        review_mode="manual",
        result=result,
        candidates=[
            {
                "candidate_id": "rscand_001",
                "proposed_name": "LangGraph",
            }
        ],
    )

    assert verification["needs_review_skill_count"] == 1
    assert verification["review_candidate_ids"] == ["rscand_001"]
    with pytest.raises(tool.ResumeE2EError, match="未进入审核队列"):
        tool.verify_review_mode(
            review_mode="manual",
            result=result,
            candidates=[],
        )


def test_input_and_output_validation_is_non_destructive(tmp_path: Path) -> None:
    tool = load_module(COMMON_TOOL, "resume_parse_e2e_paths_test")
    resume = tmp_path / "resume.txt"
    resume.write_text("Python 后端开发", encoding="utf-8")

    resolved, media_type = tool.resolve_input(resume)
    output = tool.create_output_directory(tmp_path / "outputs", "run-001")

    assert resolved == resume.resolve()
    assert media_type == "text/plain"
    assert output.is_dir()
    with pytest.raises(tool.ResumeE2EError, match="拒绝覆盖"):
        tool.create_output_directory(tmp_path / "outputs", "run-001")
    with pytest.raises(tool.ResumeE2EError, match="生产环境"):
        tool.assert_non_production(" PROD ")
