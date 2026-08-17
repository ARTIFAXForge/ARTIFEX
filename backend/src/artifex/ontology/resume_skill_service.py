from __future__ import annotations

from dataclasses import dataclass

from sqlalchemy.ext.asyncio import AsyncSession

from artifex.storage.postgres.resumes import ResumeRepository


class ResumeSkillNotFoundError(LookupError):
    pass


class ResumeSkillTransitionError(ValueError):
    pass


@dataclass(frozen=True, slots=True)
class ResumeSkillArchiveResult:
    resume_skill_id: str
    status: str


class ResumeSkillService:
    def __init__(
        self,
        repository: ResumeRepository,
        session: AsyncSession,
    ) -> None:
        self._repository = repository
        self._session = session

    async def archive(self, resume_skill_id: str) -> ResumeSkillArchiveResult:
        skill = await self._repository.get_resume_skill_for_update(resume_skill_id)
        if skill is None:
            raise ResumeSkillNotFoundError(resume_skill_id)
        skill.is_active = False
        await self._session.flush()
        return ResumeSkillArchiveResult(
            resume_skill_id=skill.resume_skill_id,
            status="archived",
        )

    async def unarchive(self, resume_skill_id: str) -> ResumeSkillArchiveResult:
        skill = await self._repository.get_resume_skill_for_update(resume_skill_id)
        if skill is None:
            raise ResumeSkillNotFoundError(resume_skill_id)
        if skill.is_active:
            return ResumeSkillArchiveResult(
                resume_skill_id=skill.resume_skill_id,
                status="active",
            )
        if skill.merged_into_skill_id is not None:
            raise ResumeSkillTransitionError("已合并的来源技能不能取消归档")
        skill.is_active = True
        await self._session.flush()
        return ResumeSkillArchiveResult(
            resume_skill_id=skill.resume_skill_id,
            status="active",
        )


__all__ = [
    "ResumeSkillArchiveResult",
    "ResumeSkillNotFoundError",
    "ResumeSkillTransitionError",
    "ResumeSkillService",
]
