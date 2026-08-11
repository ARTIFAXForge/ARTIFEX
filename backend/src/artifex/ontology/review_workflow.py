from __future__ import annotations

from dataclasses import dataclass
from datetime import UTC, datetime

from artifex.models.enums import (
    ReviewAction,
    ReviewResourceType,
    ReviewStatus,
)
from artifex.models.job import Job, JobVersion
from artifex.models.occupation_field import OccupationField
from artifex.models.skill import Skill
from artifex.storage.postgres.audit import AuditLogRepository
from artifex.storage.postgres.outbox import OutboxRepository
from artifex.storage.postgres.review_workflow import (
    ReviewItemRow,
    ReviewWorkflowRepository,
)


_TRANSITIONS: dict[ReviewStatus, dict[ReviewAction, ReviewStatus]] = {
    ReviewStatus.DRAFT: {
        ReviewAction.SUBMIT: ReviewStatus.NEEDS_REVIEW,
    },
    ReviewStatus.NEEDS_REVIEW: {
        ReviewAction.APPROVE: ReviewStatus.APPROVED,
        ReviewAction.REJECT: ReviewStatus.REJECTED,
        ReviewAction.WITHDRAW: ReviewStatus.DRAFT,
    },
    ReviewStatus.APPROVED: {
        ReviewAction.PUBLISH: ReviewStatus.PUBLISHED,
        ReviewAction.WITHDRAW: ReviewStatus.DRAFT,
    },
    ReviewStatus.REJECTED: {
        ReviewAction.SUBMIT: ReviewStatus.NEEDS_REVIEW,
    },
    ReviewStatus.PUBLISHED: {
        ReviewAction.ARCHIVE: ReviewStatus.ARCHIVED,
    },
    ReviewStatus.ARCHIVED: {},
}

_NOTE_REQUIRED_ACTIONS = {
    ReviewAction.REJECT,
    ReviewAction.ARCHIVE,
}


@dataclass(frozen=True, slots=True)
class ReviewItemResult:
    resource_type: ReviewResourceType
    resource_id: str
    title: str
    status: ReviewStatus
    created_at: datetime
    allowed_actions: tuple[ReviewAction, ...]


@dataclass(frozen=True, slots=True)
class ReviewPageResult:
    items: tuple[ReviewItemResult, ...]
    page: int
    page_size: int
    total: int
    has_next: bool


@dataclass(frozen=True, slots=True)
class ReviewTransitionCommand:
    resource_type: ReviewResourceType
    resource_id: str
    action: ReviewAction
    expected_status: ReviewStatus
    actor_id: str
    note: str | None = None
    request_id: str | None = None
    actor_type: str = "user"


@dataclass(frozen=True, slots=True)
class ReviewTransitionResult:
    resource_type: ReviewResourceType
    resource_id: str
    action: ReviewAction
    from_status: ReviewStatus
    status: ReviewStatus
    allowed_actions: tuple[ReviewAction, ...]
    audit_id: str


class ReviewItemNotFoundError(LookupError):
    pass


class ReviewTransitionConflictError(ValueError):
    pass


class ReviewStatusConflictError(ReviewTransitionConflictError):
    pass


class ReviewNoteRequiredError(ValueError):
    pass


def allowed_actions(status: ReviewStatus) -> tuple[ReviewAction, ...]:
    return tuple(_TRANSITIONS[status])


def next_status(
    status: ReviewStatus,
    action: ReviewAction,
) -> ReviewStatus:
    target = _TRANSITIONS[status].get(action)
    if target is None:
        raise ReviewTransitionConflictError(
            f"状态 {status.value!r} 不允许执行动作 {action.value!r}"
        )
    return target


class ReviewWorkflowService:
    def __init__(
        self,
        repository: ReviewWorkflowRepository,
        audit_repository: AuditLogRepository,
        outbox_repository: OutboxRepository,
    ) -> None:
        self._repository = repository
        self._audit_repository = audit_repository
        self._outbox_repository = outbox_repository

    async def list_items(
        self,
        *,
        page: int,
        page_size: int,
        resource_type: ReviewResourceType | None,
        status: ReviewStatus | None,
    ) -> ReviewPageResult:
        rows, total = await self._repository.list_items(
            page=page,
            page_size=page_size,
            resource_type=resource_type,
            status=status,
        )
        return ReviewPageResult(
            items=tuple(self._item_result(row) for row in rows),
            page=page,
            page_size=page_size,
            total=total,
            has_next=page * page_size < total,
        )

    async def transition(
        self,
        command: ReviewTransitionCommand,
    ) -> ReviewTransitionResult:
        actor_id = command.actor_id.strip()
        if not actor_id:
            raise ValueError("actor_id 不能为空")
        note = command.note.strip() if command.note is not None else None
        if note == "":
            note = None
        if command.action in _NOTE_REQUIRED_ACTIONS and note is None:
            raise ReviewNoteRequiredError(
                f"动作 {command.action.value!r} 必须提供 note"
            )

        now = datetime.now(UTC)
        version: JobVersion | None = None
        job: Job | None = None
        skill: Skill | None = None
        field: OccupationField | None = None
        if command.resource_type == ReviewResourceType.JOB_VERSION:
            locked = await self._repository.get_job_version_for_update(
                command.resource_id
            )
            if locked is None:
                raise ReviewItemNotFoundError(command.resource_id)
            version, job = locked
            raw_status = version.review_status
        elif command.resource_type == ReviewResourceType.SKILL:
            skill = await self._repository.get_skill_for_update(
                command.resource_id
            )
            if skill is None:
                raise ReviewItemNotFoundError(command.resource_id)
            raw_status = skill.status
        else:
            field = await self._repository.get_field_for_update(
                command.resource_id
            )
            if field is None:
                raise ReviewItemNotFoundError(command.resource_id)
            raw_status = field.status

        from_status = self._validated_current_status(
            raw_status,
            command.expected_status,
        )
        target_status = next_status(from_status, command.action)
        superseded_job_version_ids: tuple[str, ...] = ()

        if command.resource_type == ReviewResourceType.JOB_VERSION:
            if version is None or job is None:
                raise RuntimeError("岗位版本锁定结果不完整")
            superseded_job_version_ids = (
                await self._apply_job_version_transition(
                    command,
                    target_status,
                    note,
                    now,
                    version,
                    job,
                )
            )
        elif command.resource_type == ReviewResourceType.SKILL:
            if skill is None:
                raise RuntimeError("技能锁定结果不完整")
            await self._apply_skill_transition(
                command,
                target_status,
                now,
                skill,
            )
        else:
            if field is None:
                raise RuntimeError("领域锁定结果不完整")
            await self._apply_field_transition(
                target_status,
                now,
                field,
            )

        for superseded_id in superseded_job_version_ids:
            self._audit_repository.record_review_transition(
                resource_type=ReviewResourceType.JOB_VERSION.value,
                resource_id=superseded_id,
                action="supersede",
                actor_id=actor_id,
                from_status=ReviewStatus.PUBLISHED.value,
                to_status=ReviewStatus.ARCHIVED.value,
                note=f"由岗位版本 {command.resource_id} 替代",
                request_id=command.request_id,
                actor_type=command.actor_type,
            )

        audit = self._audit_repository.record_review_transition(
            resource_type=command.resource_type.value,
            resource_id=command.resource_id,
            action=command.action.value,
            actor_id=actor_id,
            from_status=from_status.value,
            to_status=target_status.value,
            note=note,
            request_id=command.request_id,
            actor_type=command.actor_type,
        )
        await self._repository.flush()
        if not audit.audit_id:
            raise RuntimeError("审核审计日志未生成 ID")
        return ReviewTransitionResult(
            resource_type=command.resource_type,
            resource_id=command.resource_id,
            action=command.action,
            from_status=from_status,
            status=target_status,
            allowed_actions=allowed_actions(target_status),
            audit_id=audit.audit_id,
        )

    @staticmethod
    def _item_result(row: ReviewItemRow) -> ReviewItemResult:
        status = ReviewStatus(row.status)
        return ReviewItemResult(
            resource_type=ReviewResourceType(row.resource_type),
            resource_id=row.resource_id,
            title=row.title,
            status=status,
            created_at=row.created_at,
            allowed_actions=allowed_actions(status),
        )

    @staticmethod
    def _validated_current_status(
        raw_status: str,
        expected_status: ReviewStatus,
    ) -> ReviewStatus:
        current_status = ReviewStatus(raw_status)
        if current_status != expected_status:
            raise ReviewStatusConflictError(
                "资源状态已变化："
                f"expected={expected_status.value!r}, actual={current_status.value!r}"
            )
        return current_status

    async def _apply_job_version_transition(
        self,
        command: ReviewTransitionCommand,
        target_status: ReviewStatus,
        note: str | None,
        now: datetime,
        version: JobVersion,
        job: Job,
    ) -> tuple[str, ...]:
        if command.action == ReviewAction.ARCHIVE:
            if job.published_version != version.version:
                raise ReviewTransitionConflictError(
                    "只能归档岗位当前生效的发布版本"
                )
        elif version.version != job.current_version:
            raise ReviewTransitionConflictError(
                "只能迁移岗位当前最新版本的审核状态"
            )

        version.review_status = target_status.value
        if command.action in {ReviewAction.APPROVE, ReviewAction.REJECT}:
            version.reviewer = command.actor_id.strip()
            version.review_note = note
        elif command.action in {ReviewAction.SUBMIT, ReviewAction.WITHDRAW}:
            version.reviewer = None
            version.review_note = None

        superseded_ids: tuple[str, ...] = ()
        if command.action == ReviewAction.PUBLISH:
            superseded_ids = (
                await self._repository.archive_other_published_job_versions(
                    job_id=job.job_id,
                    published_job_version_id=version.job_version_id,
                )
            )
            version.published_at = now
            job.published_version = version.version
            self._outbox_repository.enqueue_job_published(
                job_id=job.job_id,
                job_version_id=version.job_version_id,
            )
        elif command.action == ReviewAction.ARCHIVE:
            job.published_version = None
            self._outbox_repository.enqueue_job_archived(
                job_id=job.job_id,
                job_version_id=version.job_version_id,
            )

        if version.version == job.current_version:
            job.status = target_status.value
        job.updated_at = now
        return superseded_ids

    async def _apply_skill_transition(
        self,
        command: ReviewTransitionCommand,
        target_status: ReviewStatus,
        now: datetime,
        skill: Skill,
    ) -> None:
        skill.status = target_status.value
        skill.updated_at = now
        if command.action == ReviewAction.PUBLISH:
            self._outbox_repository.enqueue_skill_published(skill.skill_id)
        elif command.action == ReviewAction.ARCHIVE:
            self._outbox_repository.enqueue_skill_archived(skill.skill_id)

    async def _apply_field_transition(
        self,
        target_status: ReviewStatus,
        now: datetime,
        field: OccupationField,
    ) -> None:
        field.status = target_status.value
        field.updated_at = now


__all__ = [
    "ReviewItemNotFoundError",
    "ReviewItemResult",
    "ReviewNoteRequiredError",
    "ReviewPageResult",
    "ReviewStatusConflictError",
    "ReviewTransitionCommand",
    "ReviewTransitionConflictError",
    "ReviewTransitionResult",
    "ReviewWorkflowService",
    "allowed_actions",
    "next_status",
]
