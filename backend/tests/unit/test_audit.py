import asyncio
from datetime import UTC, datetime
from unittest.mock import AsyncMock, MagicMock

from artifex.api.routers.audit import list_audit_logs
from artifex.core.query_limits import MAX_QUERY_TEXT_CHARS, QueryInputValidationError
from artifex.models.audit import AuditLog
from artifex.models import Base
from artifex.ontology.audit_service import AuditLogPageResult, AuditLogService
from artifex.storage.postgres.audit import AuditLogRepository
from artifex.storage.postgres.skills import MergeStats


def test_audit_log_table_is_registered_in_metadata() -> None:
    table = Base.metadata.tables["audit_logs"]

    assert set(table.columns.keys()) == {
        "audit_id",
        "actor_type",
        "actor_id",
        "action",
        "resource_type",
        "resource_id",
        "before_data",
        "after_data",
        "request_id",
        "created_at",
        "workspace_id",
    }
    assert table.columns.actor_type.nullable is True
    assert table.columns.actor_id.nullable is True
    assert table.columns.action.nullable is False


def test_auth_audit_event_reuses_shared_store_with_sanitized_metadata() -> None:
    session = MagicMock()

    audit_log = AuditLogRepository(session).record_auth_event(
        action="auth.sso.login.success",
        result="success",
        auth_method="wechat",
        user_id="usr_1",
        provider="wechat",
        request_id="req_1",
        client_ip="127.0.0.1",
        user_agent="test-agent",
        error_code=None,
    )

    assert audit_log.actor_type == "user"
    assert audit_log.actor_id == "usr_1"
    assert audit_log.resource_type == "authentication"
    assert audit_log.after_data == {
        "result": "success",
        "auth_method": "wechat",
        "provider": "wechat",
        "client_ip": "127.0.0.1",
        "user_agent": "test-agent",
    }
    assert "token" not in audit_log.after_data
    session.add.assert_called_once_with(audit_log)


def test_workspace_creation_audit_is_scoped_and_records_the_organization() -> None:
    session = MagicMock()

    audit_log = AuditLogRepository(session).record_workspace_created(
        workspace_id="ws_research",
        organization_id="org_example",
        name="Research",
        actor_id="usr_owner",
        request_id="req_1",
    )

    assert audit_log.workspace_id == "ws_research"
    assert audit_log.actor_type == "user"
    assert audit_log.actor_id == "usr_owner"
    assert audit_log.action == "workspace.created"
    assert audit_log.resource_type == "workspace"
    assert audit_log.resource_id == "ws_research"
    assert audit_log.after_data == {
        "organization_id": "org_example",
        "name": "Research",
    }
    assert audit_log.request_id == "req_1"
    session.add.assert_called_once_with(audit_log)


def test_workspace_deletion_audit_keeps_the_tombstone_context() -> None:
    session = MagicMock()
    deleted_at = datetime(2026, 9, 1, 10, 30, tzinfo=UTC)

    audit_log = AuditLogRepository(session).record_workspace_deleted(
        workspace_id="ws_research",
        organization_id="org_example",
        name="Research",
        actor_id="usr_owner",
        deleted_at=deleted_at,
        request_id="req_2",
    )

    assert audit_log.workspace_id == "ws_research"
    assert audit_log.action == "workspace.deleted"
    assert audit_log.before_data == {
        "organization_id": "org_example",
        "name": "Research",
        "deleted_at": None,
    }
    assert audit_log.after_data == {"deleted_at": deleted_at.isoformat()}
    assert audit_log.request_id == "req_2"
    session.add.assert_called_once_with(audit_log)


def test_repository_records_skill_merge_reason_and_stats_without_committing() -> None:
    session = MagicMock()
    repository = AuditLogRepository(session)
    stats = MergeStats(
        migrated_alias_count=2,
        migrated_relation_count=1,
        migrated_evidence_count=3,
        collapsed_relation_count=1,
    )

    audit_log = repository.record_skill_merge(
        target_skill_id="skill_python",
        merged_skill_ids=["skill_z", "skill_a"],
        reason="同义技能",
        stats=stats,
    )

    assert audit_log.action == "skill.merge"
    assert audit_log.resource_type == "skill"
    assert audit_log.resource_id == "skill_python"
    assert audit_log.actor_type is None
    assert audit_log.before_data == {
        "target_skill_id": "skill_python",
        "merged_skill_ids": ["skill_a", "skill_z"],
    }
    assert audit_log.after_data == {
        "status": "succeeded",
        "reason": "同义技能",
        "migrated_alias_count": 2,
        "migrated_relation_count": 1,
        "migrated_evidence_count": 3,
        "collapsed_relation_count": 1,
    }
    session.add.assert_called_once_with(audit_log)
    session.commit.assert_not_called()


def test_repository_records_offline_bulk_review_status_change() -> None:
    session = MagicMock()

    audit_log = AuditLogRepository(session).record_bulk_review_status_change(
        target_status="published",
        resources=["jobs", "skills", "fields"],
        actor_id=None,
        before_status_counts={"jobs": {"draft": 2}},
        result_counts={"jobs_total": 2, "jobs_changed": 2},
    )

    assert audit_log.actor_type == "offline_tool"
    assert audit_log.actor_id is None
    assert audit_log.action == "review_status.bulk_set"
    assert audit_log.resource_type == "review_status"
    assert audit_log.resource_id == "all"
    assert audit_log.before_data == {
        "resources": ["jobs", "skills", "fields"],
        "status_counts": {"jobs": {"draft": 2}},
    }
    assert audit_log.after_data == {
        "target_status": "published",
        "jobs_total": 2,
        "jobs_changed": 2,
    }
    session.add.assert_called_once_with(audit_log)
    session.commit.assert_not_called()


def test_repository_records_review_transition_with_actor_and_statuses() -> None:
    session = MagicMock()

    audit_log = AuditLogRepository(session).record_review_transition(
        resource_type="skill",
        resource_id="skill_python",
        action="reject",
        actor_id="reviewer@example.com",
        from_status="needs_review",
        to_status="rejected",
        note="描述缺少边界",
        request_id="req_001",
    )

    assert audit_log.actor_type == "user"
    assert audit_log.actor_id == "reviewer@example.com"
    assert audit_log.action == "review.reject"
    assert audit_log.before_data == {"status": "needs_review"}
    assert audit_log.after_data == {
        "status": "rejected",
        "note": "描述缺少边界",
    }
    assert audit_log.request_id == "req_001"
    session.add.assert_called_once_with(audit_log)
    session.commit.assert_not_called()


def test_audit_endpoint_returns_filterable_history_page() -> None:
    service = MagicMock(spec=AuditLogService)
    service.list = AsyncMock(
        return_value=AuditLogPageResult(
            items=(
                AuditLog(
                    audit_id="audit_001",
                    actor_type="user",
                    actor_id="reviewer@example.com",
                    action="review.approve",
                    resource_type="job_version",
                    resource_id="jv_001",
                    before_data={"status": "needs_review"},
                    after_data={"status": "approved"},
                    request_id=None,
                    created_at=datetime(2026, 7, 22, tzinfo=UTC),
                ),
            ),
            page=1,
            page_size=20,
            total=1,
            has_next=False,
        )
    )

    result = asyncio.run(
        list_audit_logs(
            service=service,
            page=1,
            page_size=20,
            resource_type="job_version",
            resource_id="jv_001",
        )
    )

    assert result["data"]["items"][0]["action"] == "review.approve"
    service.list.assert_awaited_once_with(
        page=1,
        page_size=20,
        resource_type="job_version",
        resource_id="jv_001",
    )


def test_audit_service_rejects_oversized_filter_before_repository() -> None:
    repository = MagicMock(spec=AuditLogRepository)
    repository.list = AsyncMock()

    try:
        asyncio.run(
            AuditLogService(repository).list(
                page=1,
                page_size=20,
                resource_type=None,
                resource_id="r" * (MAX_QUERY_TEXT_CHARS + 1),
            )
        )
    except QueryInputValidationError as error:
        assert "resource_id" in str(error)
    else:
        raise AssertionError("oversized audit filter must be rejected")

    repository.list.assert_not_awaited()
