from __future__ import annotations

from dataclasses import dataclass
from hashlib import sha256

from sqlalchemy.exc import IntegrityError
from sqlalchemy.ext.asyncio import AsyncSession

from artifex.models.enums import ReviewStatus, SkillCategory
from artifex.models.skill import Skill, SkillAlias, SkillName
from artifex.ontology.skill import normalize_ontology_name
from artifex.storage.postgres.outbox import OutboxRepository
from artifex.storage.postgres.skills import SkillRepository


class SkillAlreadyExistsError(Exception):
    pass


class SkillAliasConflictError(Exception):
    pass


class SkillNotFoundError(LookupError):
    pass


class SkillMergeConflictError(ValueError):
    pass


@dataclass(frozen=True, slots=True)
class CreateSkillCommand:
    skill_name: str
    category: SkillCategory
    description: str | None
    aliases: list[str]


@dataclass(frozen=True, slots=True)
class MergeSkillsCommand:
    target_skill_id: str
    merged_skill_ids: list[str]
    reason: str


@dataclass(frozen=True, slots=True)
class SkillResult:
    skill_id: str
    skill_name: str
    normalized_name: str
    category: str
    description: str | None
    aliases: list[str]
    status: str
    merged_into_skill_id: str | None


@dataclass(frozen=True, slots=True)
class SkillPageResult:
    items: list[SkillResult]
    page: int
    page_size: int
    total: int
    has_next: bool


@dataclass(frozen=True, slots=True)
class SkillMutationResult:
    skill_id: str
    status: str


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
        session: AsyncSession,
    ) -> None:
        self._repository = repository
        self._outbox_repository = outbox_repository
        self._session = session

    @staticmethod
    def _skill_id(normalized_name: str) -> str:
        digest = sha256(normalized_name.encode("utf-8")).hexdigest()[:32]
        return f"skill_{digest}"

    @staticmethod
    def _result(skill: Skill, aliases: list[str] | None = None) -> SkillResult:
        return SkillResult(
            skill_id=skill.skill_id,
            skill_name=skill.name,
            normalized_name=skill.normalized_name,
            category=skill.category,
            description=skill.description,
            aliases=aliases or [],
            status=skill.status,
            merged_into_skill_id=skill.merged_into_skill_id,
        )

    async def list(
        self,
        *,
        page: int,
        page_size: int,
        keyword: str | None,
        category: SkillCategory | None,
        status: ReviewStatus | None,
    ) -> SkillPageResult:
        normalized_keyword = (
            normalize_ontology_name(keyword) if keyword is not None else None
        )
        items, aliases, total = await self._repository.list(
            page=page,
            page_size=page_size,
            keyword=normalized_keyword,
            category=category.value if category is not None else None,
            status=status.value if status is not None else None,
        )
        return SkillPageResult(
            items=[
                self._result(item, aliases.get(item.skill_id, []))
                for item in items
            ],
            page=page,
            page_size=page_size,
            total=total,
            has_next=page * page_size < total,
        )

    async def create(self, command: CreateSkillCommand) -> SkillMutationResult:
        normalized_name = normalize_ontology_name(command.skill_name)
        normalized_aliases = [
            normalize_ontology_name(alias) for alias in command.aliases
        ]
        requested_names = [normalized_name, *normalized_aliases]
        if len(requested_names) != len(set(requested_names)):
            raise SkillAlreadyExistsError
        await self._ensure_names_available(requested_names)

        skill = Skill(
            skill_id=self._skill_id(normalized_name),
            name=command.skill_name,
            normalized_name=normalized_name,
            category=command.category.value,
            description=command.description,
            status=ReviewStatus.DRAFT.value,
        )
        aliases = [
            SkillAlias(
                skill_id=skill.skill_id,
                alias=alias,
                normalized_alias=normalized_alias,
                source="manual",
            )
            for alias, normalized_alias in zip(
                command.aliases,
                normalized_aliases,
                strict=True,
            )
        ]
        names = [
            SkillName(
                skill_id=skill.skill_id,
                display_name=command.skill_name,
                normalized_name=normalized_name,
                name_type="canonical",
                source="manual",
            ),
            *[
                SkillName(
                    skill_id=skill.skill_id,
                    display_name=alias,
                    normalized_name=normalized_alias,
                    name_type="alias",
                    source="manual",
                )
                for alias, normalized_alias in zip(
                    command.aliases,
                    normalized_aliases,
                    strict=True,
                )
            ],
        ]

        try:
            self._repository.add(skill)
            self._repository.add_aliases(aliases)
            self._repository.add_names(names)
            await self._repository.flush()
        except IntegrityError as error:
            await self._session.rollback()
            raise SkillAlreadyExistsError from error

        return SkillMutationResult(skill_id=skill.skill_id, status=skill.status)

    async def _ensure_names_available(self, normalized_names: list[str]) -> None:
        for normalized_name in normalized_names:
            if await self._repository.get_name_owner(normalized_name) is not None:
                raise SkillAlreadyExistsError

    async def merge(self, command: MergeSkillsCommand) -> MergeSkillsResult:
        skill_ids = [command.target_skill_id, *command.merged_skill_ids]
        locked = await self._repository.get_skills_for_update(skill_ids)
        skills_by_id = {skill.skill_id: skill for skill in locked}
        if set(skills_by_id) != set(skill_ids):
            missing = sorted(set(skill_ids) - set(skills_by_id))
            raise SkillNotFoundError(", ".join(missing))

        target = skills_by_id[command.target_skill_id]
        sources = [skills_by_id[skill_id] for skill_id in command.merged_skill_ids]
        allowed = {
            ReviewStatus.DRAFT.value,
            ReviewStatus.NEEDS_REVIEW.value,
            ReviewStatus.APPROVED.value,
            ReviewStatus.PUBLISHED.value,
        }
        if target.status not in allowed or any(source.status not in allowed for source in sources):
            raise SkillMergeConflictError("只有未归档且未拒绝的技能可以参与合并")
        if target.merged_into_skill_id is not None or any(
            source.merged_into_skill_id is not None for source in sources
        ):
            raise SkillMergeConflictError("已合并过的技能不能再次参与合并")

        migrated_alias_count = await self._migrate_aliases(target, sources)
        (
            migrated_relation_count,
            migrated_evidence_count,
            collapsed_relation_count,
        ) = await self._migrate_relations(target.skill_id, command.merged_skill_ids)

        for source in sources:
            SkillRepository.archive_skill(source, target_skill_id=target.skill_id)
        self._outbox_repository.enqueue_skill_merged(
            target_skill_id=target.skill_id,
            merged_skill_ids=command.merged_skill_ids,
        )

        try:
            await self._repository.flush()
        except IntegrityError as error:
            await self._session.rollback()
            raise SkillMergeConflictError("技能合并写入时发生冲突") from error

        return MergeSkillsResult(
            target_skill_id=target.skill_id,
            merged_skill_ids=command.merged_skill_ids,
            status="succeeded",
            migrated_alias_count=migrated_alias_count,
            migrated_relation_count=migrated_relation_count,
            migrated_evidence_count=migrated_evidence_count,
            collapsed_relation_count=collapsed_relation_count,
        )

    async def _migrate_aliases(self, target: Skill, sources: list[Skill]) -> int:
        migrated = 0
        merge_participant_ids = {
            target.skill_id,
            *(source.skill_id for source in sources),
        }
        for source in sources:
            normalized_alias = source.normalized_name
            owner = await self._repository.get_name_owner(normalized_alias)
            if owner is not None and owner.skill_id not in merge_participant_ids:
                raise SkillAliasConflictError("技能别名已被其他技能占用")
            migrated += await self._repository.insert_alias_if_absent(
                skill_id=target.skill_id,
                alias=source.name,
                normalized_alias=normalized_alias,
                source="merge",
            )
        migrated += await self._repository.migrate_aliases_to_target(
            target_skill_id=target.skill_id,
            source_skill_ids=[source.skill_id for source in sources],
        )
        await self._repository.migrate_names_to_target(
            target_skill_id=target.skill_id,
            source_skill_ids=[source.skill_id for source in sources],
        )
        return migrated

    async def _migrate_relations(
        self,
        target_skill_id: str,
        source_skill_ids: list[str],
    ) -> tuple[int, int, int]:
        migrated_relations = 0
        migrated_evidences = 0
        collapsed_relations = 0
        source_relations = await self._repository.list_relations_for_skills(
            source_skill_ids
        )

        for relation in source_relations:
            target_relation = await self._repository.get_target_relation(
                job_version_id=relation.job_version_id,
                target_skill_id=target_skill_id,
            )
            if target_relation is None:
                migrated_relations += await self._repository.update_relation_skill(
                    relation_id=relation.job_version_skill_id,
                    target_skill_id=target_skill_id,
                )
                continue

            SkillRepository.merge_relation_attributes(
                target_relation=target_relation,
                source_relation=relation,
            )
            migrated_evidences += await self._repository.migrate_relation_evidences(
                source_relation_id=relation.job_version_skill_id,
                target_relation_id=target_relation.job_version_skill_id,
            )
            collapsed_relations += await self._repository.delete_relation(
                relation.job_version_skill_id
            )

        return migrated_relations, migrated_evidences, collapsed_relations


__all__ = [
    "CreateSkillCommand",
    "MergeSkillsCommand",
    "MergeSkillsResult",
    "SkillAliasConflictError",
    "SkillAlreadyExistsError",
    "SkillMergeConflictError",
    "SkillMutationResult",
    "SkillNotFoundError",
    "SkillPageResult",
    "SkillResult",
    "SkillService",
]
