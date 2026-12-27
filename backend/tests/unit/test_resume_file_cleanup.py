from __future__ import annotations

from artifex.ingestion.resume_worker import _owned_object_key


def test_owned_object_key_accepts_resume_scoped_keys() -> None:
    assert _owned_object_key(
        "ws_1", "resume_1", "resumes/resume_1/source.pdf"
    ) is True
    assert _owned_object_key(
        "ws_1", "resume_1", "resumes/resume_1/versions/2/source.pdf"
    ) is True
    assert _owned_object_key(
        "ws_1", "resume_1", "resumes/resume_1/runs/run_1/pages/1.webp"
    ) is True


def test_owned_object_key_rejects_traversal_and_cross_resume_paths() -> None:
    assert _owned_object_key(
        "ws_1", "resume_1", "resumes/resume_1/../resume_2/source.pdf"
    ) is False
    assert _owned_object_key(
        "ws_1", "resume_1", "/resumes/resume_1/source.pdf"
    ) is False
    assert _owned_object_key(
        "ws_1", "resume_1", "resumes/resume_2/source.pdf"
    ) is False
    assert _owned_object_key(
        "ws_1", "resume_1", "resumes/resume_1\\source.pdf"
    ) is False
    assert _owned_object_key("", "resume_1", "resumes/resume_1/source.pdf") is False
    assert _owned_object_key("ws_1", "", "resumes/resume_1/source.pdf") is False
