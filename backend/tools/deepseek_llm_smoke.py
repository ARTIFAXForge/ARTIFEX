"""执行一次有边界的真实 DeepSeek LLM 冒烟测试，且不会打印密钥。

使用方法（在 ``backend/`` 目录执行）：

    uv run python tools/deepseek_llm_smoke.py

运行前提：
    - 加载 ``backend/.env``，或导出当前使用的 ``ARTIFEX_LLM_*`` 环境变量。
    - 配置的 LLM 接口必须支持 ``KnowledgeTaskInterpreter`` 使用的结构化输出请求。

输出文件（写入仓库根目录）：
    - ``deepseek_llm_smoke.json``：结构化阶段结果和调用信息。
    - ``deepseek_llm_smoke.md``：简明的人类可读摘要。

本冒烟测试只验证本文件中固定 ``TASK`` 的任务解释阶段，不会调用 IQS、抓取
网页、写入 PostgreSQL，也不能据此声称完整动态知识链路通过。
"""

from __future__ import annotations

import asyncio
import json
from dataclasses import asdict, is_dataclass
from datetime import datetime
from pathlib import Path
from time import perf_counter
from typing import Any

import httpx2
from pydantic import BaseModel, ConfigDict

from artifex.core.settings import Settings
from artifex.llm import create_llm_runtime
from artifex.rag.discovery import KnowledgeTaskInterpreter


ROOT = Path(__file__).resolve().parents[2]
TASK = "查最近90天 AI Agent Engineer 新增了哪些技术技能，优先企业招聘官网和招聘平台，只保留多个独立来源支持的结果。"


class SmokeJSON(BaseModel):
    model_config = ConfigDict(extra="forbid")
    ok: bool
    answer: str


def safe_error(exc: Exception) -> str:
    text = str(exc)
    for marker in ("Bearer ", "sk-"):
        if marker in text:
            text = text.split(marker, 1)[0] + "<redacted>"
    return f"{type(exc).__name__}: {text[:500]}"


async def run() -> dict[str, Any]:
    settings = Settings()
    profile = settings.llm_profile("job")
    report: dict[str, Any] = {
        "timestamp": datetime.now().astimezone().isoformat(),
        "base_url": profile.base_url,
        "model": profile.model,
        "api_key_configured": bool(profile.api_key.get_secret_value()),
        "stages": {},
    }
    runtime = None
    try:
        started = perf_counter()
        async with httpx2.AsyncClient() as client:
            response = await client.get(profile.base_url, timeout=profile.timeout_seconds)
        report["stages"]["DEEPSEEK_ENDPOINT_REACHABLE"] = {
            "status": "PASS" if response.status_code < 600 else "FAIL",
            "http_status": response.status_code,
            "latency_ms": round((perf_counter() - started) * 1000),
        }
    except Exception as exc:
        report["stages"]["DEEPSEEK_ENDPOINT_REACHABLE"] = {"status": "FAIL", "latency_ms": 0, "error": safe_error(exc)}
    try:
        runtime = create_llm_runtime(settings.llm_profile("job"))
        started = perf_counter()
        basic = await runtime.complete_text("Reply with exactly OK.")
        report["stages"]["BASIC_COMPLETION"] = {
            "status": "PASS" if basic.content.strip() else "FAIL",
            "latency_ms": round((perf_counter() - started) * 1000),
            "usage": basic.usage,
            "response_preview": basic.content[:80],
        }
    except Exception as exc:
        report["stages"]["BASIC_COMPLETION"] = {"status": "FAIL", "latency_ms": 0, "error": safe_error(exc)}
    try:
        if runtime is None:
            raise RuntimeError("runtime 未创建")
        started = perf_counter()
        structured = await runtime.run(
            output_type=SmokeJSON,
            instructions="Return a JSON object only. Do not use Markdown or explanatory text.",
            prompt="Return ok=true and answer=JSON.",
            retries=1,
        )
        report["stages"]["STRUCTURED_LLM_RUNTIME"] = {
            "status": "PASS",
            "latency_ms": round((perf_counter() - started) * 1000),
            "output_strategy": structured.output_strategy,
            "output": structured.output,
            "usage": structured.usage,
        }
        report["stages"]["JSON_STRUCTURED_OUTPUT"] = {
            "status": "PASS",
            "json_object": True,
            "validated_by": "Pydantic",
            "latency_ms": report["stages"]["STRUCTURED_LLM_RUNTIME"]["latency_ms"],
            "usage": structured.usage,
        }
    except Exception as exc:
        report["stages"]["STRUCTURED_LLM_RUNTIME"] = {"status": "FAIL", "latency_ms": 0, "error": safe_error(exc)}
        report["stages"]["JSON_STRUCTURED_OUTPUT"] = {"status": "NOT_REACHED", "latency_ms": 0}
    try:
        if runtime is None:
            raise RuntimeError("runtime 未创建")
        started = perf_counter()
        task, usage = await KnowledgeTaskInterpreter(runtime, retries=1).interpret(TASK)
        report["stages"]["KNOWLEDGE_TASK_INTERPRETER"] = {
            "status": "PASS",
            "latency_ms": round((perf_counter() - started) * 1000),
            "usage": usage,
            "task": task,
            "legal_task": True,
        }
    except Exception as exc:
        report["stages"]["KNOWLEDGE_TASK_INTERPRETER"] = {"status": "FAIL", "latency_ms": 0, "error": safe_error(exc), "legal_task": False}
    finally:
        if runtime is not None:
            await runtime.close()
    return report


def jsonable(value: Any) -> Any:
    if is_dataclass(value):
        return jsonable(asdict(value))
    if hasattr(value, "model_dump"):
        return jsonable(value.model_dump(mode="json"))
    if hasattr(value, "__dict__") and not isinstance(value, type):
        return {key: jsonable(item) for key, item in vars(value).items()}
    if isinstance(value, dict):
        return {key: jsonable(item) for key, item in value.items()}
    if isinstance(value, (tuple, list)):
        return [jsonable(item) for item in value]
    return value


if __name__ == "__main__":
    report = jsonable(asyncio.run(run()))
    (ROOT / "deepseek_llm_smoke.json").write_text(json.dumps(report, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
    lines = ["# DeepSeek LLM Smoke", "", f"Model: `{report['model']}`", "", "## Stages", ""]
    for name, stage in report["stages"].items():
        lines.append(f"- {name}: **{stage['status']}**; latency={stage.get('latency_ms', 0)} ms; usage={stage.get('usage', {})}")
        if stage.get("error"):
            lines.append(f"  - error: {stage['error']}")
    (ROOT / "deepseek_llm_smoke.md").write_text("\n".join(lines) + "\n", encoding="utf-8")
