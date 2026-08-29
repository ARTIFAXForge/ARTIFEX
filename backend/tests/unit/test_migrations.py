from pathlib import Path
import subprocess
import sys

from alembic.config import Config
from alembic.script import ScriptDirectory
from sqlalchemy.dialects import postgresql
from sqlalchemy.schema import CreateTable

from artifex.models.graph_projection import GraphProjectionState
from artifex.models.identity import AuthIdentity, SSOOAuthState
from artifex.models.matching import MatchResult
from artifex.models.source_discovery import JobCandidate
from artifex.models.job_quality import (
    GeneratedJobQualityEvaluation,
    JobQualityEvaluation,
)
from artifex.models.job_comprehensive_quality import (
    JobContentLexicalIndexState,
    JobContentLexicalProjection,
    JobContentRelation,
    JobStatusObservation,
    JobStatusRefreshState,
)


ROOT = Path(__file__).resolve().parents[3]


def test_candidate_listing_index_matches_query_order_and_builds_concurrently() -> None:
    indexes = {index.name: index for index in JobCandidate.__table__.indexes}
    candidate_index = indexes["ix_job_candidates_workspace_run_first"]
    assert [column.name for column in candidate_index.columns] == [
        "workspace_id",
        "crawl_run_id",
        "first_discovered_at",
        "candidate_id",
    ]

    path = (
        ROOT
        / "database"
        / "postgres"
        / "migrations"
        / "versions"
        / "20260826_0075_accelerate_candidate_listing.py"
    )
    source = path.read_text(encoding="utf-8")
    assert source.count("postgresql_concurrently=True") == 2


def test_migration_graph_has_one_ordered_head() -> None:
    config = Config(ROOT / "backend" / "alembic.ini")
    script = ScriptDirectory.from_config(config)

    assert script.get_heads() == ["20260830_0083"]
    assert script.get_revision("20260828_0082").down_revision == "20260828_0081"
    assert script.get_revision("20260830_0083").down_revision == "20260828_0082"
    assert script.get_revision("20260828_0079").down_revision == "20260828_0078"
    assert script.get_revision("20260828_0078").down_revision == "20260827_0077"
    assert script.get_revision("20260827_0077").down_revision == "20260827_0076"
    assert script.get_revision("20260827_0076").down_revision == "20260826_0075"
    assert script.get_revision("20260826_0075").down_revision == "20260826_0074"
    assert script.get_revision("20260826_0074").down_revision == "20260826_0073"
    assert script.get_revision("20260826_0073").down_revision == "20260825_0072"
    assert script.get_revision("20260825_0072").down_revision == "20260825_0071"
    assert script.get_revision("20260825_0071").down_revision == "20260825_0070"
    assert script.get_revision("20260825_0070").down_revision == (
        "20260825_0069_dashboard"
    )
    assert script.get_revision("20260825_0069_dashboard").down_revision == (
        "20260825_0069"
    )
    assert set(script.get_revision("20260825_0069").down_revision) == {
        "20260825_0067",
        "20260825_0068",
    }
    assert set(script.get_revision("20260825_0068").down_revision) == {
        "20260824_0057",
        "20260824_0066",
    }
    assert script.get_revision("20260824_0066").down_revision == "20260824_0065"
    assert script.get_revision("20260824_0065").down_revision == "20260824_0064"
    assert script.get_revision("20260824_0064").down_revision == "20260824_0063"
    assert script.get_revision("20260824_0062").down_revision == "20260824_0061"
    assert script.get_revision("20260824_0061").down_revision == "20260824_0060"
    assert script.get_revision("20260824_0060").down_revision == "20260824_0059"
    assert script.get_revision("20260824_0059").down_revision == "5cc2f6fc2da3"
    assert set(script.get_revision("5cc2f6fc2da3").down_revision) == {
        "20260823_0057",
        "20260823_0058",
    }
    assert set(script.get_revision("20260822_0056").down_revision) == {
        "20260822_0052",
        "20260822_0055",
    }
    assert script.get_revision("20260822_0052").down_revision == "20260820_0042"
    assert script.get_revision("20260820_0042").down_revision == "20260822_0051"
    assert script.get_revision("20260822_0055").down_revision == "20260822_0053"
    assert script.get_revision("20260822_0053").down_revision == "20260822_0051"
    assert script.get_revision("20260822_0051").down_revision == "20260821_0049"
    assert script.get_revision("20260821_0049").down_revision == "20260820_0048"
    assert script.get_revision("20260820_0048").down_revision == "20260819_0047"
    assert script.get_revision("20260819_0047").down_revision == "20260819_0046"
    assert script.get_revision("20260819_0046").down_revision == "20260819_0045"
    assert script.get_revision("20260819_0045").down_revision == "20260819_0044"
    assert script.get_revision("20260819_0044").down_revision == "20260819_0043"
    assert script.get_revision("20260819_0043").down_revision == "20260819_0042"
    assert script.get_revision("20260819_0042").down_revision == "20260819_0041"
    assert script.get_revision("20260819_0041").down_revision == "20260818_0040"
    assert script.get_revision("20260818_0040").down_revision == "20260817_0039"
    assert script.get_revision("20260817_0039").down_revision == "20260816_0038"
    assert script.get_revision("20260816_0038").down_revision == "20260816_0037"
    assert script.get_revision("20260816_0037").down_revision == "20260816_0036"
    assert script.get_revision("20260816_0036").down_revision == "20260816_0035"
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


def test_generated_job_quality_table_keeps_role_scoring_separate_from_jd_scoring() -> (
    None
):
    ddl = str(
        CreateTable(GeneratedJobQualityEvaluation.__table__).compile(
            dialect=postgresql.dialect()
        )
    )

    assert "generated_job_quality_evaluations" in ddl
    assert "ck_generated_job_quality_scope" in ddl
    assert "score_scope = 'generated_role'" in ddl
    assert "content_detail_score" in ddl
    assert "skill_profile_score" in ddl
    assert "direction_alignment_score" in ddl
    assert "temporal_score" not in ddl
    assert "extraction_evidence_score" not in ddl


def test_dashboard_support_migration_is_append_only_and_reversible() -> None:
    path = (
        ROOT
        / "database"
        / "postgres"
        / "migrations"
        / "versions"
        / "20260825_0069_add_dashboard_evaluation_progress.py"
    )
    source = path.read_text(encoding="utf-8")
    upgrade = source[source.index("def upgrade()") : source.index("def downgrade()")]
    downgrade = source[source.index("def downgrade()") :]

    for table_name in (
        "evaluation_datasets",
        "evaluation_cases",
        "evaluation_runs",
        "evaluation_failures",
        "learning_path_progress_events",
    ):
        assert f'"{table_name}"' in upgrade
        assert f'op.drop_table("{table_name}")' in downgrade

    assert '"uq_match_results_workspace_match"' in upgrade
    assert '"uq_match_results_workspace_match"' in downgrade
    assert "op.alter_column" not in upgrade
    assert "op.drop_column" not in upgrade


def test_role_capability_supplement_tables_keep_workspace_integrity() -> None:
    path = (
        ROOT
        / "database"
        / "postgres"
        / "migrations"
        / "versions"
        / "20260824_0060_add_role_capability_web_supplement.py"
    )
    source = path.read_text(encoding="utf-8")
    upgrade = source[source.index("def upgrade()") : source.index("def downgrade()")]
    downgrade = source[source.index("def downgrade()") :]

    assert source.count('["workspace_id"], ["workspaces.workspace_id"]') == 2
    for index_name in (
        "ix_role_capability_supplement_runs_workspace_id",
        "ix_role_capability_web_retrievals_workspace_id",
    ):
        assert index_name in upgrade
        assert index_name in downgrade


def test_renumbered_source_discovery_migrations_reconcile_legacy_0060() -> None:
    versions = ROOT / "database" / "postgres" / "migrations" / "versions"
    role_supplement = (
        versions / "20260824_0060_add_role_capability_web_supplement.py"
    ).read_text(encoding="utf-8")
    target_cohort = (
        versions / "20260824_0061_pin_role_capability_target_cohort.py"
    ).read_text(encoding="utf-8")
    source_lifecycle = (
        versions / "20260824_0062_add_data_source_lifecycle.py"
    ).read_text(encoding="utf-8")
    discovery_review = (
        versions / "20260824_0063_add_discovery_import_review.py"
    ).read_text(encoding="utf-8")

    role_upgrade = role_supplement[
        role_supplement.index("def upgrade()") : role_supplement.index(
            "def downgrade()"
        )
    ]
    cohort_upgrade = target_cohort[
        target_cohort.index("def upgrade()") : target_cohort.index("def downgrade()")
    ]
    lifecycle_upgrade = source_lifecycle[
        source_lifecycle.index("def upgrade()") : source_lifecycle.index(
            "def downgrade()"
        )
    ]
    review_upgrade = discovery_review[
        discovery_review.index("def upgrade()") : discovery_review.index(
            "def downgrade()"
        )
    ]

    assert role_upgrade.index("_ensure_role_capability_base_schema()") < (
        role_upgrade.index(
            'op.create_table(\n        "role_capability_supplement_runs"'
        )
    )
    assert "20260824_0059_refactor_role_capability_evolution.py" in role_supplement
    assert cohort_upgrade.index("_ensure_reconciled_predecessors()") < (
        cohort_upgrade.index(
            'op.add_column(\n        "role_capability_supplement_runs"'
        )
    )
    assert "20260824_0060_add_role_capability_web_supplement.py" in target_cohort
    for upgrade in (lifecycle_upgrade, review_upgrade):
        assert 'if legacy_state == "complete":\n        return' in upgrade
        assert 'if legacy_state == "partial":' in upgrade


def test_agent_match_provenance_migration_binds_exact_tenant_resources() -> None:
    path = (
        ROOT
        / "database"
        / "postgres"
        / "migrations"
        / "versions"
        / "20260820_0048_add_agent_match_provenance.py"
    )
    source = path.read_text(encoding="utf-8")
    upgrade = source[source.index("def upgrade()") : source.index("def downgrade()")]
    downgrade = source[source.index("def downgrade()") :]

    assert "uq_job_versions_workspace_job_version_id" in upgrade
    assert "uq_resume_parse_runs_workspace_resume_run" in upgrade
    assert '["workspace_id", "target_job_id", "job_version_id"]' in upgrade
    assert '["workspace_id", "resume_id", "resume_parse_run_id"]' in upgrade
    assert '["workspace_id", "agent_action_id"]' in upgrade
    assert "ck_match_results_agent_provenance" in upgrade
    assert "agent_action_id IS NOT NULL" in upgrade
    assert "origin_tool_name IS NOT NULL" in upgrade
    assert "origin_tool_version IS NOT NULL" in upgrade
    assert "uq_match_results_agent_action" in upgrade
    assert downgrade.index(
        '"fk_match_results_workspace_job_version"'
    ) < downgrade.index('op.drop_column("match_results", "job_version_id")')
    assert downgrade.index(
        '"uq_resume_parse_runs_workspace_resume_run"'
    ) > downgrade.index('op.drop_column("match_results", "job_version_id")')


def test_job_search_migration_adds_indexed_fuzzy_and_relation_paths() -> None:
    path = (
        ROOT
        / "database"
        / "postgres"
        / "migrations"
        / "versions"
        / "20260822_0051_add_job_search_indexes.py"
    )
    source = path.read_text(encoding="utf-8")

    assert "CREATE EXTENSION IF NOT EXISTS pg_trgm" in source
    assert "ix_jobs_normalized_name_trgm" in source
    assert "ix_job_versions_job_name_trgm" in source
    assert "public.gin_trgm_ops" in source
    assert "ix_jobs_workspace_published_search" in source
    assert "ix_job_version_skills_skill_workspace_lookup" in source
    assert "ix_graph_projection_states_workspace_freshness" in source
    assert "DROP EXTENSION" not in source


def test_incremental_jd_content_index_is_bounded_and_model_aligned() -> None:
    path = (
        ROOT
        / "database"
        / "postgres"
        / "migrations"
        / "versions"
        / "20260828_0078_add_incremental_jd_content_index.py"
    )
    source = path.read_text(encoding="utf-8")
    upgrade = source[source.index("def upgrade()") : source.index("def downgrade()")]

    assert "job_content_lexical_projections" in upgrade
    assert "job_content_lexical_index_states" in upgrade
    assert "ix_job_content_lexical_projections_trgm_gist" in upgrade
    assert "public.gist_trgm_ops(siglen=64)" in upgrade
    assert "CREATE EXTENSION IF NOT EXISTS btree_gist" in upgrade
    assert "ANALYZE job_content_lexical_projections" in upgrade
    assert "LIMIT :batch_size" in source
    assert "_BATCH_SIZE = 500" in source
    assert "20260827_0077" in source

    projection_indexes = {
        index.name for index in JobContentLexicalProjection.__table__.indexes
    }
    assert "ix_job_content_lexical_projections_trgm_gist" in projection_indexes
    assert "ix_job_content_lexical_projections_lookup" in projection_indexes
    assert JobContentLexicalIndexState.__table__.c.record_count.server_default


def test_jd_content_relations_are_automatic_only() -> None:
    path = (
        ROOT
        / "database"
        / "postgres"
        / "migrations"
        / "versions"
        / "20260828_0079_make_jd_content_detection_automatic.py"
    )
    source = path.read_text(encoding="utf-8")
    upgrade = source[source.index("def upgrade()") : source.index("def downgrade()")]
    downgrade = source[source.index("def downgrade()") :]

    assert "拒绝自动删除" in upgrade
    assert "decision_source = 'rule'" in upgrade
    assert "review_status IN ('candidate', 'auto_supported')" in upgrade
    assert 'op.drop_column(_RELATION_TABLE, "reviewer_id")' in upgrade
    assert 'op.drop_column(_RELATION_TABLE, "reviewed_at")' in upgrade
    assert 'op.drop_column(_RELATION_TABLE, "review_reason")' in upgrade
    assert "human_supported" not in upgrade
    assert "human_supported" in downgrade
    assert "ck_job_quality_evaluations_status_scores" in upgrade
    assert "jd-overall-policy-v2" in source
    assert "jd-overall-policy-v3" in source
    assert "拒绝降级" in downgrade

    columns = JobContentRelation.__table__.c
    assert "reviewer_id" not in columns
    assert "reviewed_at" not in columns
    assert "review_reason" not in columns
    checks = {
        constraint.name: str(constraint.sqltext)
        for constraint in JobContentRelation.__table__.constraints
        if hasattr(constraint, "sqltext")
    }
    assert checks["ck_job_content_relations_decision_source"] == (
        "decision_source = 'rule'"
    )
    assert checks["ck_job_content_relations_review_status"] == (
        "review_status IN ('candidate', 'auto_supported')"
    )
    score_shape = next(
        str(constraint.sqltext)
        for constraint in JobQualityEvaluation.__table__.constraints
        if constraint.name == "ck_job_quality_evaluations_status_scores"
    )
    assert "score_policy_version = 'jd-overall-policy-v2'" in score_shape
    assert "score_policy_version = 'jd-overall-policy-v3'" in score_shape
    current_shape = score_shape.split(
        "score_policy_version = 'jd-overall-policy-v3'", maxsplit=1
    )[1]
    assert "content_independence_score" not in current_shape


def test_same_source_jd_relations_are_removed_and_rejected() -> None:
    path = (
        ROOT
        / "database"
        / "postgres"
        / "migrations"
        / "versions"
        / "20260828_0080_scope_jd_content_relations_cross_source.py"
    )
    source = path.read_text(encoding="utf-8")
    upgrade = source[source.index("def upgrade()") : source.index("def downgrade()")]
    downgrade = source[source.index("def downgrade()") :]

    assert "DELETE FROM job_content_relations" in upgrade
    assert "left_posting.source_id = right_posting.source_id" in upgrade
    assert "job_content_relations only supports cross-source pairs" in upgrade
    assert "CREATE TRIGGER" in upgrade
    assert "DROP TRIGGER IF EXISTS" in downgrade
    assert "does not invent" in downgrade


def test_cross_source_jd_score_policy_is_versioned() -> None:
    path = (
        ROOT
        / "database"
        / "postgres"
        / "migrations"
        / "versions"
        / "20260828_0081_version_cross_source_jd_score_snapshots.py"
    )
    source = path.read_text(encoding="utf-8")
    upgrade = source[source.index("def upgrade()") : source.index("def downgrade()")]
    downgrade = source[source.index("def downgrade()") :]

    assert "jd-overall-policy-v2" in source
    assert "jd-overall-policy-v3" in source
    assert "jd-overall-policy-v4" in source
    assert "include_v4=True" in upgrade
    assert "score_policy_version = 'jd-overall-policy-v4'" in downgrade
    assert "拒绝降级" in downgrade

    score_shape = next(
        str(constraint.sqltext)
        for constraint in JobQualityEvaluation.__table__.constraints
        if constraint.name == "ck_job_quality_evaluations_status_scores"
    )
    assert "score_policy_version = 'jd-overall-policy-v3'" in score_shape
    assert "score_policy_version = 'jd-overall-policy-v4'" in score_shape
    v4_shape = score_shape.split(
        "score_policy_version = 'jd-overall-policy-v4'", maxsplit=1
    )[1]
    assert "content_independence_score" not in v4_shape


def test_jd_quality_validity_window_accepts_expired_snapshots() -> None:
    path = (
        ROOT
        / "database"
        / "postgres"
        / "migrations"
        / "versions"
        / "20260828_0082_reconcile_jd_quality_validity_window.py"
    )
    source = path.read_text(encoding="utf-8")
    upgrade = source[source.index("def upgrade()") : source.index("def downgrade()")]
    downgrade = source[source.index("def downgrade()") :]

    assert "score_status = 'expired' AND valid_until <= score_as_of" in source
    assert "score_status <> 'expired' AND valid_until > score_as_of" in source
    assert "_CURRENT_CHECK" in upgrade
    assert "expired_count" in downgrade
    assert "拒绝恢复旧有效期约束" in downgrade

    validity_shape = next(
        str(constraint.sqltext)
        for constraint in JobQualityEvaluation.__table__.constraints
        if constraint.name == "ck_job_quality_evaluations_validity_window"
    )
    assert "score_status = 'expired' AND valid_until <= score_as_of" in validity_shape


def test_job_quality_migration_persists_scores_provenance_and_raw_output() -> None:
    path = (
        ROOT
        / "database"
        / "postgres"
        / "migrations"
        / "versions"
        / "20260821_0049_create_job_quality_evaluations.py"
    )
    source = path.read_text(encoding="utf-8")
    upgrade = source[source.index("def upgrade()") : source.index("def downgrade()")]
    downgrade = source[source.index("def downgrade()") :]

    assert 'op.create_table(\n        "job_quality_evaluations"' in upgrade
    assert "uq_job_quality_evaluations_snapshot_extraction_rubric" in upgrade
    assert "data_record_score" in upgrade
    assert "content_quality_score" in upgrade
    assert "extraction_evidence_score" in upgrade
    assert "jd_quality_score" in upgrade
    assert "llm_assessment" in upgrade
    assert "evaluation_result" in upgrade
    assert "raw_response" in upgrade
    assert "ck_job_quality_evaluations_usage" in upgrade
    assert 'op.drop_table("job_quality_evaluations")' in downgrade

    ddl = str(
        CreateTable(JobQualityEvaluation.__table__).compile(
            dialect=postgresql.dialect()
        )
    )
    assert "NUMERIC(5, 2)" in ddl
    assert "jd_snapshot_quality_score >= 0" in ddl
    assert "jd_overall_score >= 0 AND jd_overall_score <= 100" in ddl
    assert "score_scope != 'as_of_comprehensive'" in ddl
    assert "input_tokens >= 0 AND output_tokens >= 0 AND latency_ms >= 0" in ddl


def test_comprehensive_job_quality_migration_upgrades_the_existing_table() -> None:
    path = (
        ROOT
        / "database"
        / "postgres"
        / "migrations"
        / "versions"
        / "20260822_0053_upgrade_job_quality_to_v3.py"
    )
    source = path.read_text(encoding="utf-8")
    upgrade = source[source.index("def upgrade()") : source.index("def downgrade()")]
    downgrade = source[source.index("def downgrade()") :]

    assert '"job_status_observations"' in upgrade
    assert '"job_status_refresh_states"' in upgrade
    assert "uq_job_status_observations_refresh_attempt" in upgrade
    assert "ck_job_status_observations_evidence_payload_size" in upgrade
    assert "ck_job_status_refresh_states_running_lease" in upgrade
    assert "ck_job_status_refresh_states_eligible_identity" in upgrade
    assert "ck_job_status_refresh_states_pending_confirmation" in upgrade
    assert '"classification_policy_version"' in upgrade
    assert "source_adapter_version" not in upgrade
    assert "adapter_key" not in upgrade
    assert "adapter_version" not in upgrade
    assert "unsupported" not in upgrade
    assert '"job_content_corpus_snapshots"' in upgrade
    assert '"job_content_relations"' in upgrade
    assert '"job_embedding_projection_states"' in upgrade
    assert (
        '"jd_quality_score",\n        new_column_name="jd_snapshot_quality_score"'
        in upgrade
    )
    assert 'sa.Column("temporal_score"' in upgrade
    assert 'sa.Column("content_independence_score"' in upgrade
    assert 'sa.Column("jd_overall_score"' in upgrade
    assert "job_comprehensive_evaluations" not in upgrade
    assert "WHERE score_scope = 'as_of_comprehensive'" in downgrade
    assert 'new_column_name="jd_quality_score"' in downgrade


def test_job_quality_cache_identity_is_versioned() -> None:
    path = (
        ROOT
        / "database"
        / "postgres"
        / "migrations"
        / "versions"
        / "20260822_0055_version_job_quality_cache_identity.py"
    )
    source = path.read_text(encoding="utf-8")
    upgrade = source[source.index("def upgrade()") : source.index("def downgrade()")]

    assert "uq_job_quality_evaluations_versioned_snapshot" in upgrade
    assert '"model_name"' in upgrade
    assert '"prompt_version"' in upgrade
    assert '"evaluator_version"' in upgrade
    assert '"score_policy_version"' in upgrade


def test_job_status_models_enforce_idempotency_fencing_and_payload_bound() -> None:
    observation_ddl = str(
        CreateTable(JobStatusObservation.__table__).compile(
            dialect=postgresql.dialect()
        )
    )
    refresh_ddl = str(
        CreateTable(JobStatusRefreshState.__table__).compile(
            dialect=postgresql.dialect()
        )
    )

    assert "uq_job_status_observations_refresh_attempt" in observation_ddl
    assert "octet_length(evidence_payload::text) <= 8192" in observation_ddl
    assert "classification_policy_version VARCHAR(255) NOT NULL" in observation_ddl
    assert "score_status = 'expired' AND valid_until <= score_as_of" in str(
        CreateTable(JobQualityEvaluation.__table__).compile(
            dialect=postgresql.dialect()
        )
    )
    assert "ck_job_status_refresh_states_running_lease" in refresh_ddl
    assert "refresh_attempt_id IS NOT NULL" in refresh_ddl
    assert "ck_job_status_refresh_states_eligible_identity" in refresh_ddl
    assert "ck_job_status_refresh_states_pending_confirmation" in refresh_ddl
    assert "adapter_key" not in refresh_ddl
    assert "adapter_version" not in refresh_ddl
    assert "unsupported" not in refresh_ddl


def test_match_result_status_check_uses_persisted_enum_values() -> None:
    ddl = str(CreateTable(MatchResult.__table__).compile(dialect=postgresql.dialect()))

    assert "status IN ('pending', 'running', 'succeeded', 'failed')" in ddl
    assert "<MatchStatus." not in ddl


def test_job_number_migration_backfills_and_protects_system_number() -> None:
    path = (
        ROOT
        / "database"
        / "postgres"
        / "migrations"
        / "versions"
        / "20260818_0040_add_job_number_and_note.py"
    )
    source = path.read_text(encoding="utf-8")
    upgrade = source[source.index("def upgrade()") : source.index("def downgrade()")]

    assert "CREATE SEQUENCE job_number_seq" in upgrade
    assert 'sa.Column("job_number", sa.String(length=32), nullable=True)' in upgrade
    assert 'sa.Column("note", sa.Text(), nullable=True)' in upgrade
    assert "row_number() OVER" in upgrade
    assert "ORDER BY created_at ASC, job_id ASC" in upgrade
    assert 'op.alter_column("jobs", "job_number", nullable=False)' in upgrade
    assert 'op.create_unique_constraint("uq_jobs_job_number"' in upgrade
    assert "job_number_seq" in upgrade


def test_recommendation_aggregate_migration_backfills_children_and_is_reversible() -> (
    None
):
    path = (
        ROOT
        / "database"
        / "postgres"
        / "migrations"
        / "versions"
        / "20260819_0041_add_recommendation_aggregates.py"
    )
    source = path.read_text(encoding="utf-8")
    upgrade = source[source.index("def upgrade()") : source.index("def downgrade()")]
    downgrade = source[source.index("def downgrade()") :]

    assert 'op.create_table(\n        "recommendations"' in upgrade
    assert 'op.create_table(\n        "learning_paths"' in upgrade
    assert "FROM recommendation_items" in upgrade
    assert "FROM learning_path_steps" in upgrade
    assert "requested_time_budget_weeks" in upgrade
    assert "fk_recommendation_items_workspace_recommendation" in upgrade
    assert "fk_learning_path_steps_workspace_path" in upgrade
    assert downgrade.index('"fk_learning_path_steps_workspace_path"') < downgrade.index(
        'op.drop_table("learning_paths")'
    )
    assert downgrade.index(
        '"fk_recommendation_items_workspace_recommendation"'
    ) < downgrade.index('op.drop_table("recommendations")')


def test_growth_plan_time_budget_migration_removes_schedule_columns() -> None:
    path = (
        ROOT
        / "database"
        / "postgres"
        / "migrations"
        / "versions"
        / "20260827_0076_remove_growth_plan_time_budget.py"
    )
    source = path.read_text(encoding="utf-8")
    upgrade = source[source.index("def upgrade()") : source.index("def downgrade()")]
    downgrade = source[source.index("def downgrade()") :]

    assert 'op.drop_column("learning_paths", "requested_time_budget_weeks")' in upgrade
    assert 'op.drop_column("learning_paths", "total_weeks")' in upgrade
    assert 'op.drop_column("learning_paths", "weekly_hours")' in upgrade
    assert 'op.drop_column("learning_path_steps", "estimated_weeks")' in upgrade
    assert 'op.drop_column("learning_path_steps", "weekly_hours")' in upgrade
    assert "ck_learning_paths_requested_weeks" in upgrade
    assert "ck_learning_path_steps_weeks" in upgrade
    assert "requested_time_budget_weeks" in downgrade
    assert "estimated_weeks" in downgrade


def test_extraction_revision_migration_has_baseline_and_projection_state() -> None:
    path = (
        ROOT
        / "database"
        / "postgres"
        / "migrations"
        / "versions"
        / "20260816_0036_extraction_revisions_and_graph_projection.py"
    )
    source = path.read_text(encoding="utf-8")
    upgrade = source[source.index("def upgrade()") : source.index("def downgrade()")]
    downgrade = source[source.index("def downgrade()") :]

    create_order = [
        'op.create_table(\n        "extraction_revisions"',
        'op.create_table(\n        "extraction_revision_idempotency"',
        'op.create_table(\n        "graph_projection_states"',
    ]
    assert [upgrade.index(statement) for statement in create_order] == sorted(
        upgrade.index(statement) for statement in create_order
    )
    assert "ck_extraction_revisions_payload_digest" in upgrade
    assert "base_revision_id" in upgrade
    assert "current_extraction_revision_id" in upgrade
    assert "source-posting" in upgrade
    assert "review_status <> 'rejected'" in upgrade
    assert "skip_invalid_or_incomplete" in upgrade
    assert (
        "ON CONFLICT (workspace_id, resource_type, resource_id, revision_no)" in upgrade
    )
    assert "desired_revision_no" in upgrade
    assert "':baseline'" not in upgrade
    assert "':payload'" not in upgrade
    assert 'op.drop_table("graph_projection_states")' in downgrade
    assert 'op.drop_table("extraction_revision_idempotency")' in downgrade
    assert 'op.drop_table("extraction_revisions")' in downgrade


def test_postgres_migrations_generate_offline_sql_through_extraction_head() -> None:
    completed = subprocess.run(
        [
            sys.executable,
            "-m",
            "alembic",
            "upgrade",
            "20260816_0037",
            "--sql",
        ],
        cwd=ROOT / "backend",
        capture_output=True,
        text=True,
        check=False,
    )

    assert completed.returncode == 0, completed.stderr
    assert "CREATE UNIQUE INDEX uq_cleaned_job_postings_canonical_content_hash" in (
        completed.stdout
    )
    assert "CREATE TABLE extraction_revisions" in completed.stdout
    assert "CREATE TABLE graph_projection_states" in completed.stdout
    assert (
        "ADD COLUMN status VARCHAR(20) DEFAULT 'pending' NOT NULL" in completed.stdout
    )
    assert "SELECT revision_id, payload" not in completed.stdout


def test_graph_projection_retry_migration_is_terminal_and_reversible() -> None:
    path = (
        ROOT
        / "database"
        / "postgres"
        / "migrations"
        / "versions"
        / "20260816_0037_bound_graph_projection_retries.py"
    )
    source = path.read_text(encoding="utf-8")
    upgrade = source[source.index("def upgrade()") : source.index("def downgrade()")]
    downgrade = source[source.index("def downgrade()") :]

    assert "ck_graph_projection_states_status" in upgrade
    assert "status IN ('pending', 'synced', 'failed')" in upgrade
    assert "desired_revision_no = synced_revision_no" in upgrade
    assert "ix_graph_projection_states_status_due" in upgrade
    assert 'op.drop_column("graph_projection_states", "status")' in downgrade

    model_index_names = {index.name for index in GraphProjectionState.__table__.indexes}
    assert "ix_graph_projection_states_due" in model_index_names
    assert "ix_graph_projection_states_status_due" in model_index_names


def test_review_workflow_migration_drops_legacy_constraint_before_backfill() -> None:
    path = (
        ROOT
        / "database"
        / "postgres"
        / "migrations"
        / "versions"
        / "20260816_0038_remove_extraction_review_workflows.py"
    )
    source = path.read_text(encoding="utf-8")
    upgrade = source[source.index("def upgrade()") : source.index("def downgrade()")]

    drop_constraint = upgrade.index(
        "op.drop_constraint(\n"
        '        "ck_resume_parse_runs_skill_review_mode",\n'
        '        "resume_parse_runs",'
    )
    backfill = upgrade.index(
        "op.execute(sa.text(\"UPDATE resume_parse_runs SET skill_review_mode = 'auto'\"))"
    )
    create_constraint = upgrade.index(
        "op.create_check_constraint(\n"
        '        "ck_resume_parse_runs_skill_review_mode",\n'
        '        "resume_parse_runs",'
    )

    assert drop_constraint < backfill < create_constraint

    drop_resolution_constraint = upgrade.index(
        "op.drop_constraint(\n"
        '        "ck_resume_run_skills_resolution_method",\n'
        '        "resume_run_skills",'
    )
    materialization = upgrade.index("DO $$")
    create_resolution_constraint = upgrade.index(
        "op.create_check_constraint(\n"
        '        "ck_resume_run_skills_resolution_method",\n'
        '        "resume_run_skills",'
    )

    assert drop_resolution_constraint < materialization < create_resolution_constraint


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
    assert (
        'sa.Column("request_digest", sa.String(length=64), nullable=False)' in upgrade
    )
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


def test_job_evolution_hardening_backfills_safe_legacy_state() -> None:
    path = (
        ROOT
        / "database"
        / "postgres"
        / "migrations"
        / "versions"
        / "20260823_0057_harden_job_evolution.py"
    )
    source = path.read_text(encoding="utf-8")
    upgrade = source[source.index("def upgrade()") : source.index("def downgrade()")]
    downgrade = source[source.index("def downgrade()") :]

    assert '"base_job_version"' in upgrade
    assert "job.current_version" in upgrade
    assert "legacy_run_missing_readiness" in upgrade
    assert (
        'op.alter_column("job_evolution_runs", "readiness", nullable=False)' in upgrade
    )
    assert downgrade.index('"base_job_version"') > downgrade.index('"analysis_version"')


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
