"""PostgreSQL repository for persistent Agent Actions and Decisions."""

from __future__ import annotations

from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from artifex.models.agent import AgentRun, AgentSupervisionSession
from artifex.models.agent_action import (
    AgentActionDecision,
    AgentActionRequest,
    AgentToolInvocation,
    AgentToolReceipt,
)


class AgentActionRepository:
    """Query and append Agent Action records without committing transactions."""

    def __init__(self, session: AsyncSession) -> None:
        self._session = session

    def add_invocation(self, invocation: AgentToolInvocation) -> None:
        self._session.add(invocation)

    def add_action(self, action: AgentActionRequest) -> None:
        self._session.add(action)

    def add_decision(self, decision: AgentActionDecision) -> None:
        self._session.add(decision)

    def add_receipt(self, receipt: AgentToolReceipt) -> None:
        self._session.add(receipt)

    async def flush(self) -> None:
        await self._session.flush()

    async def get_invocation_for_call(
        self,
        *,
        workspace_id: str,
        run_id: str,
        call_id: str,
        for_update: bool = False,
    ) -> AgentToolInvocation | None:
        statement = select(AgentToolInvocation).where(
            AgentToolInvocation.workspace_id == workspace_id,
            AgentToolInvocation.run_id == run_id,
            AgentToolInvocation.call_id == call_id,
        )
        if for_update:
            statement = statement.with_for_update()
        return await self._session.scalar(statement)

    async def get_action_for_invocation(
        self,
        *,
        workspace_id: str,
        invocation_id: str,
        for_update: bool = False,
    ) -> AgentActionRequest | None:
        statement = select(AgentActionRequest).where(
            AgentActionRequest.workspace_id == workspace_id,
            AgentActionRequest.invocation_id == invocation_id,
        )
        if for_update:
            statement = statement.with_for_update()
        return await self._session.scalar(statement)

    async def get_owned_action_bundle(
        self,
        *,
        workspace_id: str,
        action_id: str,
        actor_type: str,
        actor_id: str,
        for_update: bool = False,
    ) -> tuple[
        AgentRun,
        AgentSupervisionSession,
        AgentToolInvocation,
        AgentActionRequest,
    ] | None:
        statement = (
            select(
                AgentRun,
                AgentSupervisionSession,
                AgentToolInvocation,
                AgentActionRequest,
            )
            .join(
                AgentSupervisionSession,
                (AgentSupervisionSession.workspace_id == AgentRun.workspace_id)
                & (AgentSupervisionSession.run_id == AgentRun.run_id),
            )
            .join(
                AgentActionRequest,
                (AgentActionRequest.workspace_id == AgentRun.workspace_id)
                & (AgentActionRequest.run_id == AgentRun.run_id),
            )
            .join(
                AgentToolInvocation,
                (AgentToolInvocation.workspace_id == AgentActionRequest.workspace_id)
                & (
                    AgentToolInvocation.invocation_id
                    == AgentActionRequest.invocation_id
                ),
            )
            .where(
                AgentRun.workspace_id == workspace_id,
                AgentRun.created_by_actor_type == actor_type,
                AgentRun.created_by_actor_id == actor_id,
                AgentActionRequest.action_id == action_id,
            )
        )
        if for_update:
            statement = statement.with_for_update()
        return (await self._session.execute(statement)).one_or_none()

    async def get_action(
        self,
        *,
        workspace_id: str,
        action_id: str,
        for_update: bool = False,
    ) -> AgentActionRequest | None:
        statement = select(AgentActionRequest).where(
            AgentActionRequest.workspace_id == workspace_id,
            AgentActionRequest.action_id == action_id,
        )
        if for_update:
            statement = statement.with_for_update()
        return await self._session.scalar(statement)

    async def get_invocation(
        self,
        *,
        workspace_id: str,
        invocation_id: str,
        for_update: bool = False,
    ) -> AgentToolInvocation | None:
        statement = select(AgentToolInvocation).where(
            AgentToolInvocation.workspace_id == workspace_id,
            AgentToolInvocation.invocation_id == invocation_id,
        )
        if for_update:
            statement = statement.with_for_update()
        return await self._session.scalar(statement)

    async def get_current_decision(
        self,
        *,
        workspace_id: str,
        action_id: str,
        for_update: bool = False,
    ) -> AgentActionDecision | None:
        statement = select(AgentActionDecision).where(
            AgentActionDecision.workspace_id == workspace_id,
            AgentActionDecision.action_id == action_id,
            AgentActionDecision.status == "current",
        )
        if for_update:
            statement = statement.with_for_update()
        return await self._session.scalar(statement)

    async def get_idempotent_decision(
        self,
        *,
        workspace_id: str,
        action_id: str,
        idempotency_key: str,
    ) -> AgentActionDecision | None:
        return await self._session.scalar(
            select(AgentActionDecision).where(
                AgentActionDecision.workspace_id == workspace_id,
                AgentActionDecision.action_id == action_id,
                AgentActionDecision.idempotency_key == idempotency_key,
            )
        )

    async def get_receipt(
        self,
        *,
        workspace_id: str,
        action_id: str,
        for_update: bool = False,
    ) -> AgentToolReceipt | None:
        statement = (
            select(AgentToolReceipt)
            .where(
                AgentToolReceipt.workspace_id == workspace_id,
                AgentToolReceipt.action_id == action_id,
            )
            .order_by(AgentToolReceipt.created_at.desc())
            .limit(1)
        )
        if for_update:
            statement = statement.with_for_update()
        return await self._session.scalar(statement)


__all__ = ["AgentActionRepository"]
