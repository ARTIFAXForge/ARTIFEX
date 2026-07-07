#!/usr/bin/env python3
"""Send GitHub project change notifications to a Feishu webhook."""

from __future__ import annotations

import base64
import hashlib
import hmac
import json
import os
import sys
import time
import urllib.error
import urllib.request
from collections.abc import Mapping
from typing import Any


MAX_COMMITS = 10
MAX_FILES_PER_KIND = 20


ACTION_TEXT = {
    "opened": "已创建",
    "edited": "已编辑",
    "deleted": "已删除",
    "closed": "已关闭",
    "reopened": "已重新打开",
    "assigned": "已分配负责人",
    "unassigned": "已取消负责人",
    "labeled": "已添加标签",
    "unlabeled": "已移除标签",
    "synchronize": "源分支有新提交",
    "ready_for_review": "已标记为可审查",
    "converted_to_draft": "已转为草稿",
    "review_requested": "已请求审查",
    "review_request_removed": "已取消审查请求",
    "created": "已创建",
    "submitted": "已提交",
    "dismissed": "已撤销",
    "published": "已发布",
    "released": "已发布",
    "prereleased": "已发布预发行版",
}


def one_line(value: Any, limit: int = 240) -> str:
    text = " ".join(str(value or "").replace("\r", "\n").split())
    if len(text) <= limit:
        return text
    return f"{text[: limit - 1]}..."


def action_text(action: str | None) -> str:
    return ACTION_TEXT.get(action or "", action or "状态已更新")


def env_value(env: Mapping[str, str], key: str, default: str = "") -> str:
    return env.get(key) or default


def run_url(env: Mapping[str, str]) -> str:
    server = env_value(env, "GITHUB_SERVER_URL", "https://github.com")
    repo = env_value(env, "GITHUB_REPOSITORY", "")
    run_id = env_value(env, "GITHUB_RUN_ID", "")
    if not repo or not run_id:
        return ""
    return f"{server}/{repo}/actions/runs/{run_id}"


def sender(event: Mapping[str, Any], env: Mapping[str, str]) -> str:
    return (
        (event.get("sender") or {}).get("login")
        or (event.get("pusher") or {}).get("name")
        or env_value(env, "GITHUB_ACTOR", "unknown")
    )


def collect_files(commits: list[Mapping[str, Any]], kind: str) -> list[str]:
    files: list[str] = []
    seen = set()
    for commit in commits:
        for path in commit.get(kind) or []:
            if path not in seen:
                seen.add(path)
                files.append(path)
            if len(files) >= MAX_FILES_PER_KIND:
                return files
    return files


def append_file_summary(lines: list[str], commits: list[Mapping[str, Any]]) -> None:
    file_groups = [
        ("新增", collect_files(commits, "added")),
        ("修改", collect_files(commits, "modified")),
        ("删除", collect_files(commits, "removed")),
    ]
    for label, files in file_groups:
        if files:
            lines.append(f"{label}: {', '.join(files)}")


def build_push_message(event: Mapping[str, Any], env: Mapping[str, str]) -> str:
    ref = str(event.get("ref") or "")
    branch = ref.removeprefix("refs/heads/") or ref or "unknown"
    commits = event.get("commits") or []
    if not isinstance(commits, list):
        commits = []
    total = event.get("size") if isinstance(event.get("size"), int) else len(commits)

    lines = [
        "GitHub 项目变动通知",
        "事件: push",
        f"仓库: {env_value(env, 'GITHUB_REPOSITORY', 'unknown')}",
        f"分支: {branch}",
        f"推送者: {sender(event, env)}",
        f"提交数: {total}",
    ]
    if event.get("forced"):
        lines.append("类型: force push")
    if event.get("deleted"):
        lines.append("类型: 分支删除")

    if commits:
        lines.append("提交记录:")
        for commit in commits[:MAX_COMMITS]:
            short_sha = str(commit.get("id") or "")[:7] or "unknown"
            message = one_line(commit.get("message"), 160)
            author = (commit.get("author") or {}).get("name") or "unknown"
            lines.append(f"- {short_sha} {message} ({author})")
        if total > MAX_COMMITS:
            lines.append(f"- 其余 {total - MAX_COMMITS} 个提交未展开")
        append_file_summary(lines, commits)
    else:
        lines.append("提交记录: 本次事件没有提交明细，可能是分支创建、删除或强制回退。")

    if event.get("compare"):
        lines.append(f"查看变更: {event['compare']}")
    return "\n".join(lines)


def build_pull_request_message(event_name: str, event: Mapping[str, Any], env: Mapping[str, str]) -> str:
    pr = event.get("pull_request") or {}
    lines = [
        "GitHub 项目变动通知",
        f"事件: {event_name}",
        f"仓库: {env_value(env, 'GITHUB_REPOSITORY', 'unknown')}",
        f"动作: {action_text(event.get('action'))}",
        f"PR: #{pr.get('number') or event.get('number')} {one_line(pr.get('title'), 180)}",
        f"作者: {(pr.get('user') or {}).get('login') or sender(event, env)}",
        f"分支: {(pr.get('head') or {}).get('ref', 'unknown')} -> {(pr.get('base') or {}).get('ref', 'unknown')}",
    ]
    if pr.get("merged") is True:
        lines.append("合并状态: 已合并")
    for key, label in (("commits", "提交数"), ("changed_files", "变更文件数"), ("additions", "新增行"), ("deletions", "删除行")):
        if pr.get(key) is not None:
            lines.append(f"{label}: {pr[key]}")
    if pr.get("html_url"):
        lines.append(f"查看 PR: {pr['html_url']}")
    return "\n".join(lines)


def build_issue_message(event: Mapping[str, Any], env: Mapping[str, str]) -> str:
    issue = event.get("issue") or {}
    lines = [
        "GitHub 项目变动通知",
        "事件: issues",
        f"仓库: {env_value(env, 'GITHUB_REPOSITORY', 'unknown')}",
        f"动作: {action_text(event.get('action'))}",
        f"Issue: #{issue.get('number')} {one_line(issue.get('title'), 180)}",
        f"处理人: {sender(event, env)}",
    ]
    if issue.get("html_url"):
        lines.append(f"查看 Issue: {issue['html_url']}")
    return "\n".join(lines)


def build_comment_message(event_name: str, event: Mapping[str, Any], env: Mapping[str, str]) -> str:
    comment = event.get("comment") or {}
    issue = event.get("issue") or {}
    pr = event.get("pull_request") or {}
    target = issue or pr
    title = target.get("title") or ""
    number = target.get("number") or ""
    lines = [
        "GitHub 项目变动通知",
        f"事件: {event_name}",
        f"仓库: {env_value(env, 'GITHUB_REPOSITORY', 'unknown')}",
        f"动作: {action_text(event.get('action'))}",
        f"对象: #{number} {one_line(title, 180)}",
        f"评论人: {(comment.get('user') or {}).get('login') or sender(event, env)}",
        f"内容: {one_line(comment.get('body'), 220)}",
    ]
    if comment.get("html_url"):
        lines.append(f"查看评论: {comment['html_url']}")
    return "\n".join(lines)


def build_review_message(event: Mapping[str, Any], env: Mapping[str, str]) -> str:
    review = event.get("review") or {}
    pr = event.get("pull_request") or {}
    lines = [
        "GitHub 项目变动通知",
        "事件: pull_request_review",
        f"仓库: {env_value(env, 'GITHUB_REPOSITORY', 'unknown')}",
        f"动作: {action_text(event.get('action'))}",
        f"PR: #{pr.get('number')} {one_line(pr.get('title'), 180)}",
        f"审查人: {(review.get('user') or {}).get('login') or sender(event, env)}",
        f"状态: {review.get('state') or 'unknown'}",
    ]
    if review.get("html_url"):
        lines.append(f"查看 Review: {review['html_url']}")
    return "\n".join(lines)


def build_release_message(event: Mapping[str, Any], env: Mapping[str, str]) -> str:
    release = event.get("release") or {}
    lines = [
        "GitHub 项目变动通知",
        "事件: release",
        f"仓库: {env_value(env, 'GITHUB_REPOSITORY', 'unknown')}",
        f"动作: {action_text(event.get('action'))}",
        f"版本: {release.get('tag_name') or release.get('name') or 'unknown'}",
        f"发布者: {(release.get('author') or {}).get('login') or sender(event, env)}",
    ]
    if release.get("html_url"):
        lines.append(f"查看 Release: {release['html_url']}")
    return "\n".join(lines)


def build_ref_message(event_name: str, event: Mapping[str, Any], env: Mapping[str, str]) -> str:
    return "\n".join(
        [
            "GitHub 项目变动通知",
            f"事件: {event_name}",
            f"仓库: {env_value(env, 'GITHUB_REPOSITORY', 'unknown')}",
            f"引用类型: {event.get('ref_type') or 'unknown'}",
            f"引用名称: {event.get('ref') or 'unknown'}",
            f"操作人: {sender(event, env)}",
        ]
    )


def build_message(event_name: str, event: Mapping[str, Any], env: Mapping[str, str]) -> str:
    if event_name == "push":
        message = build_push_message(event, env)
    elif event_name in {"pull_request", "pull_request_target"}:
        message = build_pull_request_message(event_name, event, env)
    elif event_name == "issues":
        message = build_issue_message(event, env)
    elif event_name in {"issue_comment", "pull_request_review_comment"}:
        message = build_comment_message(event_name, event, env)
    elif event_name == "pull_request_review":
        message = build_review_message(event, env)
    elif event_name == "release":
        message = build_release_message(event, env)
    elif event_name in {"create", "delete"}:
        message = build_ref_message(event_name, event, env)
    else:
        message = "\n".join(
            [
                "GitHub 项目变动通知",
                f"事件: {event_name}",
                f"仓库: {env_value(env, 'GITHUB_REPOSITORY', 'unknown')}",
                f"操作人: {sender(event, env)}",
            ]
        )

    workflow_url = run_url(env)
    if workflow_url:
        message = f"{message}\nActions: {workflow_url}"
    return message


def feishu_signature(secret: str, timestamp: str) -> str:
    string_to_sign = f"{timestamp}\n{secret}".encode("utf-8")
    digest = hmac.new(string_to_sign, b"", hashlib.sha256).digest()
    return base64.b64encode(digest).decode("utf-8")


def build_feishu_payload(message: str, secret: str = "") -> dict[str, Any]:
    payload: dict[str, Any] = {
        "msg_type": "text",
        "content": {"text": message},
    }
    if secret:
        timestamp = str(int(time.time()))
        payload["timestamp"] = timestamp
        payload["sign"] = feishu_signature(secret, timestamp)
    return payload


def post_to_feishu(webhook: str, payload: Mapping[str, Any]) -> None:
    data = json.dumps(payload, ensure_ascii=False).encode("utf-8")
    request = urllib.request.Request(
        webhook,
        data=data,
        headers={"Content-Type": "application/json; charset=utf-8"},
        method="POST",
    )
    try:
        with urllib.request.urlopen(request, timeout=15) as response:
            body = response.read().decode("utf-8", errors="replace")
            if response.status >= 400:
                raise RuntimeError(f"Feishu webhook returned HTTP {response.status}: {body}")
            print(f"Feishu webhook accepted notification: HTTP {response.status}")
    except urllib.error.HTTPError as exc:
        body = exc.read().decode("utf-8", errors="replace")
        raise RuntimeError(f"Feishu webhook returned HTTP {exc.code}: {body}") from exc
    except urllib.error.URLError as exc:
        raise RuntimeError(f"Failed to reach Feishu webhook: {exc.reason}") from exc


def load_event(path: str) -> dict[str, Any]:
    with open(path, "r", encoding="utf-8") as handle:
        data = json.load(handle)
    if not isinstance(data, dict):
        raise ValueError("GitHub event payload must be a JSON object.")
    return data


def main() -> int:
    webhook = os.environ.get("FEISHU_WEBHOOK", "").strip()
    if not webhook:
        print("FEISHU_WEBHOOK is not configured; skipping Feishu notification.")
        return 0

    event_name = os.environ.get("GITHUB_EVENT_NAME", "unknown")
    event_path = os.environ.get("GITHUB_EVENT_PATH", "")
    if not event_path:
        print("GITHUB_EVENT_PATH is missing; cannot build notification.", file=sys.stderr)
        return 1

    try:
        event = load_event(event_path)
        message = build_message(event_name, event, os.environ)
        payload = build_feishu_payload(message, os.environ.get("FEISHU_SECRET", "").strip())
        post_to_feishu(webhook, payload)
    except Exception as exc:
        print(str(exc), file=sys.stderr)
        return 1
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
