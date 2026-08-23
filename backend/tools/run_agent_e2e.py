#!/usr/bin/env python3
"""Start a real Agent-capable API process and run the HTTP/WS smoke suite.

This is intentionally an operator-facing acceptance command rather than an
in-process TestClient.  It proves the application lifespan can initialize the
PostgreSQL checkpoint/run-lease probes, start the Agent Worker, accept a real
HTTP Run, and deliver events over a real WebSocket connection.

Run from ``backend/``::

    uv run python tools/run_agent_e2e.py --write --confirm-write

The write flag is explicit because the live lifecycle creates persistent
Session/Run/Event rows and can call the configured Agent LLM.  The default
startup disables unrelated embedded Workers so this probe exercises the Agent
Worker in isolation.  It does not initialize or migrate database schemas.
"""

from __future__ import annotations

import argparse
import os
from pathlib import Path
import subprocess
import sys
import time
from urllib.error import URLError
from urllib.request import Request, urlopen


def parse_args(argv: list[str] | None = None) -> argparse.Namespace:
    parser = argparse.ArgumentParser(
        description="Start the real Agent API/Worker and run HTTP/WebSocket E2E"
    )
    parser.add_argument("--host", default="127.0.0.1")
    parser.add_argument("--port", type=int, default=8000)
    parser.add_argument("--workspace-id", default="ws_default")
    parser.add_argument("--timeout", type=float, default=10.0)
    parser.add_argument("--startup-timeout", type=float, default=60.0)
    parser.add_argument("--poll-interval", type=float, default=2.0)
    parser.add_argument("--wait-seconds", type=float, default=120.0)
    parser.add_argument("--worker-wait-seconds", type=float, default=30.0)
    parser.add_argument("--cookie", help="Raw Session Cookie header; never logged")
    parser.add_argument("--csrf-token", help="X-CSRF-Token for authenticated writes")
    parser.add_argument("--origin", help="WebSocket Origin")
    parser.add_argument(
        "--user-message",
        default="请只回复一句‘Agent Worker 已在线’，不要调用工具，也不要追问。",
    )
    parser.add_argument(
        "--agent-worker",
        action=argparse.BooleanOptionalAction,
        default=True,
        help="set ARTIFEX_AGENT_WORKER_ENABLED for the child process",
    )
    parser.add_argument(
        "--embedded-workers",
        action=argparse.BooleanOptionalAction,
        default=False,
        help="also start unrelated embedded Workers (default: false)",
    )
    parser.add_argument(
        "--write",
        action="store_true",
        help="create persistent Agent smoke data and exercise the Worker",
    )
    parser.add_argument(
        "--confirm-write",
        action="store_true",
        help="required together with --write",
    )
    parser.add_argument(
        "--exercise-input",
        action="store_true",
        help="with --write, also exercise durable structured input",
    )
    parser.add_argument(
        "--exercise-heartbeat",
        action="store_true",
        help="wait for the 30-second WebSocket heartbeat",
    )
    args = parser.parse_args(argv)
    if args.write and not args.confirm_write:
        parser.error("--write requires --confirm-write")
    if args.exercise_input and not args.write:
        parser.error("--exercise-input requires --write --confirm-write")
    if args.port < 1 or args.port > 65535:
        parser.error("--port must be between 1 and 65535")
    if (
        args.timeout <= 0
        or args.startup_timeout <= 0
        or args.poll_interval <= 0
        or args.wait_seconds <= 0
        or args.worker_wait_seconds <= 0
    ):
        parser.error("timeouts and intervals must be positive")
    return args


def _health_url(host: str, port: int) -> str:
    return f"http://{host}:{port}/api/v1/health"


def _wait_for_health(
    process: subprocess.Popen[bytes],
    *,
    url: str,
    timeout: float,
) -> bool:
    deadline = time.monotonic() + timeout
    while time.monotonic() < deadline:
        if process.poll() is not None:
            print(
                f"[FAIL] API process exited before health check (code={process.returncode})"
            )
            return False
        try:
            with urlopen(Request(url, method="GET"), timeout=2) as response:
                if response.status == 200:
                    print(f"[PASS] API process healthy: {url}")
                    return True
        except (OSError, URLError):
            pass
        time.sleep(0.25)
    print(f"[FAIL] API health did not become ready within {timeout:.1f}s: {url}")
    return False


def _terminate(process: subprocess.Popen[bytes]) -> None:
    if process.poll() is not None:
        return
    process.terminate()
    try:
        process.wait(timeout=15)
    except subprocess.TimeoutExpired:
        process.kill()
        process.wait(timeout=5)


def main(argv: list[str] | None = None) -> int:
    args = parse_args(argv)
    backend_dir = Path(__file__).resolve().parents[1]
    environment = os.environ.copy()
    environment["ARTIFEX_AGENT_WORKER_ENABLED"] = str(args.agent_worker).lower()
    environment["ARTIFEX_EMBEDDED_WORKERS_ENABLED"] = str(
        args.embedded_workers
    ).lower()

    process = subprocess.Popen(
        [
            sys.executable,
            "-m",
            "uvicorn",
            "artifex.main:app",
            "--host",
            args.host,
            "--port",
            str(args.port),
            "--no-access-log",
        ],
        cwd=backend_dir,
        env=environment,
        stdin=subprocess.DEVNULL,
        stdout=subprocess.DEVNULL,
        stderr=subprocess.STDOUT,
    )
    try:
        if not _wait_for_health(
            process,
            url=_health_url(args.host, args.port),
            timeout=args.startup_timeout,
        ):
            return 1

        smoke_command = [
            sys.executable,
            str(backend_dir / "tools" / "test_agent_api.py"),
            "--base-url",
            f"http://{args.host}:{args.port}/api/v1",
            "--workspace-id",
            args.workspace_id,
            "--timeout",
            str(args.timeout),
            "--poll-interval",
            str(args.poll_interval),
            "--wait-seconds",
            str(args.wait_seconds),
            "--worker-wait-seconds",
            str(args.worker_wait_seconds),
            "--user-message",
            args.user_message,
        ]
        if args.write:
            smoke_command.append("--exercise-worker")
        if args.cookie:
            smoke_command.extend(("--cookie", args.cookie))
        if args.csrf_token:
            smoke_command.extend(("--csrf-token", args.csrf_token))
        if args.origin:
            smoke_command.extend(("--origin", args.origin))
        if args.exercise_heartbeat:
            smoke_command.append("--exercise-heartbeat")
        if args.write:
            smoke_command.extend(("--write", "--confirm-write"))
        if args.exercise_input:
            smoke_command.append("--exercise-input")

        result = subprocess.run(smoke_command, cwd=backend_dir, env=environment)
        return result.returncode
    finally:
        _terminate(process)


if __name__ == "__main__":
    raise SystemExit(main())
