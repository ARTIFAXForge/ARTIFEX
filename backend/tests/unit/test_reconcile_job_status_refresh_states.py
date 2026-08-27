from __future__ import annotations

from datetime import UTC, datetime

from artifex.storage.postgres.job_status import DISCOVERY_LISTING_MONITORED_REASON
from tools.reconcile_job_status_refresh_states import _build_plan


NOW = datetime(2026, 8, 27, tzinfo=UTC)


def test_historical_discovery_import_is_repaired_to_listing_monitoring() -> None:
    plan = _build_plan(
        raw_posting_id="raw_discovery",
        source_url=None,
        discovery_managed=True,
        state_exists=True,
        current_refreshability="unrefreshable",
        current_status="suspended",
        current_next_refresh_at=None,
        current_normalized_source_url=None,
        current_disabled_reason="SOURCE_URL_MISSING",
        now=NOW,
    )

    assert plan.needs_repair is True
    assert plan.import_origin == "discovery"
    assert plan.enrollment.refreshability == "disabled"
    assert plan.enrollment.disabled_reason == DISCOVERY_LISTING_MONITORED_REASON


def test_historical_manual_import_uses_normal_page_enrollment() -> None:
    plan = _build_plan(
        raw_posting_id="raw_manual",
        source_url="https://jobs.example.com/job/123?token=secret",
        discovery_managed=False,
        state_exists=False,
        current_refreshability=None,
        current_status=None,
        current_next_refresh_at=None,
        current_normalized_source_url=None,
        current_disabled_reason=None,
        now=NOW,
    )

    assert plan.needs_repair is True
    assert plan.import_origin == "manual"
    assert plan.enrollment.refreshability == "eligible"
    assert plan.enrollment.normalized_source_url == (
        "https://jobs.example.com/job/123?token=secret"
    )
    assert plan.enrollment.next_refresh_at == NOW


def test_historical_manual_import_repairs_wrong_discovery_ownership() -> None:
    plan = _build_plan(
        raw_posting_id="raw_manual_without_url",
        source_url=None,
        discovery_managed=False,
        state_exists=True,
        current_refreshability="disabled",
        current_status="suspended",
        current_next_refresh_at=None,
        current_normalized_source_url=None,
        current_disabled_reason=DISCOVERY_LISTING_MONITORED_REASON,
        now=NOW,
    )

    assert plan.needs_repair is True
    assert plan.enrollment.refreshability == "unrefreshable"
    assert plan.enrollment.disabled_reason == "SOURCE_URL_MISSING"


def test_historical_discovery_import_repairs_inconsistent_state_flags() -> None:
    plan = _build_plan(
        raw_posting_id="raw_discovery_inconsistent",
        source_url=None,
        discovery_managed=True,
        state_exists=True,
        current_refreshability="eligible",
        current_status="waiting",
        current_next_refresh_at=NOW,
        current_normalized_source_url=None,
        current_disabled_reason=DISCOVERY_LISTING_MONITORED_REASON,
        now=NOW,
    )

    assert plan.needs_repair is True
