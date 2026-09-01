from __future__ import annotations

from dataclasses import dataclass
from datetime import UTC, datetime
from hashlib import sha256
import json
from typing import Any, Mapping
from uuid import uuid4

from sqlalchemy import or_, select, update
from sqlalchemy.dialects.postgresql import insert as postgres_insert
from sqlalchemy.ext.asyncio import AsyncSession

from artifex.extraction.limits import MAX_EXTRACTION_MUTATION_REASON_CHARS
from artifex.extraction.revisions import (
    CURRENT_EXTRACTION_SCHEMA_VERSION,
    DIFF_VERSION,
    NORMALIZER_VERSION,
    build_diff,
    diff_summary,
    normalize_payload,
    payload_digest,
    upgrade_payload,
)
from artifex.models.extraction import (
    Evidence,
    ExtractionRevision,
    ExtractionRevisionIdempotency,
    ExtractionRevisionSource,
    ExtractionRun,
)
from artifex.models.ecosystem_skill_candidate import (
    EcosystemSkillCandidate,
    EcosystemSkillCandidateEvidence,
    JobVersionSkillEcosystemEvidence,
)
from artifex.models.enums import ReviewStatus
from artifex.models.job import (
    Job,
    JobResponsibility,
    JobScenario,
    JobSkillEvidence,
    JobVersion,
    JobVersionSource,
    JobVersionSkill,
)
from artifex.models.occupation_field import OccupationField
from artifex.models.skill import Skill
from artifex.ontology import normalize_ontology_name
from artifex.storage.postgres.audit import AuditLogRepository
from artifex.storage.postgres.extractions import ExtractionRepository
from artifex.storage.postgres.outbox import OutboxRepository


class ExtractionNotFoundError(LookupError):
    pass


class ExtractionRevisionNotFoundError(LookupError):
    pass


class ExtractionRevisionConflictError(ValueError):
    pass


class ExtractionSourceChangedError(ValueError):
    pass


class ExtractionValidationError(ValueError):
    pass


class ExtractionRevisionIdempotencyConflictError(ValueError):
    pass


def _validate_change_reason(value: str | None) -> None:
    if value is None:
        return
    if (
        not isinstance(value, str)
        or not value.strip()
        or len(value.strip()) > MAX_EXTRACTION_MUTATION_REASON_CHARS
    ):
        raise ExtractionValidationError(
            "change_reason 必须为 "
            f"1-{MAX_EXTRACTION_MUTATION_REASON_CHARS} 个字符"
        )


@dataclass(frozen=True, slots=True)
class ExtractionMutationResult:
    changed: bool
    current: ExtractionRevision | None
    revision: ExtractionRevision | None
    job_version_id: str | None


@dataclass(frozen=True, slots=True)
class ExtractionPageResult:
    items: tuple[ExtractionRevision, ...]
    page: int
    page_size: int
    total: int
    has_next: bool


class ExtractionRevisionService:
    """Write all extraction-owned state through immutable revisions."""

    def __init__(
        self,
        session: AsyncSession,
        repository: ExtractionRepository,
        audit_repository: AuditLogRepository,
        outbox_repository: OutboxRepository,
    ) -> None:
        self._session = session
        self._repository = repository
        self._audit_repository = audit_repository
        self._outbox_repository = outbox_repository

    async def get_current(self, job_id: str) -> ExtractionRevision:
        current = await self._repository.get_current_revision(job_id)
        if current is None:
            raise ExtractionNotFoundError(job_id)
        return current

    async def get_current_evidence_claims(self, job_id: str) -> list[dict[str, Any]]:
        """Return each current extraction claim together with its original text."""

        revision = await self.get_current(job_id)
        payload = revision.payload if isinstance(revision.payload, Mapping) else {}

        run: ExtractionRun | None = None
        if revision.run_id:
            run = await self._session.scalar(
                select(ExtractionRun).where(
                    ExtractionRun.extraction_id == revision.run_id,
                )
            )
        if run is None:
            current_version = await self._repository.get_current_job_version(job_id)
            if current_version is not None:
                run = await self._session.scalar(
                    select(ExtractionRun)
                    .where(
                        ExtractionRun.job_version_id == current_version.job_version_id,
                        ExtractionRun.status == "succeeded",
                    )
                    .order_by(ExtractionRun.created_at.desc())
                    .limit(1)
                )

        parsed_result: Mapping[str, Any] = {}
        if run is not None and isinstance(run.parsed_result, Mapping):
            parsed_result = run.parsed_result

        payload_evidence_ids: set[str] = set()

        def strings(value: Any) -> list[str]:
            if not isinstance(value, (list, tuple)):
                return []
            return [
                item.strip() for item in value if isinstance(item, str) and item.strip()
            ]

        def mapping(value: Any) -> Mapping[str, Any]:
            return value if isinstance(value, Mapping) else {}

        def collect_payload_evidence(value: Any) -> None:
            if isinstance(value, Mapping):
                payload_evidence_ids.update(strings(value.get("evidence_ids")))
                for child in value.values():
                    collect_payload_evidence(child)
            elif isinstance(value, list):
                for child in value:
                    collect_payload_evidence(child)

        collect_payload_evidence(payload)

        if run is not None:
            evidence_rows = list(
                (
                    await self._session.scalars(
                        select(Evidence)
                        .where(Evidence.extraction_id == run.extraction_id)
                        .order_by(
                            Evidence.source_order.asc(), Evidence.evidence_id.asc()
                        )
                    )
                ).all()
            )
        elif payload_evidence_ids:
            evidence_rows = list(
                (
                    await self._session.scalars(
                        select(Evidence)
                        .where(Evidence.evidence_id.in_(payload_evidence_ids))
                        .order_by(
                            Evidence.source_order.asc(), Evidence.evidence_id.asc()
                        )
                    )
                ).all()
            )
        else:
            evidence_rows = []

        evidence_by_id = {row.evidence_id: row for row in evidence_rows}
        evidence_by_segment = {row.segment_id: row for row in evidence_rows}

        def claim_evidence_ids(
            payload_item: Any = None,
            parsed_item: Any = None,
            parsed_segment_ids: Any = None,
        ) -> list[str]:
            references: list[str] = []
            for item in (payload_item, parsed_item):
                item_mapping = mapping(item)
                references.extend(strings(item_mapping.get("evidence_ids")))
                for segment_id in strings(item_mapping.get("evidence_segment_ids")):
                    row = evidence_by_segment.get(segment_id)
                    if row is not None:
                        references.append(row.evidence_id)
            for segment_id in strings(parsed_segment_ids):
                row = evidence_by_segment.get(segment_id)
                if row is not None:
                    references.append(row.evidence_id)
            return list(dict.fromkeys(references))

        def excerpts_for(evidence_ids: list[str]) -> list[dict[str, str]]:
            return [
                {
                    "evidence_id": row.evidence_id,
                    "segment_id": row.segment_id,
                    "text_span": row.text_span,
                    "source_text": row.source_text,
                }
                for evidence_id in evidence_ids
                if (row := evidence_by_id.get(evidence_id)) is not None
            ]

        claims: list[dict[str, Any]] = []

        def add_claim(
            claim_type: str,
            text: Any,
            *,
            payload_item: Any = None,
            parsed_item: Any = None,
            parsed_segment_ids: Any = None,
            requirement_type: str | None = None,
        ) -> None:
            if not isinstance(text, str) or not text.strip():
                return
            evidence_ids = claim_evidence_ids(
                payload_item,
                parsed_item,
                parsed_segment_ids,
            )
            claims.append(
                {
                    "claim_type": claim_type,
                    "text": text.strip(),
                    "requirement_type": requirement_type,
                    "evidence": excerpts_for(evidence_ids),
                }
            )

        add_claim(
            "title",
            payload.get("title"),
            parsed_segment_ids=parsed_result.get(
                "normalized_title_evidence_segment_ids"
            ),
        )
        add_claim(
            "field",
            payload.get("field"),
            parsed_segment_ids=parsed_result.get("field_evidence_segment_ids"),
        )
        add_claim(
            "level",
            payload.get("level"),
            parsed_segment_ids=parsed_result.get("level_evidence_segment_ids"),
        )

        definition = payload.get("definition")
        parsed_definition = parsed_result.get("definition")
        add_claim(
            "definition",
            mapping(definition).get("text"),
            payload_item=definition,
            parsed_item=parsed_definition,
        )

        responsibilities = payload.get("responsibilities")
        parsed_responsibilities = parsed_result.get("responsibilities")
        for index, item in enumerate(
            responsibilities if isinstance(responsibilities, list) else ()
        ):
            parsed_item = (
                parsed_responsibilities[index]
                if isinstance(parsed_responsibilities, list)
                and index < len(parsed_responsibilities)
                else None
            )
            add_claim(
                "responsibility",
                mapping(item).get("text"),
                payload_item=item,
                parsed_item=parsed_item,
            )

        skills = payload.get("skills")
        parsed_skills = parsed_result.get("skills")
        for index, item in enumerate(skills if isinstance(skills, list) else ()):
            parsed_item = (
                parsed_skills[index]
                if isinstance(parsed_skills, list) and index < len(parsed_skills)
                else None
            )
            add_claim(
                "skill",
                mapping(item).get("name"),
                payload_item=item,
                parsed_item=parsed_item,
                requirement_type=(
                    "required" if mapping(item).get("required", True) else "preferred"
                ),
            )

        scenarios = payload.get("application_scenarios")
        parsed_scenarios = parsed_result.get("application_scenarios")
        for index, item in enumerate(scenarios if isinstance(scenarios, list) else ()):
            parsed_item = (
                parsed_scenarios[index]
                if isinstance(parsed_scenarios, list) and index < len(parsed_scenarios)
                else None
            )
            add_claim(
                "scenario",
                mapping(item).get("text"),
                payload_item=item,
                parsed_item=parsed_item,
            )

        return claims

    async def list_history(
        self,
        *,
        job_id: str,
        page: int,
        page_size: int,
    ) -> ExtractionPageResult:
        if page < 1 or page_size < 1:
            raise ValueError("分页参数必须为正数")
        items, total = await self._repository.list_revisions(
            job_id=job_id,
            page=page,
            page_size=page_size,
        )
        if not items and total == 0:
            raise ExtractionNotFoundError(job_id)
        return ExtractionPageResult(
            items=tuple(items),
            page=page,
            page_size=page_size,
            total=total,
            has_next=page * page_size < total,
        )

    async def get_revision(
        self, *, job_id: str, revision_no: int
    ) -> ExtractionRevision:
        revision = await self._repository.get_revision(
            job_id=job_id,
            revision_no=revision_no,
        )
        if revision is None:
            raise ExtractionRevisionNotFoundError(f"{job_id}@{revision_no}")
        return revision

    async def create_human_revision(
        self,
        *,
        job_id: str,
        payload: Mapping[str, Any],
        expected_revision_no: int,
        idempotency_key: str,
        change_reason: str,
        actor_id: str,
        job_version_id: str | None = None,
        request_id: str | None = None,
    ) -> ExtractionMutationResult:
        return await self._create_revision(
            job_id=job_id,
            payload=payload,
            source=ExtractionRevisionSource.HUMAN.value,
            expected_revision_no=expected_revision_no,
            idempotency_key=idempotency_key,
            change_reason=change_reason,
            created_by=actor_id,
            job_version_id=job_version_id,
            request_id=request_id,
        )

    async def restore_revision(
        self,
        *,
        job_id: str,
        target_revision_no: int,
        expected_revision_no: int,
        idempotency_key: str,
        change_reason: str | None,
        actor_id: str,
        request_id: str | None = None,
    ) -> ExtractionMutationResult:
        _validate_change_reason(change_reason)
        current = await self.get_current(job_id)
        target = await self.get_revision(
            job_id=job_id,
            revision_no=target_revision_no,
        )
        if (
            target.source_content_digest is not None
            and current.source_content_digest is not None
            and target.source_content_digest != current.source_content_digest
        ):
            raise ExtractionSourceChangedError(job_id)
        payload = upgrade_payload(target.payload, target.schema_version)
        return await self._create_revision(
            job_id=job_id,
            payload=payload,
            source=ExtractionRevisionSource.RESTORE.value,
            expected_revision_no=expected_revision_no,
            idempotency_key=idempotency_key,
            change_reason=change_reason or f"恢复抽取版本 v{target_revision_no}",
            created_by=actor_id,
            restored_from_revision_id=target.revision_id,
            source_revision_id=target.revision_id,
            source_content_digest=target.source_content_digest,
            request_id=request_id,
        )

    async def create_ai_revision(
        self,
        *,
        job_id: str,
        payload: Mapping[str, Any],
        base_revision_id: str | None,
        run_id: str | None,
        source_revision_id: str | None,
        source_content_digest: str | None,
        job_version_id: str | None = None,
        idempotency_key: str | None = None,
        change_reason: str = "AI 抽取自动生效",
        request_id: str | None = None,
    ) -> ExtractionMutationResult:
        return await self._create_revision(
            job_id=job_id,
            payload=payload,
            source=ExtractionRevisionSource.AI.value,
            expected_revision_id=base_revision_id,
            idempotency_key=idempotency_key,
            change_reason=change_reason,
            created_by=None,
            run_id=run_id,
            source_revision_id=source_revision_id,
            source_content_digest=source_content_digest,
            job_version_id=job_version_id,
            request_id=request_id,
        )

    async def create_import_baseline(
        self,
        *,
        job_id: str,
        payload: Mapping[str, Any],
        source_content_digest: str | None,
        job_version_id: str,
        request_id: str | None = None,
    ) -> ExtractionMutationResult:
        return await self._create_revision(
            job_id=job_id,
            payload=payload,
            source=ExtractionRevisionSource.IMPORT.value,
            change_reason="历史数据基线迁移",
            created_by=None,
            source_content_digest=source_content_digest,
            job_version_id=job_version_id,
            request_id=request_id,
        )

    async def _create_revision(
        self,
        *,
        job_id: str,
        payload: Mapping[str, Any],
        source: str,
        expected_revision_no: int | None = None,
        expected_revision_id: str | None = None,
        idempotency_key: str | None = None,
        change_reason: str | None,
        created_by: str | None,
        run_id: str | None = None,
        restored_from_revision_id: str | None = None,
        source_revision_id: str | None = None,
        source_content_digest: str | None = None,
        job_version_id: str | None = None,
        request_id: str | None = None,
    ) -> ExtractionMutationResult:
        _validate_change_reason(change_reason)
        canonical_payload = self._canonical_payload(payload)
        request_digest = self._request_digest(
            canonical_payload,
            expected_revision_no=expected_revision_no,
            expected_revision_id=expected_revision_id,
            source=source,
            change_reason=change_reason,
            restored_from_revision_id=restored_from_revision_id,
        )

        job = await self._repository.get_job_for_update(job_id)
        if job is None:
            raise ExtractionNotFoundError(job_id)
        current_job_version = await self._repository.get_current_job_version(job_id)

        existing_request = None
        if idempotency_key:
            existing_request = await self._repository.get_idempotency(
                job_id=job_id,
                idempotency_key=idempotency_key,
            )
            if existing_request is not None:
                if existing_request.request_digest != request_digest:
                    raise ExtractionRevisionIdempotencyConflictError(
                        "Idempotency-Key 已绑定其他抽取修改请求"
                    )
                revision = None
                if existing_request.revision_id:
                    revision = await self._session.scalar(
                        select(ExtractionRevision).where(
                            ExtractionRevision.revision_id
                            == existing_request.revision_id
                        )
                    )
                original_current_id = existing_request.response.get(
                    "current_revision_id"
                )
                original_current = None
                if isinstance(original_current_id, str):
                    original_current = await self._session.scalar(
                        select(ExtractionRevision).where(
                            ExtractionRevision.revision_id == original_current_id
                        )
                    )
                current = (
                    original_current
                    or await self._repository.get_current_revision(job_id)
                )
                original_job_version_id = existing_request.response.get(
                    "job_version_id"
                )
                return ExtractionMutationResult(
                    changed=existing_request.changed,
                    current=current,
                    revision=revision,
                    job_version_id=(
                        original_job_version_id
                        if isinstance(original_job_version_id, str)
                        else current_job_version.job_version_id
                        if current_job_version is not None
                        else None
                    ),
                )

        current = await self._repository.get_current_revision(job_id)
        self._check_precondition(
            current,
            expected_revision_no=expected_revision_no,
            expected_revision_id=expected_revision_id,
        )

        if current is not None and payload_digest(current.payload) == payload_digest(
            canonical_payload
        ):
            result = ExtractionMutationResult(
                changed=False,
                current=current,
                revision=None,
                job_version_id=(
                    current_job_version.job_version_id
                    if current_job_version is not None
                    else None
                ),
            )
            if idempotency_key:
                self._repository.add_idempotency(
                    self._idempotency_record(
                        job_id=job_id,
                        idempotency_key=idempotency_key,
                        request_digest=request_digest,
                        result=result,
                    )
                )
                await self._repository.flush()
            return result

        await self._validate_evidence_references(
            canonical_payload,
            job_id=job_id,
        )
        linked_job_version: JobVersion | None = None
        if job_version_id is not None:
            linked_job_version = await self._session.scalar(
                select(JobVersion).where(
                    JobVersion.job_version_id == job_version_id,
                    JobVersion.job_id == job.job_id,
                )
            )
            if linked_job_version is None:
                raise ExtractionValidationError(
                    f"关联的岗位版本不存在: {job_version_id}"
                )
            if linked_job_version.version != job.current_version:
                raise ExtractionValidationError(
                    "关联的岗位版本不是当前岗位版本，拒绝切换抽取 Current"
                )
        latest_revision_no = await self._repository.get_latest_revision_no(job_id)
        next_revision_no = (
            max(
                current.revision_no if current is not None else 0,
                latest_revision_no or 0,
            )
            + 1
        )
        parent_payload = current.payload if current is not None else None
        effective_source_revision_id = (
            source_revision_id
            if source_revision_id is not None
            else current.source_revision_id
            if current is not None
            else None
        )
        effective_source_content_digest = (
            source_content_digest
            if source_content_digest is not None
            else current.source_content_digest
            if current is not None
            else None
        )
        diff = build_diff(parent_payload, canonical_payload)
        revision = ExtractionRevision(
            revision_id=f"exrev_{uuid4().hex}",
            job_id=job_id,
            resource_type="job",
            resource_id=job_id,
            revision_no=next_revision_no,
            parent_revision_id=current.revision_id if current is not None else None,
            restored_from_revision_id=restored_from_revision_id,
            source=source,
            run_id=run_id,
            created_by=created_by,
            change_reason=change_reason,
            payload=canonical_payload,
            payload_digest=payload_digest(canonical_payload),
            schema_version=CURRENT_EXTRACTION_SCHEMA_VERSION,
            normalizer_version=NORMALIZER_VERSION,
            diff_version=DIFF_VERSION,
            source_revision_id=effective_source_revision_id,
            source_content_digest=effective_source_content_digest,
            diff_from_parent=diff,
            diff_summary=diff_summary(diff),
        )
        self._repository.add_revision(revision)
        await self._repository.flush()

        effective_job_version_id = job_version_id
        created_new_job_version = effective_job_version_id is None
        try:
            if effective_job_version_id is None:
                effective_job_version_id = await self._apply_relational_projection(
                    job=job,
                    payload=canonical_payload,
                    change_reason=change_reason,
                    source=source,
                )
            else:
                if linked_job_version is None:
                    raise RuntimeError("岗位版本预校验结果丢失")
                job.current_extraction_revision_id = revision.revision_id
                job.extraction_revision_no = revision.revision_no
                job.status = "published"
                job.published_version = job.current_version
                version = linked_job_version
                await self._archive_other_published_versions(
                    job_id=job.job_id,
                    keep_version_id=version.job_version_id,
                )
                version.review_status = ReviewStatus.PUBLISHED.value
                version.published_at = datetime.now(UTC)
                version.change_reason = change_reason
                await self._apply_linked_ecosystem_evidence(
                    job_version_id=version.job_version_id,
                    payload=canonical_payload,
                    workspace_id=job.workspace_id,
                )
        except (
            ExtractionRevisionConflictError,
            ExtractionRevisionIdempotencyConflictError,
            ExtractionValidationError,
        ):
            # The Router translates these domain errors into a normal HTTP
            # response, so the request-scope provider cannot infer that the
            # transaction must roll back. The revision row was already
            # flushed before relational projection validation, therefore an
            # explicit rollback is required to prevent orphan revisions.
            await self._session.rollback()
            raise

        job.current_extraction_revision_id = revision.revision_id
        job.extraction_revision_no = revision.revision_no

        await self._repository.upsert_graph_projection_state(
            job_id=job_id,
            revision_no=revision.revision_no,
            revision_id=revision.revision_id,
        )
        self._audit_repository.record_extraction_revision(
            job_id=job_id,
            revision_id=revision.revision_id,
            source=source,
            before_revision_id=current.revision_id if current is not None else None,
            diff=diff,
            change_reason=change_reason,
            actor_id=created_by,
            request_id=request_id,
            actor_type="system" if created_by is None else "user",
        )
        self._outbox_repository.enqueue_extraction_revision_changed(
            job_id=job_id,
            revision_id=revision.revision_id,
            revision_no=revision.revision_no,
        )
        if created_new_job_version:
            self._outbox_repository.enqueue_job_published(
                job_id=job_id,
                job_version_id=effective_job_version_id,
            )
            self._outbox_repository.enqueue_job_quality_scoring_requested(
                job_id=job_id,
                job_version_id=effective_job_version_id,
                revision_id=revision.revision_id,
            )

        result = ExtractionMutationResult(
            changed=True,
            current=revision,
            revision=revision,
            job_version_id=effective_job_version_id,
        )
        if idempotency_key:
            self._repository.add_idempotency(
                self._idempotency_record(
                    job_id=job_id,
                    idempotency_key=idempotency_key,
                    request_digest=request_digest,
                    result=result,
                )
            )
        await self._repository.flush()
        return result

    async def _apply_relational_projection(
        self,
        *,
        job: Job,
        payload: Mapping[str, Any],
        change_reason: str | None,
        source: str,
    ) -> str:
        field_code = str(payload["field"])
        field = await self._session.scalar(
            select(OccupationField)
            .where(
                OccupationField.code == field_code,
                OccupationField.status == ReviewStatus.PUBLISHED.value,
            )
            .with_for_update()
        )
        if field is None or field.status != ReviewStatus.PUBLISHED.value:
            raise ExtractionValidationError(f"职业领域不存在或未发布: {field_code}")

        skills = list(payload.get("skills", []))
        skill_ids = tuple(dict.fromkeys(str(item["skill_id"]) for item in skills))
        existing_skills = (
            (
                await self._session.scalars(
                    select(Skill).where(Skill.skill_id.in_(skill_ids)).with_for_update()
                )
            ).all()
            if skill_ids
            else ()
        )
        resolved_skills = {skill.skill_id: skill for skill in existing_skills}
        for item in skills:
            skill_id = str(item["skill_id"])
            skill = resolved_skills.get(skill_id)
            if skill is None and source not in {
                ExtractionRevisionSource.AI.value,
                ExtractionRevisionSource.IMPORT.value,
            }:
                raise ExtractionValidationError(f"技能不存在: {skill_id}")
            if skill is not None and skill.status == ReviewStatus.ARCHIVED.value:
                raise ExtractionValidationError(f"技能已归档: {skill_id}")
            if skill is None:
                skill = Skill(
                    skill_id=skill_id,
                    name=str(item["name"]),
                    normalized_name=normalize_ontology_name(str(item["name"])),
                    category=str(item.get("category") or "domain_knowledge"),
                    status=ReviewStatus.PUBLISHED.value,
                )
                self._session.add(skill)
                resolved_skills[skill_id] = skill

        current_version = await self._repository.get_current_job_version(job.job_id)
        version_number = (job.current_version + 1) if current_version is not None else 1
        version = JobVersion(
            job_version_id=f"jobv_{uuid4().hex}",
            job_id=job.job_id,
            version=version_number,
            job_name=str(payload["title"]),
            definition=str(payload["definition"]["text"]),
            confidence=payload.get("overall_confidence", 1.0),
            review_status=ReviewStatus.PUBLISHED.value,
            change_reason=change_reason or f"{source} extraction revision",
            published_at=datetime.now(UTC),
        )
        self._session.add(version)
        if current_version is not None:
            source_rows = list(
                (
                    await self._session.scalars(
                        select(JobVersionSource).where(
                            JobVersionSource.job_version_id
                            == current_version.job_version_id
                        )
                    )
                ).all()
            )
            if not source_rows:
                # Older human revisions did not copy source bindings. Recover
                # them from the newest version that still has an immutable
                # source relation so the next published version can be scored.
                source_rows = list(
                    (
                        await self._session.scalars(
                            select(JobVersionSource)
                            .join(
                                JobVersion,
                                JobVersion.job_version_id
                                == JobVersionSource.job_version_id,
                            )
                            .where(JobVersion.job_id == job.job_id)
                            .order_by(
                                JobVersion.version.desc(),
                                JobVersionSource.raw_posting_id.asc(),
                            )
                        )
                    ).all()
                )
            source_rows_by_raw: dict[str, JobVersionSource] = {}
            for source_row in source_rows:
                source_rows_by_raw.setdefault(source_row.raw_posting_id, source_row)
            self._session.add_all(
                JobVersionSource(
                    workspace_id=job.workspace_id,
                    job_version_id=version.job_version_id,
                    raw_posting_id=source_row.raw_posting_id,
                    contribution_weight=source_row.contribution_weight,
                )
                for source_row in source_rows_by_raw.values()
            )
        await self._archive_other_published_versions(
            job_id=job.job_id,
            keep_version_id=version.job_version_id,
        )
        job.current_version = version_number
        job.published_version = version_number
        job.status = "published"
        job.normalized_name = normalize_ontology_name(str(payload["title"]))
        job.field = field_code
        job.level = str(payload["level"])
        await self._repository.flush()

        for item in skills:
            skill_id = str(item["skill_id"])
            skill = resolved_skills[skill_id]
            # AI/import revisions are already effective; a legacy draft or
            # review-state catalog row must not block the current snapshot.
            skill.status = ReviewStatus.PUBLISHED.value

            relation = JobVersionSkill(
                job_version_skill_id=f"jobvs_{uuid4().hex}",
                job_version_id=version.job_version_id,
                skill_id=skill.skill_id,
                requirement_type="required"
                if item.get("required", True)
                else "preferred",
                weight=item.get("weight", 1.0),
                confidence=item.get("confidence", 1.0),
            )
            self._session.add(relation)
            for evidence_id in sorted(set(item.get("evidence_ids", []))):
                self._session.add(
                    JobSkillEvidence(
                        job_version_skill_id=relation.job_version_skill_id,
                        evidence_id=evidence_id,
                    )
                )
            ecosystem_evidence_ids = sorted(
                set(item.get("ecosystem_evidence_ids", []))
            )
            candidate_ids = sorted(
                set(item.get("ecosystem_skill_candidate_ids", []))
            )
            if ecosystem_evidence_ids:
                candidate_id = candidate_ids[0]
                for evidence_id in ecosystem_evidence_ids:
                    self._session.add(
                        JobVersionSkillEcosystemEvidence(
                            workspace_id=job.workspace_id,
                            job_version_skill_id=relation.job_version_skill_id,
                            evidence_id=evidence_id,
                            candidate_id=candidate_id,
                        )
                    )

        for index, item in enumerate(payload.get("responsibilities", [])):
            self._session.add(
                JobResponsibility(
                    responsibility_id=f"jr_{uuid4().hex}",
                    job_version_id=version.job_version_id,
                    content=str(item["text"]),
                    sort_order=index,
                    confidence=item.get("confidence", 1.0),
                )
            )
        for index, item in enumerate(payload.get("application_scenarios", [])):
            self._session.add(
                JobScenario(
                    scenario_id=f"js_{uuid4().hex}",
                    job_version_id=version.job_version_id,
                    content=str(item["text"]),
                    sort_order=index,
                )
            )
        await self._repository.flush()
        return version.job_version_id

    async def _apply_linked_ecosystem_evidence(
        self,
        *,
        job_version_id: str,
        payload: Mapping[str, Any],
        workspace_id: str,
    ) -> None:
        values: list[dict[str, str]] = []
        skill_ids = tuple(
            dict.fromkeys(
                str(item["skill_id"])
                for item in payload.get("skills", [])
                if item.get("ecosystem_evidence_ids")
            )
        )
        if not skill_ids:
            return
        rows = (
            await self._session.scalars(
                select(JobVersionSkill).where(
                    JobVersionSkill.job_version_id == job_version_id,
                    JobVersionSkill.skill_id.in_(skill_ids),
                )
            )
        ).all()
        relation_by_skill_id = {row.skill_id: row for row in rows}
        for item in payload.get("skills", []):
            evidence_ids = tuple(
                sorted(set(item.get("ecosystem_evidence_ids", [])))
            )
            if not evidence_ids:
                continue
            relation = relation_by_skill_id.get(str(item["skill_id"]))
            candidate_ids = tuple(
                sorted(set(item.get("ecosystem_skill_candidate_ids", [])))
            )
            if relation is None or len(candidate_ids) != 1:
                raise ExtractionValidationError(
                    "生态技能证据无法绑定到关联岗位版本的技能关系"
                )
            values.extend(
                {
                    "workspace_id": workspace_id,
                    "job_version_skill_id": relation.job_version_skill_id,
                    "evidence_id": evidence_id,
                    "candidate_id": candidate_ids[0],
                }
                for evidence_id in evidence_ids
            )
        if values:
            await self._session.execute(
                postgres_insert(JobVersionSkillEcosystemEvidence)
                .values(values)
                .on_conflict_do_nothing()
            )

    async def _archive_other_published_versions(
        self,
        *,
        job_id: str,
        keep_version_id: str,
    ) -> None:
        await self._session.execute(
            update(JobVersion)
            .where(
                JobVersion.job_id == job_id,
                JobVersion.job_version_id != keep_version_id,
                JobVersion.review_status == ReviewStatus.PUBLISHED.value,
            )
            .values(review_status=ReviewStatus.ARCHIVED.value)
        )

    async def _validate_evidence_references(
        self,
        payload: Mapping[str, Any],
        *,
        job_id: str,
    ) -> None:
        evidence_ids = {
            str(evidence_id)
            for key in (
                "definition",
                "responsibilities",
                "application_scenarios",
            )
            for item in (
                [payload[key]] if key == "definition" else payload.get(key, [])
            )
            for evidence_id in item.get("evidence_ids", [])
        }
        evidence_ids.update(
            str(evidence_id)
            for skill in payload.get("skills", [])
            for evidence_id in skill.get("evidence_ids", [])
        )
        ecosystem_evidence_ids = {
            str(evidence_id)
            for skill in payload.get("skills", [])
            for evidence_id in skill.get("ecosystem_evidence_ids", [])
        }
        ecosystem_candidate_ids = {
            str(candidate_id)
            for skill in payload.get("skills", [])
            for candidate_id in skill.get("ecosystem_skill_candidate_ids", [])
        }
        for index, skill in enumerate(payload.get("skills", [])):
            skill_ecosystem_evidence_ids = set(
                str(evidence_id)
                for evidence_id in skill.get("ecosystem_evidence_ids", [])
            )
            skill_candidate_ids = set(
                str(candidate_id)
                for candidate_id in skill.get("ecosystem_skill_candidate_ids", [])
            )
            if skill_ecosystem_evidence_ids and len(skill_candidate_ids) != 1:
                raise ExtractionValidationError(
                    f"skills[{index}] 的生态证据必须绑定一个已验证技能候选"
                )
            if skill_candidate_ids and not skill_ecosystem_evidence_ids:
                raise ExtractionValidationError(
                    f"skills[{index}] 的生态技能候选缺少生态证据"
                )

        if ecosystem_evidence_ids:
            if not ecosystem_candidate_ids:
                raise ExtractionValidationError(
                    "生态技能证据缺少已验证技能候选来源"
                )
            candidate_rows = (
                await self._session.scalars(
                    select(EcosystemSkillCandidate.candidate_id).where(
                        EcosystemSkillCandidate.candidate_id.in_(
                            ecosystem_candidate_ids
                        ),
                        EcosystemSkillCandidate.status == "verified",
                    )
                )
            ).all()
            missing_candidates = sorted(
                ecosystem_candidate_ids - set(candidate_rows)
            )
            if missing_candidates:
                raise ExtractionValidationError(
                    "生态技能候选不存在、未验证或不允许用于正式岗位: "
                    + ", ".join(missing_candidates)
                )
            links = (
                await self._session.execute(
                    select(
                        EcosystemSkillCandidateEvidence.candidate_id,
                        EcosystemSkillCandidateEvidence.evidence_id,
                    ).where(
                        EcosystemSkillCandidateEvidence.candidate_id.in_(
                            ecosystem_candidate_ids
                        ),
                        EcosystemSkillCandidateEvidence.evidence_id.in_(
                            ecosystem_evidence_ids
                        ),
                    )
                )
            ).all()
            linked_pairs = {
                (str(candidate_id), str(evidence_id))
                for candidate_id, evidence_id in links
            }
            missing_pairs = sorted(
                {
                    (str(candidate_id), str(evidence_id))
                    for skill in payload.get("skills", [])
                    for candidate_id in skill.get(
                        "ecosystem_skill_candidate_ids", []
                    )
                    for evidence_id in skill.get("ecosystem_evidence_ids", [])
                    if (str(candidate_id), str(evidence_id)) not in linked_pairs
                }
            )
            if missing_pairs:
                formatted = ", ".join(
                    f"{candidate_id}/{evidence_id}"
                    for candidate_id, evidence_id in missing_pairs
                )
                raise ExtractionValidationError(
                    "生态技能候选与生态证据没有可追溯绑定: " + formatted
                )

        if not evidence_ids:
            return
        source_evidence = (
            select(JobVersionSource.raw_posting_id)
            .join(
                JobVersion,
                JobVersion.job_version_id == JobVersionSource.job_version_id,
            )
            .where(
                JobVersionSource.raw_posting_id == Evidence.raw_posting_id,
                JobVersion.job_id == job_id,
            )
            .correlate(Evidence)
            .exists()
        )
        linked_skill_evidence = (
            select(JobSkillEvidence.evidence_id)
            .join(
                JobVersionSkill,
                JobVersionSkill.job_version_skill_id
                == JobSkillEvidence.job_version_skill_id,
            )
            .join(
                JobVersion,
                JobVersion.job_version_id == JobVersionSkill.job_version_id,
            )
            .where(
                JobSkillEvidence.evidence_id == Evidence.evidence_id,
                JobVersion.job_id == job_id,
            )
            .correlate(Evidence)
            .exists()
        )
        rows = await self._session.scalars(
            select(Evidence.evidence_id).where(
                Evidence.evidence_id.in_(evidence_ids),
                or_(source_evidence, linked_skill_evidence),
            )
        )
        present = set(rows.all())
        missing = sorted(evidence_ids - present)
        if missing:
            raise ExtractionValidationError(
                f"引用的 Evidence 不存在或不属于当前岗位: {', '.join(missing)}"
            )

    @staticmethod
    def _canonical_payload(payload: Mapping[str, Any]) -> dict[str, Any]:
        try:
            return normalize_payload(payload)
        except Exception as error:
            raise ExtractionValidationError(str(error)) from error

    @staticmethod
    def _check_precondition(
        current: ExtractionRevision | None,
        *,
        expected_revision_no: int | None,
        expected_revision_id: str | None,
    ) -> None:
        if expected_revision_no is not None:
            actual = current.revision_no if current is not None else 0
            if actual != expected_revision_no:
                raise ExtractionRevisionConflictError(
                    f"当前抽取版本为 {actual}，请求基于 {expected_revision_no}"
                )
        if expected_revision_id is not None:
            actual_id = current.revision_id if current is not None else None
            if actual_id != expected_revision_id:
                raise ExtractionRevisionConflictError("抽取版本已被其他写入更新")

    @staticmethod
    def _request_digest(
        payload: Mapping[str, Any],
        *,
        expected_revision_no: int | None,
        expected_revision_id: str | None,
        source: str,
        change_reason: str | None,
        restored_from_revision_id: str | None,
    ) -> str:
        data = {
            "payload": payload,
            "expected_revision_no": expected_revision_no,
            "expected_revision_id": expected_revision_id,
            "source": source,
            "change_reason": change_reason,
            "restored_from_revision_id": restored_from_revision_id,
        }
        return sha256(
            json.dumps(
                data, ensure_ascii=False, sort_keys=True, separators=(",", ":")
            ).encode("utf-8")
        ).hexdigest()

    @staticmethod
    def _idempotency_record(
        *,
        job_id: str,
        idempotency_key: str,
        request_digest: str,
        result: ExtractionMutationResult,
    ) -> ExtractionRevisionIdempotency:
        revision_id = result.revision.revision_id if result.revision else None
        revision_no = (
            result.revision.revision_no
            if result.revision is not None
            else result.current.revision_no
            if result.current is not None
            else None
        )
        return ExtractionRevisionIdempotency(
            request_id=f"exreq_{uuid4().hex}",
            job_id=job_id,
            idempotency_key=idempotency_key,
            request_digest=request_digest,
            revision_id=revision_id,
            changed=result.changed,
            response={
                "changed": result.changed,
                "revision_id": revision_id,
                "current_revision_id": (
                    result.current.revision_id if result.current is not None else None
                ),
                "revision_no": revision_no,
                "job_version_id": result.job_version_id,
            },
        )


__all__ = [
    "ExtractionMutationResult",
    "ExtractionNotFoundError",
    "ExtractionPageResult",
    "ExtractionRevisionConflictError",
    "ExtractionRevisionIdempotencyConflictError",
    "ExtractionRevisionNotFoundError",
    "ExtractionRevisionService",
    "ExtractionSourceChangedError",
    "ExtractionValidationError",
]
