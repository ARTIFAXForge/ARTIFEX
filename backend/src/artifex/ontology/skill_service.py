from __future__ import annotations

from dataclasses import dataclass
from uuid import uuid4

from sqlalchemy.exc import IntegrityError

from artifex.models.enums import ReviewStatus
from artifex.models.skill import Skill, SkillAlias
from artifex.ontology.skill import normalize_ontology_name
from artifex.storage.postgres.outbox import OutboxRepository
from artifex.storage.postgres.skills import (
    SkillListPage,
    SkillMergeConflictError,
    SkillNotFoundError,
    SkillRepository,
)


class SkillConflictError(ValueError):
    pass


class SkillValidationError(ValueError):
    pass


@dataclass(frozen=True, slots=True)
class ListSkillsCommand:
    page: int
    page_size: int
    keyword: str | None
    category: str | None
    status: str | None


@dataclass(frozen=True, slots=True)
class CreateSkillCommand:
    skill_name: str
    category: str
    description: str | None
    aliases: list[str]


@dataclass(frozen=True, slots=True)
class CreateSkillResult:
    skill_id: str
    status: str


@dataclass(frozen=True, slots=True)
class MergeSkillsCommand:
    target_skill_id: str
    merged_skill_ids: list[str]
    reason: str


@dataclass(frozen=True, slots=True)
class MergeSkillsResult:
    target_skill_id: str
    merged_skill_ids: list[str]
    status: str
    migrated_alias_count: int
    migrated_relation_count: int
    migrated_evidence_count: int
    collapsed_relation_count: int


class SkillService:
    def __init__(
        self,
        repository: SkillRepository,
        outbox_repository: OutboxRepository,
    ) -> None:
        self._repository = repository
        self._outbox_repository = outbox_repository

    async def list_skills(self, command: ListSkillsCommand) -> SkillListPage:
        keyword = (
            normalize_ontology_name(command.keyword)
            if command.keyword is not None and command.keyword.strip()
            else None
        )
        return await self._repository.list_skills(
            page=command.page,
            page_size=command.page_size,
            keyword=keyword,
            category=command.category,
            status=command.status,
        )

    async def create_skill(self, command: CreateSkillCommand) -> CreateSkillResult:
        normalized_name = normalize_ontology_name(command.skill_name)
        normalized_aliases = {
            normalize_ontology_name(alias)
            for alias in command.aliases
            if normalize_ontology_name(alias) != normalized_name
        }
        if await self._repository.normalized_skill_exists(normalized_name):
            raise SkillConflictError("技能规范名称已存在")
        if await self._repository.normalized_alias_exists(normalized_aliases):
            raise SkillConflictError("技能别名已被占用")

        skill = Skill(
            skill_id=f"skill_{uuid4().hex}",
            name=command.skill_name,
            normalized_name=normalized_name,
            category=command.category,
            description=command.description,
            status=ReviewStatus.DRAFT.value,
        )
        alias_rows: list[SkillAlias] = []
        seen_aliases: set[str] = set()
        for alias in command.aliases:
            normalized_alias = normalize_ontology_name(alias)
            if (
                normalized_alias not in normalized_aliases
                or normalized_alias in seen_aliases
            ):
                continue
            alias_rows.append(
                SkillAlias(
                    skill_id=skill.skill_id,
                    alias=alias,
                    normalized_alias=normalized_alias,
                    source="manual",
                )
            )
            seen_aliases.add(normalized_alias)
        try:
            created = await self._repository.create_skill(skill, alias_rows)
        except IntegrityError as error:
            await self._repository.rollback()
            raise SkillConflictError("技能规范名称或别名已被占用") from error
        return CreateSkillResult(skill_id=created.skill_id, status=created.status)

    async def merge_skills(self, command: MergeSkillsCommand) -> MergeSkillsResult:
        if command.target_skill_id in command.merged_skill_ids:
            raise SkillValidationError("目标技能不能出现在待合并技能列表中")
        if len(set(command.merged_skill_ids)) != len(command.merged_skill_ids):
            raise SkillValidationError("待合并技能 ID 不能重复")

        try:
            stats = await self._repository.merge_skills(
                target_skill_id=command.target_skill_id,
                merged_skill_ids=command.merged_skill_ids,
            )
        except IntegrityError as error:
            await self._repository.rollback()
            raise SkillConflictError("技能合并发生持久化冲突") from error

        self._outbox_repository.enqueue_skill_merged(
            target_skill_id=command.target_skill_id,
            merged_skill_ids=command.merged_skill_ids,
        )
        return MergeSkillsResult(
            target_skill_id=command.target_skill_id,
            merged_skill_ids=command.merged_skill_ids,
            status="succeeded",
            migrated_alias_count=stats.migrated_alias_count,
            migrated_relation_count=stats.migrated_relation_count,
            migrated_evidence_count=stats.migrated_evidence_count,
            collapsed_relation_count=stats.collapsed_relation_count,
        )


__all__ = [
    "CreateSkillCommand",
    "CreateSkillResult",
    "ListSkillsCommand",
    "MergeSkillsCommand",
    "MergeSkillsResult",
    "SkillConflictError",
    "SkillMergeConflictError",
    "SkillNotFoundError",
    "SkillService",
    "SkillValidationError",
]
