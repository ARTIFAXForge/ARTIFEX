from __future__ import annotations

from dataclasses import dataclass
from datetime import UTC, datetime
from uuid import uuid4

from sqlalchemy.exc import IntegrityError
from sqlalchemy.ext.asyncio import AsyncSession

from artifex.models.resume import (
    ResumeSkill,
    ResumeSkillAlias,
    ResumeSkillReviewCandidate,
    ResumeSkillReviewStatus,
)
from artifex.ontology.resume_skill import normalize_resume_skill_name
from artifex.storage.postgres.audit import AuditLogRepository
from artifex.storage.postgres.resumes import ResumeRepository


@dataclass(frozen=True, slots=True)
class ResumeSkillCandidateEvidenceResult:
    resume_id: str
    parse_run_id: str
    skill_name: str
    confidence: float
    evidence_text: str


@dataclass(frozen=True, slots=True)
class ResumeSkillReviewCandidateResult:
    candidate_id: str
    proposed_name: str
    normalized_name: str
    proposed_category: str | None
    confidence: float
    status: str
    occurrence_count: int
    evidence_examples: tuple[ResumeSkillCandidateEvidenceResult, ...]
    approved_resume_skill_id: str | None
    reviewed_by: str | None
    review_note: str | None
    reviewed_at: datetime | None
    created_at: datetime
    updated_at: datetime


@dataclass(frozen=True, slots=True)
class ResumeSkillReviewCandidatePageResult:
    items: tuple[ResumeSkillReviewCandidateResult, ...]
    page: int
    page_size: int
    total: int
    has_next: bool


@dataclass(frozen=True, slots=True)
class ApproveResumeSkillCandidateCommand:
    candidate_id: str
    canonical_name: str
    category: str
    aliases: tuple[str, ...]
    description: str | None
    actor_id: str
    note: str | None
    request_id: str | None
    actor_type: str = "user"


@dataclass(frozen=True, slots=True)
class RejectResumeSkillCandidateCommand:
    candidate_id: str
    actor_id: str
    note: str
    request_id: str | None
    actor_type: str = "user"


class ResumeSkillReviewCandidateNotFoundError(LookupError):
    pass


class ResumeSkillReviewConflictError(ValueError):
    pass


class ResumeSkillReviewService:
    def __init__(
        self,
        repository: ResumeRepository,
        audit_repository: AuditLogRepository,
        session: AsyncSession,
    ) -> None:
        self._repository = repository
        self._audit_repository = audit_repository
        self._session = session

    async def list_candidates(
        self,
        *,
        page: int,
        page_size: int,
        status: ResumeSkillReviewStatus | None,
    ) -> ResumeSkillReviewCandidatePageResult:
        rows, total = await self._repository.list_review_candidates(
            page=page,
            page_size=page_size,
            status=status.value if status is not None else None,
        )
        items = []
        for row in rows:
            items.append(await self._build_result(row.candidate, row.occurrence_count))
        return ResumeSkillReviewCandidatePageResult(
            items=tuple(items),
            page=page,
            page_size=page_size,
            total=total,
            has_next=page * page_size < total,
        )

    async def approve(
        self, command: ApproveResumeSkillCandidateCommand
    ) -> ResumeSkillReviewCandidateResult:
        candidate = await self._pending_candidate(command.candidate_id)
        canonical_name = command.canonical_name.strip()
        normalized_name = normalize_resume_skill_name(canonical_name)
        if not normalized_name:
            raise ResumeSkillReviewConflictError("规范技能名称不能为空")
        actor_id = command.actor_id.strip()
        if not actor_id:
            raise ResumeSkillReviewConflictError("审核人不能为空")
        existing_skill, _, ambiguous = await self._repository.resolve_skill(
            normalized_name
        )
        if existing_skill is not None or ambiguous:
            raise ResumeSkillReviewConflictError("规范技能名称已存在于简历技能目录")

        resume_skill_id = f"rskill_{uuid4().hex}"
        skill = ResumeSkill(
            resume_skill_id=resume_skill_id,
            name=canonical_name,
            normalized_name=normalized_name,
            category=command.category,
            description=self._optional_text(command.description),
            source="resume_skill_candidate_review",
            is_active=True,
        )
        aliases = self._build_aliases(
            resume_skill_id=resume_skill_id,
            canonical_normalized_name=normalized_name,
            values=(candidate.proposed_name, *command.aliases),
        )
        for alias in aliases:
            existing_skill, _, ambiguous = await self._repository.resolve_skill(
                alias.normalized_alias
            )
            if existing_skill is not None or ambiguous:
                raise ResumeSkillReviewConflictError(
                    f"别名 {alias.alias!r} 已存在于简历技能目录"
                )
        now = datetime.now(UTC)
        candidate.status = ResumeSkillReviewStatus.APPROVED.value
        candidate.approved_resume_skill_id = resume_skill_id
        candidate.reviewed_by = actor_id
        candidate.review_note = self._optional_text(command.note)
        candidate.reviewed_at = now
        self._repository.add_skill(skill)
        self._repository.add_skill_aliases(aliases)
        await self._repository.resolve_review_candidate_occurrences(
            candidate_id=candidate.candidate_id,
            resume_skill_id=resume_skill_id,
            category=command.category,
        )
        self._audit_repository.record_resume_skill_candidate_review(
            candidate_id=candidate.candidate_id,
            action="approved",
            actor_id=candidate.reviewed_by,
            proposed_name=candidate.proposed_name,
            resume_skill_id=resume_skill_id,
            note=candidate.review_note,
            request_id=command.request_id,
            actor_type=command.actor_type,
        )
        try:
            await self._repository.flush()
        except IntegrityError as error:
            await self._session.rollback()
            raise ResumeSkillReviewConflictError(
                "简历技能目录已存在同名技能或别名"
            ) from error
        return await self._build_result(candidate)

    async def reject(
        self, command: RejectResumeSkillCandidateCommand
    ) -> ResumeSkillReviewCandidateResult:
        candidate = await self._pending_candidate(command.candidate_id)
        actor_id = command.actor_id.strip()
        note = command.note.strip()
        if not actor_id:
            raise ResumeSkillReviewConflictError("审核人不能为空")
        if not note:
            raise ResumeSkillReviewConflictError("驳回原因不能为空")
        now = datetime.now(UTC)
        candidate.status = ResumeSkillReviewStatus.REJECTED.value
        candidate.approved_resume_skill_id = None
        candidate.reviewed_by = actor_id
        candidate.review_note = note
        candidate.reviewed_at = now
        await self._repository.reject_review_candidate_occurrences(
            candidate.candidate_id
        )
        self._audit_repository.record_resume_skill_candidate_review(
            candidate_id=candidate.candidate_id,
            action="rejected",
            actor_id=candidate.reviewed_by,
            proposed_name=candidate.proposed_name,
            resume_skill_id=None,
            note=candidate.review_note,
            request_id=command.request_id,
            actor_type=command.actor_type,
        )
        await self._repository.flush()
        return await self._build_result(candidate)

    async def _pending_candidate(self, candidate_id: str) -> ResumeSkillReviewCandidate:
        candidate = await self._repository.get_review_candidate_for_update(candidate_id)
        if candidate is None:
            raise ResumeSkillReviewCandidateNotFoundError(candidate_id)
        if candidate.status != ResumeSkillReviewStatus.PENDING.value:
            raise ResumeSkillReviewConflictError(
                f"候选技能已经处于 {candidate.status!r} 状态"
            )
        return candidate

    async def _build_result(
        self,
        candidate: ResumeSkillReviewCandidate,
        occurrence_count: int | None = None,
    ) -> ResumeSkillReviewCandidateResult:
        evidence_rows = await self._repository.list_candidate_evidence(
            candidate.candidate_id
        )
        evidence_examples = []
        for row in evidence_rows:
            segment_text = {
                segment["segment_id"]: segment["text"]
                for segment in (row.parse_run.cleaning_result or {}).get("segments", [])
                if "segment_id" in segment and "text" in segment
            }
            evidence_examples.append(
                ResumeSkillCandidateEvidenceResult(
                    resume_id=row.parse_run.resume_id,
                    parse_run_id=row.parse_run.parse_run_id,
                    skill_name=row.run_skill.extracted_name,
                    confidence=float(row.run_skill.confidence),
                    evidence_text="\n".join(
                        segment_text[segment_id]
                        for segment_id in row.run_skill.evidence_segment_ids
                        if segment_id in segment_text
                    ),
                )
            )
        return ResumeSkillReviewCandidateResult(
            candidate_id=candidate.candidate_id,
            proposed_name=candidate.proposed_name,
            normalized_name=candidate.normalized_name,
            proposed_category=candidate.proposed_category,
            confidence=float(candidate.confidence),
            status=candidate.status,
            occurrence_count=(
                occurrence_count
                if occurrence_count is not None
                else await self._repository.count_candidate_occurrences(
                    candidate.candidate_id
                )
            ),
            evidence_examples=tuple(evidence_examples),
            approved_resume_skill_id=candidate.approved_resume_skill_id,
            reviewed_by=candidate.reviewed_by,
            review_note=candidate.review_note,
            reviewed_at=candidate.reviewed_at,
            created_at=candidate.created_at,
            updated_at=candidate.updated_at,
        )

    @staticmethod
    def _build_aliases(
        *,
        resume_skill_id: str,
        canonical_normalized_name: str,
        values: tuple[str, ...],
    ) -> list[ResumeSkillAlias]:
        aliases: list[ResumeSkillAlias] = []
        seen: set[str] = {canonical_normalized_name}
        for value in values:
            alias = value.strip()
            normalized = normalize_resume_skill_name(alias)
            if not normalized or normalized in seen:
                continue
            seen.add(normalized)
            aliases.append(
                ResumeSkillAlias(
                    resume_skill_id=resume_skill_id,
                    alias=alias,
                    normalized_alias=normalized,
                    source="resume_skill_candidate_review",
                )
            )
        return aliases

    @staticmethod
    def _optional_text(value: str | None) -> str | None:
        if value is None:
            return None
        stripped = value.strip()
        return stripped or None


__all__ = [
    "ApproveResumeSkillCandidateCommand",
    "RejectResumeSkillCandidateCommand",
    "ResumeSkillCandidateEvidenceResult",
    "ResumeSkillReviewCandidateNotFoundError",
    "ResumeSkillReviewCandidatePageResult",
    "ResumeSkillReviewCandidateResult",
    "ResumeSkillReviewConflictError",
    "ResumeSkillReviewService",
]
