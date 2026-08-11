from __future__ import annotations

from dataclasses import dataclass

from artifex.models.base import DEFAULT_WORKSPACE_ID
from artifex.storage.postgres import AsyncSessionFactory
from artifex.storage.postgres.audit import AuditLogRepository
from artifex.storage.postgres.workspace_scope import set_workspace_scope


@dataclass(frozen=True, slots=True)
class AuthRequestContext:
    request_id: str | None = None
    client_ip: str | None = None
    user_agent: str | None = None


class AuthAuditService:
    """Persist global authentication events in the existing audit log store."""

    def __init__(self, session_factory: AsyncSessionFactory) -> None:
        self._session_factory = session_factory

    async def record(
        self,
        *,
        action: str,
        result: str,
        auth_method: str,
        user_id: str | None = None,
        provider: str | None = None,
        error_code: str | None = None,
        context: AuthRequestContext | None = None,
    ) -> None:
        context = context or AuthRequestContext()
        async with self._session_factory() as session:
            set_workspace_scope(session, DEFAULT_WORKSPACE_ID)
            async with session.begin():
                AuditLogRepository(session).record_auth_event(
                    action=action,
                    result=result,
                    auth_method=auth_method,
                    user_id=user_id,
                    provider=provider,
                    request_id=context.request_id,
                    client_ip=_truncate(context.client_ip, 100),
                    user_agent=_truncate(context.user_agent, 500),
                    error_code=error_code,
                )


def _truncate(value: str | None, maximum: int) -> str | None:
    if value is None:
        return None
    cleaned = value.replace("\r", "").replace("\n", "").strip()
    return cleaned[:maximum] or None


__all__ = ["AuthAuditService", "AuthRequestContext"]
