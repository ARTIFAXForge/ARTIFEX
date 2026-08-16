"""Reviewed contract for the first production Agent Tool."""

from __future__ import annotations

from typing import Annotated

from pydantic import AnyHttpUrl, StringConstraints, model_validator

from artifex.agent.contracts import (
    DecisionSource,
    IdempotencyStrategy,
    RedactionPolicy,
    ReconciliationStrategy,
    RiskLevel,
    SideEffectKind,
    StrictContract,
    SupervisionMode,
    ToolConcurrency,
)
from artifex.agent.tools.spec import (
    DeclaredRiskClassifier,
    RegisteredTool,
    build_tool_spec,
)
from artifex.identity.permissions import Permission
from artifex.models.data_source import DataSourceStatus, SourceType, TrustLevel


NonEmptyName = Annotated[
    str,
    StringConstraints(strip_whitespace=True, min_length=1, max_length=200),
]
OptionalLicense = Annotated[
    str,
    StringConstraints(strip_whitespace=True, min_length=1, max_length=100),
]
OptionalDescription = Annotated[
    str,
    StringConstraints(strip_whitespace=True, min_length=1, max_length=20_000),
]


class CreateDataSourceToolInput(StrictContract):
    """Canonical input accepted by ``data_sources.create@1``."""

    name: NonEmptyName
    source_type: SourceType
    base_url: AnyHttpUrl | None = None
    license: OptionalLicense | None = None
    trust_level: TrustLevel
    description: OptionalDescription | None = None

    @model_validator(mode="after")
    def reject_credentials_in_reviewed_url(self) -> CreateDataSourceToolInput:
        if self.base_url is None:
            return self
        if (
            self.base_url.username is not None
            or self.base_url.password is not None
            or self.base_url.query is not None
            or self.base_url.fragment is not None
        ):
            raise ValueError(
                "base_url cannot contain credentials, query parameters, or fragments"
            )
        return self


class CreateDataSourceToolOutput(StrictContract):
    """Safe projection returned to the Planner and Agent client."""

    source_id: str
    name: str
    source_type: SourceType
    base_url: str | None = None
    license: str | None = None
    trust_level: TrustLevel
    description: str | None = None
    status: DataSourceStatus


class _ApprovalOnlyDataSourceHandler:
    """Prevent the generic read-only pipeline from bypassing Action execution."""

    async def invoke(self, value, *, context):  # pragma: no cover - safety tripwire
        del value, context
        raise RuntimeError(
            "data_sources.create@1 must execute through the approved Action port"
        )


DATA_SOURCE_CREATE_TOOL = RegisteredTool(
    spec=build_tool_spec(
        name="data_sources.create",
        version="1",
        description=(
            "Create one Workspace data-source registration after a formal "
            "approval decision"
        ),
        input_model=CreateDataSourceToolInput,
        output_model=CreateDataSourceToolOutput,
        required_permissions=(Permission.DATA_MANAGE,),
        allowed_modes=(SupervisionMode.ASK_ME,),
        # AI is a real decision actor in the frozen Tool contract. The current
        # ask_me runtime enables Human only; review_for_me grants arrive later.
        allowed_decision_sources=(DecisionSource.HUMAN, DecisionSource.AI),
        risk_level=RiskLevel.R2,
        impact_class="data_source_create",
        side_effect_kind=SideEffectKind.LOCAL_TRANSACTION,
        idempotency=IdempotencyStrategy.INVOCATION_KEY,
        provider_idempotency_required=False,
        reconciliation=ReconciliationStrategy.LOOKUP_BY_IDEMPOTENCY_KEY,
        concurrency=ToolConcurrency.SERIAL,
        timeout_seconds=10,
        max_calls_per_run=3,
        redaction_policy=RedactionPolicy.SAFE_PROJECTION_V1,
    ),
    handler=_ApprovalOnlyDataSourceHandler(),
    risk_classifier=DeclaredRiskClassifier(),
)


def data_source_create_safe_summary(
    value: CreateDataSourceToolInput,
) -> dict[str, str | None]:
    """Return the bounded review view; never include credentials or raw files."""

    return {
        "name": value.name,
        "source_type": value.source_type.value,
        "base_url": str(value.base_url) if value.base_url is not None else None,
        "license": value.license,
        "trust_level": value.trust_level.value,
        "description": value.description,
    }


__all__ = [
    "CreateDataSourceToolInput",
    "CreateDataSourceToolOutput",
    "DATA_SOURCE_CREATE_TOOL",
    "data_source_create_safe_summary",
]
