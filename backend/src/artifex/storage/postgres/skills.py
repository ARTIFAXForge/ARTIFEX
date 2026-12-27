from __future__ import annotations

from collections import defaultdict
from dataclasses import dataclass
from typing import Mapping, Sequence

from sqlalchemy import case, func, or_, select, text
from sqlalchemy.dialects.postgresql import insert
from sqlalchemy.dialects.mysql import insert as mysql_insert
from sqlalchemy.ext.asyncio import AsyncSession

from artifex.models.enums import ReviewStatus
from artifex.models.job import JobSkillEvidence, JobVersionSkill
from artifex.models.skill import Skill, SkillAlias
from artifex.storage.postgres.skill_names import lock_skill_names
from artifex.storage.postgres.sql_dialect import acquire_transaction_locks, is_mysql
from artifex.storage.postgres.workspace_scope import get_workspace_scope


_LOCK_SKILL_MERGE = text(
    "SELECT pg_advisory_xact_lock(hashtextextended('skill-merge', 0))"
)
_TRY_LOCK_SKILL_RESOLUTION_RUN = text(
    "SELECT pg_try_advisory_xact_lock(hashtextextended('skill-resolution-run', 0))"
)
_EVIDENCE_MOVE_BATCH_SIZE = 500


@dataclass(frozen=True, slots=True)
class SkillListRow:
    skill: Skill
    aliases: tuple[str, ...]


@dataclass(frozen=True, slots=True)
class SkillListPage:
    items: tuple[SkillListRow, ...]
    page: int
    page_size: int
    total: int
    has_next: bool


@dataclass(frozen=True, slots=True)
class MergeStats:
    migrated_alias_count: int
    migrated_relation_count: int
    migrated_evidence_count: int
    collapsed_relation_count: int


class SkillRepository:
    def __init__(self, session: AsyncSession) -> None:
        self._session = session

    async def list_skills(
        self,
        *,
        page: int,
        page_size: int,
        keyword: str | None,
        category: str | None,
        status: str | None,
    ) -> SkillListPage:
        conditions = []
        if keyword:
            pattern = f"%{keyword}%"
            matching_alias = (
                select(SkillAlias.alias_id)
                .where(
                    SkillAlias.skill_id == Skill.skill_id,
                    SkillAlias.workspace_id == Skill.workspace_id,
                    or_(
                        SkillAlias.alias.ilike(pattern),
                        SkillAlias.normalized_alias.ilike(pattern),
                    ),
                )
                .exists()
            )
            conditions.append(
                or_(
                    Skill.name.ilike(pattern),
                    Skill.normalized_name.ilike(pattern),
                    matching_alias,
                )
            )
        if category:
            conditions.append(Skill.category == category)
        if status:
            conditions.append(Skill.status == status)

        total = await self._session.scalar(
            select(func.count()).select_from(Skill).where(*conditions)
        )
        skills = (
            (
                await self._session.scalars(
                    select(Skill)
                    .where(*conditions)
                    .order_by(
                        case(
                            (
                                Skill.status == ReviewStatus.ARCHIVED.value,
                                1,
                            ),
                            else_=0,
                        ),
                        Skill.normalized_name,
                        Skill.skill_id,
                    )
                    .offset((page - 1) * page_size)
                    .limit(page_size)
                )
            )
            .unique()
            .all()
        )
        aliases_by_skill_id = await self._aliases_by_skill_id(
            [skill.skill_id for skill in skills]
        )
        total_count = int(total or 0)
        return SkillListPage(
            items=tuple(
                SkillListRow(
                    skill=skill,
                    aliases=tuple(aliases_by_skill_id.get(skill.skill_id, ())),
                )
                for skill in skills
            ),
            page=page,
            page_size=page_size,
            total=total_count,
            has_next=page * page_size < total_count,
        )

    async def create_skill(
        self,
        skill: Skill,
        aliases: Sequence[SkillAlias],
    ) -> Skill:
        self._session.add(skill)
        self._session.add_all(list(aliases))
        await self._session.flush()
        return skill

    async def flush(self) -> None:
        await self._session.flush()

    async def get_skill_for_update(self, skill_id: str) -> Skill | None:
        return await self._session.scalar(
            select(Skill).where(Skill.skill_id == skill_id).with_for_update()
        )

    async def lock_normalized_names(self, normalized_names: set[str]) -> None:
        await lock_skill_names(self._session, normalized_names)

    async def normalized_names_in_use(self, normalized_names: set[str]) -> bool:
        if not normalized_names:
            return False
        skill_id = await self._session.scalar(
            select(Skill.skill_id)
            .where(Skill.normalized_name.in_(normalized_names))
            .limit(1)
        )
        if skill_id is not None:
            return True
        alias_id = await self._session.scalar(
            select(SkillAlias.alias_id)
            .where(SkillAlias.normalized_alias.in_(normalized_names))
            .limit(1)
        )
        return alias_id is not None

    async def try_lock_resolution_run(self) -> bool:
        """Prevent a manual merge from overlapping a global resolution run."""
        if is_mysql(self._session):
            holder = await self._session.scalar(
                text("SELECT IS_USED_LOCK('skill-resolution-run')")
            )
            return holder is None
        return bool(await self._session.scalar(_TRY_LOCK_SKILL_RESOLUTION_RUN))

    async def merge_skills(
        self,
        *,
        target_skill_id: str,
        merged_skill_ids: list[str],
    ) -> MergeStats:
        all_skill_ids = [target_skill_id, *merged_skill_ids]
        skills = await self.lock_merge_candidates(all_skill_ids)
        skill_by_id = {skill.skill_id: skill for skill in skills}
        missing = [
            skill_id for skill_id in all_skill_ids if skill_id not in skill_by_id
        ]
        if missing:
            raise SkillNotFoundError(missing)

        allowed_statuses = {
            ReviewStatus.DRAFT.value,
            ReviewStatus.NEEDS_REVIEW.value,
            ReviewStatus.APPROVED.value,
            ReviewStatus.PUBLISHED.value,
        }
        invalid = [
            skill.skill_id
            for skill in skills
            if skill.status not in allowed_statuses
            or skill.merged_into_skill_id is not None
        ]
        if invalid:
            raise SkillMergeConflictError(f"技能状态不允许合并: {', '.join(invalid)}")

        migrated_alias_count = await self._merge_aliases(
            target=skill_by_id[target_skill_id],
            sources=[skill_by_id[skill_id] for skill_id in merged_skill_ids],
        )
        (
            migrated_relation_count,
            migrated_evidence_count,
            collapsed_relation_count,
        ) = await self._merge_relations(
            target_skill_id=target_skill_id,
            merged_skill_ids=merged_skill_ids,
        )

        skill_by_id[target_skill_id].status = ReviewStatus.PUBLISHED.value
        for skill_id in merged_skill_ids:
            source = skill_by_id[skill_id]
            source.status = ReviewStatus.ARCHIVED.value
            source.merged_into_skill_id = target_skill_id

        await self._session.flush()
        return MergeStats(
            migrated_alias_count=migrated_alias_count,
            migrated_relation_count=migrated_relation_count,
            migrated_evidence_count=migrated_evidence_count,
            collapsed_relation_count=collapsed_relation_count,
        )

    async def lock_merge_candidates(
        self,
        skill_ids: Sequence[str],
    ) -> tuple[Skill, ...]:
        """Serialize merges, then lock all names before the related Skill rows."""
        if is_mysql(self._session):
            await acquire_transaction_locks(self._session, ["skill-merge"])
        else:
            await self._session.execute(_LOCK_SKILL_MERGE)
        canonical_names = set(
            (
                await self._session.scalars(
                    select(Skill.normalized_name).where(Skill.skill_id.in_(skill_ids))
                )
            ).all()
        )
        alias_names = set(
            (
                await self._session.scalars(
                    select(SkillAlias.normalized_alias).where(
                        SkillAlias.skill_id.in_(skill_ids)
                    )
                )
            ).all()
        )
        await lock_skill_names(self._session, canonical_names | alias_names)

        skills = (
            (
                await self._session.scalars(
                    select(Skill)
                    .where(Skill.skill_id.in_(skill_ids))
                    .order_by(Skill.skill_id)
                    .with_for_update()
                )
            )
            .unique()
            .all()
        )
        return tuple(skills)

    async def rollback(self) -> None:
        await self._session.rollback()

    async def _aliases_by_skill_id(
        self,
        skill_ids: Sequence[str],
    ) -> dict[str, list[str]]:
        if not skill_ids:
            return {}
        rows = (
            await self._session.execute(
                select(SkillAlias.skill_id, SkillAlias.alias)
                .where(SkillAlias.skill_id.in_(skill_ids))
                .order_by(SkillAlias.alias_id)
            )
        ).all()
        aliases_by_skill_id: dict[str, list[str]] = defaultdict(list)
        for skill_id, alias in rows:
            aliases_by_skill_id[str(skill_id)].append(str(alias))
        return aliases_by_skill_id

    async def _merge_aliases(
        self,
        *,
        target: Skill,
        sources: list[Skill],
    ) -> int:
        source_ids = [source.skill_id for source in sources]
        aliases = (
            (
                await self._session.scalars(
                    select(SkillAlias)
                    .where(SkillAlias.skill_id.in_([target.skill_id, *source_ids]))
                    .order_by(SkillAlias.alias_id)
                    .with_for_update()
                )
            )
            .unique()
            .all()
        )
        target_normalized_aliases = {
            alias.normalized_alias
            for alias in aliases
            if alias.skill_id == target.skill_id
        }
        source_id_set = set(source_ids)
        source_aliases = [alias for alias in aliases if alias.skill_id in source_id_set]
        normalized_candidates = {
            source.normalized_name: source.name for source in sources
        }
        for alias in source_aliases:
            normalized_candidates.setdefault(alias.normalized_alias, alias.alias)

        conflicting_alias_id = await self._session.scalar(
            select(SkillAlias.alias_id)
            .where(
                SkillAlias.normalized_alias.in_(normalized_candidates),
                SkillAlias.skill_id.notin_([target.skill_id, *source_ids]),
            )
            .limit(1)
        )
        conflicting_skill_id = await self._session.scalar(
            select(Skill.skill_id)
            .where(
                Skill.normalized_name.in_(normalized_candidates),
                Skill.skill_id.notin_([target.skill_id, *source_ids]),
            )
            .limit(1)
        )
        if conflicting_alias_id is not None or conflicting_skill_id is not None:
            raise SkillMergeConflictError("别名或规范名称已被其他技能占用")

        migrated_alias_count = 0
        for alias in source_aliases:
            if (
                alias.normalized_alias == target.normalized_name
                or alias.normalized_alias in target_normalized_aliases
            ):
                await self._session.delete(alias)
                continue
            alias.skill_id = target.skill_id
            alias.source = "merge"
            target_normalized_aliases.add(alias.normalized_alias)
            migrated_alias_count += 1

        for source in sources:
            if (
                source.normalized_name == target.normalized_name
                or source.normalized_name in target_normalized_aliases
            ):
                continue
            self._session.add(
                SkillAlias(
                    skill_id=target.skill_id,
                    alias=source.name,
                    normalized_alias=source.normalized_name,
                    source="merge",
                )
            )
            target_normalized_aliases.add(source.normalized_name)
            migrated_alias_count += 1

        await self._session.flush()
        return migrated_alias_count

    async def _merge_relations(
        self,
        *,
        target_skill_id: str,
        merged_skill_ids: list[str],
    ) -> tuple[int, int, int]:
        affected_skill_ids = [target_skill_id, *merged_skill_ids]
        relations = (
            (
                await self._session.scalars(
                    select(JobVersionSkill)
                    .where(JobVersionSkill.skill_id.in_(affected_skill_ids))
                    .order_by(
                        JobVersionSkill.job_version_id,
                        JobVersionSkill.created_at,
                        JobVersionSkill.job_version_skill_id,
                    )
                    .with_for_update()
                )
            )
            .unique()
            .all()
        )
        relations_by_version: dict[str, list[JobVersionSkill]] = defaultdict(list)
        for relation in relations:
            relations_by_version[relation.job_version_id].append(relation)

        migrated_relation_count = 0
        collapsed_relation_count = 0
        evidence_moves: dict[str, list[str]] = defaultdict(list)
        delete_relations: list[JobVersionSkill] = []

        for version_relations in relations_by_version.values():
            source_relations = [
                relation
                for relation in version_relations
                if relation.skill_id in merged_skill_ids
            ]
            if not source_relations:
                continue
            target_relation = next(
                (
                    relation
                    for relation in version_relations
                    if relation.skill_id == target_skill_id
                ),
                None,
            )
            keeper = target_relation or source_relations[0]
            if keeper.skill_id != target_skill_id:
                keeper.skill_id = target_skill_id
                migrated_relation_count += 1

            candidates = [keeper, *source_relations]
            if any(relation.requirement_type == "required" for relation in candidates):
                keeper.requirement_type = "required"
            keeper.weight = max(relation.weight for relation in candidates)
            keeper.confidence = max(relation.confidence for relation in candidates)

            version_delete_relations = [
                relation
                for relation in source_relations
                if relation.job_version_skill_id != keeper.job_version_skill_id
            ]
            evidence_moves[keeper.job_version_skill_id].extend(
                relation.job_version_skill_id for relation in version_delete_relations
            )
            delete_relations.extend(version_delete_relations)
            collapsed_relation_count += len(version_delete_relations)

        migrated_evidence_count = await self._move_evidences_batch(evidence_moves)
        for relation in delete_relations:
            await self._session.delete(relation)

        await self._session.flush()
        return (
            migrated_relation_count,
            migrated_evidence_count,
            collapsed_relation_count,
        )

    async def _move_evidences(
        self,
        *,
        keeper_id: str,
        source_ids: list[str],
    ) -> int:
        return await self._move_evidences_batch({keeper_id: source_ids})

    async def _move_evidences_batch(
        self,
        moves: Mapping[str, Sequence[str]],
    ) -> int:
        source_to_keeper = {
            source_id: keeper_id
            for keeper_id, source_ids in moves.items()
            for source_id in source_ids
        }
        if not source_to_keeper:
            return 0
        evidence_rows = (
            await self._session.execute(
                select(
                    JobSkillEvidence.job_version_skill_id,
                    JobSkillEvidence.evidence_id,
                ).where(JobSkillEvidence.job_version_skill_id.in_(source_to_keeper))
            )
        ).all()
        workspace_id = get_workspace_scope(self._session)
        values = tuple(
            {
                "job_version_skill_id": keeper_id,
                "evidence_id": evidence_id,
                "workspace_id": workspace_id,
            }
            for keeper_id, evidence_id in sorted(
                {
                    (source_to_keeper[str(source_id)], str(evidence_id))
                    for source_id, evidence_id in evidence_rows
                }
            )
        )
        migrated = 0
        for offset in range(0, len(values), _EVIDENCE_MOVE_BATCH_SIZE):
            batch = values[offset : offset + _EVIDENCE_MOVE_BATCH_SIZE]
            if is_mysql(self._session):
                result = await self._session.execute(
                    mysql_insert(JobSkillEvidence)
                    .prefix_with("IGNORE")
                    .values(batch)
                )
                migrated += max(int(result.rowcount or 0), 0)
                continue
            result = await self._session.execute(
                insert(JobSkillEvidence)
                .values(batch)
                .on_conflict_do_nothing()
                .returning(
                    JobSkillEvidence.job_version_skill_id,
                    JobSkillEvidence.evidence_id,
                )
            )
            migrated += len(result.all())
        return migrated


class SkillNotFoundError(LookupError):
    def __init__(self, skill_ids: Sequence[str]) -> None:
        self.skill_ids = tuple(skill_ids)
        super().__init__(", ".join(self.skill_ids))


class SkillMergeConflictError(ValueError):
    pass


__all__ = [
    "MergeStats",
    "SkillListPage",
    "SkillListRow",
    "SkillMergeConflictError",
    "SkillNotFoundError",
    "SkillRepository",
]
