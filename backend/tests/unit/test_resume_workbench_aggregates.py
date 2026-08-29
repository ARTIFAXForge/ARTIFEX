"""前端工作台真正依赖的三个聚合端点（queue / stats/today / talents）的服务层与路由测试。

覆盖状态映射、计数、筛选、分页、真实快照上限与截断标志、权限声明与 Workspace 隔离。
"""

from __future__ import annotations

import asyncio
from datetime import UTC, datetime, timedelta
from decimal import Decimal
import json
from types import SimpleNamespace
from unittest.mock import AsyncMock, MagicMock

import pytest
from fastapi.responses import JSONResponse
from sqlalchemy.ext.asyncio import AsyncSession

from artifex.api.routers.resume_workbench import (
    get_queue,
    get_today_stats,
    list_talents,
    router,
)
from artifex.identity.permissions import Permission, WorkspaceRole
from artifex.identity.types import WorkspaceContext
from artifex.ingestion.resume_service import (
    WORKBENCH_SNAPSHOT_LIMIT,
    InvalidResumeFileError,
    ResumeInvalidStateError,
    ResumeService,
)
from artifex.models.base import WorkspaceScoped
from artifex.models.resume import (
    Resume,
    ResumeParseStage,
    ResumeParseStatus,
    ResumeReview,
    ResumeReviewStatus,
    ResumeRunSkillReviewStatus,
    ResumeWorkflowDisposition,
)
from artifex.storage.files import ResumeFileStorage
from artifex.storage.postgres.resumes import ResumeRepository


# 上海时间 2026-08-28 09:30，用于验证「今日」按请求时区而不是 UTC 切分。
NOW = datetime(2026, 8, 28, 1, 30, tzinfo=UTC)
SHANGHAI = "Asia/Shanghai"


def _extractor() -> SimpleNamespace:
    return SimpleNamespace(
        model_name="test-model",
        runtime_provider="test",
        endpoint_hostname="test.local",
        output_strategy="prompted_json",
        runtime_version="test-runtime/1.0",
        graph_version="test-graph/1.0",
        prompt_version="1.0.0",
        schema_version="1.0.0",
        extractor_version="llm-resume-extractor/1.0.0",
    )


def _service(
    *,
    snapshot: list[tuple[object, object, object]],
    run_skills: list[object] | None = None,
) -> tuple[ResumeService, MagicMock]:
    session = MagicMock(spec=AsyncSession)
    session.info = {}
    session.execute = AsyncMock(
        return_value=SimpleNamespace(all=lambda: list(snapshot))
    )
    session.scalars = AsyncMock(return_value=list(run_skills or []))
    repository = MagicMock(spec=ResumeRepository)
    repository.flush = AsyncMock()
    service = ResumeService(
        repository,
        session,
        MagicMock(spec=ResumeFileStorage),
        _extractor(),
        1024,
    )
    return service, session


def _resume(
    *,
    resume_id: str,
    file_name: str,
    created_at: datetime = NOW,
) -> Resume:
    return Resume(
        resume_id=resume_id,
        original_file_name=file_name,
        detected_content_type="application/pdf",
        file_size=1024,
        file_sha256="a" * 64,
        object_key=f"resumes/{resume_id}.pdf",
        created_at=created_at,
        deleted_at=None,
        workflow_disposition=ResumeWorkflowDisposition.ACTIVE.value,
    )


def _run(
    *,
    parse_run_id: str,
    resume_id: str,
    status: str,
    stage: str = ResumeParseStage.COMPLETED.value,
    created_at: datetime = NOW,
    latency_ms: int | None = None,
    overall_confidence: Decimal | None = Decimal("0.93"),
    parsed_result: dict | None = None,
    file_name: str = "简历.pdf",
) -> SimpleNamespace:
    return SimpleNamespace(
        parse_run_id=parse_run_id,
        resume_id=resume_id,
        run_no=1,
        status=status,
        stage=stage,
        progress=Decimal("1"),
        completed_stages=[],
        created_at=created_at,
        updated_at=created_at,
        stage_updated_at=created_at + timedelta(minutes=5),
        started_at=created_at,
        finished_at=created_at,
        state_version=1,
        attempt_count=1,
        manual_retry_count=0,
        latency_ms=latency_ms,
        overall_confidence=overall_confidence,
        parsed_result=parsed_result,
        source_file_name=file_name,
        error_code=None,
        error_message=None,
        target_job_id=None,
        normalize_skills=True,
        hallucination_guard=True,
        trigger="upload",
    )


def _review(*, status: str, confirmation_source: str | None = None) -> ResumeReview:
    return ResumeReview(
        review_id="review_1",
        resume_id="resume_1",
        parse_run_id="rprun_1",
        status=status,
        auto_confirm_threshold=Decimal("0.9"),
        profile_overrides={},
        confirmed_target_ids=[],
        revision=2,
        confirmation_source=confirmation_source,
    )


def _run_skill(
    *,
    row_id: str,
    parse_run_id: str,
    name: str,
    index: int = 0,
    confidence: str = "0.95",
    review_status: str = ResumeRunSkillReviewStatus.UNREVIEWED.value,
    name_override: str | None = None,
) -> SimpleNamespace:
    return SimpleNamespace(
        resume_run_skill_id=row_id,
        parse_run_id=parse_run_id,
        source_skill_index=index,
        extracted_name=name,
        name_override=name_override,
        confidence=Decimal(confidence),
        resolution_status="resolved",
        review_status=review_status,
    )


def _workspace() -> WorkspaceContext:
    return WorkspaceContext(
        workspace_id="ws_1",
        organization_id="org_1",
        role=WorkspaceRole.OWNER,
        reviewer_can_run_agent=True,
    )


def _request() -> SimpleNamespace:
    return SimpleNamespace(state=SimpleNamespace(workspace_context=_workspace()))


def _confirmed_snapshot(count: int) -> list[tuple[object, object, object]]:
    return [
        (
            _resume(resume_id=f"resume_{index}", file_name=f"候选人{index}.pdf"),
            _run(
                parse_run_id=f"rprun_{index}",
                resume_id=f"resume_{index}",
                status=ResumeParseStatus.SUCCEEDED.value,
                file_name=f"候选人{index}.pdf",
            ),
            _review(status=ResumeReviewStatus.CONFIRMED.value),
        )
        for index in range(count)
    ]


def _json(response: JSONResponse) -> dict[str, object]:
    return json.loads(response.body)


def test_queue_maps_every_status_bucket_and_pages_inside_one_snapshot() -> None:
    snapshot = [
        (
            _resume(resume_id="resume_wait", file_name="等待.pdf"),
            _run(
                parse_run_id="rprun_wait",
                resume_id="resume_wait",
                status=ResumeParseStatus.PENDING.value,
                stage=ResumeParseStage.QUEUED.value,
                overall_confidence=None,
                file_name="等待.pdf",
            ),
            _review(status=ResumeReviewStatus.PENDING.value),
        ),
        (
            _resume(resume_id="resume_review", file_name="待校对.pdf"),
            _run(
                parse_run_id="rprun_review",
                resume_id="resume_review",
                status=ResumeParseStatus.SUCCEEDED.value,
                file_name="待校对.pdf",
            ),
            _review(status=ResumeReviewStatus.PENDING.value),
        ),
        (
            _resume(resume_id="resume_done", file_name="已确认.pdf"),
            _run(
                parse_run_id="rprun_done",
                resume_id="resume_done",
                status=ResumeParseStatus.SUCCEEDED.value,
                file_name="已确认.pdf",
            ),
            _review(status=ResumeReviewStatus.CONFIRMED.value),
        ),
        (
            _resume(resume_id="resume_failed", file_name="失败.pdf"),
            _run(
                parse_run_id="rprun_failed",
                resume_id="resume_failed",
                status=ResumeParseStatus.FAILED.value,
                stage=ResumeParseStage.FAILED.value,
                overall_confidence=None,
                file_name="失败.pdf",
            ),
            None,
        ),
    ]
    service, session = _service(
        snapshot=snapshot,
        run_skills=[
            _run_skill(
                row_id="rs_1",
                parse_run_id="rprun_review",
                name="Python",
                confidence="0.4",
            ),
            _run_skill(
                row_id="rs_2",
                parse_run_id="rprun_review",
                name="SQL",
                index=1,
                review_status=ResumeRunSkillReviewStatus.REMOVED.value,
            ),
        ],
    )

    data = asyncio.run(service.workbench_queue(page=1, page_size=2))

    assert data["counts"] == {
        "all": 4,
        "parsing": 1,
        "review": 1,
        "confirmed": 1,
        "failed": 1,
    }
    assert [item["id"] for item in data["items"]] == ["resume_wait", "resume_review"]
    assert data["total"] == 4
    assert data["has_next"] is True
    assert data["snapshot_limit"] == WORKBENCH_SNAPSHOT_LIMIT
    assert data["snapshot_truncated"] is False

    review_item = data["items"][1]
    assert review_item["status"] == "review"
    # 被移除的技能不计入技能数；低于阈值的未复核技能计入待确认。
    assert review_item["skill_count"] == 1
    assert review_item["low_confidence_count"] == 1
    assert data["items"][0]["queue_position"] == 1

    failed = asyncio.run(service.workbench_queue(page=2, page_size=2))
    assert failed["items"][1]["error"]["code"] == "RESUME_PARSE_FAILED"
    assert failed["has_next"] is False

    # 技能只批量查一次，不再按简历逐条查询。
    assert session.scalars.await_count == 2


def test_queue_keyword_and_status_filters_narrow_the_page_without_touching_counts() -> (
    None
):
    snapshot = [
        (
            _resume(resume_id="resume_a", file_name="张明.pdf"),
            _run(
                parse_run_id="rprun_a",
                resume_id="resume_a",
                status=ResumeParseStatus.SUCCEEDED.value,
                file_name="张明.pdf",
            ),
            _review(status=ResumeReviewStatus.PENDING.value),
        ),
        (
            _resume(resume_id="resume_b", file_name="李雷.pdf"),
            _run(
                parse_run_id="rprun_b",
                resume_id="resume_b",
                status=ResumeParseStatus.FAILED.value,
                stage=ResumeParseStage.FAILED.value,
                file_name="李雷.pdf",
            ),
            None,
        ),
    ]
    service, _ = _service(snapshot=snapshot)

    by_keyword = asyncio.run(
        service.workbench_queue(page=1, page_size=20, keyword="李雷")
    )
    assert [item["id"] for item in by_keyword["items"]] == ["resume_b"]
    assert by_keyword["total"] == 1
    assert by_keyword["counts"]["all"] == 2

    by_status = asyncio.run(
        service.workbench_queue(page=1, page_size=20, status_filter="review")
    )
    assert [item["id"] for item in by_status["items"]] == ["resume_a"]


def test_queue_snapshot_limit_and_truncation_flag_report_the_real_cap() -> None:
    service, session = _service(
        snapshot=_confirmed_snapshot(WORKBENCH_SNAPSHOT_LIMIT + 1)
    )

    data = asyncio.run(service.workbench_queue(page=1, page_size=20))

    assert data["snapshot_limit"] == WORKBENCH_SNAPSHOT_LIMIT
    assert data["snapshot_truncated"] is True
    assert data["total"] == WORKBENCH_SNAPSHOT_LIMIT
    # 多取的那一行只用于判断截断，不进入计数。
    assert data["counts"]["all"] == WORKBENCH_SNAPSHOT_LIMIT

    statement = session.execute.await_args.args[0]
    assert statement._limit == WORKBENCH_SNAPSHOT_LIMIT + 1


def _stats_service(
    *,
    runs: list[object],
    pending_review: int = 0,
) -> tuple[ResumeService, MagicMock]:
    """Service whose session answers the two today-stats queries separately.

    今日统计现在读的是「当天创建的每个 parse run」，待校对则是一条精确的
    count 查询，因此这里不能再复用 queue 的快照 mock。
    """

    session = MagicMock(spec=AsyncSession)
    session.info = {}
    session.execute = AsyncMock(
        return_value=SimpleNamespace(scalars=lambda: list(runs))
    )
    session.scalar = AsyncMock(return_value=pending_review)
    repository = MagicMock(spec=ResumeRepository)
    repository.flush = AsyncMock()
    service = ResumeService(
        repository,
        session,
        MagicMock(spec=ResumeFileStorage),
        _extractor(),
        1024,
    )
    return service, session


def test_today_stats_counts_every_run_of_the_day_in_the_request_timezone() -> None:
    # UTC 前一天 17:00 = 上海 2026-08-28 01:00，必须计入「今日」。
    yesterday_utc = datetime(2026, 8, 27, 17, 0, tzinfo=UTC)
    runs = [
        _run(
            parse_run_id="rprun_ok",
            resume_id="resume_ok",
            status=ResumeParseStatus.SUCCEEDED.value,
            created_at=yesterday_utc,
            latency_ms=8000,
        ),
        _run(
            parse_run_id="rprun_bad",
            resume_id="resume_bad",
            status=ResumeParseStatus.FAILED.value,
            stage=ResumeParseStage.FAILED.value,
            created_at=NOW,
        ),
    ]
    service, session = _stats_service(runs=runs, pending_review=1)

    with _freeze_now(NOW):
        data = asyncio.run(service.workbench_today_stats(SHANGHAI))

    assert data["parsed_count"] == 2
    assert data["success_rate"] == 0.5
    assert data["avg_seconds"] == 8.0
    # 待校对是一条精确 count，不受今日窗口或快照上限影响。
    assert data["pending_review"] == 1
    assert data["snapshot_limit"] == WORKBENCH_SNAPSHOT_LIMIT
    assert data["snapshot_truncated"] is False

    # 时区窗口在 SQL 之外算好，查询本身是 UTC 区间比较。
    compiled = str(session.execute.await_args.args[0])
    assert "resume_parse_runs.created_at >=" in compiled
    assert "resume_parse_runs.created_at <" in compiled


def test_today_stats_counts_each_retry_of_the_same_resume_separately() -> None:
    """同一份简历当天 retry / reparse 出的每个 run 都是一次真实解析。

    之前统计复用「每份简历只取最新 run」的快照，同一天的重试会互相覆盖：
    解析总量少算、成功率被最后一次结果单方面决定。
    """

    runs = [
        _run(
            parse_run_id="rprun_v1",
            resume_id="resume_same",
            status=ResumeParseStatus.FAILED.value,
            stage=ResumeParseStage.FAILED.value,
            created_at=NOW,
        ),
        _run(
            parse_run_id="rprun_v2",
            resume_id="resume_same",
            status=ResumeParseStatus.SUCCEEDED.value,
            created_at=NOW + timedelta(minutes=10),
            latency_ms=6000,
        ),
        _run(
            parse_run_id="rprun_v3",
            resume_id="resume_same",
            status=ResumeParseStatus.SUCCEEDED.value,
            created_at=NOW + timedelta(minutes=20),
            latency_ms=4000,
        ),
    ]
    service, _ = _stats_service(runs=runs)

    with _freeze_now(NOW):
        data = asyncio.run(service.workbench_today_stats(SHANGHAI))

    assert data["parsed_count"] == 3
    assert data["success_rate"] == pytest.approx(2 / 3)
    assert data["avg_seconds"] == 5.0


def test_today_stats_reports_truncation_against_the_real_cap() -> None:
    runs = [
        _run(
            parse_run_id=f"rprun_{index}",
            resume_id=f"resume_{index}",
            status=ResumeParseStatus.SUCCEEDED.value,
            latency_ms=1000,
        )
        for index in range(WORKBENCH_SNAPSHOT_LIMIT + 1)
    ]
    service, _ = _stats_service(runs=runs)

    with _freeze_now(NOW):
        data = asyncio.run(service.workbench_today_stats(SHANGHAI))

    assert data["snapshot_truncated"] is True
    # 多取的那一行只用于判断截断，不进入统计。
    assert data["parsed_count"] == WORKBENCH_SNAPSHOT_LIMIT


@pytest.mark.parametrize(
    "timezone_name",
    ["Mars/Phobos", "/UTC", "../../etc/passwd", "C:/Windows"],
)
def test_today_stats_rejects_invalid_timezones_as_domain_errors(
    timezone_name: str,
) -> None:
    """路径型时区在 zoneinfo 里抛的是 ValueError，不能逃逸成 500。"""

    service, _ = _stats_service(runs=[])

    with pytest.raises(InvalidResumeFileError):
        asyncio.run(service.workbench_today_stats(timezone_name))

    response = asyncio.run(
        get_today_stats(service=service, timezone=timezone_name)
    )
    assert isinstance(response, JSONResponse)
    assert response.status_code == 400
    assert _json(response)["error"]["code"] == "INVALID_TIMEZONE"


def test_talents_snapshot_uses_import_time_and_one_batched_skill_query() -> None:
    imported_at = datetime(2026, 8, 20, 3, 0, tzinfo=UTC)
    snapshot = [
        (
            _resume(
                resume_id="resume_1",
                file_name="张明_简历.pdf",
                created_at=imported_at,
            ),
            _run(
                parse_run_id="rprun_1",
                resume_id="resume_1",
                status=ResumeParseStatus.SUCCEEDED.value,
                file_name="张明_简历.pdf",
                parsed_result={"candidate_fields": {"name": {"value": "张明"}}},
            ),
            _review(
                status=ResumeReviewStatus.CONFIRMED.value,
                confirmation_source="manual",
            ),
        ),
        (
            _resume(
                resume_id="resume_2",
                file_name="李雷_简历.pdf",
                created_at=imported_at,
            ),
            _run(
                parse_run_id="rprun_2",
                resume_id="resume_2",
                status=ResumeParseStatus.SUCCEEDED.value,
                file_name="李雷_简历.pdf",
                parsed_result=None,
            ),
            _review(
                status=ResumeReviewStatus.CONFIRMED.value,
                confirmation_source="auto",
            ),
        ),
    ]
    run_skills = [
        _run_skill(row_id="rs_1", parse_run_id="rprun_1", name="Python"),
        _run_skill(
            row_id="rs_2",
            parse_run_id="rprun_1",
            name="Pytorch",
            index=1,
            name_override="PyTorch",
        ),
        _run_skill(
            row_id="rs_3",
            parse_run_id="rprun_1",
            name="Excel",
            index=2,
            review_status=ResumeRunSkillReviewStatus.REMOVED.value,
        ),
        _run_skill(row_id="rs_4", parse_run_id="rprun_2", name="Go"),
    ]
    service, session = _service(snapshot=snapshot, run_skills=run_skills)

    result = asyncio.run(service.workbench_talents())

    assert [item.resume_id for item in result.items] == ["resume_1", "resume_2"]
    first = result.items[0]
    assert first.candidate_name == "张明"
    assert first.top_skills == ["Python", "PyTorch"]
    assert first.skill_total == 2
    assert first.manual_confirmed is True
    # 导入时间必须来自简历记录，而不是解析运行的阶段更新时间。
    assert first.imported_at == imported_at
    assert first.imported_at != snapshot[0][1].stage_updated_at
    assert result.items[1].candidate_name == "李雷"
    assert result.items[1].manual_confirmed is False
    assert result.snapshot_limit == WORKBENCH_SNAPSHOT_LIMIT
    assert result.snapshot_truncated is False

    # 两名人才共用一次快照查询与一次技能批量查询。
    assert session.execute.await_count == 1
    assert session.scalars.await_count == 1


def test_talents_snapshot_filters_by_keyword_and_skill_and_flags_truncation() -> None:
    snapshot = [
        (
            _resume(resume_id="resume_1", file_name="张明_简历.pdf"),
            _run(
                parse_run_id="rprun_1",
                resume_id="resume_1",
                status=ResumeParseStatus.SUCCEEDED.value,
                file_name="张明_简历.pdf",
            ),
            _review(status=ResumeReviewStatus.CONFIRMED.value),
        ),
        (
            _resume(resume_id="resume_2", file_name="李雷_简历.pdf"),
            _run(
                parse_run_id="rprun_2",
                resume_id="resume_2",
                status=ResumeParseStatus.SUCCEEDED.value,
                file_name="李雷_简历.pdf",
            ),
            _review(status=ResumeReviewStatus.CONFIRMED.value),
        ),
    ]
    run_skills = [
        _run_skill(row_id="rs_1", parse_run_id="rprun_1", name="Python"),
        _run_skill(row_id="rs_2", parse_run_id="rprun_2", name="Go"),
    ]
    service, _ = _service(snapshot=snapshot, run_skills=run_skills)

    by_keyword = asyncio.run(service.workbench_talents(keyword="李雷"))
    assert [item.resume_id for item in by_keyword.items] == ["resume_2"]

    by_skill = asyncio.run(service.workbench_talents(skill="python"))
    assert [item.resume_id for item in by_skill.items] == ["resume_1"]

    truncated_service, session = _service(
        snapshot=_confirmed_snapshot(WORKBENCH_SNAPSHOT_LIMIT + 1)
    )
    truncated = asyncio.run(truncated_service.workbench_talents())
    assert len(truncated.items) == WORKBENCH_SNAPSHOT_LIMIT
    assert truncated.snapshot_truncated is True
    assert session.execute.await_args.args[0]._limit == WORKBENCH_SNAPSHOT_LIMIT + 1


def test_talent_snapshot_query_stays_workspace_scoped() -> None:
    """快照走 ORM select，Workspace 过滤由 session 级 loader criteria 统一注入。"""

    service, session = _service(snapshot=[])

    asyncio.run(service.workbench_talents())

    statement = session.execute.await_args.args[0]
    entities = [
        description["entity"] for description in statement.column_descriptions
    ]
    assert entities and all(
        isinstance(entity, type) and issubclass(entity, WorkspaceScoped)
        for entity in entities
    )
    compiled = " ".join(str(statement).split())
    assert "resumes.deleted_at IS NULL" in compiled
    assert "resume_reviews.status" in compiled


def test_talents_route_paginates_filters_by_job_and_forwards_snapshot_flags() -> None:
    snapshot_items = [
        SimpleNamespace(
            resume_id=f"resume_{index}",
            candidate_name=f"候选人{index}",
            file_name=f"候选人{index}.pdf",
            top_skills=["Python"],
            skill_total=1,
            confidence=0.9,
            manual_confirmed=False,
            imported_at=NOW,
        )
        for index in range(3)
    ]
    service = SimpleNamespace(
        workbench_talents=AsyncMock(
            return_value=SimpleNamespace(
                items=snapshot_items,
                snapshot_limit=WORKBENCH_SNAPSHOT_LIMIT,
                snapshot_truncated=True,
            )
        ),
        get_confirmed=AsyncMock(),
    )
    matches = {
        "resume_0": SimpleNamespace(
            resume_id="resume_0",
            target_job_title="数据平台工程师",
            target_job_id="job_1",
            overall_score=0.78,
            created_at=NOW,
        ),
        "resume_1": SimpleNamespace(
            resume_id="resume_1",
            target_job_title="前端工程师",
            target_job_id="job_2",
            overall_score=0.61,
            created_at=NOW,
        ),
    }
    matching_service = SimpleNamespace(
        latest_matches_by_resume=AsyncMock(return_value=matches),
        list_matches=AsyncMock(),
    )

    response = asyncio.run(
        list_talents(
            request=_request(),
            service=service,
            matching_service=matching_service,
            page=1,
            page_size=2,
            keyword="候选",
            skill="Python",
            job=None,
        )
    )
    data = response["data"]

    assert [item["id"] for item in data["items"]] == ["resume_0", "resume_1"]
    assert data["total"] == 3
    assert data["has_next"] is True
    assert data["snapshot_limit"] == WORKBENCH_SNAPSHOT_LIMIT
    assert data["snapshot_truncated"] is True
    assert data["items"][0]["last_score"] == 78
    assert data["items"][0]["target_job"] == "数据平台工程师"
    assert data["items"][2 - 1]["imported_at"] == NOW
    assert data["items"][0]["imported_at"] == NOW
    # 关键字/技能过滤下推给服务层的一次快照查询。
    assert service.workbench_talents.await_args.kwargs == {
        "keyword": "候选",
        "skill": "Python",
    }
    # 不再对每个已确认简历单独加载详情。
    service.get_confirmed.assert_not_awaited()
    # 「最近匹配」按快照里的 resume_id 一次取回，不再翻遍工作区匹配记录。
    matching_service.list_matches.assert_not_awaited()
    assert matching_service.latest_matches_by_resume.await_args.args[0].resume_ids == (
        "resume_0",
        "resume_1",
        "resume_2",
    )

    filtered = asyncio.run(
        list_talents(
            request=_request(),
            service=service,
            matching_service=matching_service,
            page=1,
            page_size=20,
            keyword=None,
            skill=None,
            job="前端",
        )
    )
    assert [item["id"] for item in filtered["data"]["items"]] == ["resume_1"]


def test_queue_route_forwards_paging_and_filters_to_the_service() -> None:
    service = SimpleNamespace(workbench_queue=AsyncMock(return_value={"items": []}))

    asyncio.run(
        get_queue(
            service=service,
            page=3,
            page_size=50,
            status_filter="failed",
            keyword="张",
        )
    )

    assert service.workbench_queue.await_args.kwargs == {
        "page": 3,
        "page_size": 50,
        "keyword": "张",
        "status_filter": "failed",
    }


def test_workbench_read_routes_require_data_manage_permission() -> None:
    routes = {route.path: route for route in router.routes}

    assert set(routes) == {
        "/resume-workbench/stats/today",
        "/resume-workbench/queue",
        "/resume-workbench/talents",
        "/resume-workbench/talents/{talent_id}",
    }
    for path in routes:
        assert routes[path]._access_requirement.permissions == {
            Permission.DATA_MANAGE
        }, path


def test_ignore_guard_protects_confirmed_talents_and_running_parses() -> None:
    """忽略不可逆且没有恢复端点，只有失败/取消/待校对的简历允许被忽略。"""

    confirmed_run = _run(
        parse_run_id="rprun_1",
        resume_id="resume_1",
        status=ResumeParseStatus.SUCCEEDED.value,
    )
    service, session = _service(snapshot=[])
    service._repository.get_for_update = AsyncMock(
        return_value=_resume(resume_id="resume_1", file_name="张明.pdf")
    )
    service._repository.get_latest_run = AsyncMock(return_value=confirmed_run)
    session.scalar = AsyncMock(
        return_value=_review(status=ResumeReviewStatus.CONFIRMED.value)
    )

    with pytest.raises(ResumeInvalidStateError) as confirmed_error:
        asyncio.run(
            service.set_disposition(
                "resume_1", ResumeWorkflowDisposition.IGNORED
            )
        )
    assert confirmed_error.value.code == "IGNORE_NOT_ALLOWED"

    session.scalar = AsyncMock(
        return_value=_review(status=ResumeReviewStatus.PENDING.value)
    )
    pending = asyncio.run(
        service.set_disposition("resume_1", ResumeWorkflowDisposition.IGNORED)
    )
    assert pending.status == ResumeWorkflowDisposition.IGNORED.value

    running_run = _run(
        parse_run_id="rprun_2",
        resume_id="resume_1",
        status=ResumeParseStatus.RUNNING.value,
        stage=ResumeParseStage.LLM_EXTRACTION.value,
    )
    service._repository.get_latest_run = AsyncMock(return_value=running_run)
    with pytest.raises(ResumeInvalidStateError):
        asyncio.run(
            service.set_disposition(
                "resume_1", ResumeWorkflowDisposition.IGNORED
            )
        )

    failed_run = _run(
        parse_run_id="rprun_3",
        resume_id="resume_1",
        status=ResumeParseStatus.FAILED.value,
        stage=ResumeParseStage.FAILED.value,
    )
    service._repository.get_latest_run = AsyncMock(return_value=failed_run)
    ignored = asyncio.run(
        service.set_disposition("resume_1", ResumeWorkflowDisposition.IGNORED)
    )
    assert ignored.status == ResumeWorkflowDisposition.IGNORED.value


class _FrozenDatetime(datetime):
    _frozen: datetime

    @classmethod
    def now(cls, tz=None):  # type: ignore[override]
        return cls._frozen.astimezone(tz) if tz is not None else cls._frozen


def _freeze_now(moment: datetime):
    from unittest.mock import patch

    frozen = type("_Frozen", (_FrozenDatetime,), {"_frozen": moment})
    return patch("artifex.ingestion.resume_service.datetime", frozen)
