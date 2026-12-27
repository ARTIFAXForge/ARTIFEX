"""PostgreSQL persistence for evidence-gated ecosystem skill candidates."""

from __future__ import annotations

from collections.abc import Iterable
from datetime import UTC, datetime

from sqlalchemy import select
from sqlalchemy.dialects.mysql import insert as mysql_insert
from sqlalchemy.dialects.postgresql import insert
from sqlalchemy.ext.asyncio import AsyncSession

from artifex.evolution.ecosystem_skill_candidates import (
    EcosystemSkillCandidateRecord,
)
from artifex.storage.postgres.sql_dialect import is_mysql
from artifex.models.ecosystem_skill_candidate import (
    EcosystemSkillCandidate,
    EcosystemSkillCandidateEvidence,
    EcosystemSkillCandidateTopic,
)


class EcosystemSkillCandidateRepository:
    """Persist candidate state without committing the request transaction."""

    def __init__(self, session: AsyncSession) -> None:
        self._session = session

    async def upsert(
        self,
        candidates: Iterable[EcosystemSkillCandidateRecord],
    ) -> None:
        values = tuple(candidates)
        if not values:
            return
        candidate_ids = tuple(item.candidate_id for item in values)
        existing_rows = list(
            (
                await self._session.scalars(
                    select(EcosystemSkillCandidate).where(
                        EcosystemSkillCandidate.candidate_id.in_(candidate_ids)
                    )
                )
            ).all()
        )
        existing_by_id = {row.candidate_id: row for row in existing_rows}
        now = datetime.now(UTC)
        for item in values:
            row = existing_by_id.get(item.candidate_id)
            if row is None:
                row = EcosystemSkillCandidate(
                    candidate_id=item.candidate_id,
                    capability_id=item.capability_id,
                    normalized_name=item.normalized_name,
                    name=item.name,
                    category=item.category,
                    description=item.description,
                    lifecycle_state=item.lifecycle_state,
                    status=item.status,
                    confidence=item.confidence,
                    independent_event_count=item.independent_event_count,
                    source_count=item.source_count,
                    source_role_count=item.source_role_count,
                    entity_count=item.entity_count,
                    practice_source_count=item.practice_source_count,
                    evidence_count=len(item.evidence_ids),
                    aliases=list(item.aliases),
                    verification_reasons=list(item.verification_reasons),
                    first_seen_at=item.first_seen_at,
                    last_seen_at=item.last_seen_at,
                    verified_at=now if item.status == "verified" else None,
                )
                self._session.add(row)
                existing_by_id[item.candidate_id] = row
                continue

            # A later weak scan must not downgrade an already verified or
            # explicitly rejected/merged candidate.
            if row.status not in {"rejected", "merged"}:
                row.status = "verified" if item.status == "verified" else row.status
                if row.status == "verified" and row.verified_at is None:
                    row.verified_at = now
            row.name = item.name
            row.description = item.description
            row.category = item.category
            row.lifecycle_state = item.lifecycle_state
            row.confidence = max(float(row.confidence), item.confidence)
            row.independent_event_count = max(
                row.independent_event_count,
                item.independent_event_count,
            )
            row.source_count = max(row.source_count, item.source_count)
            row.source_role_count = max(row.source_role_count, item.source_role_count)
            row.entity_count = max(row.entity_count, item.entity_count)
            row.practice_source_count = max(
                row.practice_source_count,
                item.practice_source_count,
            )
            row.evidence_count = max(row.evidence_count, len(item.evidence_ids))
            row.aliases = sorted(set(row.aliases or []) | set(item.aliases))
            row.verification_reasons = sorted(
                set(row.verification_reasons or []) | set(item.verification_reasons)
            )
            row.first_seen_at = min(row.first_seen_at, item.first_seen_at)
            row.last_seen_at = max(row.last_seen_at, item.last_seen_at)

        await self._session.flush()
        evidence_values = [
            {
                "candidate_id": item.candidate_id,
                "evidence_id": evidence_id,
            }
            for item in values
            for evidence_id in item.evidence_ids
        ]
        if evidence_values:
            if is_mysql(self._session):
                statement = (
                    mysql_insert(EcosystemSkillCandidateEvidence)
                    .prefix_with("IGNORE")
                    .values(evidence_values)
                )
            else:
                statement = (
                    insert(EcosystemSkillCandidateEvidence)
                    .values(evidence_values)
                    .on_conflict_do_nothing()
                )
            await self._session.execute(statement)
        topic_values = [
            {
                "candidate_id": item.candidate_id,
                "topic_id": topic_id,
            }
            for item in values
            for topic_id in item.topic_ids
        ]
        if topic_values:
            if is_mysql(self._session):
                statement = (
                    mysql_insert(EcosystemSkillCandidateTopic)
                    .prefix_with("IGNORE")
                    .values(topic_values)
                )
            else:
                statement = (
                    insert(EcosystemSkillCandidateTopic)
                    .values(topic_values)
                    .on_conflict_do_nothing()
                )
            await self._session.execute(statement)

    async def get_verified(
        self,
        candidate_ids: Iterable[str],
    ) -> tuple[EcosystemSkillCandidate, ...]:
        ids = tuple(dict.fromkeys(candidate_ids))
        if not ids:
            return ()
        rows = (
            await self._session.scalars(
                select(EcosystemSkillCandidate)
                .where(
                    EcosystemSkillCandidate.candidate_id.in_(ids),
                    EcosystemSkillCandidate.status == "verified",
                )
                .order_by(EcosystemSkillCandidate.candidate_id)
            )
        ).all()
        return tuple(rows)

    async def get_statuses(
        self,
        candidate_ids: Iterable[str],
    ) -> dict[str, str]:
        """Return persisted status for known candidates.

        A candidate row may not exist yet when the database was upgraded after
        an older ecosystem scan.  Callers use the distinction between
        ``missing`` and an explicitly ``rejected``/``merged`` row to lazily
        materialize a currently verified signal without reopening discarded
        candidates.
        """

        ids = tuple(dict.fromkeys(candidate_ids))
        if not ids:
            return {}
        rows = (
            await self._session.execute(
                select(
                    EcosystemSkillCandidate.candidate_id,
                    EcosystemSkillCandidate.status,
                ).where(EcosystemSkillCandidate.candidate_id.in_(ids))
            )
        ).all()
        return {str(candidate_id): str(status) for candidate_id, status in rows}

    async def validate_bindings(
        self,
        *,
        candidate_ids: Iterable[str],
        evidence_ids: Iterable[str],
    ) -> tuple[set[str], set[tuple[str, str]]]:
        """Return missing verified candidates and candidate/evidence links."""

        ids = set(candidate_ids)
        evidence = set(evidence_ids)
        if not ids or not evidence:
            return ids, {
                (candidate_id, evidence_id)
                for candidate_id in ids
                for evidence_id in evidence
            }
        verified = set(
            (
                await self._session.scalars(
                    select(EcosystemSkillCandidate.candidate_id).where(
                        EcosystemSkillCandidate.candidate_id.in_(ids),
                        EcosystemSkillCandidate.status == "verified",
                    )
                )
            ).all()
        )
        rows = (
            await self._session.execute(
                select(
                    EcosystemSkillCandidateEvidence.candidate_id,
                    EcosystemSkillCandidateEvidence.evidence_id,
                ).where(
                    EcosystemSkillCandidateEvidence.candidate_id.in_(ids),
                    EcosystemSkillCandidateEvidence.evidence_id.in_(evidence),
                )
            )
        ).all()
        linked = {
            (str(candidate_id), str(evidence_id)) for candidate_id, evidence_id in rows
        }
        missing_links = {
            (candidate_id, evidence_id)
            for candidate_id in ids
            for evidence_id in evidence
            if (candidate_id, evidence_id) not in linked
        }
        return ids - verified, missing_links


__all__ = ["EcosystemSkillCandidateRepository"]
