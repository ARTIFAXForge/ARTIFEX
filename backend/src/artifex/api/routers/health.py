from __future__ import annotations

import asyncio
from time import perf_counter
from typing import Any

from dishka.integrations.fastapi import DishkaRoute, FromDishka
from fastapi import APIRouter, Response, status
from loguru import logger
from pydantic_ai import ModelRequest, ModelSettings
from pydantic_ai.direct import model_request
from pydantic_ai.models import Model
from sqlalchemy import text
from sqlalchemy.exc import SQLAlchemyError
from sqlalchemy.ext.asyncio import AsyncSession

from artifex.api.responses import api_success


router = APIRouter(
    prefix="/health",
    tags=["health"],
    route_class=DishkaRoute,
)


def calculate_latency_ms(started_at: float) -> float:
    """计算检查耗时，单位为毫秒。"""
    return round(
        (perf_counter() - started_at) * 1000,
        2,
    )


def not_configured_status() -> dict[str, Any]:
    """返回尚未配置的依赖状态。"""
    return {
        "status": "not_configured",
        "latency_ms": None,
    }


async def check_postgres(
    session: AsyncSession,
) -> dict[str, Any]:
    """检查 PostgreSQL 是否可以建立连接并执行查询。"""
    started_at = perf_counter()

    try:
        async with asyncio.timeout(5):
            result = await session.execute(text("SELECT 1"))
            value = result.scalar_one()

        return {
            "status": "ok" if value == 1 else "error",
            "latency_ms": calculate_latency_ms(started_at),
        }

    except (SQLAlchemyError, TimeoutError) as exc:
        logger.exception(
            "PostgreSQL health check failed: {}",
            type(exc).__name__,
        )

        return {
            "status": "error",
            "latency_ms": calculate_latency_ms(started_at),
            "error": type(exc).__name__,
        }


async def check_llm(
    model: Model,
) -> dict[str, Any]:
    """
    检查大模型是否可以正常处理请求。

    该检查会真实调用一次模型，因此会产生少量 Token 消耗。
    """
    started_at = perf_counter()

    try:
        async with asyncio.timeout(15):
            result = await model_request(
                model=model,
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
            "latency_ms": calculate_latency_ms(started_at),
            "model": result.model_name,
        }

    except TimeoutError:
        logger.exception("LLM health check timed out")

        return {
            "status": "error",
            "latency_ms": calculate_latency_ms(started_at),
            "error": "TimeoutError",
        }

    except Exception as exc:
        # 健康检查边界需要捕获模型 SDK、HTTP 客户端和兼容接口错误。
        logger.exception(
            "LLM health check failed: {}",
            type(exc).__name__,
        )

        return {
            "status": "error",
            "latency_ms": calculate_latency_ms(started_at),
            "error": type(exc).__name__,
        }


@router.get("")
async def health_check() -> dict[str, object]:
    #检查 API 服务自身是否正常运行。
    return api_success(
        {
            "status": "ok",
            "service": "artifex-api",
            "version": "0.1.0",
        }
    )


@router.get("/dependencies")
async def dependency_health_check(
    response: Response,
    session: FromDishka[AsyncSession],
    llm_model: FromDishka[Model],
) -> dict[str, object]:
    """并发检查已经接入的外部依赖。"""
    postgres_status, llm_status = await asyncio.gather(
        check_postgres(session),
        check_llm(llm_model),
    )

    dependencies: dict[str, dict[str, Any]] = {
        "postgres": postgres_status,
        "neo4j": not_configured_status(),
        "vector_store": not_configured_status(),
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

    if has_error:
        overall_status = "unhealthy"
        response.status_code = status.HTTP_503_SERVICE_UNAVAILABLE
    else:
        overall_status = "ok"

    return api_success(
        {
            "status": overall_status,
            "dependencies": dependencies,
        }
    )