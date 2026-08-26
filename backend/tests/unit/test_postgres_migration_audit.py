from tools.audit_postgres_migration_state import (
    REQUIRED_HEAD_TABLES,
    classify_migration_state,
)


KNOWN = {"rev_1", "rev_2"}
REQUIRED = {"parent", "child"}


def test_required_head_tables_include_dashboard_support_persistence() -> None:
    assert {
        "evaluation_datasets",
        "evaluation_cases",
        "evaluation_runs",
        "evaluation_failures",
        "learning_path_progress_events",
        "generated_job_quality_evaluations",
    } <= REQUIRED_HEAD_TABLES


def test_migration_audit_accepts_exact_head_and_schema() -> None:
    state = classify_migration_state(
        local_heads=("rev_2",),
        known_revisions=KNOWN,
        database_revisions=("rev_2",),
        present_tables=REQUIRED,
        required_tables=REQUIRED,
    )

    assert state.current is True
    assert state.status == "current"


def test_migration_audit_reports_unknown_database_revision_first() -> None:
    state = classify_migration_state(
        local_heads=("rev_2",),
        known_revisions=KNOWN,
        database_revisions=("rev_3",),
        present_tables={"child"},
        required_tables=REQUIRED,
    )

    assert state.current is False
    assert state.status == "database_has_unknown_revision"
    assert state.unknown_database_revisions == ("rev_3",)
    assert state.missing_required_tables == ("parent",)


def test_migration_audit_distinguishes_known_behind_from_missing_schema() -> None:
    behind = classify_migration_state(
        local_heads=("rev_2",),
        known_revisions=KNOWN,
        database_revisions=("rev_1",),
        present_tables=REQUIRED,
        required_tables=REQUIRED,
    )
    incomplete = classify_migration_state(
        local_heads=("rev_2",),
        known_revisions=KNOWN,
        database_revisions=("rev_2",),
        present_tables={"child"},
        required_tables=REQUIRED,
    )

    assert behind.status == "database_not_at_local_head"
    assert incomplete.status == "local_head_schema_incomplete"
