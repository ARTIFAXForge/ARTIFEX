from __future__ import annotations

from sqlalchemy.ext.asyncio import AsyncSession

from artifex.models.audit import AuditLog
from artifex.storage.postgres.skills import MergeStats


class AuditLogRepository:
    def __init__(self, session: AsyncSession) -> None:
        self._session = session

    def record_skill_merge(
        self,
        *,
        target_skill_id: str,
        merged_skill_ids: list[str],
        reason: str,
        stats: MergeStats,
    ) -> AuditLog:
        sorted_merged_skill_ids = sorted(merged_skill_ids)
        audit_log = AuditLog(
            actor_type=None,
            actor_id=None,
            action="skill.merge",
            resource_type="skill",
            resource_id=target_skill_id,
            before_data={
                "target_skill_id": target_skill_id,
                "merged_skill_ids": sorted_merged_skill_ids,
            },
            after_data={
                "status": "succeeded",
                "reason": reason,
                "migrated_alias_count": stats.migrated_alias_count,
                "migrated_relation_count": stats.migrated_relation_count,
                "migrated_evidence_count": stats.migrated_evidence_count,
                "collapsed_relation_count": stats.collapsed_relation_count,
            },
            request_id=None,
        )
        self._session.add(audit_log)
        return audit_log


__all__ = ["AuditLogRepository"]
