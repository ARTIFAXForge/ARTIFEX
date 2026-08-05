"""Shared implementation for the two resume parsing E2E entry points."""

from __future__ import annotations

import argparse
from collections.abc import Mapping, Sequence
from datetime import datetime
import json
from pathlib import Path
import sys
import time
import traceback
from typing import Any, Literal
from uuid import uuid4

from fastapi.testclient import TestClient

from artifex.core.settings import Settings


ReviewMode = Literal["manual", "skip"]
REPOSITORY_ROOT = Path(__file__).resolve().parents[2]
DEFAULT_OUTPUT_ROOT = REPOSITORY_ROOT / "outputs" / "resume-e2e"
TERMINAL_PARSE_STATUSES = frozenset({"succeeded", "failed", "cancelled"})
PRODUCTION_ENVIRONMENTS = frozenset({"production", "prod"})
MEDIA_TYPES = {
    ".pdf": "application/pdf",
    ".docx": (
        "application/vnd.openxmlformats-officedocument.wordprocessingml.document"
    ),
    ".txt": "text/plain",
    ".md": "text/markdown",
}


class ResumeE2EError(RuntimeError):
    """A user-actionable resume E2E failure."""


def make_run_id(now: datetime | None = None) -> str:
    timestamp = (now or datetime.now().astimezone()).strftime("%Y%m%dT%H%M%S")
    return f"{timestamp}-{uuid4().hex[:8]}"


def parse_args(
    argv: Sequence[str] | None,
    *,
    review_mode: ReviewMode,
) -> argparse.Namespace:
    parser = argparse.ArgumentParser(
        description=(
            "运行简历解析 E2E（"
            + ("人工审核" if review_mode == "manual" else "免审核")
            + "模式）"
        )
    )
    parser.add_argument(
        "--input",
        type=Path,
        required=True,
        help="待解析简历路径，支持 PDF、DOCX、TXT、Markdown",
    )
    parser.add_argument(
        "--output-root",
        type=Path,
        default=DEFAULT_OUTPUT_ROOT / review_mode,
        help="报告输出根目录；每次运行会创建唯一子目录",
    )
    parser.add_argument(
        "--timeout-seconds",
        type=float,
        default=180.0,
        help="等待解析终态的最长秒数，默认 180",
    )
    parser.add_argument(
        "--poll-interval",
        type=float,
        default=1.0,
        help="轮询解析结果的间隔秒数，默认 1",
    )
    args = parser.parse_args(argv)
    if args.timeout_seconds <= 0:
        parser.error("--timeout-seconds 必须大于 0")
    if args.poll_interval <= 0:
        parser.error("--poll-interval 必须大于 0")
    return args


def assert_non_production(environment: str) -> None:
    if environment.strip().lower() in PRODUCTION_ENVIRONMENTS:
        raise ResumeE2EError("拒绝在生产环境运行简历 E2E")


def resolve_input(path: Path) -> tuple[Path, str]:
    resolved = path.expanduser().resolve()
    if not resolved.is_file():
        raise ResumeE2EError(f"简历文件不存在: {resolved}")
    try:
        media_type = MEDIA_TYPES[resolved.suffix.casefold()]
    except KeyError as error:
        raise ResumeE2EError(
            f"不支持的简历格式 {resolved.suffix!r}；仅支持 PDF、DOCX、TXT、Markdown"
        ) from error
    return resolved, media_type


def create_output_directory(output_root: Path, run_id: str) -> Path:
    output_dir = output_root.expanduser().resolve() / run_id
    try:
        output_dir.mkdir(parents=True, exist_ok=False)
    except FileExistsError as error:
        raise ResumeE2EError(f"拒绝覆盖既有 E2E 输出目录: {output_dir}") from error
    return output_dir


def write_json(path: Path, payload: Mapping[str, Any]) -> None:
    path.write_text(
        json.dumps(payload, ensure_ascii=False, indent=2, default=str) + "\n",
        encoding="utf-8",
    )


def _response_payload(response: Any, *, operation: str) -> dict[str, Any]:
    try:
        payload = response.json()
    except ValueError as error:
        raise ResumeE2EError(f"{operation} 返回了非 JSON 响应") from error
    if not isinstance(payload, dict):
        raise ResumeE2EError(f"{operation} 响应不是 JSON 对象")
    return payload


def _api_error_message(payload: Mapping[str, Any]) -> str:
    error = payload.get("error")
    if isinstance(error, Mapping):
        return f"{error.get('code')}: {error.get('message')}"
    return str(payload)


def _require_success_data(
    response: Any,
    *,
    operation: str,
    accepted_statuses: set[int],
) -> tuple[dict[str, Any], dict[str, Any]]:
    payload = _response_payload(response, operation=operation)
    if response.status_code not in accepted_statuses:
        raise ResumeE2EError(
            f"{operation} HTTP {response.status_code}: {_api_error_message(payload)}"
        )
    data = payload.get("data")
    if payload.get("success") is not True or not isinstance(data, dict):
        raise ResumeE2EError(f"{operation} 业务响应失败: {_api_error_message(payload)}")
    return data, payload


def request_health(client: TestClient) -> tuple[dict[str, Any], dict[str, Any]]:
    response = client.get("/api/v1/health/dependencies")
    payload = _response_payload(response, operation="依赖健康检查")
    record = {
        "method": "GET",
        "path": "/api/v1/health/dependencies",
        "status_code": response.status_code,
        "response": payload,
    }
    if response.status_code not in {200, 503}:
        raise ResumeE2EError(
            f"依赖健康检查 HTTP {response.status_code}: {_api_error_message(payload)}"
        )
    return payload, record


def submit_resume(
    client: TestClient,
    *,
    input_path: Path,
    media_type: str,
    review_mode: ReviewMode,
) -> tuple[dict[str, Any], dict[str, Any]]:
    with input_path.open("rb") as handle:
        response = client.post(
            "/api/v1/resumes/parse",
            files={"file": (input_path.name, handle, media_type)},
            data={"skill_review_mode": review_mode},
        )
    data, payload = _require_success_data(
        response,
        operation="提交简历解析",
        accepted_statuses={202},
    )
    if data.get("skill_review_mode") != review_mode:
        raise ResumeE2EError(
            "解析受理响应中的 skill_review_mode 不匹配: "
            f"expected={review_mode}, actual={data.get('skill_review_mode')}"
        )
    return data, {
        "method": "POST",
        "path": "/api/v1/resumes/parse",
        "status_code": response.status_code,
        "request": {
            "file_name": input_path.name,
            "media_type": media_type,
            "skill_review_mode": review_mode,
        },
        "response": payload,
    }


def wait_for_result(
    client: TestClient,
    *,
    resume_id: str,
    review_mode: ReviewMode,
    timeout_seconds: float,
    poll_interval: float,
) -> tuple[dict[str, Any], int, list[dict[str, Any]]]:
    deadline = time.monotonic() + timeout_seconds
    attempts = 0
    records: list[dict[str, Any]] = []
    while True:
        attempts += 1
        path = f"/api/v1/resumes/{resume_id}"
        response = client.get(path)
        data, payload = _require_success_data(
            response,
            operation="查询简历解析结果",
            accepted_statuses={200},
        )
        records.append(
            {
                "method": "GET",
                "path": path,
                "status_code": response.status_code,
                "response": payload,
            }
        )
        if data.get("skill_review_mode") != review_mode:
            raise ResumeE2EError(
                "解析结果中的 skill_review_mode 不匹配: "
                f"expected={review_mode}, actual={data.get('skill_review_mode')}"
            )
        parse_status = data.get("parse_status")
        if parse_status in TERMINAL_PARSE_STATUSES:
            if parse_status != "succeeded":
                raise ResumeE2EError(
                    f"简历解析终态为 {parse_status!r}: {data.get('failure')}"
                )
            return data, attempts, records
        if time.monotonic() >= deadline:
            raise ResumeE2EError(f"等待简历解析超时，最后状态为 {parse_status!r}")
        time.sleep(poll_interval)


def list_review_candidates_for_resume(
    client: TestClient,
    *,
    resume_id: str,
) -> tuple[list[dict[str, Any]], list[dict[str, Any]]]:
    page = 1
    matches: list[dict[str, Any]] = []
    records: list[dict[str, Any]] = []
    while True:
        path = "/api/v1/resume-skill-candidates"
        response = client.get(path, params={"page": page, "page_size": 100})
        data, payload = _require_success_data(
            response,
            operation="查询简历技能审核队列",
            accepted_statuses={200},
        )
        records.append(
            {
                "method": "GET",
                "path": path,
                "query": {"page": page, "page_size": 100},
                "status_code": response.status_code,
                "response": payload,
            }
        )
        items = data.get("items")
        if not isinstance(items, list):
            raise ResumeE2EError("审核队列响应缺少 items 数组")
        for item in items:
            if not isinstance(item, dict):
                continue
            evidence = item.get("evidence_examples")
            if isinstance(evidence, list) and any(
                isinstance(example, Mapping) and example.get("resume_id") == resume_id
                for example in evidence
            ):
                matches.append(item)
        if data.get("has_next") is not True:
            return matches, records
        page += 1


def verify_review_mode(
    *,
    review_mode: ReviewMode,
    result: Mapping[str, Any],
    candidates: Sequence[Mapping[str, Any]],
) -> dict[str, Any]:
    profile = result.get("candidate_profile")
    if not isinstance(profile, Mapping):
        raise ResumeE2EError("成功结果缺少 candidate_profile")
    skills = profile.get("skills")
    if not isinstance(skills, list):
        raise ResumeE2EError("成功结果缺少 skills 数组")
    needs_review = [
        skill
        for skill in skills
        if isinstance(skill, Mapping)
        and skill.get("resolution_status") == "needs_review"
    ]
    if review_mode == "manual":
        candidate_names = {
            "".join(str(item.get("proposed_name", "")).split()).casefold()
            for item in candidates
        }
        missing_candidates = [
            skill.get("skill_name")
            for skill in needs_review
            if "".join(str(skill.get("skill_name", "")).split()).casefold()
            not in candidate_names
        ]
        if missing_candidates:
            raise ResumeE2EError(
                f"manual 模式的待审核技能未进入审核队列: {missing_candidates}"
            )
    else:
        if candidates:
            raise ResumeE2EError("skip 模式仍为本次简历创建了审核候选")
        if needs_review:
            raise ResumeE2EError("skip 模式结果中仍存在 needs_review 技能")
    return {
        "review_mode": review_mode,
        "skill_count": len(skills),
        "needs_review_skill_count": len(needs_review),
        "review_candidate_count": len(candidates),
        "review_candidate_ids": [item.get("candidate_id") for item in candidates],
        "passed": True,
    }


def run_resume_e2e(
    args: argparse.Namespace,
    *,
    review_mode: ReviewMode,
    run_id: str,
    output_dir: Path,
) -> dict[str, Any]:
    from artifex.main import create_app

    started_at = datetime.now().astimezone()
    started = time.monotonic()
    input_path, media_type = resolve_input(args.input)
    report: dict[str, Any] = {
        "format": "artifex-resume-e2e-report-v2",
        "run_id": run_id,
        "status": "running",
        "skill_review_mode": review_mode,
        "started_at": started_at,
        "input": {
            "path": str(input_path),
            "file_name": input_path.name,
            "suffix": input_path.suffix.casefold(),
            "size_bytes": input_path.stat().st_size,
        },
    }
    transcript: list[dict[str, Any]] = []
    write_json(output_dir / "report.json", report)
    with TestClient(create_app()) as client:
        health, health_record = request_health(client)
        transcript.append(health_record)
        accepted, accepted_record = submit_resume(
            client,
            input_path=input_path,
            media_type=media_type,
            review_mode=review_mode,
        )
        transcript.append(accepted_record)
        resume_id = accepted.get("resume_id")
        if not isinstance(resume_id, str) or not resume_id:
            raise ResumeE2EError("解析受理响应缺少 resume_id")
        result, poll_attempts, poll_records = wait_for_result(
            client,
            resume_id=resume_id,
            review_mode=review_mode,
            timeout_seconds=args.timeout_seconds,
            poll_interval=args.poll_interval,
        )
        transcript.extend(poll_records)
        candidates, candidate_records = list_review_candidates_for_resume(
            client,
            resume_id=resume_id,
        )
        transcript.extend(candidate_records)
        verification = verify_review_mode(
            review_mode=review_mode,
            result=result,
            candidates=candidates,
        )

    report.update(
        {
            "status": "succeeded",
            "health": health,
            "accepted": accepted,
            "resume_id": resume_id,
            "result": result,
            "review_candidates": candidates,
            "verification": verification,
            "poll_attempts": poll_attempts,
            "duration_seconds": round(time.monotonic() - started, 3),
            "finished_at": datetime.now().astimezone(),
            "api_transcript_file": "api_transcript.json",
        }
    )
    write_json(output_dir / "api_transcript.json", {"requests": transcript})
    write_json(output_dir / "report.json", report)
    return report


def main(
    review_mode: ReviewMode,
    argv: Sequence[str] | None = None,
) -> int:
    args = parse_args(argv, review_mode=review_mode)
    run_id = make_run_id()
    output_dir: Path | None = None
    report: dict[str, Any] = {}
    try:
        settings = Settings()
        assert_non_production(settings.environment)
        input_path, _ = resolve_input(args.input)
        output_dir = create_output_directory(args.output_root, run_id)
        print(f"[mode] {review_mode}")
        print(f"[input] {input_path}")
        print(f"[output] {output_dir}")
        report = run_resume_e2e(
            args,
            review_mode=review_mode,
            run_id=run_id,
            output_dir=output_dir,
        )
    except Exception as error:
        if output_dir is not None:
            existing_report_path = output_dir / "report.json"
            if existing_report_path.is_file():
                try:
                    loaded_report = json.loads(
                        existing_report_path.read_text(encoding="utf-8")
                    )
                except (OSError, json.JSONDecodeError):
                    loaded_report = {}
                if isinstance(loaded_report, dict):
                    report = loaded_report
            report.update(
                {
                    "format": "artifex-resume-e2e-report-v2",
                    "run_id": run_id,
                    "status": "failed",
                    "skill_review_mode": review_mode,
                    "finished_at": datetime.now().astimezone(),
                    "error": {
                        "type": type(error).__name__,
                        "message": str(error),
                        "traceback": traceback.format_exc(),
                    },
                }
            )
            write_json(output_dir / "report.json", report)
            print(
                f"诊断报告：{output_dir / 'report.json'}",
                file=sys.stderr,
            )
        print(
            f"简历 E2E 失败：{type(error).__name__}: {error}",
            file=sys.stderr,
        )
        return 1

    verification = report["verification"]
    print(
        "简历 E2E 通过："
        f"技能 {verification['skill_count']} 个，"
        f"待审核 {verification['needs_review_skill_count']} 个，"
        f"审核候选 {verification['review_candidate_count']} 个。"
    )
    print(f"完整报告：{output_dir / 'report.json'}")
    return 0


__all__ = [
    "ResumeE2EError",
    "assert_non_production",
    "create_output_directory",
    "main",
    "make_run_id",
    "parse_args",
    "resolve_input",
    "run_resume_e2e",
    "verify_review_mode",
]
