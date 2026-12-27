from __future__ import annotations

from collections.abc import Sequence
from decimal import Decimal

from sqlalchemy import select
from sqlalchemy.dialects.postgresql import insert
from sqlalchemy.dialects.mysql import insert as mysql_insert
from sqlalchemy.ext.asyncio import AsyncSession

from artifex.models.skill_pair_review import SkillPairReviewRecord
from artifex.ontology.skill_resolver import SkillPairReview, SkillRelation
from artifex.storage.postgres.sql_dialect import is_mysql
from artifex.storage.postgres.workspace_scope import get_workspace_scope


_REVIEW_UNIQUE_CONSTRAINT = "uq_skill_pair_reviews_input_policy_fingerprint"
_LOAD_CHUNK_SIZE = 1000


class SkillPairReviewRepository:
    """Persist fingerprint-bound LLM pair reviews without owning commits."""

    def __init__(self, session: AsyncSession) -> None:
        self._session = session

    async def load(
        self,
        input_fingerprints: Sequence[str],
        *,
        policy_fingerprint: str,
    ) -> tuple[SkillPairReview, ...]:
        normalized_fingerprints = tuple(sorted(set(input_fingerprints)))
        if not normalized_fingerprints:
            return ()

        records: list[SkillPairReviewRecord] = []
        for offset in range(0, len(normalized_fingerprints), _LOAD_CHUNK_SIZE):
            chunk = normalized_fingerprints[offset : offset + _LOAD_CHUNK_SIZE]
            records.extend(
                (
                    await self._session.scalars(
                        select(SkillPairReviewRecord)
                        .where(
                            SkillPairReviewRecord.input_fingerprint.in_(chunk),
                            SkillPairReviewRecord.policy_fingerprint
                            == policy_fingerprint,
                        )
                        .order_by(
                            SkillPairReviewRecord.input_fingerprint,
                            SkillPairReviewRecord.left_skill_id,
                            SkillPairReviewRecord.right_skill_id,
                        )
                    )
                ).all()
            )
        return tuple(_to_skill_pair_review(record) for record in records)

    async def save(
        self,
        reviews: Sequence[SkillPairReview],
        *,
        policy_fingerprint: str,
    ) -> None:
        if not reviews:
            return

        mismatched = [
            review.input_fingerprint
            for review in reviews
            if review.policy_fingerprint
            and review.policy_fingerprint != policy_fingerprint
        ]
        if mismatched:
            raise ValueError(
                "review policy_fingerprint does not match repository key: "
                + ", ".join(sorted(set(mismatched)))
            )
        workspace_id = get_workspace_scope(self._session)
        values = [
            {
                "workspace_id": workspace_id,
                "input_fingerprint": review.input_fingerprint,
                "policy_fingerprint": policy_fingerprint,
                "left_skill_id": review.left_skill_id,
                "right_skill_id": review.right_skill_id,
                "reported_relation": review.reported_relation.value,
                "applied_relation": review.relation.value,
                "confidence": Decimal(str(review.confidence)),
                "reason_code": review.reason_code,
                "rationale": review.rationale,
                "model_name": review.model_name,
                "prompt_version": review.prompt_version,
            }
            for review in reviews
        ]
        if is_mysql(self._session):
            await self._session.execute(
                mysql_insert(SkillPairReviewRecord)
                .prefix_with("IGNORE")
                .values(values)
            )
            return
        statement = (
            insert(SkillPairReviewRecord)
            .values(values)
            .on_conflict_do_nothing(constraint=_REVIEW_UNIQUE_CONSTRAINT)
        )
        await self._session.execute(statement)


def _to_skill_pair_review(record: SkillPairReviewRecord) -> SkillPairReview:
    return SkillPairReview(
        left_skill_id=record.left_skill_id,
        right_skill_id=record.right_skill_id,
        input_fingerprint=record.input_fingerprint,
        reported_relation=SkillRelation(record.reported_relation),
        relation=SkillRelation(record.applied_relation),
        confidence=float(record.confidence),
        reason_code=record.reason_code,
        rationale=record.rationale,
        model_name=record.model_name,
        prompt_version=record.prompt_version,
        policy_fingerprint=record.policy_fingerprint,
    )


__all__ = ["SkillPairReviewRepository"]
