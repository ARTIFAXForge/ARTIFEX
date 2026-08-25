"""Reviewed contract for the first production Agent Tool."""

from __future__ import annotations

from typing import Annotated

from pydantic import AnyHttpUrl, Field, StringConstraints, model_validator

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
from artifex.storage.postgres import AsyncSessionFactory
from artifex.storage.postgres.data_sources import DataSourceRepository
from artifex.storage.postgres.workspace_scope import set_workspace_scope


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
BoundedIdentifier = Annotated[
    str,
    StringConstraints(
        strip_whitespace=True,
        min_length=1,
        max_length=200,
        pattern=r"^[A-Za-z0-9][A-Za-z0-9_.:-]*$",
    ),
]
BoundedSearchQuery = Annotated[
    str,
    StringConstraints(strip_whitespace=True, min_length=1, max_length=100),
]


class SearchDataSourcesToolInput(StrictContract):
    """List current-Workspace sources or resolve a user-supplied name/ID."""

    source_id: BoundedIdentifier | None = Field(
        default=None,
        description="已知的现有数据源 ID；按名称查找时省略，不得编造。",
        examples=["src_123"],
    )
    name_query: BoundedSearchQuery | None = Field(
        default=None,
        description="数据源名称的模糊关键词，例如 校园招聘、企业官网；列出全部时省略。",
        examples=["校园招聘", "企业官网"],
    )
    source_type: SourceType | None = Field(
        default=None,
        description="用户明确要求的数据源类型；未指定时不要额外过滤。",
    )
    limit: int = Field(
        default=10,
        ge=1,
        le=20,
        description="最多返回的数据源数量，默认 10，最大 20。",
    )


class DataSourceSearchItem(StrictContract):
    source_id: BoundedIdentifier
    name: NonEmptyName
    source_type: SourceType
    trust_level: TrustLevel
    status: DataSourceStatus


class SearchDataSourcesToolOutput(StrictContract):
    items: tuple[DataSourceSearchItem, ...] = Field(max_length=20)
    total: int = Field(ge=0)
    has_more: bool


class DataSourceSearchHandler:
    def __init__(self, session_factory: AsyncSessionFactory) -> None:
        self._session_factory = session_factory

    async def invoke(
        self,
        value: SearchDataSourcesToolInput,
        *,
        context,
    ) -> SearchDataSourcesToolOutput:
        async with self._session_factory() as session:
            set_workspace_scope(session, context.workspace_id)
            try:
                repository = DataSourceRepository(session)
                if value.source_id is not None:
                    item = await repository.get_by_id(value.source_id)
                    matches = item is not None and (
                        value.source_type is None
                        or item.source_type == value.source_type.value
                    )
                    if matches and value.name_query is not None:
                        matches = value.name_query.casefold() in item.name.casefold()
                    sources = [item] if matches else []
                    total = len(sources)
                else:
                    sources, total = await repository.list(
                        page=1,
                        page_size=value.limit,
                        source_type=value.source_type,
                        keyword=value.name_query,
                    )
                items = tuple(
                    DataSourceSearchItem(
                        source_id=item.source_id,
                        name=item.name,
                        source_type=item.source_type,
                        trust_level=item.trust_level,
                        status=item.status,
                    )
                    for item in sources
                )
                await session.rollback()
                return SearchDataSourcesToolOutput(
                    items=items,
                    total=total,
                    has_more=total > len(items),
                )
            except BaseException:
                await session.rollback()
                raise


class _UnboundDataSourceSearchHandler:
    async def invoke(self, value, *, context):  # pragma: no cover - safety tripwire
        del value, context
        raise RuntimeError(
            "data_sources.search@1 requires its server-owned database bindings"
        )


DATA_SOURCE_SEARCH_TOOL = RegisteredTool(
    spec=build_tool_spec(
        name="data_sources.search",
        version="1",
        description=(
            "只读搜索或列出当前 Workspace 的现有数据源，支持名称模糊查询和 ID 精确定位。"
            "向已有数据源导入 JD 但只知道数据源名称时，先用本工具取得真实 source_id。"
            "仅返回 ID、名称、类型、可信度和状态，不会创建或修改数据源。"
        ),
        input_model=SearchDataSourcesToolInput,
        output_model=SearchDataSourcesToolOutput,
        required_permissions=(Permission.DATA_READ,),
        allowed_modes=(SupervisionMode.ASK_ME,),
        allowed_decision_sources=(),
        risk_level=RiskLevel.R1,
        impact_class="data_source_catalog_read",
        side_effect_kind=SideEffectKind.NONE,
        idempotency=IdempotencyStrategy.NONE,
        provider_idempotency_required=False,
        reconciliation=ReconciliationStrategy.NONE,
        concurrency=ToolConcurrency.PARALLEL_READ,
        timeout_seconds=10,
        max_calls_per_run=20,
        redaction_policy=RedactionPolicy.SAFE_PROJECTION_V1,
    ),
    handler=_UnboundDataSourceSearchHandler(),
    risk_classifier=DeclaredRiskClassifier(),
)


def bind_data_source_search_tool(
    session_factory: AsyncSessionFactory,
) -> RegisteredTool[SearchDataSourcesToolInput, SearchDataSourcesToolOutput]:
    return RegisteredTool(
        spec=DATA_SOURCE_SEARCH_TOOL.spec,
        handler=DataSourceSearchHandler(session_factory),
        risk_classifier=DeclaredRiskClassifier(),
    )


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
    "DATA_SOURCE_SEARCH_TOOL",
    "DataSourceSearchHandler",
    "DataSourceSearchItem",
    "SearchDataSourcesToolInput",
    "SearchDataSourcesToolOutput",
    "bind_data_source_search_tool",
    "data_source_create_safe_summary",
]
