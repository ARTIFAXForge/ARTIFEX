from unittest.mock import MagicMock

from artifex.models import Base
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
    }
    assert table.columns.actor_type.nullable is True
    assert table.columns.actor_id.nullable is True
    assert table.columns.action.nullable is False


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
