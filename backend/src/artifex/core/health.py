from __future__ import annotations

import asyncio
from time import perf_counter
from typing import Any, TypedDict

from loguru import logger
from neo4j import AsyncDriver, RoutingControl
from neo4j.exceptions import DriverError, Neo4jError
from pydantic_ai import ModelRequest, ModelSettings
from pydantic_ai.direct import model_request
from pydantic_ai.models import Model
from sqlalchemy import text
from sqlalchemy.exc import SQLAlchemyError

from artifex.core.settings import Settings
from artifex.storage.postgres import AsyncSessionFactory
from artifex.storage.qdrant import QdrantClientManager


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
        neo4j_driver: AsyncDriver,
        qdrant_manager: QdrantClientManager,
        llm_model: Model,
        settings: Settings,
    ) -> None:
        self._session_factory = session_factory
        self._neo4j_driver = neo4j_driver
        self._qdrant_manager = qdrant_manager
        self._llm_model = llm_model
        self._neo4j_database = settings.neo4j_db
        self._llm_health_cache_ttl_seconds = (
            settings.llm_health_cache_ttl_seconds
        )
        self._llm_health_error_cache_ttl_seconds = (
            settings.llm_health_error_cache_ttl_seconds
        )
        self._llm_health_cache: tuple[float, DependencyStatus] | None = None
        self._llm_health_lock = asyncio.Lock()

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
        """检查 PostgreSQL 是否能够正常执行查询。"""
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

        except TimeoutError:
            logger.exception(
                "PostgreSQL health check timed out"
            )

            return {
                "status": "error",
                "latency_ms": self._calculate_latency_ms(
                    started_at
                ),
                "error": "TimeoutError",
            }

        except SQLAlchemyError as exc:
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

        except Exception as exc:
            # 防止未知驱动或连接池异常导致整个
            # 应用启动健康检查直接中断。
            logger.exception(
                "Unexpected PostgreSQL health check "
                "failure: {}",
                type(exc).__name__,
            )

            return {
                "status": "error",
                "latency_ms": self._calculate_latency_ms(
                    started_at
                ),
                "error": type(exc).__name__,
            }

    async def check_neo4j(
        self,
    ) -> DependencyStatus:
        """
        检查 Neo4j 是否能够连接到指定数据库并执行查询。

        相比只调用 verify_connectivity，这里执行 RETURN 1，
        可以同时检查数据库名称、认证信息和查询权限。
        """
        started_at = perf_counter()

        try:
            async with asyncio.timeout(5):
                result = (
                    await self._neo4j_driver.execute_query(
                        "RETURN 1 AS value",
                        database_=self._neo4j_database,
                        routing_=RoutingControl.READ,
                    )
                )

                value: Any = result.records[0]["value"]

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

        except TimeoutError:
            logger.exception(
                "Neo4j health check timed out"
            )

            return {
                "status": "error",
                "latency_ms": self._calculate_latency_ms(
                    started_at
                ),
                "error": "TimeoutError",
            }

        except (DriverError, Neo4jError) as exc:
            logger.exception(
                "Neo4j health check failed: {}",
                type(exc).__name__,
            )

            return {
                "status": "error",
                "latency_ms": self._calculate_latency_ms(
                    started_at
                ),
                "error": type(exc).__name__,
            }

        except Exception as exc:
            # Neo4j 连接阶段还可能出现网络、TLS、
            # DNS 或其他底层异常。
            logger.exception(
                "Unexpected Neo4j health check "
                "failure: {}",
                type(exc).__name__,
            )

            return {
                "status": "error",
                "latency_ms": self._calculate_latency_ms(
                    started_at
                ),
                "error": type(exc).__name__,
            }

    async def check_qdrant(
        self,
    ) -> DependencyStatus:
        """
        检查 Qdrant 向量库是否能够正常响应。

        调用 ``get_collections`` 既验证了网络连通性与认证，
        也验证了服务进程已完成初始化并可处理元数据请求。
        """
        started_at = perf_counter()

        try:
            async with asyncio.timeout(5):
                details = await self._qdrant_manager.health_check()

            return {
                "status": "ok" if details["ok"] else "error",
                "latency_ms": self._calculate_latency_ms(started_at),
                "collections": details["collection_count"],
                "transport": details["transport"],
            }

        except TimeoutError:
            logger.exception(
                "Qdrant health check timed out"
            )

            return {
                "status": "error",
                "latency_ms": self._calculate_latency_ms(
                    started_at
                ),
                "error": "TimeoutError",
            }

        except Exception as exc:
            logger.exception(
                "Qdrant health check failed: {}",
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

        该检查会真实调用模型，因此按成功/失败分别缓存，避免健康探针重复消耗
        Token；缓存过期后的并发请求只会触发一次实际检查。
        """
        cached = self._cached_llm_status()
        if cached is not None:
            return cached
        async with self._llm_health_lock:
            cached = self._cached_llm_status()
            if cached is not None:
                return cached
            status = await self._check_llm_uncached()
            self._llm_health_cache = (perf_counter(), status)
            return dict(status)

    def _cached_llm_status(self) -> DependencyStatus | None:
        cached = self._llm_health_cache
        if cached is None:
            return None
        checked_at, status = cached
        ttl_seconds = (
            self._llm_health_cache_ttl_seconds
            if status["status"] == "ok"
            else self._llm_health_error_cache_ttl_seconds
        )
        if perf_counter() - checked_at >= ttl_seconds:
            return None
        return dict(status)

    async def _check_llm_uncached(
        self,
    ) -> DependencyStatus:
        """执行一次真实 LLM 健康检查。"""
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
        (
            postgres_status,
            neo4j_status,
            qdrant_status,
            llm_status,
        ) = await asyncio.gather(
            self.check_postgres(),
            self.check_neo4j(),
            self.check_qdrant(),
            self.check_llm(),
        )

        dependencies: dict[
            str,
            DependencyStatus,
        ] = {
            "postgres": postgres_status,
            "neo4j": neo4j_status,
            "vector_store": qdrant_status,
            "llm": llm_status,
        }

        required_dependencies = (
            postgres_status,
            neo4j_status,
            qdrant_status,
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
