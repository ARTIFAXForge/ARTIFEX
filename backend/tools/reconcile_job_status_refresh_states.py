"""Reconcile status-refresh enrollment for jobs imported before enrollment existed.

Run from ``backend/``. The default command is read-only; ``--apply`` creates or
repairs refresh-state rows without fabricating job-status observations::

    uv run python tools/reconcile_job_status_refresh_states.py
    uv run python tools/reconcile_job_status_refresh_states.py --apply
    uv run python tools/reconcile_job_status_refresh_states.py \
        --workspace-id ws_default --limit 500

Discovery imports are monitored by listing scans and therefore become
``DISCOVERY_LISTING_MONITORED``. Manual imports keep the normal safe detail-page
enrollment rules. Periodic full discovery runs append the actual active/inactive
observations later; this repair never guesses a historical status.
"""

from __future__ import annotations

import argparse
import asyncio
from collections.abc import Sequence
from dataclasses import dataclass
from datetime import UTC, datetime
import sys

from sqlalchemy import and_, select

from artifex.core.settings import Settings
from artifex.ingestion.job_status import RefreshEnrollment, build_refresh_enrollment
from artifex.models.import_task import (
    ImportItemStatus,
    ImportTask,
    ImportTaskItem,
    ImportTaskOrigin,
)
from artifex.models.job_comprehensive_quality import JobStatusRefreshState
from artifex.models.raw_job_posting import RawJobPosting
from artifex.storage.postgres import (
    AsyncSessionFactory,
    create_postgres_engine,
    create_postgres_session_factory,
)
from artifex.storage.postgres.job_status import (
    DISCOVERY_LISTING_MONITORED_REASON,
    JobStatusRepository,
)
from artifex.storage.postgres.workspace_scope import set_workspace_scope


@dataclass(frozen=True, slots=True)
class EnrollmentRepairPlan:
    raw_posting_id: str
    import_origin: str
    enrollment: RefreshEnrollment
    needs_repair: bool


def parse_args(argv: Sequence[str] | None = None) -> argparse.Namespace:
    parser = argparse.ArgumentParser(
        description="补登记历史岗位的状态刷新方式；默认只预览，不写数据库",
    )
    parser.add_argument(
        "--apply",
        action="store_true",
        help="实际创建或修复 job_status_refresh_states",
    )
    parser.add_argument(
        "--workspace-id",
        help="目标 Workspace；默认使用 ARTIFEX_AUTH_DEV_WORKSPACE_ID",
    )
    parser.add_argument(
        "--limit",
        type=int,
        help="最多检查多少条已成功导入的历史岗位",
    )
    args = parser.parse_args(argv)
    if args.limit is not None and args.limit <= 0:
        parser.error("--limit must be greater than zero")
    return args


def _discovery_enrollment() -> RefreshEnrollment:
    return RefreshEnrollment(
        refreshability="disabled",
        normalized_source_url=None,
        status="suspended",
        next_refresh_at=None,
        disabled_reason=DISCOVERY_LISTING_MONITORED_REASON,
    )


def _build_plan(
    *,
    raw_posting_id: str,
    source_url: str | None,
    discovery_managed: bool,
    state_exists: bool,
    current_refreshability: str | None,
    current_status: str | None,
    current_next_refresh_at: datetime | None,
    current_normalized_source_url: str | None,
    current_disabled_reason: str | None,
    now: datetime,
) -> EnrollmentRepairPlan:
    enrollment = (
        _discovery_enrollment()
        if discovery_managed
        else build_refresh_enrollment(source_url, now=now)
    )
    needs_repair = not state_exists or (
        current_normalized_source_url != enrollment.normalized_source_url
        or (
            discovery_managed
            and (
                current_disabled_reason != DISCOVERY_LISTING_MONITORED_REASON
                or current_refreshability != enrollment.refreshability
                or current_status != enrollment.status
                or current_next_refresh_at != enrollment.next_refresh_at
            )
        )
        or (
            not discovery_managed
            and current_disabled_reason == DISCOVERY_LISTING_MONITORED_REASON
        )
    )
    return EnrollmentRepairPlan(
        raw_posting_id=raw_posting_id,
        import_origin=(
            ImportTaskOrigin.DISCOVERY.value
            if discovery_managed
            else ImportTaskOrigin.MANUAL.value
        ),
        enrollment=enrollment,
        needs_repair=needs_repair,
    )


async def _load_plans(
    session_factory: AsyncSessionFactory,
    *,
    workspace_id: str,
    now: datetime,
    limit: int | None,
) -> list[EnrollmentRepairPlan]:
    successful_import_exists = (
        select(ImportTaskItem.item_id)
        .join(
            ImportTask,
            and_(
                ImportTask.workspace_id == ImportTaskItem.workspace_id,
                ImportTask.task_id == ImportTaskItem.task_id,
            ),
        )
        .where(
            ImportTaskItem.workspace_id == RawJobPosting.workspace_id,
            ImportTaskItem.raw_posting_id == RawJobPosting.raw_posting_id,
            ImportTaskItem.status == ImportItemStatus.SUCCEEDED.value,
        )
        .correlate(RawJobPosting)
        .exists()
    )
    discovery_import_exists = (
        select(ImportTaskItem.item_id)
        .join(
            ImportTask,
            and_(
                ImportTask.workspace_id == ImportTaskItem.workspace_id,
                ImportTask.task_id == ImportTaskItem.task_id,
            ),
        )
        .where(
            ImportTaskItem.workspace_id == RawJobPosting.workspace_id,
            ImportTaskItem.raw_posting_id == RawJobPosting.raw_posting_id,
            ImportTaskItem.status == ImportItemStatus.SUCCEEDED.value,
            ImportTaskItem.candidate_id.is_not(None),
            ImportTask.origin == ImportTaskOrigin.DISCOVERY.value,
        )
        .correlate(RawJobPosting)
        .exists()
    )
    statement = (
        select(
            RawJobPosting.raw_posting_id,
            RawJobPosting.source_url,
            discovery_import_exists.label("discovery_managed"),
            JobStatusRefreshState.raw_posting_id.label("state_raw_posting_id"),
            JobStatusRefreshState.refreshability,
            JobStatusRefreshState.status,
            JobStatusRefreshState.next_refresh_at,
            JobStatusRefreshState.normalized_source_url,
            JobStatusRefreshState.disabled_reason,
        )
        .outerjoin(
            JobStatusRefreshState,
            and_(
                JobStatusRefreshState.workspace_id == RawJobPosting.workspace_id,
                JobStatusRefreshState.raw_posting_id == RawJobPosting.raw_posting_id,
            ),
        )
        .where(successful_import_exists)
        .order_by(RawJobPosting.raw_posting_id)
    )
    if limit is not None:
        statement = statement.limit(limit)
    async with session_factory() as session:
        set_workspace_scope(session, workspace_id)
        rows = (await session.execute(statement)).all()
        await session.rollback()
    return [
        _build_plan(
            raw_posting_id=str(row.raw_posting_id),
            source_url=(str(row.source_url) if row.source_url is not None else None),
            discovery_managed=bool(row.discovery_managed),
            state_exists=row.state_raw_posting_id is not None,
            current_refreshability=(
                str(row.refreshability) if row.refreshability is not None else None
            ),
            current_status=(str(row.status) if row.status is not None else None),
            current_next_refresh_at=row.next_refresh_at,
            current_normalized_source_url=(
                str(row.normalized_source_url)
                if row.normalized_source_url is not None
                else None
            ),
            current_disabled_reason=(
                str(row.disabled_reason) if row.disabled_reason is not None else None
            ),
            now=now,
        )
        for row in rows
    ]


async def _apply_repairs(
    session_factory: AsyncSessionFactory,
    *,
    workspace_id: str,
    plans: Sequence[EnrollmentRepairPlan],
    now: datetime,
) -> int:
    repairs = [plan for plan in plans if plan.needs_repair]
    if not repairs:
        return 0
    async with session_factory() as session:
        set_workspace_scope(session, workspace_id)
        repository = JobStatusRepository(session)
        try:
            for plan in repairs:
                await repository.upsert_refresh_state(
                    workspace_id=workspace_id,
                    raw_posting_id=plan.raw_posting_id,
                    enrollment=plan.enrollment,
                    now=now,
                )
            await session.commit()
        except BaseException:
            await session.rollback()
            raise
    return len(repairs)


def _print_summary(
    plans: Sequence[EnrollmentRepairPlan],
    *,
    workspace_id: str,
    applied: bool,
) -> None:
    repairs = [plan for plan in plans if plan.needs_repair]
    discovery = sum(
        plan.import_origin == ImportTaskOrigin.DISCOVERY.value for plan in repairs
    )
    manual = len(repairs) - discovery
    missing_url = sum(
        plan.enrollment.disabled_reason == "SOURCE_URL_MISSING" for plan in repairs
    )
    print(f"目标 Workspace：{workspace_id}")
    print(f"已检查历史岗位：{len(plans)}")
    print(f"需要补登记：{len(repairs)}")
    print(f"  自动发现列表监控：{discovery}")
    print(f"  人工详情页刷新：{manual}")
    print(f"  其中人工导入但缺少 URL：{missing_url}")
    for plan in repairs[:20]:
        reason = plan.enrollment.disabled_reason or "DETAIL_PAGE_REFRESH"
        print(f"  {plan.raw_posting_id}: {plan.import_origin} -> {reason}")
    if len(repairs) > 20:
        print(f"  另有 {len(repairs) - 20} 条未逐项展示")
    print("补登记已提交。" if applied else "dry-run 完成；数据库未修改。")


async def async_main(argv: Sequence[str] | None = None) -> int:
    args = parse_args(argv)
    settings = Settings()
    workspace_id = args.workspace_id or settings.auth_dev_workspace_id
    engine = create_postgres_engine(settings)
    session_factory = create_postgres_session_factory(
        engine,
        workspace_id=workspace_id,
    )
    now = datetime.now(UTC)
    try:
        plans = await _load_plans(
            session_factory,
            workspace_id=workspace_id,
            now=now,
            limit=args.limit,
        )
        applied = False
        if args.apply:
            await _apply_repairs(
                session_factory,
                workspace_id=workspace_id,
                plans=plans,
                now=now,
            )
            applied = True
        _print_summary(plans, workspace_id=workspace_id, applied=applied)
        return 0
    except Exception as error:
        print(
            f"状态刷新历史补登记失败：{type(error).__name__}: {error}",
            file=sys.stderr,
        )
        return 1
    finally:
        await engine.dispose()


def main() -> int:
    return asyncio.run(async_main())


if __name__ == "__main__":
    raise SystemExit(main())
