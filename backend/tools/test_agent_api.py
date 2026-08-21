#!/usr/bin/env python3
"""测试 Agent HTTP API 及其 WebSocket 下行通道。

默认测试套件为只读模式。它会检查依赖项健康状态、Agent 的所有
OpenAPI 操作、响应/错误封装格式、分页边界、无效身份认证、
Workspace 隔离、WebSocket 游标处理、仅允许下行通信的限制，
以及访问未知资源时的错误处理。

添加 ``--exercise-heartbeat`` 参数，可以等待并测试 30 秒一次的
WebSocket 心跳。

写入测试套件需要显式启用，因为它会在所选 Workspace 中创建并
持久化 Agent session、Run、message、event 以及控制回执:

    uv run python tools/test_agent_api.py --write --confirm-write

如果要测试端到端的结构化输入场景，请再添加 ``--exercise-input``。
该测试会等待状态进入 ``waiting_input``，读取持久化的输入请求，
通过 HTTP 提交答案，并验证答案提交的幂等性。

该过程可能会调用已配置的 LLM，因此只应在专门用于冒烟测试数据的
Workspace 中运行。
全量测试：
    uv run python tools/test_agent_api.py \
    --write \
    --confirm-write \
    --exercise-input \
    --exercise-heartbeat
"""

from __future__ import annotations

import argparse
import asyncio
import json
import sys
import time
from dataclasses import dataclass
from typing import Any
from urllib.parse import urlencode, urlsplit, urlunsplit
from uuid import uuid4

import httpx2
from websockets.asyncio.client import connect as async_connect
from websockets.exceptions import ConnectionClosed
from websockets.sync.client import connect


AGENT_HTTP_PATHS = {
    "/api/v1/agent/actions/{action_id}",
    "/api/v1/agent/actions/{action_id}/decision",
    "/api/v1/agent/sessions",
    "/api/v1/agent/sessions/{session_id}/messages",
    "/api/v1/agent/sessions/{session_id}/runs",
    "/api/v1/agent/runs/{run_id}",
    "/api/v1/agent/runs/{run_id}/messages",
    "/api/v1/agent/runs/{run_id}/events",
    "/api/v1/agent/runs/{run_id}/pause",
    "/api/v1/agent/runs/{run_id}/resume",
    "/api/v1/agent/runs/{run_id}/cancel",
    "/api/v1/agent/events",
}
EXPECTED_AGENT_OPERATIONS = {
    "/api/v1/agent/actions/{action_id}": ("get", "getAgentAction", 200),
    "/api/v1/agent/actions/{action_id}/decision": (
        "post",
        "decideAgentAction",
        202,
    ),
    "/api/v1/agent/sessions": ("post", "createAgentSession", 201),
    "/api/v1/agent/sessions/{session_id}/messages": (
        "get",
        "listAgentSessionMessages",
        200,
    ),
    "/api/v1/agent/sessions/{session_id}/runs": ("post", "createAgentRun", 202),
    "/api/v1/agent/runs/{run_id}": ("get", "getAgentRun", 200),
    "/api/v1/agent/runs/{run_id}/messages": (
        "post",
        "submitAgentRunMessage",
        202,
    ),
    "/api/v1/agent/runs/{run_id}/events": (
        "get",
        "listAgentRunEvents",
        200,
    ),
    "/api/v1/agent/runs/{run_id}/pause": ("post", "pauseAgentRun", 202),
    "/api/v1/agent/runs/{run_id}/resume": ("post", "resumeAgentRun", 202),
    "/api/v1/agent/runs/{run_id}/cancel": ("post", "cancelAgentRun", 202),
    "/api/v1/agent/events": ("get", "listAgentWorkspaceEvents", 200),
}
AGENT_EVENT_TYPES = {
    "run.created",
    "run.started",
    "run.progress",
    "run.tool_called",
    "run.tool_result",
    "run.retry_scheduled",
    "run.input_requested",
    "run.input_received",
    "run.action_requested",
    "run.action_decided",
    "run.tool_succeeded",
    "run.tool_failed",
    "run.pause_requested",
    "run.pause_cancelled",
    "run.paused",
    "run.resumed",
    "run.cancel_requested",
    "run.cancelled",
    "run.completed",
    "run.failed",
    "run.manual_repair",
    "run.manual_repair_summary",
}
TERMINAL_STATUSES = {"completed", "failed", "manual_repair", "cancelled"}


@dataclass
class CheckResult:
    label: str
    state: str
    detail: str


class AgentApiSmoke:
    def __init__(self, args: argparse.Namespace) -> None:
        self.args = args
        self.base_url = args.base_url.rstrip("/")
        self.workspace_id = args.workspace_id
        self.results: list[CheckResult] = []
        self.last_request_error: str | None = None
        headers = {"X-Workspace-ID": self.workspace_id}
        if args.cookie:
            headers["Cookie"] = args.cookie
        if args.csrf_token:
            headers["X-CSRF-Token"] = args.csrf_token
        self.client = httpx2.AsyncClient(
            base_url=self.base_url,
            headers=headers,
            timeout=args.timeout,
            follow_redirects=False,
            trust_env=False,
        )

        parsed = urlsplit(self.base_url)
        self.root_url = urlunsplit(
            (parsed.scheme, parsed.netloc, "", "", "")
        )
        ws_scheme = {"http": "ws", "https": "wss"}.get(parsed.scheme)
        if ws_scheme is None:
            raise ValueError("--base-url must use http:// or https://")
        self.ws_root = urlunsplit(
            (ws_scheme, parsed.netloc, parsed.path, "", "")
        )
        self.origin = args.origin or urlunsplit(
            (parsed.scheme, parsed.netloc, "", "", "")
        )

    def record(self, label: str, state: str, detail: str) -> None:
        self.results.append(CheckResult(label, state, detail))
        marker = {"pass": "PASS", "fail": "FAIL", "skip": "SKIP"}[state]
        print(f"[{marker}] {label}: {detail}")

    def verify(self, label: str, condition: bool, detail: str) -> None:
        self.record(label, "pass" if condition else "fail", detail)

    def skip(self, label: str, detail: str) -> None:
        self.record(label, "skip", detail)

    async def request(
        self,
        method: str,
        path: str,
        *,
        params: dict[str, Any] | None = None,
        body: dict[str, Any] | None = None,
        headers: dict[str, str] | None = None,
    ) -> httpx2.Response | None:
        self.last_request_error = None
        try:
            return await self.client.request(
                method,
                path,
                params=params,
                json=body,
                headers=headers,
            )
        except Exception as error:  # pragma: no cover - depends on live network
            self.last_request_error = f"{type(error).__name__}: {error}"
            return None

    @staticmethod
    def response_body(response: httpx2.Response | None) -> Any:
        if response is None or not response.content:
            return None
        try:
            return response.json()
        except (ValueError, json.JSONDecodeError):
            return response.text[:400]

    @staticmethod
    def compact(value: Any, limit: int = 500) -> str:
        if value is None:
            return ""
        try:
            text = json.dumps(value, ensure_ascii=False, default=str)
        except (TypeError, ValueError):
            text = str(value)
        return text if len(text) <= limit else f"{text[:limit]}..."

    async def expect_status(
        self,
        label: str,
        method: str,
        path: str,
        expected: set[int],
        *,
        params: dict[str, Any] | None = None,
        body: dict[str, Any] | None = None,
        headers: dict[str, str] | None = None,
    ) -> tuple[httpx2.Response | None, Any]:
        response = await self.request(
            method,
            path,
            params=params,
            body=body,
            headers=headers,
        )
        if response is None:
            self.record(
                label,
                "fail",
                self.last_request_error or "request failed or service unreachable",
            )
            return None, None

        payload = self.response_body(response)
        ok = response.status_code in expected
        expected_text = ",".join(str(code) for code in sorted(expected))
        detail = f"{method} {path} -> {response.status_code} (expected {expected_text})"
        if not ok:
            detail += f" body={self.compact(payload)}"
        self.record(label, "pass" if ok else "fail", detail)
        return response, payload

    async def expect_error(
        self,
        label: str,
        method: str,
        path: str,
        status_code: int,
        error_code: str,
        *,
        params: dict[str, Any] | None = None,
        body: dict[str, Any] | None = None,
        headers: dict[str, str] | None = None,
    ) -> Any:
        _, payload = await self.expect_status(
            label,
            method,
            path,
            {status_code},
            params=params,
            body=body,
            headers=headers,
        )
        error = payload.get("error", {}) if isinstance(payload, dict) else {}
        self.verify(
            f"{label} error envelope",
            isinstance(payload, dict)
            and payload.get("success") is False
            and payload.get("data") is None
            and isinstance(error, dict)
            and error.get("code") == error_code,
            self.compact(error),
        )
        return payload

    async def run(self) -> int:
        try:
            if not await self.test_health():
                self.skip(
                    "remaining live API checks",
                    "service preflight failed; stopped to avoid cascading connection errors",
                )
            else:
                await self.test_openapi()
                await self.test_workspace_event_history()
                head_sequence = await self.test_websocket()
                if self.args.exercise_heartbeat:
                    await self.test_websocket_heartbeat(head_sequence)
                else:
                    self.skip(
                        "WebSocket heartbeat",
                        "not requested; add --exercise-heartbeat (waits for the 30s heartbeat interval)",
                    )
                await self.test_http_validation_boundaries()
                await self.test_authentication_boundaries()
                await self.test_unknown_resource_boundaries()

                if self.args.write:
                    await self.test_write_scenario(head_sequence)
                else:
                    self.skip(
                        "write lifecycle",
                        "read-only mode; use --write --confirm-write to create persistent smoke data",
                    )
        finally:
            await self.client.aclose()

        passed = sum(result.state == "pass" for result in self.results)
        failed = sum(result.state == "fail" for result in self.results)
        skipped = sum(result.state == "skip" for result in self.results)
        print(
            f"\nSummary: {passed} passed, {failed} failed, {skipped} skipped"
        )
        return 1 if failed else 0

    async def test_health(self) -> bool:
        health_response, payload = await self.expect_status(
            "API health",
            "GET",
            "/health",
            {200},
        )
        if health_response is None:
            return False
        health = payload.get("data", {}) if isinstance(payload, dict) else {}
        self.verify(
            "API health envelope",
            payload.get("success") is True and health.get("status") == "ok"
            if isinstance(payload, dict)
            else False,
            self.compact(health),
        )

        dependency_response, payload = await self.expect_status(
            "dependency health",
            "GET",
            "/health/dependencies",
            {200},
        )
        if dependency_response is None:
            return True
        data = payload.get("data", {}) if isinstance(payload, dict) else {}
        dependencies = data.get("dependencies", {})
        statuses = {
            name: value.get("status")
            for name, value in dependencies.items()
            if isinstance(value, dict)
        }
        self.verify(
            "all configured dependencies healthy",
            bool(statuses) and all(status == "ok" for status in statuses.values()),
            self.compact(statuses),
        )
        return True

    async def test_openapi(self) -> None:
        _, document = await self.expect_status(
            "runtime OpenAPI",
            "GET",
            f"{self.root_url}/openapi.json",
            {200},
        )
        paths = document.get("paths", {}) if isinstance(document, dict) else {}
        missing = sorted(AGENT_HTTP_PATHS - set(paths))
        self.verify(
            "all Agent HTTP routes registered",
            not missing,
            f"missing={missing}" if missing else f"routes={len(AGENT_HTTP_PATHS)}",
        )
        for path, (method, operation_id, success_status) in EXPECTED_AGENT_OPERATIONS.items():
            operation = paths.get(path, {}).get(method, {}) if isinstance(paths, dict) else {}
            self.verify(
                f"OpenAPI {method.upper()} {path} operation",
                operation.get("operationId") == operation_id
                and str(success_status) in operation.get("responses", {}),
                self.compact(
                    {
                        "operationId": operation.get("operationId"),
                        "responses": sorted(operation.get("responses", {})),
                    }
                ),
            )
            security = operation.get("security")
            self.verify(
                f"OpenAPI {method.upper()} {path} session/workspace security",
                security == [{"SessionCookie": [], "WorkspaceHeader": []}],
                self.compact(security),
            )
        websocket_extension = (
            paths.get("/api/v1/agent/events", {})
            .get("x-websocket", {})
            if isinstance(paths, dict)
            else {}
        )
        self.verify(
            "WebSocket downlink contract published",
            websocket_extension.get("operationId")
            == "streamAgentWorkspaceEvents"
            and websocket_extension.get("direction") == "server-to-client"
            and websocket_extension.get("clientMessages") is False,
            self.compact(websocket_extension),
        )

    async def test_workspace_event_history(self) -> int:
        _, payload = await self.expect_status(
            "workspace event history",
            "GET",
            "/agent/events",
            {200},
            params={"after_sequence": 0, "limit": 100},
        )
        data = payload.get("data", {}) if isinstance(payload, dict) else {}
        items = data.get("items") if isinstance(data, dict) else None
        head = data.get("head_sequence") if isinstance(data, dict) else None
        valid_items = isinstance(items, list) and all(
            isinstance(item, dict)
            and isinstance(item.get("stream_sequence"), int)
            and item.get("stream_sequence", 0) >= 1
            and item.get("event_type") in AGENT_EVENT_TYPES
            for item in items
        )
        sequences = [item["stream_sequence"] for item in items] if valid_items else []
        self.verify(
            "workspace event page shape",
            isinstance(data, dict)
            and isinstance(items, list)
            and isinstance(head, int)
            and head >= 0
            and valid_items,
            f"items={len(items) if isinstance(items, list) else 'invalid'}, head={head}",
        )
        self.verify(
            "workspace event stream sequence ordering",
            sequences == sorted(set(sequences))
            and (not sequences or sequences[-1] <= head)
            and isinstance(data, dict)
            and data.get("next_after_sequence")
            == (sequences[-1] if sequences else data.get("after_sequence")),
            f"sequences={sequences[:10]}, next={data.get('next_after_sequence') if isinstance(data, dict) else None}",
        )
        _, tail_payload = await self.expect_status(
            "workspace event exact-head replay",
            "GET",
            "/agent/events",
            {200},
            params={"after_sequence": head if isinstance(head, int) else 0, "limit": 1},
        )
        tail_data = self._data(tail_payload)
        self.verify(
            "workspace exact-head page is empty",
            isinstance(tail_data, dict)
            and tail_data.get("items") == []
            and tail_data.get("has_more") is False
            and tail_data.get("next_after_sequence") == tail_data.get("after_sequence"),
            self.compact(tail_data),
        )
        await self.collect_pages(
            "workspace event pagination",
            "/agent/events",
            after_sequence=0,
            sequence_field="stream_sequence",
        )
        return head if isinstance(head, int) and head >= 0 else 0

    async def collect_pages(
        self,
        label: str,
        path: str,
        *,
        after_sequence: int,
        sequence_field: str,
    ) -> list[dict[str, Any]]:
        """Read a bounded prefix of a cursor page and verify cursor progress."""

        cursor = after_sequence
        collected: list[dict[str, Any]] = []
        for page_number in range(1, self.args.max_pages + 1):
            _, payload = await self.expect_status(
                f"{label} page {page_number}",
                "GET",
                path,
                {200},
                params={"after_sequence": cursor, "limit": 1},
            )
            data = self._data(payload)
            items = data.get("items", []) if isinstance(data, dict) else []
            page_sequences = [
                item.get(sequence_field)
                for item in items
                if isinstance(item, dict)
            ]
            valid_progress = (
                isinstance(data, dict)
                and isinstance(items, list)
                and all(
                    isinstance(sequence, int) and sequence > cursor
                    for sequence in page_sequences
                )
                and page_sequences == sorted(set(page_sequences))
                and data.get("after_sequence") == cursor
            )
            self.verify(
                f"{label} page {page_number} cursor shape",
                valid_progress,
                f"after={cursor}, sequences={page_sequences}, next={data.get('next_after_sequence') if isinstance(data, dict) else None}",
            )
            collected.extend(
                item for item in items if isinstance(item, dict)
            )
            if not isinstance(data, dict) or data.get("has_more") is not True:
                self.verify(
                    f"{label} page {page_number} terminates consistently",
                    isinstance(data, dict)
                    and data.get("has_more") is False
                    and data.get("next_after_sequence")
                    == (page_sequences[-1] if page_sequences else cursor),
                    self.compact(data),
                )
                return collected
            next_cursor = data.get("next_after_sequence")
            if not isinstance(next_cursor, int) or next_cursor <= cursor:
                self.record(
                    f"{label} cursor progress",
                    "fail",
                    f"invalid next_after_sequence={next_cursor} from cursor={cursor}",
                )
                return collected
            cursor = next_cursor

        self.record(
            f"{label} bounded pagination",
            "skip",
            f"has_more remained true after {self.args.max_pages} pages; increase --max-pages for a full replay",
        )
        return collected

    async def test_websocket(self) -> int:
        ready = await asyncio.to_thread(self._receive_ws_frame, 0)
        ready_ok = (
            isinstance(ready, dict)
            and ready.get("type") == "connection.ready"
            and ready.get("workspace_id") == self.workspace_id
            and isinstance(ready.get("head_sequence"), int)
        )
        self.verify("WebSocket connection.ready", ready_ok, self.compact(ready))
        head = ready.get("head_sequence", 0) if isinstance(ready, dict) else 0

        downlink_ok, downlink_detail = await asyncio.to_thread(
            self._send_business_message_and_expect_close
        )
        self.verify("WebSocket is downlink-only", downlink_ok, downlink_detail)

        # Use a deliberately distant cursor. A concurrent Run may advance the
        # stream between the ready probe and this connection; ``head + 1`` can
        # therefore become valid before the server evaluates it.
        future_cursor = head + 1_000_000
        resync = await asyncio.to_thread(self._receive_ws_frame, future_cursor)
        resync_ok = (
            isinstance(resync, dict)
            and resync.get("type") == "connection.resync_required"
            and resync.get("reason") == "cursor_gap"
            and resync.get("requested_after_sequence") == future_cursor
        )
        self.verify("WebSocket future cursor rejected for resync", resync_ok, self.compact(resync))
        return head

    async def test_websocket_heartbeat(self, head_sequence: int) -> None:
        heartbeat = await asyncio.to_thread(
            self._receive_ws_heartbeat,
            head_sequence,
        )
        self.verify(
            "WebSocket heartbeat frame",
            isinstance(heartbeat, dict)
            and heartbeat.get("type") == "connection.heartbeat"
            and isinstance(heartbeat.get("head_sequence"), int)
            and isinstance(heartbeat.get("sent_at"), str),
            self.compact(heartbeat),
        )

    async def test_http_validation_boundaries(self) -> None:
        missing_session = f"agsess_validation_{uuid4().hex}"
        missing_run = f"agrun_validation_{uuid4().hex}"
        for path in (
            "/agent/events",
            f"/agent/sessions/{missing_session}/messages",
            f"/agent/runs/{missing_run}/events",
        ):
            for params, suffix in (
                ({"after_sequence": -1, "limit": 1}, "negative cursor"),
                ({"after_sequence": 0, "limit": 0}, "zero limit"),
                ({"after_sequence": 0, "limit": 201}, "oversized limit"),
            ):
                await self.expect_error(
                    f"{path} {suffix} validation",
                    "GET",
                    path,
                    400,
                    "VALIDATION_ERROR",
                    params=params,
                )

        await self.expect_error(
            "empty session title validation",
            "POST",
            "/agent/sessions",
            400,
            "VALIDATION_ERROR",
            body={"title": ""},
        )
        await self.expect_error(
            "unknown session extra field validation",
            "POST",
            "/agent/sessions",
            400,
            "VALIDATION_ERROR",
            body={"unexpected": "field"},
        )

        valid_run_body = {
            "workflow_name": "person_job_matching",
            "workflow_version": "1",
            "purpose": "validation smoke",
            "mode": "ask_me",
            "user_message": "validation smoke",
        }
        await self.expect_error(
            "create Run unknown session -> 404",
            "POST",
            f"/agent/sessions/{missing_session}/runs",
            404,
            "AGENT_SESSION_NOT_FOUND",
            body=valid_run_body,
            headers={"Idempotency-Key": f"validation-missing-session-{uuid4().hex}"},
        )
        await self.expect_error(
            "create Run missing required fields",
            "POST",
            f"/agent/sessions/{missing_session}/runs",
            400,
            "VALIDATION_ERROR",
            body={},
            headers={"Idempotency-Key": f"validation-run-{uuid4().hex}"},
        )
        await self.expect_error(
            "create Run unsupported mode validation",
            "POST",
            f"/agent/sessions/{missing_session}/runs",
            400,
            "VALIDATION_ERROR",
            body={**valid_run_body, "mode": "review_for_me"},
            headers={"Idempotency-Key": f"validation-mode-{uuid4().hex}"},
        )
        await self.expect_error(
            "create Run missing idempotency key validation",
            "POST",
            f"/agent/sessions/{missing_session}/runs",
            400,
            "VALIDATION_ERROR",
            body=valid_run_body,
        )

        answer_body = {
            "pending_input_id": "agin_validation",
            "pending_input_version": 1,
            "expected_checkpoint_version": 1,
            "answers": {"target_job": "smoke"},
        }
        await self.expect_error(
            "answer empty answers validation",
            "POST",
            f"/agent/runs/{missing_run}/messages",
            400,
            "VALIDATION_ERROR",
            body={**answer_body, "answers": {}},
            headers={"Idempotency-Key": f"validation-answer-{uuid4().hex}"},
        )
        await self.expect_error(
            "answer missing idempotency key validation",
            "POST",
            f"/agent/runs/{missing_run}/messages",
            400,
            "VALIDATION_ERROR",
            body=answer_body,
        )
        await self.expect_error(
            "control empty reason validation",
            "POST",
            f"/agent/runs/{missing_run}/cancel",
            400,
            "VALIDATION_ERROR",
            body={"reason": ""},
            headers={"Idempotency-Key": f"validation-control-{uuid4().hex}"},
        )
        await self.expect_error(
            "control missing idempotency key validation",
            "POST",
            f"/agent/runs/{missing_run}/cancel",
            400,
            "VALIDATION_ERROR",
            body={},
        )

    async def test_authentication_boundaries(self) -> None:
        await self.expect_error(
            "invalid API key rejected",
            "GET",
            "/agent/events",
            401,
            "HTTP_401",
            headers={"Authorization": "Bearer agent-api-smoke-invalid"},
        )
        await self.expect_error(
            "invalid session cookie rejected",
            "GET",
            "/agent/events",
            401,
            "HTTP_401",
            headers={"Cookie": "artifex_session=agent-api-smoke-invalid"},
        )
        await self.expect_error(
            "unknown Workspace rejected",
            "GET",
            "/agent/events",
            403,
            "HTTP_403",
            headers={"X-Workspace-ID": f"ws_smoke_forbidden_{uuid4().hex}"},
        )

        invalid_cookie = await asyncio.to_thread(
            self._websocket_auth_probe,
            self.workspace_id,
            self.origin,
            {"Cookie": "artifex_session=agent-api-smoke-invalid"},
        )
        self.verify(
            "WebSocket invalid cookie rejected",
            self._ws_probe_has_close(invalid_cookie, 4401, 403),
            self.compact(invalid_cookie),
        )
        invalid_key = await asyncio.to_thread(
            self._websocket_auth_probe,
            self.workspace_id,
            self.origin,
            {"Authorization": "Bearer agent-api-smoke-invalid"},
        )
        self.verify(
            "WebSocket API key rejected",
            self._ws_probe_has_close(invalid_key, 4401, 403),
            self.compact(invalid_key),
        )
        forbidden_workspace = await asyncio.to_thread(
            self._websocket_auth_probe,
            f"ws_smoke_forbidden_{uuid4().hex}",
            self.origin,
            None,
        )
        self.verify(
            "WebSocket unknown Workspace rejected",
            self._ws_probe_has_close(forbidden_workspace, 4403, 403),
            self.compact(forbidden_workspace),
        )
        invalid_origin = await asyncio.to_thread(
            self._websocket_auth_probe,
            self.workspace_id,
            "https://agent-api-smoke.invalid",
            None,
        )
        self.verify(
            "WebSocket invalid Origin rejected",
            self._ws_probe_has_close(invalid_origin, 4403, 403),
            self.compact(invalid_origin),
        )

    def _ws_url(self, after_sequence: int, workspace_id: str | None = None) -> str:
        query = urlencode(
            {
                "workspace_id": workspace_id or self.workspace_id,
                "after_sequence": after_sequence,
            }
        )
        return f"{self.ws_root}/agent/events?{query}"

    def _ws_headers(
        self,
        extra: dict[str, str] | None = None,
    ) -> dict[str, str] | None:
        headers = {"Cookie": self.args.cookie} if self.args.cookie else {}
        if extra:
            headers.update(extra)
        return headers or None

    def _websocket_auth_probe(
        self,
        workspace_id: str,
        origin: str,
        headers: dict[str, str] | None,
    ) -> dict[str, Any]:
        try:
            with connect(
                self._ws_url(0, workspace_id),
                origin=origin,
                additional_headers=headers,
                proxy=None,
                open_timeout=self.args.timeout,
                close_timeout=self.args.timeout,
            ) as websocket:
                try:
                    raw = websocket.recv(timeout=self.args.timeout)
                    return {"connected": True, "frame": json.loads(raw)}
                except ConnectionClosed as closed:
                    return {
                        "connected": True,
                        "close_code": closed.code,
                        "reason": closed.reason,
                    }
        except Exception as error:  # pragma: no cover - live network dependent
            return {
                "connected": False,
                "exception": f"{type(error).__name__}: {error}",
            }

    @staticmethod
    def _ws_probe_has_close(
        probe: dict[str, Any],
        expected_close_code: int,
        expected_http_status: int,
    ) -> bool:
        if probe.get("close_code") == expected_close_code:
            return True
        exception = str(probe.get("exception", ""))
        return str(expected_http_status) in exception

    def _receive_ws_frame(self, after_sequence: int) -> Any:
        try:
            with connect(
                self._ws_url(after_sequence),
                origin=self.origin,
                additional_headers=self._ws_headers(),
                proxy=None,
                open_timeout=self.args.timeout,
                close_timeout=self.args.timeout,
            ) as websocket:
                raw = websocket.recv(timeout=self.args.timeout)
                return json.loads(raw)
        except Exception as error:  # pragma: no cover - live network dependent
            return {"error": f"{type(error).__name__}: {error}"}

    def _send_business_message_and_expect_close(self) -> tuple[bool, str]:
        try:
            with connect(
                self._ws_url(0),
                origin=self.origin,
                additional_headers=self._ws_headers(),
                proxy=None,
                open_timeout=self.args.timeout,
                close_timeout=self.args.timeout,
            ) as websocket:
                first = json.loads(websocket.recv(timeout=self.args.timeout))
                if first.get("type") != "connection.ready":
                    return False, f"expected ready before probe, got={self.compact(first)}"
                websocket.send(json.dumps({"type": "business.write", "payload": {}}))
                try:
                    deadline = time.monotonic() + self.args.timeout
                    while time.monotonic() < deadline:
                        raw = websocket.recv(
                            timeout=max(0.05, deadline - time.monotonic())
                        )
                        frame = json.loads(raw)
                        if frame.get("type") in {
                            "agent.event",
                            "connection.heartbeat",
                        }:
                            continue
                        return False, f"unexpected frame={self.compact(frame)}"
                except ConnectionClosed as closed:
                    ok = closed.code == 1008 and "downlink" in (closed.reason or "")
                    return ok, f"close_code={closed.code}, reason={closed.reason!r}"
                return False, "server did not close after client business message"
        except Exception as error:  # pragma: no cover - live network dependent
            return False, f"{type(error).__name__}: {error}"

    def _receive_ws_heartbeat(self, after_sequence: int) -> Any:
        try:
            with connect(
                self._ws_url(after_sequence),
                origin=self.origin,
                additional_headers=self._ws_headers(),
                proxy=None,
                open_timeout=self.args.timeout,
                close_timeout=self.args.timeout,
            ) as websocket:
                ready = json.loads(websocket.recv(timeout=self.args.timeout))
                if ready.get("type") != "connection.ready":
                    return {"error": f"expected ready, got={self.compact(ready)}"}
                deadline = time.monotonic() + self.args.heartbeat_wait
                while time.monotonic() < deadline:
                    raw = websocket.recv(
                        timeout=max(0.05, deadline - time.monotonic())
                    )
                    frame = json.loads(raw)
                    if frame.get("type") == "connection.heartbeat":
                        return frame
                return {"error": "heartbeat timeout"}
        except Exception as error:  # pragma: no cover - live network dependent
            return {"error": f"{type(error).__name__}: {error}"}

    async def _wait_for_ws_session_event(
        self,
        session_id: str,
        after_sequence: int,
        ready: asyncio.Event,
    ) -> dict[str, Any]:
        result: dict[str, Any] = {"ready": False}
        try:
            async with async_connect(
                self._ws_url(after_sequence),
                origin=self.origin,
                additional_headers=self._ws_headers(),
                proxy=None,
                open_timeout=self.args.timeout,
                close_timeout=self.args.timeout,
            ) as websocket:
                first = json.loads(
                    await asyncio.wait_for(
                        websocket.recv(), timeout=self.args.timeout
                    )
                )
                if first.get("type") != "connection.ready":
                    result["error"] = f"expected ready, got={self.compact(first)}"
                    return result
                result["ready"] = True
                ready.set()
                deadline = time.monotonic() + self.args.timeout
                while time.monotonic() < deadline:
                    remaining = max(0.05, deadline - time.monotonic())
                    frame = json.loads(
                        await asyncio.wait_for(
                            websocket.recv(), timeout=remaining
                        )
                    )
                    event = frame.get("event") if isinstance(frame, dict) else None
                    if (
                        isinstance(frame, dict)
                        and frame.get("type") == "agent.event"
                        and isinstance(event, dict)
                        and event.get("session_id") == session_id
                    ):
                        result["event"] = frame
                        return result
                result["error"] = "no event for session before timeout"
        except asyncio.CancelledError:
            raise
        except Exception as error:  # pragma: no cover - live network dependent
            result["error"] = f"{type(error).__name__}: {error}"
        finally:
            ready.set()
        return result

    async def create_run_with_live_stream(
        self,
        session_id: str,
        run_body: dict[str, Any],
        run_key: str,
        after_sequence: int,
    ) -> Any:
        ready = asyncio.Event()
        stream_task = asyncio.create_task(
            self._wait_for_ws_session_event(session_id, after_sequence, ready)
        )
        try:
            try:
                await asyncio.wait_for(ready.wait(), timeout=self.args.timeout)
            except TimeoutError:
                self.record(
                    "WebSocket pre-run subscription",
                    "fail",
                    "connection.ready was not received before create Run",
                )
            else:
                if stream_task.done():
                    stream_result = stream_task.result()
                    self.record(
                        "WebSocket pre-run subscription",
                        "pass" if stream_result.get("ready") else "fail",
                        self.compact(stream_result),
                    )
                else:
                    self.record(
                        "WebSocket pre-run subscription",
                        "pass",
                        "connection.ready received before create Run",
                    )

            _, run_payload = await self.expect_status(
                "create run",
                "POST",
                f"/agent/sessions/{session_id}/runs",
                {202},
                body=run_body,
                headers={"Idempotency-Key": run_key},
            )
            if not stream_task.done():
                stream_result = await stream_task
            else:
                stream_result = stream_task.result()
            event = stream_result.get("event")
            event_data = event.get("event", {}) if isinstance(event, dict) else {}
            run_id = self._data(run_payload).get("run_id")
            self.verify(
                "live WebSocket receives created Run event",
                isinstance(run_id, str)
                and isinstance(event_data, dict)
                and event_data.get("run_id") == run_id
                and event_data.get("event_type") == "run.created",
                self.compact(stream_result),
            )
            return run_payload
        finally:
            if not stream_task.done():
                stream_task.cancel()
                await asyncio.gather(stream_task, return_exceptions=True)

    async def test_unknown_resource_boundaries(self) -> None:
        missing_session = f"agsess_smoke_missing_{uuid4().hex}"
        missing_run = f"agrun_smoke_missing_{uuid4().hex}"
        missing_action = f"agact_smoke_missing_{uuid4().hex}"
        await self.expect_error(
            "unknown session messages -> 404",
            "GET",
            f"/agent/sessions/{missing_session}/messages",
            404,
            "AGENT_SESSION_NOT_FOUND",
            params={"after_sequence": 0, "limit": 10},
        )
        await self.expect_error(
            "unknown run snapshot -> 404",
            "GET",
            f"/agent/runs/{missing_run}",
            404,
            "AGENT_RUN_NOT_FOUND",
        )
        await self.expect_error(
            "unknown Action -> 404",
            "GET",
            f"/agent/actions/{missing_action}",
            404,
            "AGENT_ACTION_NOT_FOUND",
        )
        await self.expect_error(
            "unknown run events -> 404",
            "GET",
            f"/agent/runs/{missing_run}/events",
            404,
            "AGENT_RUN_NOT_FOUND",
            params={"after_sequence": 0, "limit": 10},
        )

        answer_body = {
            "pending_input_id": "agin_smoke_missing",
            "pending_input_version": 1,
            "expected_checkpoint_version": 1,
            "answers": {"target_job": "smoke"},
        }
        await self.expect_error(
            "unknown run answer -> 404",
            "POST",
            f"/agent/runs/{missing_run}/messages",
            404,
            "AGENT_RUN_NOT_FOUND",
            body=answer_body,
            headers={"Idempotency-Key": f"smoke-answer-{uuid4().hex}"},
        )
        for action in ("pause", "resume", "cancel"):
            await self.expect_error(
                f"unknown run {action} -> 404",
                "POST",
                f"/agent/runs/{missing_run}/{action}",
                404,
                "AGENT_RUN_NOT_FOUND",
                body={},
                headers={"Idempotency-Key": f"smoke-{action}-{uuid4().hex}"},
            )

    async def test_write_scenario(self, initial_head: int) -> None:
        suffix = uuid4().hex[:12]
        _, session_payload = await self.expect_status(
            "create session",
            "POST",
            "/agent/sessions",
            {201},
            body={"title": f"agent-api-smoke-{suffix}"},
        )
        session_data = self._data(session_payload)
        session_id = session_data.get("session_id") if session_data else None
        self.verify("created session id", isinstance(session_id, str) and bool(session_id), self.compact(session_data))
        self.verify(
            "session response shape",
            isinstance(session_data, dict)
            and session_data.get("workspace_id") == self.workspace_id
            and isinstance(session_data.get("created_at"), str)
            and isinstance(session_data.get("updated_at"), str),
            self.compact(session_data),
        )
        if not isinstance(session_id, str):
            self.record("write scenario continuation", "fail", "session creation did not return session_id")
            return

        _, messages_payload = await self.expect_status(
            "new session messages",
            "GET",
            f"/agent/sessions/{session_id}/messages",
            {200},
            params={"after_sequence": 0, "limit": 100},
        )
        messages_data = self._data(messages_payload)
        self.verify(
            "new session message page",
            isinstance(messages_data, dict) and isinstance(messages_data.get("items"), list),
            self.compact(messages_data),
        )
        self.verify(
            "new session message page is empty and cursor-stable",
            isinstance(messages_data, dict)
            and messages_data.get("items") == []
            and messages_data.get("after_sequence") == 0
            and messages_data.get("next_after_sequence") == 0
            and messages_data.get("has_more") is False,
            self.compact(messages_data),
        )
        await self.collect_pages(
            "new session message pagination",
            f"/agent/sessions/{session_id}/messages",
            after_sequence=0,
            sequence_field="sequence",
        )

        run_body = {
            "workflow_name": self.args.workflow_name,
            "workflow_version": "1",
            "purpose": "Agent API smoke test",
            "mode": "ask_me",
            "user_message": self.args.user_message,
            "budget": {
                "max_turns": 8,
                "max_llm_requests": 12,
                "max_tool_calls": 16,
                "max_repeated_action": 2,
            },
        }
        run_key = f"agent-api-smoke-run-{suffix}"
        run_payload = await self.create_run_with_live_stream(
            session_id,
            run_body,
            run_key,
            initial_head,
        )
        run_data = self._data(run_payload)
        run_id = run_data.get("run_id") if run_data else None
        self.verify("created run id", isinstance(run_id, str) and bool(run_id), self.compact(run_data))
        self.verify(
            "run response shape",
            isinstance(run_data, dict)
            and run_data.get("session_id") == session_id
            and run_data.get("workspace_id") == self.workspace_id
            and run_data.get("requested_mode") == "ask_me"
            and run_data.get("effective_mode") == "ask_me"
            and run_data.get("status") in {
                "queued",
                "running",
                "waiting_input",
                "waiting_decision",
                "paused",
                "completed",
                "failed",
                "manual_repair",
                "cancelling",
                "cancelled",
            }
            and isinstance(run_data.get("revision"), int)
            and isinstance(run_data.get("last_event_sequence"), int),
            self.compact(run_data),
        )
        if not isinstance(run_id, str):
            return

        if self.args.exercise_worker:
            await self.exercise_worker(run_id)
        else:
            self.skip(
                "Agent Worker claims Run",
                "not requested; add --exercise-worker to wait for run.started or a terminal boundary",
            )

        _, duplicate_payload = await self.expect_status(
            "create run idempotent retry",
            "POST",
            f"/agent/sessions/{session_id}/runs",
            {202},
            body=run_body,
            headers={"Idempotency-Key": run_key},
        )
        duplicate_data = self._data(duplicate_payload)
        self.verify(
            "run retry returns same run",
            duplicate_data.get("run_id") == run_id if duplicate_data else False,
            self.compact(duplicate_data),
        )

        concurrent_payloads = await asyncio.gather(
            *(
                self.request(
                    "POST",
                    f"/agent/sessions/{session_id}/runs",
                    body=run_body,
                    headers={"Idempotency-Key": run_key},
                )
                for _ in range(2)
            )
        )
        concurrent_statuses = [
            response.status_code
            for response in concurrent_payloads
            if response is not None
        ]
        concurrent_ids = [
            self._data(self.response_body(response)).get("run_id")
            for response in concurrent_payloads
            if response is not None
        ]
        self.verify(
            "concurrent identical Run requests are idempotent",
            concurrent_statuses == [202, 202]
            and concurrent_ids == [run_id, run_id],
            f"statuses={concurrent_statuses}, run_ids={concurrent_ids}",
        )

        changed_run_body = {**run_body, "user_message": f"changed-{suffix}"}
        _, conflict_payload = await self.expect_status(
            "run idempotency conflict",
            "POST",
            f"/agent/sessions/{session_id}/runs",
            {409},
            body=changed_run_body,
            headers={"Idempotency-Key": run_key},
        )
        self.verify(
            "run idempotency conflict error code",
            isinstance(conflict_payload, dict)
            and conflict_payload.get("error", {}).get("code")
            == "AGENT_RUN_IDEMPOTENCY_CONFLICT",
            self.compact(conflict_payload),
        )

        _, snapshot_payload = await self.expect_status(
            "run snapshot",
            "GET",
            f"/agent/runs/{run_id}",
            {200},
        )
        snapshot_data = self._data(snapshot_payload)
        self.verify(
            "run snapshot is consistent",
            snapshot_data.get("run_id") == run_id
            and snapshot_data.get("session_id") == session_id
            and isinstance(snapshot_data.get("revision"), int)
            and isinstance(snapshot_data.get("last_event_sequence"), int),
            self.compact(snapshot_data),
        )
        _, run_events_payload = await self.expect_status(
            "run event history",
            "GET",
            f"/agent/runs/{run_id}/events",
            {200},
            params={"after_sequence": 0, "limit": 100},
        )
        run_events = self._data(run_events_payload)
        run_event_items = run_events.get("items", []) if isinstance(run_events, dict) else []
        run_sequences = [
            event.get("sequence") for event in run_event_items if isinstance(event, dict)
        ]
        run_stream_sequences = [
            event.get("stream_sequence")
            for event in run_event_items
            if isinstance(event, dict)
        ]
        self.verify(
            "run event history has durable sequence",
            isinstance(run_events, dict)
            and isinstance(run_events.get("items"), list)
            and bool(run_events.get("items"))
            and all(
                isinstance(event, dict)
                and isinstance(event.get("sequence"), int)
                and isinstance(event.get("stream_sequence"), int)
                and event.get("run_id") == run_id
                and event.get("event_type") in AGENT_EVENT_TYPES
                for event in run_events["items"]
            ),
            self.compact(run_events),
        )
        self.verify(
            "run event sequence ordering",
            run_sequences == sorted(set(run_sequences))
            and run_stream_sequences == sorted(set(run_stream_sequences))
            and "run.created" in {
                event.get("event_type")
                for event in run_event_items
                if isinstance(event, dict)
            },
            f"run_sequences={run_sequences}, stream_sequences={run_stream_sequences}",
        )
        run_tail_sequence = run_sequences[-1] if run_sequences else 0
        _, run_tail_payload = await self.expect_status(
            "run event exact-tail replay",
            "GET",
            f"/agent/runs/{run_id}/events",
            {200},
            params={"after_sequence": run_tail_sequence, "limit": 1},
        )
        run_tail_data = self._data(run_tail_payload)
        self.verify(
            "run exact-tail page is empty",
            run_tail_data.get("items") == []
            and run_tail_data.get("has_more") is False
            and run_tail_data.get("next_after_sequence") == run_tail_sequence,
            self.compact(run_tail_data),
        )
        await self.collect_pages(
            "run event pagination",
            f"/agent/runs/{run_id}/events",
            after_sequence=0,
            sequence_field="sequence",
        )

        _, session_after_run_payload = await self.expect_status(
            "session messages after Run creation",
            "GET",
            f"/agent/sessions/{session_id}/messages",
            {200},
            params={"after_sequence": 0, "limit": 200},
        )
        session_after_run = self._data(session_after_run_payload)
        session_messages = session_after_run.get("items", []) if isinstance(session_after_run, dict) else []
        self.verify(
            "initial user message is durable",
            any(
                isinstance(message, dict)
                and message.get("run_id") == run_id
                and message.get("message_type") == "user_message"
                and isinstance(message.get("sequence"), int)
                for message in session_messages
            ),
            self.compact(session_after_run),
        )
        session_tail_sequence = (
            session_after_run.get("next_after_sequence", 0)
            if isinstance(session_after_run, dict)
            else 0
        )
        _, session_tail_payload = await self.expect_status(
            "session message exact-tail replay",
            "GET",
            f"/agent/sessions/{session_id}/messages",
            {200},
            params={"after_sequence": session_tail_sequence, "limit": 1},
        )
        session_tail_data = self._data(session_tail_payload)
        self.verify(
            "session exact-tail page is empty",
            session_tail_data.get("items") == []
            and session_tail_data.get("has_more") is False
            and session_tail_data.get("next_after_sequence") == session_tail_sequence,
            self.compact(session_tail_data),
        )

        _, workspace_events_payload = await self.expect_status(
            "workspace events include created run",
            "GET",
            "/agent/events",
            {200},
            params={"after_sequence": initial_head, "limit": 100},
        )
        workspace_events = self._data(workspace_events_payload)
        matching_events = [
            event
            for event in workspace_events.get("items", [])
            if isinstance(event, dict) and event.get("run_id") == run_id
        ] if isinstance(workspace_events, dict) else []
        self.verify(
            "workspace replay sees run event",
            bool(matching_events),
            f"run_id={run_id}, matching_events={len(matching_events)}",
        )
        self.verify(
            "workspace replay has globally ordered event cursor",
            all(
                isinstance(event, dict)
                and isinstance(event.get("stream_sequence"), int)
                and event.get("stream_sequence", 0) > initial_head
                for event in matching_events
            ),
            self.compact(matching_events[:3]),
        )
        await self.collect_pages(
            "workspace replay pagination after Run",
            "/agent/events",
            after_sequence=initial_head,
            sequence_field="stream_sequence",
        )

        replay_ready = asyncio.Event()
        replay = await self._wait_for_ws_session_event(
            session_id,
            initial_head,
            replay_ready,
        )
        replay_event = replay.get("event", {}) if isinstance(replay, dict) else {}
        replay_event_data = replay_event.get("event", {}) if isinstance(replay_event, dict) else {}
        self.verify(
            "WebSocket reconnect replays durable Run event",
            replay.get("ready") is True
            and replay_event_data.get("run_id") == run_id
            and replay_event_data.get("event_type") == "run.created",
            self.compact(replay),
        )

        if self.args.exercise_input:
            await self.exercise_structured_input(session_id, run_id)
        else:
            self.skip(
                "structured input wait/resume",
                "not requested; add --exercise-input to invoke the LLM and submit a durable answer",
            )

        await self.test_controls(run_id)

    async def exercise_worker(self, run_id: str) -> None:
        """Prove that the live Agent Worker claimed the newly created Run."""

        deadline = time.monotonic() + self.args.worker_wait_seconds
        seen_event_types: set[str] = set()
        latest_status: str | None = None
        while time.monotonic() < deadline:
            snapshot_response = await self.request(
                "GET",
                f"/agent/runs/{run_id}",
            )
            if snapshot_response is None:
                self.record(
                    "Agent Worker claims Run",
                    "fail",
                    self.last_request_error or "Run snapshot request failed",
                )
                return
            if snapshot_response.status_code != 200:
                self.record(
                    "Agent Worker claims Run",
                    "fail",
                    f"GET /agent/runs/{run_id} -> {snapshot_response.status_code}",
                )
                return
            snapshot_payload = self.response_body(snapshot_response)
            latest_status = self._data(snapshot_payload).get("status")

            events_response = await self.request(
                "GET",
                f"/agent/runs/{run_id}/events",
                params={"after_sequence": 0, "limit": 200},
            )
            if events_response is None:
                self.record(
                    "Agent Worker claims Run",
                    "fail",
                    self.last_request_error or "Run event request failed",
                )
                return
            if events_response.status_code != 200:
                self.record(
                    "Agent Worker claims Run",
                    "fail",
                    f"GET /agent/runs/{run_id}/events -> {events_response.status_code}",
                )
                return
            events_payload = self.response_body(events_response)
            event_items = self._data(events_payload).get("items", [])
            seen_event_types.update(
                event.get("event_type")
                for event in event_items
                if isinstance(event, dict) and isinstance(event.get("event_type"), str)
            )
            if "run.started" in seen_event_types:
                self.verify(
                    "Agent Worker claims Run",
                    True,
                    f"status={latest_status}, events={sorted(seen_event_types)}",
                )
                return
            if latest_status in TERMINAL_STATUSES:
                self.record(
                    "Agent Worker claims Run",
                    "fail",
                    f"terminal status={latest_status} without run.started; events={sorted(seen_event_types)}",
                )
                return
            await asyncio.sleep(self.args.poll_interval)

        self.record(
            "Agent Worker claims Run",
            "fail",
            f"run.started not observed within {self.args.worker_wait_seconds:.1f}s; status={latest_status}, events={sorted(seen_event_types)}",
        )

    async def exercise_structured_input(self, session_id: str, run_id: str) -> None:
        deadline = time.monotonic() + self.args.wait_seconds
        latest_run: dict[str, Any] | None = None
        while time.monotonic() < deadline:
            _, payload = await self.expect_status(
                "poll run for input state",
                "GET",
                f"/agent/runs/{run_id}",
                {200},
            )
            latest_run = self._data(payload)
            status = latest_run.get("status") if latest_run else None
            if status == "waiting_input":
                break
            if status in TERMINAL_STATUSES:
                self.skip(
                    "structured input wait/resume",
                    f"run reached terminal status={status} before waiting_input",
                )
                return
            await asyncio.sleep(self.args.poll_interval)
        else:
            self.skip(
                "structured input wait/resume",
                f"run did not reach waiting_input within {self.args.wait_seconds:.1f}s",
            )
            return

        _, messages_payload = await self.expect_status(
            "load durable input request",
            "GET",
            f"/agent/sessions/{session_id}/messages",
            {200},
            params={"after_sequence": 0, "limit": 200},
        )
        message_data = self._data(messages_payload)
        input_message = next(
            (
                item
                for item in reversed(message_data.get("items", []))
                if isinstance(item, dict) and item.get("message_type") == "input_request"
            ),
            None,
        ) if isinstance(message_data, dict) else None
        raw_content = input_message.get("content", {}) if input_message else {}
        content = raw_content if isinstance(raw_content, dict) else {}
        questions = content.get("questions", []) if isinstance(content, dict) else []
        answers = {
            question["question_id"]: self.args.input_answer
            for question in questions
            if isinstance(question, dict) and isinstance(question.get("question_id"), str)
        }
        self.verify(
            "durable input request is answerable",
            bool(input_message)
            and isinstance(content.get("pending_input_id"), str)
            and isinstance(content.get("pending_input_version"), int)
            and isinstance(content.get("checkpoint_version"), int)
            and bool(answers),
            self.compact(content),
        )
        if not answers:
            return

        answer_body = {
            "pending_input_id": content["pending_input_id"],
            "pending_input_version": content["pending_input_version"],
            "expected_checkpoint_version": content["checkpoint_version"],
            "answers": answers,
        }
        stale_body = {
            **answer_body,
            "expected_checkpoint_version": answer_body[
                "expected_checkpoint_version"
            ]
            + 1,
        }
        _, stale_payload = await self.expect_status(
            "stale structured answer rejected",
            "POST",
            f"/agent/runs/{run_id}/messages",
            {409},
            body=stale_body,
            headers={"Idempotency-Key": f"agent-api-smoke-stale-{uuid4().hex[:12]}"},
        )
        self.verify(
            "stale structured answer has input conflict code",
            isinstance(stale_payload, dict)
            and stale_payload.get("error", {}).get("code")
            == "AGENT_INPUT_STATE_CONFLICT",
            self.compact(stale_payload),
        )
        answer_key = f"agent-api-smoke-answer-{uuid4().hex[:12]}"
        _, answer_payload = await self.expect_status(
            "submit structured answer",
            "POST",
            f"/agent/runs/{run_id}/messages",
            {202},
            body=answer_body,
            headers={"Idempotency-Key": answer_key},
        )
        _, answer_retry_payload = await self.expect_status(
            "structured answer idempotent retry",
            "POST",
            f"/agent/runs/{run_id}/messages",
            {202},
            body=answer_body,
            headers={"Idempotency-Key": answer_key},
        )
        answer_run_id = self._data(answer_payload).get("run_id") if self._data(answer_payload) else None
        retry_run_id = self._data(answer_retry_payload).get("run_id") if self._data(answer_retry_payload) else None
        self.verify(
            "answer retry returns same run",
            answer_run_id == run_id and retry_run_id == run_id,
            f"first={answer_run_id}, retry={retry_run_id}",
        )
        changed_answer = {
            **answer_body,
            "answers": {key: f"changed-{value}" for key, value in answers.items()},
        }
        _, answer_conflict_payload = await self.expect_status(
            "answer idempotency conflict",
            "POST",
            f"/agent/runs/{run_id}/messages",
            {409},
            body=changed_answer,
            headers={"Idempotency-Key": answer_key},
        )
        self.verify(
            "answer idempotency conflict has stable code",
            isinstance(answer_conflict_payload, dict)
            and answer_conflict_payload.get("error", {}).get("code")
            == "AGENT_MESSAGE_IDEMPOTENCY_CONFLICT",
            self.compact(answer_conflict_payload),
        )

        deadline = time.monotonic() + self.args.wait_seconds
        while time.monotonic() < deadline:
            _, resumed_payload = await self.expect_status(
                "poll Run after answer",
                "GET",
                f"/agent/runs/{run_id}",
                {200},
            )
            resumed_status = self._data(resumed_payload).get("status")
            if resumed_status != "waiting_input":
                self.verify(
                    "answer resumes Run from durable input wait",
                    resumed_status in {
                        "queued",
                        "running",
                        "completed",
                        "failed",
                        "manual_repair",
                        "cancelled",
                    },
                    f"status={resumed_status}",
                )
                break
            await asyncio.sleep(self.args.poll_interval)
        else:
            self.record(
                "answer resumes Run from durable input wait",
                "fail",
                "Run remains waiting_input after answer timeout",
            )

    async def test_controls(self, run_id: str) -> None:
        _, snapshot_payload = await self.expect_status(
            "control preflight snapshot",
            "GET",
            f"/agent/runs/{run_id}",
            {200},
        )
        snapshot = self._data(snapshot_payload)
        status = snapshot.get("status") if snapshot else None
        if status in TERMINAL_STATUSES:
            for action in ("pause", "resume", "cancel"):
                _, terminal_payload = await self.expect_status(
                    f"{action} terminal run -> state conflict",
                    "POST",
                    f"/agent/runs/{run_id}/{action}",
                    {409},
                    body={"reason": f"smoke terminal-state {action}"},
                    headers={
                        "Idempotency-Key": (
                            f"agent-api-smoke-{action}-{uuid4().hex[:12]}"
                        )
                    },
                )
                self.verify(
                    f"{action} terminal run stable error code",
                    isinstance(terminal_payload, dict)
                    and terminal_payload.get("error", {}).get("code")
                    == "AGENT_RUN_STATE_CONFLICT",
                    self.compact(terminal_payload),
                )
            return

        pause_key = f"agent-api-smoke-pause-{uuid4().hex[:12]}"
        pause_response, pause_payload = await self.expect_status(
            "pause run control",
            "POST",
            f"/agent/runs/{run_id}/pause",
            {202, 409},
            body={"reason": "smoke pause"},
            headers={"Idempotency-Key": pause_key},
        )
        if pause_response is not None and pause_response.status_code == 202:
            _, pause_retry_payload = await self.expect_status(
                "pause control idempotent retry",
                "POST",
                f"/agent/runs/{run_id}/pause",
                {202},
                body={"reason": "smoke pause"},
                headers={"Idempotency-Key": pause_key},
            )
            self.verify(
                "pause retry returns same Run",
                self._data(pause_retry_payload).get("run_id") == run_id,
                self.compact(pause_retry_payload),
            )
            _, pause_conflict_payload = await self.expect_status(
                "pause control idempotency conflict",
                "POST",
                f"/agent/runs/{run_id}/pause",
                {409},
                body={"reason": "changed smoke pause"},
                headers={"Idempotency-Key": pause_key},
            )
            self.verify(
                "pause control conflict has stable code",
                isinstance(pause_conflict_payload, dict)
                and pause_conflict_payload.get("error", {}).get("code")
                == "AGENT_CONTROL_IDEMPOTENCY_CONFLICT",
                self.compact(pause_conflict_payload),
            )
        elif pause_payload:
            self.verify(
                "pause state conflict has stable code",
                pause_payload.get("error", {}).get("code")
                == "AGENT_RUN_STATE_CONFLICT",
                self.compact(pause_payload),
            )

        resume_key = f"agent-api-smoke-resume-{uuid4().hex[:12]}"
        resume_response, resume_payload = await self.expect_status(
            "resume run control",
            "POST",
            f"/agent/runs/{run_id}/resume",
            {202, 409},
            body={"reason": "smoke resume"},
            headers={"Idempotency-Key": resume_key},
        )
        if resume_response is not None and resume_response.status_code == 202:
            _, resume_retry_payload = await self.expect_status(
                "resume control idempotent retry",
                "POST",
                f"/agent/runs/{run_id}/resume",
                {202},
                body={"reason": "smoke resume"},
                headers={"Idempotency-Key": resume_key},
            )
            self.verify(
                "resume retry returns same Run",
                self._data(resume_retry_payload).get("run_id") == run_id,
                self.compact(resume_retry_payload),
            )
        elif resume_payload:
            self.verify(
                "resume state conflict has stable code",
                resume_payload.get("error", {}).get("code")
                in {"AGENT_RUN_STATE_CONFLICT", "AGENT_RUNS_UNAVAILABLE"},
                self.compact(resume_payload),
            )
        cancel_key = f"agent-api-smoke-cancel-{uuid4().hex[:12]}"
        cancel_response, cancel_payload = await self.expect_status(
            "cancel run control",
            "POST",
            f"/agent/runs/{run_id}/cancel",
            {202, 409},
            body={"reason": "smoke cancel"},
            headers={"Idempotency-Key": cancel_key},
        )
        if cancel_response is not None and cancel_response.status_code == 202:
            _, retry_payload = await self.expect_status(
                "cancel control idempotent retry",
                "POST",
                f"/agent/runs/{run_id}/cancel",
                {202},
                body={"reason": "smoke cancel"},
                headers={"Idempotency-Key": cancel_key},
            )
            self.verify(
                "cancel retry returns same run",
                self._data(retry_payload).get("run_id") == run_id,
                self.compact(self._data(retry_payload)),
            )
            _, cancel_conflict_payload = await self.expect_status(
                "cancel control idempotency conflict",
                "POST",
                f"/agent/runs/{run_id}/cancel",
                {409},
                body={"reason": "changed smoke cancel"},
                headers={"Idempotency-Key": cancel_key},
            )
            self.verify(
                "cancel control conflict has stable code",
                isinstance(cancel_conflict_payload, dict)
                and cancel_conflict_payload.get("error", {}).get("code")
                == "AGENT_CONTROL_IDEMPOTENCY_CONFLICT",
                self.compact(cancel_conflict_payload),
            )
        elif cancel_payload:
            self.verify(
                "cancel state conflict has stable code",
                cancel_payload.get("error", {}).get("code")
                == "AGENT_RUN_STATE_CONFLICT",
                self.compact(cancel_payload),
            )

    @staticmethod
    def _data(payload: Any) -> dict[str, Any]:
        if not isinstance(payload, dict):
            return {}
        data = payload.get("data")
        return data if isinstance(data, dict) else {}


def parse_args() -> argparse.Namespace:
    parser = argparse.ArgumentParser(
        description="Smoke-test the Agent HTTP API and WebSocket downlink."
    )
    parser.add_argument(
        "--base-url",
        default="http://127.0.0.1:8000/api/v1",
        help="API root, default: %(default)s",
    )
    parser.add_argument("--workspace-id", default="ws_default")
    parser.add_argument(
        "--cookie",
        help="Raw Session Cookie header, e.g. 'artifex_session=...'; never log this value",
    )
    parser.add_argument("--csrf-token", help="X-CSRF-Token for write mode")
    parser.add_argument("--origin", help="WebSocket Origin; defaults to API host origin")
    parser.add_argument("--timeout", type=float, default=10.0)
    parser.add_argument("--poll-interval", type=float, default=2.0)
    parser.add_argument("--wait-seconds", type=float, default=120.0)
    parser.add_argument(
        "--worker-wait-seconds",
        type=float,
        default=30.0,
        help="wait window for the live Worker to publish run.started (default: %(default)s)",
    )
    parser.add_argument(
        "--exercise-heartbeat",
        action="store_true",
        help="wait for and validate the 30s WebSocket heartbeat frame",
    )
    parser.add_argument(
        "--heartbeat-wait",
        type=float,
        default=32.0,
        help="heartbeat wait window in seconds (default: %(default)s)",
    )
    parser.add_argument(
        "--max-pages",
        type=int,
        default=20,
        help="maximum pages per cursor replay probe (default: %(default)s)",
    )
    parser.add_argument("--workflow-name", default="person_job_matching")
    parser.add_argument(
        "--user-message",
        default="请分析这个候选人是否适合该岗位；如果信息不足，请提出结构化问题。",
    )
    parser.add_argument("--input-answer", default="软件工程师")
    parser.add_argument(
        "--write",
        action="store_true",
        help="create persistent session/run/event/control data",
    )
    parser.add_argument(
        "--confirm-write",
        action="store_true",
        help="required together with --write",
    )
    parser.add_argument(
        "--exercise-input",
        action="store_true",
        help="with --write, wait for input_request and submit an answer",
    )
    parser.add_argument(
        "--exercise-worker",
        action="store_true",
        help="with --write, wait for the live Worker to claim the Run",
    )
    args = parser.parse_args()
    if args.write and not args.confirm_write:
        parser.error("--write requires --confirm-write because it creates persistent data")
    if args.exercise_input and not args.write:
        parser.error("--exercise-input requires --write --confirm-write")
    if (
        args.timeout <= 0
        or args.poll_interval <= 0
        or args.wait_seconds <= 0
        or args.worker_wait_seconds <= 0
        or args.max_pages <= 0
        or args.heartbeat_wait <= 0
    ):
        parser.error(
            "--timeout, --poll-interval, --wait-seconds, --heartbeat-wait and --max-pages must be positive"
        )
    return args


def main() -> int:
    try:
        return asyncio.run(AgentApiSmoke(parse_args()).run())
    except KeyboardInterrupt:
        print("\nInterrupted", file=sys.stderr)
        return 130
    except Exception as error:
        print(f"Fatal: {type(error).__name__}: {error}", file=sys.stderr)
        return 2


if __name__ == "__main__":
    raise SystemExit(main())
