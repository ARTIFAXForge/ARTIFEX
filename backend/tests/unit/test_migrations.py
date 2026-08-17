from pathlib import Path

from alembic.config import Config
from alembic.script import ScriptDirectory

from artifex.models.identity import AuthIdentity, SSOOAuthState


ROOT = Path(__file__).resolve().parents[3]


def test_migration_graph_has_one_ordered_head() -> None:
    config = Config(ROOT / "backend" / "alembic.ini")
    script = ScriptDirectory.from_config(config)

    assert script.get_heads() == ["20260817_0039"]
    assert script.get_revision("20260817_0039").down_revision == "20260816_0035"
    assert script.get_revision("20260816_0035").down_revision == "20260816_0034"
    assert script.get_revision("20260816_0034").down_revision == "20260816_0033"
    assert script.get_revision("20260816_0033").down_revision == "20260815_0032"
    assert script.get_revision("20260814_0031").down_revision == "20260813_0030"
    assert script.get_revision("20260813_0030").down_revision == "20260813_0029"
    assert script.get_revision("20260813_0029").down_revision == "20260809_0028"
    assert script.get_revision("20260809_0028").down_revision == "20260809_0027"
    assert script.get_revision("20260809_0027").down_revision == "20260809_0026"
    assert script.get_revision("20260809_0026").down_revision == "20260808_0025"
    assert script.get_revision("20260808_0025").down_revision == "20260808_0024"
    assert script.get_revision("20260808_0024").down_revision == "20260807_0023"
    assert script.get_revision("20260807_0023").down_revision == "20260805_0022"
    assert script.get_revision("20260721_0010").down_revision == "20260720_0009"
    assert script.get_revision("20260721_0011").down_revision == "20260721_0010"
    assert script.get_revision("20260722_0012").down_revision == "20260721_0011"
    assert script.get_revision("20260730_0015").down_revision == "20260727_0014"
    assert script.get_revision("20260730_0016").down_revision == "20260730_0015"
    assert script.get_revision("20260801_0017").down_revision == "20260730_0016"
    assert script.get_revision("20260803_0018").down_revision == "20260801_0017"
    assert script.get_revision("20260727_0014").down_revision == "20260722_0012"


def test_agent_control_plane_migration_preserves_f1a_boundaries() -> None:
    path = (
        ROOT
        / "database"
        / "postgres"
        / "migrations"
        / "versions"
        / "20260813_0029_create_agent_control_plane.py"
    )
    source = path.read_text(encoding="utf-8")
    upgrade = source[source.index("def upgrade()") : source.index("def downgrade()")]
    downgrade = source[source.index("def downgrade()") :]

    create_order = [
        'op.create_table(\n        "agent_sessions"',
        'op.create_table(\n        "agent_runs"',
        'op.create_table(\n        "agent_supervision_sessions"',
        'op.create_table(\n        "agent_messages"',
        'op.create_table(\n        "agent_run_events"',
    ]
    drop_order = [
        'op.drop_table("agent_run_events")',
        'op.drop_table("agent_messages")',
        'op.drop_table("agent_supervision_sessions")',
        'op.drop_table("agent_runs")',
        'op.drop_table("agent_sessions")',
    ]

    assert [upgrade.index(statement) for statement in create_order] == sorted(
        upgrade.index(statement) for statement in create_order
    )
    assert [downgrade.index(statement) for statement in drop_order] == sorted(
        downgrade.index(statement) for statement in drop_order
    )
    assert 'sa.Column("request_digest", sa.String(length=64), nullable=False)' in upgrade
    assert "ck_agent_runs_request_digest" in upgrade
    assert "pause_requested" in upgrade
    assert "uq_agent_runs_session_idempotency" in upgrade
    assert "uq_agent_messages_pending_input_response" in upgrade
    assert "ck_agent_run_events_hash_chain" in upgrade
    assert 'op.create_table(\n        "checkpoints"' not in upgrade
    assert 'op.create_table(\n        "checkpoint_blobs"' not in upgrade
    assert 'op.create_table(\n        "checkpoint_writes"' not in upgrade


def test_agent_reasoning_effort_migration_is_nullable_and_reversible() -> None:
    path = (
        ROOT
        / "database"
        / "postgres"
        / "migrations"
        / "versions"
        / "20260815_0032_add_agent_reasoning_effort.py"
    )
    source = path.read_text(encoding="utf-8")
    upgrade = source[source.index("def upgrade()") : source.index("def downgrade()")]
    downgrade = source[source.index("def downgrade()") :]

    assert 'sa.Column("requested_reasoning_effort"' in upgrade
    assert 'sa.Column("effective_reasoning_effort"' in upgrade
    assert "ck_agent_runs_reasoning_effort" in upgrade
    assert "requested_reasoning_effort = effective_reasoning_effort" in upgrade
    assert '"minimal"' in source
    assert 'op.drop_column("agent_runs", "effective_reasoning_effort")' in downgrade
    assert 'op.drop_column("agent_runs", "requested_reasoning_effort")' in downgrade


def test_agent_action_plane_migration_is_tenant_bound_and_reversible() -> None:
    path = (
        ROOT
        / "database"
        / "postgres"
        / "migrations"
        / "versions"
        / "20260816_0033_create_agent_action_plane.py"
    )
    source = path.read_text(encoding="utf-8")
    upgrade = source[source.index("def upgrade()") : source.index("def downgrade()")]
    downgrade = source[source.index("def downgrade()") :]

    create_order = [
        'op.create_table(\n        "agent_tool_invocations"',
        'op.create_table(\n        "agent_action_requests"',
        'op.create_table(\n        "agent_action_decisions"',
        'op.create_table(\n        "agent_tool_receipts"',
    ]
    assert [upgrade.index(statement) for statement in create_order] == sorted(
        upgrade.index(statement) for statement in create_order
    )
    assert "uq_agent_tool_invocations_workspace_run_invocation" in upgrade
    assert "fk_agent_action_requests_workspace_run_invocation" in upgrade
    assert "fk_agent_action_decisions_workspace_run_action" in upgrade
    assert "fk_agent_tool_receipts_workspace_run_action_decision" in upgrade
    assert "fk_agent_action_requests_current_decision" in upgrade
    assert "fk_agent_supervision_pending_action" in upgrade
    assert "deferrable=True" in upgrade
    assert upgrade.index("agent_action_decisions") < upgrade.index(
        '"fk_agent_action_requests_current_decision"'
    )
    assert downgrade.index('"fk_agent_supervision_pending_action"') < downgrade.index(
        'op.drop_table("agent_action_requests")'
    )
    assert downgrade.index(
        '"fk_agent_action_requests_current_decision"'
    ) < downgrade.index('op.drop_table("agent_action_decisions")')


def test_agent_authz_revision_migration_widens_timestamp_revision_to_bigint() -> None:
    path = (
        ROOT
        / "database"
        / "postgres"
        / "migrations"
        / "versions"
        / "20260816_0034_widen_agent_authz_revision.py"
    )
    source = path.read_text(encoding="utf-8")
    upgrade = source[source.index("def upgrade()") : source.index("def downgrade()")]
    downgrade = source[source.index("def downgrade()") :]

    assert '"authorization_snapshot_revision"' in upgrade
    assert "type_=sa.BigInteger()" in upgrade
    assert "existing_type=sa.Integer()" in upgrade
    assert "type_=sa.Integer()" in downgrade
    assert "existing_type=sa.BigInteger()" in downgrade


def test_agent_run_lease_migration_is_additive_and_backfills_existing_runs() -> None:
    path = (
        ROOT
        / "database"
        / "postgres"
        / "migrations"
        / "versions"
        / "20260813_0030_add_agent_run_leases.py"
    )
    source = path.read_text(encoding="utf-8")
    upgrade = source[source.index("def upgrade()") : source.index("def downgrade()")]
    downgrade = source[source.index("def downgrade()") :]

    assert '"next_attempt_at"' in upgrade
    assert '"recovery_count"' in upgrade
    assert 'op.create_table(\n        "agent_run_leases"' in upgrade
    assert "fk_agent_run_leases_workspace_run" in upgrade
    assert "ck_agent_run_leases_active_shape" in upgrade
    assert "ix_agent_runs_recovery_due" in upgrade
    assert "ix_agent_run_leases_expiry" in upgrade
    assert "UPDATE agent_runs SET next_attempt_at = created_at" in upgrade
    assert "INSERT INTO agent_run_leases" in upgrade
    assert downgrade.index('op.drop_table("agent_run_leases")') < downgrade.index(
        'op.drop_column("agent_runs", "next_attempt_at")'
    )
    assert 'op.create_table(\n        "checkpoints"' not in upgrade


def test_agent_workspace_stream_migration_allocates_sequences_transactionally() -> None:
    path = (
        ROOT
        / "database"
        / "postgres"
        / "migrations"
        / "versions"
        / "20260814_0031_add_agent_workspace_event_stream.py"
    )
    source = path.read_text(encoding="utf-8")
    upgrade = source[source.index("def upgrade()") : source.index("def downgrade()")]
    downgrade = source[source.index("def downgrade()") :]

    assert 'op.create_table(\n        "agent_workspace_event_streams"' in upgrade
    assert 'sa.Column("stream_sequence", sa.BigInteger(), nullable=True)' in upgrade
    assert "row_number() OVER" in upgrade
    assert "PARTITION BY workspace_id" in upgrade
    assert "assign_agent_workspace_stream_sequence" in upgrade
    assert "BEFORE INSERT ON agent_run_events" in upgrade
    assert "uq_agent_run_events_workspace_stream_sequence" in upgrade
    assert 'op.create_table(\n        "agent_run_control_receipts"' in upgrade
    assert "uq_agent_run_control_receipts_idempotency" in upgrade
    assert downgrade.index(
        'op.drop_table("agent_run_control_receipts")'
    ) < downgrade.index('op.drop_column("agent_run_events", "stream_sequence")')


def test_workspace_scope_downgrade_guard_runs_before_schema_changes() -> None:
    path = (
        ROOT
        / "database"
        / "postgres"
        / "migrations"
        / "versions"
        / "20260807_0023_create_identity_workspace_rbac.py"
    )
    source = path.read_text(encoding="utf-8")
    downgrade = source[source.index("def downgrade()") :]

    assert downgrade.index("has_non_default_workspace") < downgrade.index(
        'op.drop_index("uq_jobs_concept_normalized_name"'
    )
    assert "不能降级 20260807_0023" in downgrade


def test_sso_identity_and_state_uniqueness_are_database_enforced() -> None:
    identity_indexes = {index.name: index for index in AuthIdentity.__table__.indexes}
    state_indexes = {index.name: index for index in SSOOAuthState.__table__.indexes}

    external = identity_indexes["uq_auth_identities_external_subject"]
    assert external.unique is True
    assert [column.name for column in external.columns] == [
        "provider",
        "provider_app_id",
        "provider_user_id",
    ]
    user_provider = identity_indexes["uq_auth_identities_user_provider"]
    assert user_provider.unique is True
    assert [column.name for column in user_provider.columns] == [
        "user_id",
        "provider",
    ]
    assert state_indexes["uq_sso_oauth_states_provider_code"].unique is True
