"""Safe skill and occupation-field discovery for Agent task planning."""

from __future__ import annotations

from typing import Annotated

from pydantic import Field, StringConstraints
from sqlalchemy.ext.asyncio import AsyncSession

from artifex.agent.contracts import StrictContract
from artifex.agent.tools.read_support import (
    BoundedIdentifier,
    BoundedLabel,
    BoundedQuery,
    WorkspaceReadHandler,
    bind_read_tool,
    build_read_tool,
)
from artifex.agent.tools.spec import RegisteredTool
from artifex.identity.permissions import Permission
from artifex.models.enums import ReviewStatus, SkillCategory
from artifex.ontology.field_service import (
    OccupationFieldNotFoundError,
    OccupationFieldService,
)
from artifex.ontology.skill_service import ListSkillsCommand, SkillService
from artifex.storage.postgres import AsyncSessionFactory
from artifex.storage.postgres.audit import AuditLogRepository
from artifex.storage.postgres.fields import OccupationFieldRepository
from artifex.storage.postgres.outbox import OutboxRepository
from artifex.storage.postgres.skills import SkillRepository


BoundedAlias = Annotated[
    str,
    StringConstraints(strip_whitespace=True, min_length=1, max_length=200),
]


class SearchSkillsToolInput(StrictContract):
    name_query: BoundedQuery | None = Field(
        default=None,
        description="技能规范名称或别名的模糊关键词，例如 Python、机器学习、LLM。",
        examples=["Python", "机器学习", "LLM"],
    )
    category: SkillCategory | None = Field(
        default=None,
        description="用户明确指定的技能分类；未知时省略，不要猜测。",
    )
    status: ReviewStatus = Field(
        default=ReviewStatus.PUBLISHED,
        description="默认只查询已发布技能；只有用户明确要求其他状态时才修改。",
    )
    limit: int = Field(default=10, ge=1, le=20, description="最多返回 20 个技能。")


class SkillSearchItem(StrictContract):
    skill_id: BoundedIdentifier
    skill_name: BoundedLabel
    category: SkillCategory
    aliases: tuple[BoundedAlias, ...] = Field(max_length=10)
    status: ReviewStatus


class SearchSkillsToolOutput(StrictContract):
    items: tuple[SkillSearchItem, ...] = Field(max_length=20)
    total: int = Field(ge=0)
    has_more: bool


class SkillSearchHandler(
    WorkspaceReadHandler[SearchSkillsToolInput, SearchSkillsToolOutput]
):
    async def read(
        self,
        value: SearchSkillsToolInput,
        *,
        session: AsyncSession,
        workspace_id: str,
    ) -> SearchSkillsToolOutput:
        del workspace_id
        service = SkillService(
            SkillRepository(session),
            AuditLogRepository(session),
            OutboxRepository(session),
        )
        page = await service.list_skills(
            ListSkillsCommand(
                page=1,
                page_size=value.limit,
                keyword=value.name_query,
                category=value.category.value if value.category is not None else None,
                status=value.status.value,
            )
        )
        return SearchSkillsToolOutput(
            items=tuple(
                SkillSearchItem(
                    skill_id=row.skill.skill_id,
                    skill_name=row.skill.name,
                    category=row.skill.category,
                    aliases=tuple(row.aliases[:10]),
                    status=row.skill.status,
                )
                for row in page.items
            ),
            total=page.total,
            has_more=page.has_next,
        )


class SearchFieldsToolInput(StrictContract):
    field_code: BoundedIdentifier | None = Field(
        default=None,
        description="用户提供或已查询到的真实职业领域编码；没有时使用 name_query。",
    )
    name_query: BoundedQuery | None = Field(
        default=None,
        description="领域编码或中文名称的模糊关键词，例如人工智能、软件开发。",
        examples=["人工智能", "软件开发", "data"],
    )
    status: ReviewStatus = Field(
        default=ReviewStatus.PUBLISHED,
        description="默认只查询已发布职业领域。",
    )
    limit: int = Field(default=10, ge=1, le=20, description="最多返回 20 个领域。")


class FieldSearchItem(StrictContract):
    field_code: BoundedIdentifier
    display_name: BoundedLabel
    status: ReviewStatus


class SearchFieldsToolOutput(StrictContract):
    items: tuple[FieldSearchItem, ...] = Field(max_length=20)
    total: int = Field(ge=0)
    has_more: bool


class FieldSearchHandler(
    WorkspaceReadHandler[SearchFieldsToolInput, SearchFieldsToolOutput]
):
    async def read(
        self,
        value: SearchFieldsToolInput,
        *,
        session: AsyncSession,
        workspace_id: str,
    ) -> SearchFieldsToolOutput:
        del workspace_id
        service = OccupationFieldService(OccupationFieldRepository(session), session)
        if value.field_code is not None:
            try:
                item = await service.get(value.field_code)
            except OccupationFieldNotFoundError:
                records = ()
            else:
                matches = item.status == value.status.value
                if matches and value.name_query is not None:
                    keyword = value.name_query.casefold()
                    matches = (
                        keyword in item.code.casefold()
                        or keyword in item.display_name.casefold()
                    )
                records = (item,) if matches else ()
            total = len(records)
            has_more = False
        else:
            page = await service.list(
                page=1,
                page_size=value.limit,
                status=value.status,
                keyword=value.name_query,
            )
            records = tuple(page.items)
            total = page.total
            has_more = page.has_next
        return SearchFieldsToolOutput(
            items=tuple(
                FieldSearchItem(
                    field_code=item.code,
                    display_name=item.display_name,
                    status=item.status,
                )
                for item in records
            ),
            total=total,
            has_more=has_more,
        )


SKILL_SEARCH_TOOL = build_read_tool(
    name="skills.search",
    description=(
        "只读搜索当前 Workspace 已发布的技能词典，支持规范名称、别名和分类筛选。"
        "用户询问某项技能、技术栈、同义词或有哪些能力时优先使用本工具；"
        "仅返回技能 ID、名称、分类和别名，不会创建或修改技能。"
    ),
    input_model=SearchSkillsToolInput,
    output_model=SearchSkillsToolOutput,
    permission=Permission.CATALOG_READ,
    impact_class="skill_catalog_read",
)

FIELD_SEARCH_TOOL = build_read_tool(
    name="fields.search",
    description=(
        "只读搜索当前 Workspace 已发布职业领域，支持编码精确定位和名称模糊查询。"
        "用户询问人工智能、软件开发等职业方向时使用；仅返回领域编码、名称和状态。"
    ),
    input_model=SearchFieldsToolInput,
    output_model=SearchFieldsToolOutput,
    permission=Permission.CATALOG_READ,
    impact_class="occupation_field_catalog_read",
)


def bind_skill_search_tool(
    session_factory: AsyncSessionFactory,
) -> RegisteredTool[SearchSkillsToolInput, SearchSkillsToolOutput]:
    return bind_read_tool(SKILL_SEARCH_TOOL, SkillSearchHandler(session_factory))


def bind_field_search_tool(
    session_factory: AsyncSessionFactory,
) -> RegisteredTool[SearchFieldsToolInput, SearchFieldsToolOutput]:
    return bind_read_tool(FIELD_SEARCH_TOOL, FieldSearchHandler(session_factory))


__all__ = [
    "FIELD_SEARCH_TOOL",
    "SKILL_SEARCH_TOOL",
    "FieldSearchHandler",
    "FieldSearchItem",
    "SearchFieldsToolInput",
    "SearchFieldsToolOutput",
    "SearchSkillsToolInput",
    "SearchSkillsToolOutput",
    "SkillSearchHandler",
    "SkillSearchItem",
    "bind_field_search_tool",
    "bind_skill_search_tool",
]
