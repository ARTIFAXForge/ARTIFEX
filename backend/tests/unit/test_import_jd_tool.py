from __future__ import annotations

import argparse
from collections.abc import Iterator
import importlib.util
import json
from pathlib import Path
import sys
from typing import Any

import pytest


ROOT = Path(__file__).resolve().parents[3]
TOOL_PATH = ROOT / "backend" / "tools" / "import_jd.py"


def load_tool() -> Any:
    spec = importlib.util.spec_from_file_location("import_jd_tool", TOOL_PATH)
    assert spec is not None
    assert spec.loader is not None
    module = importlib.util.module_from_spec(spec)
    sys.modules[spec.name] = module
    spec.loader.exec_module(module)
    return module


class FakeResponse:
    def __init__(self, payload: dict[str, object]) -> None:
        self._payload = payload

    def __enter__(self) -> FakeResponse:
        return self

    def __exit__(self, *_args: object) -> None:
        return None

    def read(self) -> bytes:
        return json.dumps(self._payload).encode("utf-8")


def success(data: dict[str, object]) -> dict[str, object]:
    return {"success": True, "data": data, "error": None, "meta": {}}


def test_load_payload_accepts_frontend_array_and_generates_external_id(
    tmp_path: Path,
) -> None:
    tool = load_tool()
    path = tmp_path / "jobs.json"
    path.write_text(
        json.dumps(
            [
                {
                    "title": " AI Engineer ",
                    "raw_text": " Build AI systems ",
                    "company": " Example ",
                    "url": "https://example.com/jobs/1",
                }
            ]
        ),
        encoding="utf-8",
    )

    payload = tool.load_import_payload(path, "src_manual")

    assert payload.source_id == "src_manual"
    assert payload.items[0]["external_id"].startswith("jd_")
    assert payload.items[0]["title"] == "AI Engineer"
    assert payload.items[0]["raw_text"] == "Build AI systems"
    assert payload.items[0]["company"] == "Example"


def test_load_payload_extracts_title_from_raw_text_item(tmp_path: Path) -> None:
    tool = load_tool()
    path = tmp_path / "jobs.json"
    path.write_text(
        json.dumps(
            [
                "\n  AI Engineer  \nResponsibilities: Build AI systems.\nRequirements: Python.",
            ],
            ensure_ascii=False,
        ),
        encoding="utf-8",
    )

    payload = tool.load_import_payload(path, "src_manual")

    assert payload.items[0]["title"] == "AI Engineer"
    assert (
        payload.items[0]["raw_text"]
        == "Responsibilities: Build AI systems.\nRequirements: Python."
    )


def test_load_payload_extracts_title_from_content_field(tmp_path: Path) -> None:
    tool = load_tool()
    path = tmp_path / "jobs.json"
    path.write_text(
        json.dumps(
            [
                {
                    "external_id": "job_001",
                    "content": "Data Engineer\nBuild data pipelines.\nUse SQL.",
                    "company": "Example",
                },
            ]
        ),
        encoding="utf-8",
    )

    payload = tool.load_import_payload(path, "src_manual")

    assert payload.items[0]["external_id"] == "job_001"
    assert payload.items[0]["title"] == "Data Engineer"
    assert payload.items[0]["raw_text"] == "Build data pipelines.\nUse SQL."
    assert payload.items[0]["company"] == "Example"


def test_load_payload_uses_content_as_raw_text_when_title_exists(
    tmp_path: Path,
) -> None:
    tool = load_tool()
    path = tmp_path / "jobs.json"
    path.write_text(
        json.dumps(
            [
                {
                    "external_id": "job_001",
                    "title": "Data Engineer",
                    "content": "Build data pipelines.\nUse SQL.",
                },
            ]
        ),
        encoding="utf-8",
    )

    payload = tool.load_import_payload(path, "src_manual")

    assert payload.items[0]["title"] == "Data Engineer"
    assert payload.items[0]["raw_text"] == "Build data pipelines.\nUse SQL."


def test_load_payload_composes_raw_text_from_structured_job_export(
    tmp_path: Path,
) -> None:
    tool = load_tool()
    path = tmp_path / "jobs.json"
    path.write_text(
        json.dumps(
            [
                {
                    "jobType": "internship",
                    "id": "tencent_001",
                    "title": "Content Creator",
                    "company": "Tencent",
                    "department": "IEG, PCG",
                    "location": "Shenzhen",
                    "publishDate": "2026-06-01",
                    "applyLink": "https://join.qq.com/post_detail.html?postid=001",
                    "responsibilities": ["Plan content.", "Edit videos."],
                    "requirements": ["Strong writing.", "Good communication."],
                    "detail": "Responsibilities:\nPlan content.\n\nRequirements:\nWriting.",
                    "highlights": [],
                    "salary": "",
                },
            ]
        ),
        encoding="utf-8",
    )

    payload = tool.load_import_payload(path, "src_manual")

    item = payload.items[0]
    assert item["external_id"] == "tencent_001"
    assert item["title"] == "Content Creator"
    assert item["company"] == "Tencent"
    assert item["location"] == "Shenzhen"
    assert item["url"] == "https://join.qq.com/post_detail.html?postid=001"
    assert item["published_at"] == "2026-06-01"
    assert "title:" not in item["raw_text"]
    assert "id: tencent_001" in item["raw_text"]
    assert "responsibilities:\nPlan content.\nEdit videos." in item["raw_text"]
    assert "detail: Responsibilities:\nPlan content." in item["raw_text"]


def test_load_payload_accepts_object_with_source_id(tmp_path: Path) -> None:
    tool = load_tool()
    path = tmp_path / "jobs.json"
    path.write_text(
        json.dumps(
            {
                "source_id": "src_json",
                "items": [
                    {
                        "external_id": "job_001",
                        "title": "Data Engineer",
                        "raw_text": "Build data pipelines.",
                    }
                ],
            }
        ),
        encoding="utf-8",
    )

    payload = tool.load_import_payload(path, None)

    assert payload.source_id == "src_json"
    assert payload.items[0]["external_id"] == "job_001"


def test_load_payload_rejects_duplicate_external_id(tmp_path: Path) -> None:
    tool = load_tool()
    path = tmp_path / "jobs.json"
    path.write_text(
        json.dumps(
            [
                {"external_id": "dup", "title": "A", "raw_text": "A text"},
                {"external_id": "dup", "title": "B", "raw_text": "B text"},
            ]
        ),
        encoding="utf-8",
    )

    with pytest.raises(tool.ImportJdError, match="duplicate external_id"):
        tool.load_import_payload(path, "src_manual")


def test_load_payload_rejects_raw_text_without_body(tmp_path: Path) -> None:
    tool = load_tool()
    path = tmp_path / "jobs.json"
    path.write_text(json.dumps(["Only Title"]), encoding="utf-8")

    with pytest.raises(tool.ImportJdError, match="content after the title"):
        tool.load_import_payload(path, "src_manual")


def test_submit_import_posts_to_job_postings_endpoint(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    tool = load_tool()
    requests: list[object] = []

    def fake_urlopen(request: object, timeout: float) -> FakeResponse:
        requests.append(request)
        assert timeout == 10
        return FakeResponse(
            success(
                {
                    "task_id": "task_import_001",
                    "status": "pending",
                    "accepted_count": 1,
                    "rejected_count": 0,
                }
            )
        )

    monkeypatch.setattr(tool, "urlopen", fake_urlopen)
    payload = tool.ImportPayload(
        source_id="src_manual",
        items=[
            {
                "external_id": "job_001",
                "title": "AI Engineer",
                "raw_text": "Build AI systems.",
            }
        ],
    )

    result = tool.submit_import(
        "http://api.example.test/api/v1",
        payload,
        timeout_seconds=10,
    )

    request = requests[0]
    assert request.full_url == "http://api.example.test/api/v1/imports/job-postings"
    assert request.get_method() == "POST"
    assert json.loads(request.data.decode("utf-8")) == {
        "source_id": "src_manual",
        "items": payload.items,
    }
    assert result["task_id"] == "task_import_001"


def test_run_waits_for_successful_task(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
    capsys: pytest.CaptureFixture[str],
) -> None:
    tool = load_tool()
    path = tmp_path / "jobs.json"
    path.write_text(
        json.dumps([{"external_id": "job_001", "title": "A", "raw_text": "A text"}]),
        encoding="utf-8",
    )
    responses: Iterator[dict[str, object]] = iter(
        [
            success(
                {
                    "task_id": "task_import_001",
                    "status": "pending",
                    "accepted_count": 1,
                    "rejected_count": 0,
                }
            ),
            success(
                {
                    "task_id": "task_import_001",
                    "status": "running",
                    "progress": 0.5,
                    "message": "extracting",
                    "result": None,
                }
            ),
            success(
                {
                    "task_id": "task_import_001",
                    "status": "succeeded",
                    "progress": 1.0,
                    "message": "done",
                    "result": {"processed_count": 1, "failed_count": 0},
                }
            ),
        ]
    )
    monkeypatch.setattr(
        tool,
        "urlopen",
        lambda _request, timeout: FakeResponse(next(responses)),
    )
    monkeypatch.setattr(tool, "sleep", lambda _seconds: None)
    args = argparse.Namespace(
        json_file=path,
        source_id="src_manual",
        api_base_url="http://api.example.test/api/v1",
        wait=True,
        poll_interval=0.1,
        timeout=10,
    )

    exit_code = tool.run(args)

    assert exit_code == 0
    assert "Final task status: succeeded" in capsys.readouterr().out


def test_run_reports_failed_items(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
    capsys: pytest.CaptureFixture[str],
) -> None:
    tool = load_tool()
    path = tmp_path / "jobs.json"
    path.write_text(
        json.dumps([{"external_id": "job_001", "title": "A", "raw_text": "A text"}]),
        encoding="utf-8",
    )
    responses: Iterator[dict[str, object]] = iter(
        [
            success(
                {
                    "task_id": "task_import_001",
                    "status": "pending",
                    "accepted_count": 1,
                    "rejected_count": 0,
                }
            ),
            success(
                {
                    "task_id": "task_import_001",
                    "status": "failed",
                    "progress": 1.0,
                    "message": "failed",
                    "result": {"processed_count": 1, "failed_count": 1},
                }
            ),
            success(
                {
                    "items": [
                        {
                            "external_id": "job_001",
                            "error_code": "LLM_EXTRACTION_FAILED",
                            "error_message": "bad output",
                        }
                    ],
                    "page": 1,
                    "page_size": 100,
                    "total": 1,
                    "has_next": False,
                }
            ),
        ]
    )
    monkeypatch.setattr(
        tool,
        "urlopen",
        lambda _request, timeout: FakeResponse(next(responses)),
    )
    args = argparse.Namespace(
        json_file=path,
        source_id="src_manual",
        api_base_url="http://api.example.test/api/v1",
        wait=True,
        poll_interval=0.1,
        timeout=10,
    )

    exit_code = tool.run(args)

    assert exit_code == 1
    assert "LLM_EXTRACTION_FAILED" in capsys.readouterr().out
