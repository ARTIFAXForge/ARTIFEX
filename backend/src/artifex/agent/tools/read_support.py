"""Shared, fail-closed infrastructure for bounded Workspace read Tools."""

from __future__ import annotations

from abc import ABC, abstractmethod
from typing import Annotated, Generic, TypeVar

from pydantic import BaseModel, StringConstraints
from sqlalchemy.ext.asyncio import AsyncSession

from artifex.agent.contracts import (
    IdempotencyStrategy,
    RedactionPolicy,
    ReconciliationStrategy,
    RiskLevel,
    SideEffectKind,
    SupervisionMode,
    ToolConcurrency,
    ToolExecutionContext,
)
from artifex.agent.tools.spec import (
    DeclaredRiskClassifier,
    RegisteredTool,
    ToolHandler,
    build_tool_spec,
)
from artifex.identity.permissions import Permission
from artifex.storage.postgres import AsyncSessionFactory
from artifex.storage.postgres.workspace_scope import set_workspace_scope


BoundedIdentifier = Annotated[
    str,
    StringConstraints(
        strip_whitespace=True,
        min_length=1,
        max_length=200,
        pattern=r"^[A-Za-z0-9][A-Za-z0-9_.:-]*$",
    ),
]
BoundedQuery = Annotated[
    str,
    StringConstraints(strip_whitespace=True, min_length=1, max_length=100),
]
BoundedLabel = Annotated[
    str,
    StringConstraints(strip_whitespace=True, min_length=1, max_length=300),
]

InputT = TypeVar("InputT", bound=BaseModel)
OutputT = TypeVar("OutputT", bound=BaseModel)


class WorkspaceReadHandler(ABC, Generic[InputT, OutputT]):
    """Own exactly one short, rolled-back, Workspace-scoped read transaction."""

    def __init__(self, session_factory: AsyncSessionFactory) -> None:
        self._session_factory = session_factory

    async def invoke(
        self,
        value: InputT,
        *,
        context: ToolExecutionContext,
    ) -> OutputT:
        async with self._session_factory() as session:
            set_workspace_scope(session, context.workspace_id)
            try:
                result = await self.read(
                    value,
                    session=session,
                    workspace_id=context.workspace_id,
                )
                await session.rollback()
                return result
            except BaseException:
                await session.rollback()
                raise

    @abstractmethod
    async def read(
        self,
        value: InputT,
        *,
        session: AsyncSession,
        workspace_id: str,
    ) -> OutputT:
        """Read one safe business projection without committing changes."""


class UnboundReadHandler:
    """Ensure a frozen catalog Tool cannot accidentally access persistence."""

    def __init__(self, exact_ref: str) -> None:
        self._exact_ref = exact_ref

    async def invoke(self, value: BaseModel, *, context: ToolExecutionContext):
        del value, context
        raise RuntimeError(
            f"{self._exact_ref} requires its server-owned database bindings"
        )


def build_read_tool(
    *,
    name: str,
    description: str,
    input_model: type[InputT],
    output_model: type[OutputT],
    permission: Permission,
    impact_class: str,
    timeout_seconds: float = 12,
    max_calls_per_run: int = 12,
) -> RegisteredTool[InputT, OutputT]:
    """Create an exact-version R1 Tool with one immutable reviewed contract."""

    return RegisteredTool(
        spec=build_tool_spec(
            name=name,
            version="1",
            description=description,
            input_model=input_model,
            output_model=output_model,
            required_permissions=(permission,),
            allowed_modes=(SupervisionMode.ASK_ME,),
            allowed_decision_sources=(),
            risk_level=RiskLevel.R1,
            impact_class=impact_class,
            side_effect_kind=SideEffectKind.NONE,
            idempotency=IdempotencyStrategy.NONE,
            provider_idempotency_required=False,
            reconciliation=ReconciliationStrategy.NONE,
            concurrency=ToolConcurrency.PARALLEL_READ,
            timeout_seconds=timeout_seconds,
            max_calls_per_run=max_calls_per_run,
            redaction_policy=RedactionPolicy.SAFE_PROJECTION_V1,
        ),
        handler=UnboundReadHandler(f"{name}@1"),
        risk_classifier=DeclaredRiskClassifier(),
    )


def bind_read_tool(
    tool: RegisteredTool[InputT, OutputT],
    handler: ToolHandler[InputT, OutputT],
) -> RegisteredTool[InputT, OutputT]:
    """Rebind execution without changing a Tool's immutable signed contract."""

    return RegisteredTool(
        spec=tool.spec,
        handler=handler,
        risk_classifier=DeclaredRiskClassifier(),
    )


__all__ = [
    "BoundedIdentifier",
    "BoundedLabel",
    "BoundedQuery",
    "WorkspaceReadHandler",
    "bind_read_tool",
    "build_read_tool",
]
