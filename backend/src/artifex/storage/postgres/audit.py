from __future__ import annotations

from datetime import datetime
from typing import Any

from sqlalchemy import func, select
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
        request_id: str | None = None,
        actor_type: str | None = None,
        actor_id: str | None = None,
    ) -> AuditLog:
        sorted_merged_skill_ids = sorted(merged_skill_ids)
        audit_log = AuditLog(
            actor_type=actor_type,
            actor_id=actor_id,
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
            request_id=request_id,
        )
        self._session.add(audit_log)
        return audit_log

    def record_auth_event(
        self,
        *,
        action: str,
        result: str,
        auth_method: str,
        user_id: str | None,
        provider: str | None,
        request_id: str | None,
        client_ip: str | None,
        user_agent: str | None,
        error_code: str | None,
    ) -> AuditLog:
        after_data: dict[str, Any] = {
            "result": result,
            "auth_method": auth_method,
        }
        if provider is not None:
            after_data["provider"] = provider
        if client_ip is not None:
            after_data["client_ip"] = client_ip
        if user_agent is not None:
            after_data["user_agent"] = user_agent
        if error_code is not None:
            after_data["error_code"] = error_code
        audit_log = AuditLog(
            actor_type="user" if user_id is not None else None,
            actor_id=user_id,
            action=action,
            resource_type="authentication",
            resource_id=user_id or provider or auth_method,
            before_data=None,
            after_data=after_data,
            request_id=request_id,
        )
        self._session.add(audit_log)
        return audit_log

    def record_workspace_created(
        self,
        *,
        workspace_id: str,
        organization_id: str,
        name: str,
        actor_id: str,
        request_id: str | None,
    ) -> AuditLog:
        audit_log = AuditLog(
            workspace_id=workspace_id,
            actor_type="user",
            actor_id=actor_id,
            action="workspace.created",
            resource_type="workspace",
            resource_id=workspace_id,
            before_data=None,
            after_data={
                "organization_id": organization_id,
                "name": name,
            },
            request_id=request_id,
        )
        self._session.add(audit_log)
        return audit_log

    def record_workspace_deleted(
        self,
        *,
        workspace_id: str,
        organization_id: str,
        name: str,
        actor_id: str,
        deleted_at: datetime,
        request_id: str | None,
    ) -> AuditLog:
        audit_log = AuditLog(
            workspace_id=workspace_id,
            actor_type="user",
            actor_id=actor_id,
            action="workspace.deleted",
            resource_type="workspace",
            resource_id=workspace_id,
            before_data={
                "organization_id": organization_id,
                "name": name,
                "deleted_at": None,
            },
            after_data={"deleted_at": deleted_at.isoformat()},
            request_id=request_id,
        )
        self._session.add(audit_log)
        return audit_log

    def record_bulk_review_status_change(
        self,
        *,
        target_status: str,
        resources: list[str],
        actor_id: str | None,
        before_status_counts: dict[str, dict[str, int]],
        result_counts: dict[str, Any],
    ) -> AuditLog:
        audit_log = AuditLog(
            actor_type="offline_tool",
            actor_id=actor_id,
            action="review_status.bulk_set",
            resource_type="review_status",
            resource_id="all",
            before_data={
                "resources": resources,
                "status_counts": before_status_counts,
            },
            after_data={
                "target_status": target_status,
                **result_counts,
            },
            request_id=None,
        )
        self._session.add(audit_log)
        return audit_log

    def record_review_transition(
        self,
        *,
        resource_type: str,
        resource_id: str,
        action: str,
        actor_id: str,
        from_status: str,
        to_status: str,
        note: str | None,
        request_id: str | None = None,
        actor_type: str = "user",
    ) -> AuditLog:
        after_data: dict[str, Any] = {"status": to_status}
        if note is not None:
            after_data["note"] = note
        audit_log = AuditLog(
            actor_type=actor_type,
            actor_id=actor_id,
            action=f"review.{action}",
            resource_type=resource_type,
            resource_id=resource_id,
            before_data={"status": from_status},
            after_data=after_data,
            request_id=request_id,
        )
        self._session.add(audit_log)
        return audit_log

    def record_extraction_revision(
        self,
        *,
        job_id: str,
        revision_id: str,
        source: str,
        before_revision_id: str | None,
        diff: dict[str, Any],
        change_reason: str | None,
        actor_id: str | None,
        request_id: str | None,
        actor_type: str | None = "user",
    ) -> AuditLog:
        audit_log = AuditLog(
            actor_type=actor_type,
            actor_id=actor_id,
            action="extraction_revision.created",
            resource_type="extraction_revision",
            resource_id=revision_id,
            before_data={
                "job_id": job_id,
                "revision_id": before_revision_id,
            },
            after_data={
                "job_id": job_id,
                "revision_id": revision_id,
                "source": source,
                "diff": diff,
                "change_reason": change_reason,
            },
            request_id=request_id,
        )
        self._session.add(audit_log)
        return audit_log

    def record_graph_snapshot_deleted(
        self,
        *,
        snapshot_id: str,
        label: str | None,
        created_at: datetime | None,
        stats: dict[str, int],
        actor_type: str | None,
        actor_id: str | None,
        request_id: str | None,
    ) -> AuditLog:
        audit_log = AuditLog(
            actor_type=actor_type,
            actor_id=actor_id,
            action="graph_snapshot.deleted",
            resource_type="graph_snapshot",
            resource_id=snapshot_id,
            before_data={
                "label": label,
                "created_at": created_at.isoformat() if created_at else None,
                "stats": dict(stats),
            },
            after_data=None,
            request_id=request_id,
        )
        self._session.add(audit_log)
        return audit_log

    async def list(
        self,
        *,
        page: int,
        page_size: int,
        resource_type: str | None,
        resource_id: str | None,
    ) -> tuple[list[AuditLog], int]:
        filters = []
        if resource_type is not None:
            filters.append(AuditLog.resource_type == resource_type)
        if resource_id is not None:
            filters.append(AuditLog.resource_id == resource_id)
        total = await self._session.scalar(
            select(func.count()).select_from(AuditLog).where(*filters)
        )
        rows = await self._session.scalars(
            select(AuditLog)
            .where(*filters)
            .order_by(AuditLog.created_at.desc(), AuditLog.audit_id.desc())
            .offset((page - 1) * page_size)
            .limit(page_size)
        )
        return list(rows.all()), int(total or 0)


__all__ = ["AuditLogRepository"]
