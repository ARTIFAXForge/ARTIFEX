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


def test_resume_e2e_entry_point_uses_automatic_resolution() -> None:
    common = load_module(COMMON_TOOL, "_resume_parse_e2e")
    assert common.parse_args(["--input", "resume.pdf"]).output_root == (
        common.DEFAULT_OUTPUT_ROOT / "auto"
    )


def test_auto_verification_accepts_resolved_out_of_catalog_skill() -> None:
    tool = load_module(COMMON_TOOL, "resume_parse_e2e_auto_test")
    result = {
        "candidate_profile": {
            "skills": [
                {
                    "skill_name": "LangGraph",
                    "resolution_status": "resolved",
                    "resolution_method": "auto_created",
                }
            ]
        }
    }

    verification = tool.verify_auto_resolution(result=result)

    assert verification == {
        "skill_count": 1,
        "needs_review_skill_count": 0,
        "passed": True,
    }


def test_auto_verification_rejects_review_side_effect() -> None:
    tool = load_module(COMMON_TOOL, "resume_parse_e2e_review_test")
    result = {
        "candidate_profile": {
            "skills": [
                {
                    "skill_name": "LangGraph",
                    "resolution_status": "needs_review",
                }
            ]
        }
    }

    with pytest.raises(tool.ResumeE2EError, match="needs_review"):
        tool.verify_auto_resolution(result=result)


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
