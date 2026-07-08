#!/usr/bin/env python3
"""Gate OpenCodeReview JSON results for PR auto-merge."""

from __future__ import annotations

import argparse
import json
import os
import sys
import urllib.error
import urllib.request
from collections.abc import Iterable, Mapping
from pathlib import Path
from typing import Any


COMMENT_MARKER = "<!-- artifex-ai-review-gate -->"
BLOCKING_CATEGORIES = {
    "bug",
    "security",
    "test",
    "breaking",
    "breaking_change",
    "breaking-change",
    "compatibility",
}
BLOCKING_SEVERITIES = {"critical", "high"}
FINDING_KEYS = ("comments", "reviews", "issues", "findings", "results", "items")
MAX_RENDERED_FINDINGS = 20


class GateInputError(RuntimeError):
    """Raised when the OCR JSON output cannot be evaluated safely."""


class ReviewFinding:
    def __init__(
        self,
        path: str,
        line: str,
        category: str,
        severity: str,
        content: str,
    ) -> None:
        self.path = path
        self.line = line
        self.category = category
        self.severity = severity
        self.content = content

    @property
    def location(self) -> str:
        if self.path and self.line:
            return f"{self.path}:{self.line}"
        return self.path or "unknown location"


class GateResult:
    def __init__(
        self,
        blocking_findings: list[ReviewFinding],
        non_blocking_findings: list[ReviewFinding],
    ) -> None:
        self.blocking_findings = blocking_findings
        self.non_blocking_findings = non_blocking_findings
        self.markdown = build_markdown(blocking_findings, non_blocking_findings)

    @property
    def passed(self) -> bool:
        return not self.blocking_findings


def normalize_text(value: Any) -> str:
    return " ".join(str(value or "").split())


def normalize_label(value: Any) -> str:
    return normalize_text(value).lower().replace(" ", "_")


def is_finding(value: Mapping[str, Any]) -> bool:
    return bool(value.get("category") or value.get("severity")) and bool(
        value.get("content") or value.get("message") or value.get("body")
    )


def walk_findings(value: Any) -> Iterable[Mapping[str, Any]]:
    stack = [value]
    while stack:
        current = stack.pop()
        if isinstance(current, list):
            stack.extend(reversed(current))
            continue

        if not isinstance(current, dict):
            continue

        if is_finding(current):
            yield current

        nested_values = [current[key] for key in FINDING_KEYS if key in current]
        if "result" in current:
            nested_values.append(current["result"])
        stack.extend(reversed(nested_values))


def to_finding(raw: Mapping[str, Any]) -> ReviewFinding:
    line = raw.get("start_line") or raw.get("line") or raw.get("end_line") or ""
    return ReviewFinding(
        path=normalize_text(raw.get("path") or raw.get("file") or raw.get("filename")),
        line=normalize_text(line),
        category=normalize_label(raw.get("category") or "other"),
        severity=normalize_label(raw.get("severity") or "low"),
        content=normalize_text(raw.get("content") or raw.get("message") or raw.get("body")),
    )


def is_blocking(finding: ReviewFinding) -> bool:
    return finding.category in BLOCKING_CATEGORIES and finding.severity in BLOCKING_SEVERITIES


def evaluate_review(data: Any) -> GateResult:
    findings = [to_finding(raw) for raw in walk_findings(data)]
    blocking = [finding for finding in findings if is_blocking(finding)]
    non_blocking = [finding for finding in findings if not is_blocking(finding)]
    return GateResult(blocking, non_blocking)


def load_review_json(path: Path) -> Any:
    try:
        with path.open("r", encoding="utf-8") as handle:
            return json.load(handle)
    except FileNotFoundError as exc:
        raise GateInputError(f"OCR output file does not exist: {path}") from exc
    except json.JSONDecodeError as exc:
        raise GateInputError(f"OCR output is not valid JSON: {exc}") from exc


def render_findings(title: str, findings: list[ReviewFinding]) -> list[str]:
    lines = [f"### {title} ({len(findings)})"]
    if not findings:
        lines.append("- 无")
        return lines

    for finding in findings[:MAX_RENDERED_FINDINGS]:
        lines.append(
            f"- `{finding.location}` [{finding.category} / {finding.severity}] {finding.content}"
        )
    remaining = len(findings) - MAX_RENDERED_FINDINGS
    if remaining > 0:
        lines.append(f"- {remaining} additional finding(s) omitted from this summary.")
    return lines


def build_markdown(
    blocking_findings: list[ReviewFinding], non_blocking_findings: list[ReviewFinding]
) -> str:
    status = (
        "发现阻塞性 AI Review 问题。"
        if blocking_findings
        else "未发现阻塞性 AI Review 问题。"
    )
    lines = [
        COMMENT_MARKER,
        "## AI Review 门禁",
        "",
        status,
        "",
        "阻塞策略：仅当 AI Review 发现 high 或 critical 级别的 bug、安全风险、破坏性变更或关键测试缺失时阻塞合并。风格建议和低严重级别意见只评论，不阻塞。",
        "",
        *render_findings("阻塞问题", blocking_findings),
        "",
        *render_findings("非阻塞问题", non_blocking_findings),
        "",
    ]
    return "\n".join(lines)


def write_summary(path: Path, result: GateResult) -> None:
    with path.open("a", encoding="utf-8") as handle:
        handle.write(result.markdown)
        handle.write("\n")


def github_request(url: str, token: str, method: str = "GET", payload: Mapping[str, Any] | None = None) -> Any:
    data = None
    if payload is not None:
        data = json.dumps(payload).encode("utf-8")
    request = urllib.request.Request(
        url,
        data=data,
        method=method,
        headers={
            "Accept": "application/vnd.github+json",
            "Authorization": f"Bearer {token}",
            "Content-Type": "application/json",
            "X-GitHub-Api-Version": "2022-11-28",
        },
    )
    with urllib.request.urlopen(request, timeout=20) as response:
        body = response.read().decode("utf-8")
        if not body:
            return None
        try:
            return json.loads(body)
        except json.JSONDecodeError as exc:
            raise GateInputError("GitHub API returned a non-JSON response.") from exc


def post_or_update_pr_comment(repo: str, pr_number: str, token: str, body: str) -> None:
    base_url = f"https://api.github.com/repos/{repo}/issues/{pr_number}/comments"
    comments = github_request(base_url, token)
    if not isinstance(comments, list):
        raise RuntimeError("GitHub comments API returned an unexpected response.")

    for comment in comments:
        if isinstance(comment, dict) and COMMENT_MARKER in str(comment.get("body") or ""):
            github_request(str(comment["url"]), token, method="PATCH", payload={"body": body})
            return
    github_request(base_url, token, method="POST", payload={"body": body})


def parse_args() -> argparse.Namespace:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--input", required=True, type=Path, help="Path to OCR JSON output.")
    parser.add_argument(
        "--comment",
        action="store_true",
        help="Create or update a PR comment using GITHUB_TOKEN.",
    )
    parser.add_argument(
        "--fail-on-blocking",
        action="store_true",
        help="Exit non-zero when blocking findings are present.",
    )
    return parser.parse_args()


def main() -> int:
    args = parse_args()
    try:
        result = evaluate_review(load_review_json(args.input))
        summary_path = os.environ.get("GITHUB_STEP_SUMMARY")
        if summary_path:
            write_summary(Path(summary_path), result)

        print(result.markdown)

        if args.comment:
            repo = os.environ.get("GITHUB_REPOSITORY", "")
            pr_number = os.environ.get("PR_NUMBER", "")
            token = os.environ.get("GITHUB_TOKEN", "")
            if not repo or not pr_number or not token:
                raise GateInputError("GITHUB_REPOSITORY, PR_NUMBER, and GITHUB_TOKEN are required for comments.")
            post_or_update_pr_comment(repo, pr_number, token, result.markdown)

        return 1 if args.fail_on_blocking and not result.passed else 0
    except (GateInputError, RuntimeError, OSError, urllib.error.URLError) as exc:
        print(f"AI review gate failed closed: {exc}", file=sys.stderr)
        return 1


if __name__ == "__main__":
    raise SystemExit(main())
