from __future__ import annotations

import asyncio
from collections.abc import Mapping
from hashlib import sha256
from time import perf_counter
from typing import Any, TypedDict

from loguru import logger
from neo4j import AsyncDriver, RoutingControl
from neo4j.exceptions import DriverError, Neo4jError
from sqlalchemy import text
from sqlalchemy.exc import SQLAlchemyError

from artifex.core.settings import LLMProfileSettings, LLMScenarioName, Settings
from artifex.llm import (
    StructuredLLMRuntime,
    build_llm_model_settings,
)
from artifex.storage.postgres import AsyncSessionFactory
from artifex.storage.qdrant import QdrantClientManager


LLMHealthProfileName = LLMScenarioName
LLM_HEALTH_PROFILES: tuple[LLMHealthProfileName, ...] = (
    "job_extraction",
    "job_quality",
    "resume_extraction",
    "skill_pair_review",
    "agent_planner",
    "source_profile",
    "job_status",
    "evolution_context",
)
_LLM_HEALTH_MAX_TOKENS = 128


class DependencyStatus(TypedDict, total=False):
    status: str
    latency_ms: float | None
    error: str
    model: str
    profiles: dict[str, "DependencyStatus"]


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
        llm_runtime: StructuredLLMRuntime | None = None,
        settings: Settings | None = None,
        *,
        llm_runtimes: Mapping[LLMHealthProfileName, StructuredLLMRuntime] | None = None,
    ) -> None:
        if settings is None:
            raise ValueError("健康检查必须提供 Settings")
        legacy_single_runtime = llm_runtimes is None
        resolved_llm_runtimes = (
            {"agent_planner": llm_runtime}
            if legacy_single_runtime and llm_runtime is not None
            else llm_runtimes
        )
        if resolved_llm_runtimes is None:
            raise ValueError("健康检查必须提供 LLM runtime")
        health_profiles = (
            ("agent_planner",) if legacy_single_runtime else LLM_HEALTH_PROFILES
        )
        missing_profiles = set(health_profiles) - set(resolved_llm_runtimes)
        if missing_profiles:
            missing = ", ".join(sorted(missing_profiles))
            raise ValueError(f"缺少 LLM 健康检查 runtime: {missing}")

        self._session_factory = session_factory
        self._neo4j_driver = neo4j_driver
        self._qdrant_manager = qdrant_manager
        self._llm_runtimes = dict(resolved_llm_runtimes)
        self._llm_health_profiles = health_profiles
        self._llm_health_configs = {
            profile: settings.llm_profile(profile) for profile in health_profiles
        }
        self._llm_health_model_settings = {
            profile: self._build_llm_health_model_settings(
                self._llm_health_configs[profile]
            )
            for profile in health_profiles
        }
        self._neo4j_database = settings.neo4j_db
        self._llm_health_cache_ttl_seconds = settings.llm_health_cache_ttl_seconds
        self._llm_health_error_cache_ttl_seconds = (
            settings.llm_health_error_cache_ttl_seconds
        )
        self._llm_health_cache: dict[
            LLMHealthProfileName,
            tuple[float, DependencyStatus],
        ] = {}
        self._llm_health_locks = {
            profile: asyncio.Lock() for profile in health_profiles
        }

    @staticmethod
    def _build_llm_health_model_settings(
        llm_config: LLMProfileSettings,
    ) -> dict[str, Any]:
        """Build a minimal probe without changing the configured reasoning mode.

        A probe must prove the configured route works.  Forcing ``off`` here
        made mandatory-reasoning models fail their health check even though
        the application would otherwise send a valid request.
        """
        return build_llm_model_settings(llm_config)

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

    async def check_mysql(
        self,
    ) -> DependencyStatus:
        """检查 MySQL 8.4 事实数据库是否能够正常执行查询。"""
        started_at = perf_counter()

        try:
            async with asyncio.timeout(5):
                async with self._session_factory() as session:
                    result = await session.execute(text("SELECT 1"))
                    value = result.scalar_one()

            return {
                "status": ("ok" if value == 1 else "error"),
                "latency_ms": self._calculate_latency_ms(started_at),
            }

        except TimeoutError:
            logger.exception("MySQL health check timed out")

            return {
                "status": "error",
                "latency_ms": self._calculate_latency_ms(started_at),
                "error": "TimeoutError",
            }

        except SQLAlchemyError as exc:
            logger.exception(
                "MySQL health check failed: {}",
                type(exc).__name__,
            )

            return {
                "status": "error",
                "latency_ms": self._calculate_latency_ms(started_at),
                "error": type(exc).__name__,
            }

        except Exception as exc:
            logger.exception(
                "Unexpected MySQL health check failure: {}",
                type(exc).__name__,
            )

            return {
                "status": "error",
                "latency_ms": self._calculate_latency_ms(started_at),
                "error": type(exc).__name__,
            }

    async def check_postgres(
        self,
    ) -> DependencyStatus:
        """Backward-compatible alias delegating to MySQL relational health check."""
        return await self.check_mysql()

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
                result = await self._neo4j_driver.execute_query(
                    "RETURN 1 AS value",
                    database_=self._neo4j_database,
                    routing_=RoutingControl.READ,
                )

                value: Any = result.records[0]["value"]

            return {
                "status": ("ok" if value == 1 else "error"),
                "latency_ms": self._calculate_latency_ms(started_at),
            }

        except TimeoutError:
            logger.exception("Neo4j health check timed out")

            return {
                "status": "error",
                "latency_ms": self._calculate_latency_ms(started_at),
                "error": "TimeoutError",
            }

        except (DriverError, Neo4jError) as exc:
            logger.exception(
                "Neo4j health check failed: {}",
                type(exc).__name__,
            )

            return {
                "status": "error",
                "latency_ms": self._calculate_latency_ms(started_at),
                "error": type(exc).__name__,
            }

        except Exception as exc:
            # Neo4j 连接阶段还可能出现网络、TLS、
            # DNS 或其他底层异常。
            logger.exception(
                "Unexpected Neo4j health check failure: {}",
                type(exc).__name__,
            )

            return {
                "status": "error",
                "latency_ms": self._calculate_latency_ms(started_at),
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
            logger.exception("Qdrant health check timed out")

            return {
                "status": "error",
                "latency_ms": self._calculate_latency_ms(started_at),
                "error": "TimeoutError",
            }

        except Exception as exc:
            logger.exception(
                "Qdrant health check failed: {}",
                type(exc).__name__,
            )

            return {
                "status": "error",
                "latency_ms": self._calculate_latency_ms(started_at),
                "error": type(exc).__name__,
            }

    async def check_llm(
        self,
        profile: LLMHealthProfileName = "agent_planner",
    ) -> DependencyStatus:
        """
        检查指定 LLM profile 是否能够正常处理请求。

        该检查会真实调用模型，因此按成功/失败分别缓存，避免健康探针重复消耗
        Token；缓存过期后的并发请求只会触发一次实际检查。
        """
        cached = self._cached_llm_status(profile)
        if cached is not None:
            return cached
        async with self._llm_health_locks[profile]:
            cached = self._cached_llm_status(profile)
            if cached is not None:
                return cached
            status = await self._check_llm_uncached(profile)
            self._llm_health_cache[profile] = (perf_counter(), status)
            return dict(status)

    def _cached_llm_status(
        self,
        profile: LLMHealthProfileName,
    ) -> DependencyStatus | None:
        cached = self._llm_health_cache.get(profile)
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
        profile: LLMHealthProfileName,
    ) -> DependencyStatus:
        """执行一次指定 profile 的真实 LLM 健康检查。"""
        started_at = perf_counter()
        llm_config = self._llm_health_configs[profile]
        timeout_seconds = llm_config.timeout_seconds * max(
            llm_config.max_retries + 1,
            1,
        )
        model_settings = dict(self._llm_health_model_settings[profile])
        model_settings.setdefault("max_tokens", _LLM_HEALTH_MAX_TOKENS)

        try:
            async with asyncio.timeout(timeout_seconds):
                result = await self._llm_runtimes[profile].complete_text(
                    "Reply with exactly: OK",
                    model_settings=model_settings,
                )

            return {
                "status": "ok",
                "latency_ms": self._calculate_latency_ms(started_at),
                "model": result.model_name,
            }

        except TimeoutError:
            logger.exception("{} LLM health check timed out", profile)

            return {
                "status": "error",
                "latency_ms": self._calculate_latency_ms(started_at),
                "error": "TimeoutError",
            }

        except Exception as exc:
            # 健康检查边界需要捕获模型 SDK、
            # HTTP 客户端和兼容接口错误。
            logger.exception(
                "{} LLM health check failed: {}",
                profile,
                type(exc).__name__,
            )

            return {
                "status": "error",
                "latency_ms": self._calculate_latency_ms(started_at),
                "error": type(exc).__name__,
            }

    async def check_llm_profiles(
        self,
    ) -> dict[str, DependencyStatus]:
        """Probe each distinct authenticated endpoint once.

        A startup probe establishes endpoint/authentication availability.  The
        same result is fanned out to every business profile on that endpoint,
        avoiding a burst of identical requests to a shared provider pool.
        Credentials remain part of the identity so one valid key cannot hide
        another profile's invalid key.
        """
        groups: dict[tuple[str, bytes], list[LLMHealthProfileName]] = {}
        for profile in self._llm_health_profiles:
            groups.setdefault(self._llm_health_endpoint_key(profile), []).append(
                profile
            )

        grouped_profiles = tuple(groups.values())
        statuses = await asyncio.gather(
            *(self.check_llm(profiles[0]) for profiles in grouped_profiles)
        )

        results: dict[str, DependencyStatus] = {}
        cached_at = perf_counter()
        for profiles, status in zip(grouped_profiles, statuses, strict=True):
            for profile in profiles:
                self._llm_health_cache[profile] = (cached_at, status)
                results[profile] = dict(status)
        return results

    def _llm_health_endpoint_key(
        self,
        profile: LLMHealthProfileName,
    ) -> tuple[str, bytes]:
        """Return a normalized, secret-safe authenticated endpoint identity."""
        config = self._llm_health_configs[profile]
        return (
            config.base_url.rstrip("/"),
            sha256(config.api_key.get_secret_value().encode("utf-8")).digest(),
        )

    @staticmethod
    def _aggregate_llm_status(
        profiles: dict[str, DependencyStatus],
    ) -> DependencyStatus:
        """汇总 LLM profile 状态，同时保留各 profile 的可诊断结果。"""
        latencies = [
            latency
            for profile in profiles.values()
            if (latency := profile.get("latency_ms")) is not None
        ]
        return {
            "status": (
                "ok"
                if all(profile["status"] == "ok" for profile in profiles.values())
                else "error"
            ),
            "latency_ms": max(latencies) if latencies else None,
            "profiles": profiles,
        }

    async def check_dependencies(
        self,
    ) -> HealthReport:
        """并发检查全部外部依赖。"""
        (
            mysql_status,
            neo4j_status,
            qdrant_status,
            llm_profiles,
        ) = await asyncio.gather(
            self.check_mysql(),
            self.check_neo4j(),
            self.check_qdrant(),
            self.check_llm_profiles(),
        )
        llm_status = self._aggregate_llm_status(llm_profiles)

        dependencies: dict[
            str,
            DependencyStatus,
        ] = {
            "mysql": mysql_status,
            "neo4j": neo4j_status,
            "vector_store": qdrant_status,
            "llm": llm_status,
        }

        required_dependencies = (
            mysql_status,
            neo4j_status,
            qdrant_status,
            llm_status,
        )

        has_error = any(
            dependency["status"] != "ok" for dependency in required_dependencies
        )

        return {
            "status": ("unhealthy" if has_error else "ok"),
            "dependencies": dependencies,
        }


def format_health_report(
    report: HealthReport,
) -> str:
    """将健康检查结果格式化为易读的启动日志。"""
    lines = [
        "ARTIFEX dependency health:",
    ]

    def append_dependency_line(
        name: str,
        dependency: DependencyStatus,
        *,
        indent: str,
    ) -> None:
        dependency_status = dependency["status"]
        latency = dependency.get("latency_ms")

        if dependency_status == "ok":
            icon = "✓"
        elif dependency_status == "not_configured":
            icon = "-"
        else:
            icon = "✗"

        latency_text = f"{latency:.2f} ms" if isinstance(latency, int | float) else "-"

        details = dependency.get("error") or dependency.get("model") or ""
        profiles = dependency.get("profiles")
        if profiles and not details:
            details = f"{len(profiles)} profiles"

        line = f"{indent}{icon} {name:<20} {dependency_status:<15} {latency_text:<12}"

        if details:
            line += f" {details}"

        lines.append(line)

        if profiles:
            for profile_name, profile_status in profiles.items():
                append_dependency_line(
                    f"{name}.{profile_name}",
                    profile_status,
                    indent=f"{indent}  ",
                )

    for name, dependency in report["dependencies"].items():
        append_dependency_line(name, dependency, indent="  ")

    return "\n".join(lines)
