from __future__ import annotations

import asyncio
from collections import defaultdict
from collections.abc import AsyncIterator, Sequence
from contextlib import asynccontextmanager
from dataclasses import dataclass

from sqlalchemy import select, text
from sqlalchemy.ext.asyncio import AsyncConnection, AsyncEngine, AsyncSession

from artifex.storage.postgres.sql_dialect import connection_dialect_name

from artifex.models.import_task import ImportTaskItem
from artifex.models.job import (
    Job,
    JobSkillEvidence,
    JobVersion,
    JobVersionSkill,
    JobVersionSource,
)
from artifex.models.skill import Skill, SkillAlias
from artifex.ontology.skill_resolver import SkillObservation, SkillProfile


_ACTIVE_SKILL_STATUSES = ("draft", "needs_review", "approved", "published")
_ACTIVE_JOB_STATUSES = ("draft", "needs_review", "approved", "published")
_TRY_LOCK_SKILL_RESOLUTION_RUN = text(
    "SELECT pg_try_advisory_xact_lock("
    "hashtextextended('skill-resolution-run', 0))"
)
_TRY_SESSION_LOCK_SKILL_RESOLUTION_RUN = text(
    "SELECT pg_try_advisory_lock("
    "hashtextextended('skill-resolution-run', 0))"
)
_UNLOCK_SKILL_RESOLUTION_RUN = text(
    "SELECT pg_advisory_unlock("
    "hashtextextended('skill-resolution-run', 0))"
)
_SKILL_RESOLUTION_RUN_LOCK_OWNED = text(
    "WITH lock_key AS ("
    "SELECT hashtextextended('skill-resolution-run', 0) AS value"
    ") "
    "SELECT EXISTS ("
    "SELECT 1 FROM pg_locks, lock_key "
    "WHERE locktype = 'advisory' "
    "AND pid = pg_backend_pid() "
    "AND granted "
    "AND classid::bigint = "
    "((lock_key.value >> 32) & 4294967295::bigint) "
    "AND objid::bigint = (lock_key.value & 4294967295::bigint)"
    ")"
)


class SkillResolutionRunLockLostError(RuntimeError):
    """The connection no longer owns the cross-process resolution lock."""


@dataclass(slots=True)
class SkillResolutionRunLease:
    """A transaction-free connection holding a PostgreSQL session lock."""

    _connection: AsyncConnection
    backend_pid: int

    async def assert_owned(self) -> None:
        if self._connection.closed:
            raise SkillResolutionRunLockLostError("技能解析全局锁连接已关闭")
        try:
            owned = bool(
                await self._connection.scalar(
                    text("SELECT IS_USED_LOCK('skill-resolution-run') = CONNECTION_ID()")
                    if connection_dialect_name(self._connection) == "mysql"
                    else _SKILL_RESOLUTION_RUN_LOCK_OWNED
                )
            )
            await self._connection.commit()
        except Exception as error:
            await _invalidate_connection(self._connection)
            raise SkillResolutionRunLockLostError(
                "无法确认技能解析全局锁所有权"
            ) from error
        if not owned:
            await _invalidate_connection(self._connection)
            raise SkillResolutionRunLockLostError("技能解析全局锁所有权已丢失")


class SkillResolutionRunLock:
    """Cross-process single-flight lock without an open DB transaction."""

    def __init__(self, engine: AsyncEngine) -> None:
        self._engine = engine

    @asynccontextmanager
    async def try_acquire(
        self,
    ) -> AsyncIterator[SkillResolutionRunLease | None]:
        connection = await self._engine.connect()
        acquired = False
        safe_to_pool = False
        try:
            acquired = bool(
                await connection.scalar(
                    text("SELECT GET_LOCK('skill-resolution-run', 0)")
                    if connection_dialect_name(connection) == "mysql"
                    else _TRY_SESSION_LOCK_SKILL_RESOLUTION_RUN
                )
            )
            backend_pid = int(
                await connection.scalar(
                    text("SELECT CONNECTION_ID()")
                    if connection_dialect_name(connection) == "mysql"
                    else text("SELECT pg_backend_pid()")
                )
            )
            await connection.commit()
            if not acquired:
                safe_to_pool = True
                yield None
                return

            lease = SkillResolutionRunLease(connection, backend_pid)
            try:
                yield lease
            finally:
                if not connection.closed:
                    await _release_without_cancellation(connection)
                safe_to_pool = True
        except BaseException:
            if not safe_to_pool and not connection.closed:
                await _invalidate_without_cancellation(connection)
            raise
        finally:
            if not connection.closed:
                if safe_to_pool:
                    await connection.close()
                else:
                    await _invalidate_without_cancellation(connection)


async def _release_without_cancellation(connection: AsyncConnection) -> None:
    release_task = asyncio.create_task(_release_connection_lock(connection))
    try:
        await asyncio.shield(release_task)
    except asyncio.CancelledError:
        await release_task
        raise


async def _invalidate_without_cancellation(connection: AsyncConnection) -> None:
    invalidate_task = asyncio.create_task(_invalidate_connection(connection))
    try:
        await asyncio.shield(invalidate_task)
    except asyncio.CancelledError:
        await invalidate_task
        raise


async def _release_connection_lock(connection: AsyncConnection) -> None:
    try:
        unlocked = bool(
            await connection.scalar(
                text("SELECT RELEASE_LOCK('skill-resolution-run')")
                if connection_dialect_name(connection) == "mysql"
                else _UNLOCK_SKILL_RESOLUTION_RUN
            )
        )
        await connection.commit()
        if not unlocked:
            raise SkillResolutionRunLockLostError(
                "技能解析全局锁在显式释放前已丢失"
            )
    except BaseException:
        await _invalidate_connection(connection)
        raise


async def _invalidate_connection(connection: AsyncConnection) -> None:
    if connection.closed:
        return
    try:
        await connection.invalidate()
    finally:
        await connection.close()


class SkillResolutionRepository:
    """Load a bounded, current-version snapshot for offline skill resolution."""

    def __init__(self, session: AsyncSession) -> None:
        self._session = session

    async def try_lock_run(self) -> bool:
        """Hold the cross-process run lock until this transaction ends."""
        from artifex.storage.postgres.sql_dialect import is_mysql

        if is_mysql(self._session):
            holder = await self._session.scalar(
                text("SELECT IS_USED_LOCK('skill-resolution-run')")
            )
            return holder is None
        return bool(await self._session.scalar(_TRY_LOCK_SKILL_RESOLUTION_RUN))

    async def skill_ids_for_import_tasks(
        self,
        task_ids: Sequence[str],
    ) -> frozenset[str]:
        """Return skills touched by job versions sourced from import tasks."""
        normalized_task_ids = {task_id for task_id in task_ids if task_id}
        if not normalized_task_ids:
            return frozenset()
        skill_ids = await self._session.scalars(
            select(JobVersionSkill.skill_id)
            .join(
                JobVersionSource,
                JobVersionSource.job_version_id == JobVersionSkill.job_version_id,
            )
            .join(
                ImportTaskItem,
                ImportTaskItem.raw_posting_id == JobVersionSource.raw_posting_id,
            )
            .where(ImportTaskItem.task_id.in_(normalized_task_ids))
            .distinct()
            .order_by(JobVersionSkill.skill_id)
        )
        return frozenset(str(skill_id) for skill_id in skill_ids.all())

    async def load_profiles(
        self,
        skill_ids: Sequence[str] | None = None,
    ) -> tuple[SkillProfile, ...]:
        skill_query = (
            select(Skill)
            .where(Skill.status.in_(_ACTIVE_SKILL_STATUSES))
            .order_by(Skill.normalized_name, Skill.skill_id)
        )
        if skill_ids is not None:
            if not skill_ids:
                return ()
            skill_query = skill_query.where(Skill.skill_id.in_(set(skill_ids)))

        skills = tuple((await self._session.scalars(skill_query)).all())
        if not skills:
            return ()

        alias_rows = (
            await self._session.execute(
                select(SkillAlias.skill_id, SkillAlias.alias)
                .where(
                    SkillAlias.workspace_id == skills[0].workspace_id,
                    SkillAlias.skill_id.in_({skill.skill_id for skill in skills}),
                )
                .order_by(SkillAlias.skill_id, SkillAlias.alias_id)
            )
        ).all()
        aliases_by_skill_id: dict[str, list[str]] = defaultdict(list)
        for skill_id, alias in alias_rows:
            aliases_by_skill_id[str(skill_id)].append(str(alias))

        skill_id_set = {skill.skill_id for skill in skills}
        rows = (
            await self._session.execute(
                select(
                    JobVersionSkill.job_version_skill_id,
                    JobVersionSkill.skill_id,
                    JobVersionSkill.job_version_id,
                    Job.field,
                    JobVersion.job_name,
                    JobSkillEvidence.evidence_id,
                )
                .join(
                    JobVersion,
                    JobVersion.job_version_id == JobVersionSkill.job_version_id,
                )
                .join(Job, Job.job_id == JobVersion.job_id)
                .outerjoin(
                    JobSkillEvidence,
                    JobSkillEvidence.job_version_skill_id
                    == JobVersionSkill.job_version_skill_id,
                )
                .where(
                    JobVersionSkill.skill_id.in_(skill_id_set),
                    JobVersion.version == Job.current_version,
                    Job.status.in_(_ACTIVE_JOB_STATUSES),
                    JobVersion.review_status.in_(_ACTIVE_JOB_STATUSES),
                )
                .order_by(
                    JobVersionSkill.skill_id,
                    JobVersionSkill.job_version_id,
                    JobSkillEvidence.evidence_id,
                )
            )
        ).all()

        relation_data: dict[str, tuple[str, str, str, str]] = {}
        evidence_by_relation: dict[str, set[str]] = defaultdict(set)
        for (
            relation_id,
            skill_id,
            job_version_id,
            field_name,
            title,
            evidence_id,
        ) in rows:
            relation_key = str(relation_id)
            relation_data[relation_key] = (
                str(skill_id),
                str(job_version_id),
                str(field_name),
                str(title),
            )
            if evidence_id is not None:
                evidence_by_relation[relation_key].add(str(evidence_id))

        observations_by_skill: dict[str, list[SkillObservation]] = defaultdict(list)
        for relation_id, (
            skill_id,
            job_version_id,
            field_name,
            title,
        ) in sorted(relation_data.items()):
            observations_by_skill[skill_id].append(
                SkillObservation(
                    job_version_id=job_version_id,
                    field_name=field_name,
                    title=title,
                    evidence_ids=frozenset(evidence_by_relation[relation_id]),
                )
            )

        return tuple(
            SkillProfile(
                skill_id=skill.skill_id,
                name=skill.name,
                normalized_name=skill.normalized_name,
                category=skill.category,
                status=skill.status,
                aliases=tuple(aliases_by_skill_id.get(skill.skill_id, ())),
                observations=tuple(observations_by_skill.get(skill.skill_id, ())),
            )
            for skill in skills
        )


__all__ = [
    "SkillResolutionRepository",
    "SkillResolutionRunLease",
    "SkillResolutionRunLock",
    "SkillResolutionRunLockLostError",
]
