from __future__ import annotations

import asyncio
from time import perf_counter
from typing import Any, TypedDict

from loguru import logger
from pydantic_ai import ModelRequest, ModelSettings
from pydantic_ai.direct import model_request
from pydantic_ai.models import Model
from sqlalchemy import text
from sqlalchemy.exc import SQLAlchemyError

from artifex.storage.postgres import AsyncSessionFactory


class DependencyStatus(TypedDict, total=False):
    status: str
    latency_ms: float | None
    error: str
    model: str


class HealthReport(TypedDict):
    status: str
    dependencies: dict[str, DependencyStatus]


class HealthCheckService:
    """检查应用外部依赖的运行状态。"""

    def __init__(
        self,
        session_factory: AsyncSessionFactory,
        llm_model: Model,
    ) -> None:
        self._session_factory = session_factory
        self._llm_model = llm_model

    @staticmethod
    def _calculate_latency_ms(
        started_at: float,
    ) -> float:
        """计算检查耗时，单位为毫秒。"""
        return round(
            (perf_counter() - started_at) * 1000,
            2,
        )

    @staticmethod
    def _not_configured_status() -> DependencyStatus:
        """返回依赖尚未配置的状态。"""
        return {
            "status": "not_configured",
            "latency_ms": None,
        }

    async def check_postgres(
        self,
    ) -> DependencyStatus:
        """检查 PostgreSQL 是否能够执行查询。"""
        started_at = perf_counter()

        try:
            async with asyncio.timeout(5):
                async with self._session_factory() as session:
                    result = await session.execute(
                        text("SELECT 1")
                    )
                    value = result.scalar_one()

            return {
                "status": (
                    "ok"
                    if value == 1
                    else "error"
                ),
                "latency_ms": self._calculate_latency_ms(
                    started_at
                ),
            }

        except (SQLAlchemyError, TimeoutError) as exc:
            logger.exception(
                "PostgreSQL health check failed: {}",
                type(exc).__name__,
            )

            return {
                "status": "error",
                "latency_ms": self._calculate_latency_ms(
                    started_at
                ),
                "error": type(exc).__name__,
            }

    async def check_llm(
        self,
    ) -> DependencyStatus:
        """
        检查 LLM 是否能够正常处理请求。

        该检查会真实调用模型，因此会产生少量 Token 消耗。
        """
        started_at = perf_counter()

        try:
            async with asyncio.timeout(15):
                result = await model_request(
                    model=self._llm_model,
                    messages=[
                        ModelRequest.user_text_prompt(
                            "Reply with exactly: OK"
                        )
                    ],
                    model_settings=ModelSettings(
                        max_tokens=16,
                        timeout=10.0,
                    ),
                )

            return {
                "status": "ok",
                "latency_ms": self._calculate_latency_ms(
                    started_at
                ),
                "model": result.model_name,
            }

        except TimeoutError:
            logger.exception(
                "LLM health check timed out"
            )

            return {
                "status": "error",
                "latency_ms": self._calculate_latency_ms(
                    started_at
                ),
                "error": "TimeoutError",
            }

        except Exception as exc:
            # 健康检查边界需要捕获模型 SDK、
            # HTTP 客户端和兼容接口错误。
            logger.exception(
                "LLM health check failed: {}",
                type(exc).__name__,
            )

            return {
                "status": "error",
                "latency_ms": self._calculate_latency_ms(
                    started_at
                ),
                "error": type(exc).__name__,
            }

    async def check_dependencies(
        self,
    ) -> HealthReport:
        """并发检查全部外部依赖。"""
        postgres_status, llm_status = (
            await asyncio.gather(
                self.check_postgres(),
                self.check_llm(),
            )
        )

        dependencies: dict[
            str,
            DependencyStatus,
        ] = {
            "postgres": postgres_status,
            "neo4j": self._not_configured_status(),
            "vector_store": (
                self._not_configured_status()
            ),
            "llm": llm_status,
        }

        required_dependencies = (
            postgres_status,
            llm_status,
        )

        has_error = any(
            dependency["status"] != "ok"
            for dependency in required_dependencies
        )

        return {
            "status": (
                "unhealthy"
                if has_error
                else "ok"
            ),
            "dependencies": dependencies,
        }


def format_health_report(
    report: HealthReport,
) -> str:
    """将健康检查结果格式化为易读的启动日志。"""
    lines = [
        "ARTIFEX dependency health:",
    ]

    for name, dependency in (
        report["dependencies"].items()
    ):
        dependency_status = dependency["status"]
        latency = dependency.get("latency_ms")

        if dependency_status == "ok":
            icon = "✓"
        elif dependency_status == "not_configured":
            icon = "-"
        else:
            icon = "✗"

        latency_text = (
            f"{latency:.2f} ms"
            if isinstance(latency, int | float)
            else "-"
        )

        details = (
            dependency.get("error")
            or dependency.get("model")
            or ""
        )

        line = (
            f"  {icon} "
            f"{name:<14} "
            f"{dependency_status:<15} "
            f"{latency_text:<12}"
        )

        if details:
            line += f" {details}"

        lines.append(line)

    return "\n".join(lines)