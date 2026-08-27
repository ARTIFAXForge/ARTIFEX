from __future__ import annotations

from dataclasses import dataclass
from uuid import uuid4

from sqlalchemy.exc import IntegrityError

from artifex.models.enums import ReviewStatus
from artifex.models.skill import Skill, SkillAlias
from artifex.ontology.skill import normalize_ontology_name
from artifex.ontology.skill_limits import (
    MAX_SKILL_ALIASES,
    MAX_SKILL_DESCRIPTION_CHARS,
    MAX_SKILL_IDENTIFIER_CHARS,
    MAX_SKILL_MERGE_REASON_CHARS,
    MAX_SKILL_MERGE_SOURCES,
    MAX_SKILL_NAME_CHARS,
)
from artifex.storage.postgres.audit import AuditLogRepository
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


class SkillTransitionError(ValueError):
    pass


class SkillMergeInProgressError(RuntimeError):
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
class SkillArchiveResult:
    skill_id: str
    status: str


@dataclass(frozen=True, slots=True)
class MergeSkillsCommand:
    target_skill_id: str
    merged_skill_ids: list[str]
    reason: str
    request_id: str | None = None
    actor_type: str | None = None
    actor_id: str | None = None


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
        audit_repository: AuditLogRepository,
        outbox_repository: OutboxRepository,
    ) -> None:
        self._repository = repository
        self._audit_repository = audit_repository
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
        _validate_create_skill_command(command)
        normalized_name = normalize_ontology_name(command.skill_name)
        normalized_aliases = [
            normalize_ontology_name(alias) for alias in command.aliases
        ]
        if normalized_name in normalized_aliases:
            raise SkillValidationError("技能别名不能与规范名称重复")
        if len(set(normalized_aliases)) != len(normalized_aliases):
            raise SkillValidationError("技能别名不能重复")

        normalized_names = {normalized_name, *normalized_aliases}
        await self._repository.lock_normalized_names(normalized_names)
        if await self._repository.normalized_names_in_use(normalized_names):
            raise SkillConflictError("技能规范名称或别名已被占用")

        skill = Skill(
            skill_id=f"skill_{uuid4().hex}",
            name=command.skill_name,
            normalized_name=normalized_name,
            category=command.category,
            description=command.description,
            status=ReviewStatus.PUBLISHED.value,
        )
        alias_rows: list[SkillAlias] = []
        for alias, normalized_alias in zip(
            command.aliases,
            normalized_aliases,
            strict=True,
        ):
            alias_rows.append(
                SkillAlias(
                    skill_id=skill.skill_id,
                    alias=alias,
                    normalized_alias=normalized_alias,
                    source="manual",
                )
            )
        try:
            created = await self._repository.create_skill(skill, alias_rows)
        except IntegrityError as error:
            await self._repository.rollback()
            raise SkillConflictError("技能规范名称或别名已被占用") from error
        self._outbox_repository.enqueue_skill_published(created.skill_id)
        return CreateSkillResult(skill_id=created.skill_id, status=created.status)

    async def archive_skill(self, skill_id: str) -> SkillArchiveResult:
        skill = await self._repository.get_skill_for_update(skill_id)
        if skill is None:
            raise SkillNotFoundError([skill_id])
        already_archived = skill.status == ReviewStatus.ARCHIVED.value
        skill.status = ReviewStatus.ARCHIVED.value
        if not already_archived and self._outbox_repository is not None:
            self._outbox_repository.enqueue_skill_archived(skill.skill_id)
        await self._repository.flush()
        return SkillArchiveResult(skill_id=skill.skill_id, status=skill.status)

    async def unarchive_skill(self, skill_id: str) -> SkillArchiveResult:
        skill = await self._repository.get_skill_for_update(skill_id)
        if skill is None:
            raise SkillNotFoundError([skill_id])
        if skill.status == ReviewStatus.PUBLISHED.value:
            return SkillArchiveResult(skill_id=skill.skill_id, status=skill.status)
        if skill.status != ReviewStatus.ARCHIVED.value:
            raise SkillTransitionError(
                f"状态为 {skill.status!r} 的技能不能取消归档"
            )
        if skill.merged_into_skill_id is not None:
            raise SkillTransitionError("已合并的来源技能不能取消归档")

        skill.status = ReviewStatus.PUBLISHED.value
        if self._outbox_repository is not None:
            self._outbox_repository.enqueue_skill_published(skill.skill_id)
        await self._repository.flush()
        return SkillArchiveResult(skill_id=skill.skill_id, status=skill.status)

    async def merge_skills(
        self,
        command: MergeSkillsCommand,
        *,
        resolution_run_lock_held: bool = False,
    ) -> MergeSkillsResult:
        _validate_merge_skills_command(command)
        if command.target_skill_id in command.merged_skill_ids:
            raise SkillValidationError("目标技能不能出现在待合并技能列表中")
        if len(set(command.merged_skill_ids)) != len(command.merged_skill_ids):
            raise SkillValidationError("待合并技能 ID 不能重复")
        if (
            not resolution_run_lock_held
            and not await self._repository.try_lock_resolution_run()
        ):
            raise SkillMergeInProgressError("另一个技能合并或自动解析任务正在运行")

        try:
            stats = await self._repository.merge_skills(
                target_skill_id=command.target_skill_id,
                merged_skill_ids=command.merged_skill_ids,
            )
        except IntegrityError as error:
            await self._repository.rollback()
            raise SkillConflictError("技能合并发生持久化冲突") from error

        self._audit_repository.record_skill_merge(
            target_skill_id=command.target_skill_id,
            merged_skill_ids=command.merged_skill_ids,
            reason=command.reason,
            stats=stats,
            request_id=command.request_id,
            actor_type=command.actor_type,
            actor_id=command.actor_id,
        )
        self._outbox_repository.enqueue_skill_merged(
            target_skill_id=command.target_skill_id,
            merged_skill_ids=command.merged_skill_ids,
            reason=command.reason,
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


def _require_bounded_text(
    value: str | None,
    *,
    field_name: str,
    max_length: int,
) -> None:
    if value is None:
        return
    if (
        not isinstance(value, str)
        or not value.strip()
        or len(value.strip()) > max_length
    ):
        raise SkillValidationError(f"{field_name} 必须为 1-{max_length} 个字符")


def _validate_create_skill_command(command: CreateSkillCommand) -> None:
    _require_bounded_text(
        command.skill_name,
        field_name="skill_name",
        max_length=MAX_SKILL_NAME_CHARS,
    )
    _require_bounded_text(
        command.description,
        field_name="description",
        max_length=MAX_SKILL_DESCRIPTION_CHARS,
    )
    if len(command.aliases) > MAX_SKILL_ALIASES:
        raise SkillValidationError(f"aliases 最多允许 {MAX_SKILL_ALIASES} 项")
    for index, alias in enumerate(command.aliases):
        _require_bounded_text(
            alias,
            field_name=f"aliases[{index}]",
            max_length=MAX_SKILL_NAME_CHARS,
        )


def _validate_merge_skills_command(command: MergeSkillsCommand) -> None:
    _require_bounded_text(
        command.target_skill_id,
        field_name="target_skill_id",
        max_length=MAX_SKILL_IDENTIFIER_CHARS,
    )
    if not command.merged_skill_ids:
        raise SkillValidationError("merged_skill_ids 至少需要 1 项")
    if len(command.merged_skill_ids) > MAX_SKILL_MERGE_SOURCES:
        raise SkillValidationError(
            f"merged_skill_ids 最多允许 {MAX_SKILL_MERGE_SOURCES} 项"
        )
    for index, skill_id in enumerate(command.merged_skill_ids):
        _require_bounded_text(
            skill_id,
            field_name=f"merged_skill_ids[{index}]",
            max_length=MAX_SKILL_IDENTIFIER_CHARS,
        )
    _require_bounded_text(
        command.reason,
        field_name="reason",
        max_length=MAX_SKILL_MERGE_REASON_CHARS,
    )


__all__ = [
    "CreateSkillCommand",
    "CreateSkillResult",
    "ListSkillsCommand",
    "MergeSkillsCommand",
    "MergeSkillsResult",
    "SkillConflictError",
    "SkillArchiveResult",
    "SkillMergeInProgressError",
    "SkillMergeConflictError",
    "SkillNotFoundError",
    "SkillTransitionError",
    "SkillService",
    "SkillValidationError",
]
