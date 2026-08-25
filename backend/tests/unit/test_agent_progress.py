from __future__ import annotations

import pytest
from pydantic import ValidationError

from artifex.agent.contracts import (
    AgentInputQuestion,
    AgentPendingAction,
    ObservationStatus,
    ProposedToolCall,
    RiskLevel,
    ToolObservation,
)
from artifex.agent.progress import AgentProgressNarrator, AgentProgressPayload


def test_progress_payload_is_bounded_and_redacted() -> None:
    payload = AgentProgressPayload.model_validate(
        {
            "phase": "tool",
            "summary": "正在调用工具 analysis.read@1",
            "call_id": "call-1",
            "tool_name": "analysis.read",
            "tool_version": "1",
            "status": "started",
            "input_digest": "a" * 64,
            "risk_level": 1,
        }
    )

    dumped = payload.model_dump(mode="json", exclude_none=True)
    assert dumped["summary"] == "正在调用工具 analysis.read@1"
    assert "arguments" not in dumped
    assert "output" not in dumped


@pytest.mark.parametrize(
    "extra",
    [
        {"arguments": {"resume_text": "secret"}},
        {"output": {"ssn": "secret"}},
        {"error_code": "provider timed out with prompt=secret"},
    ],
)
def test_progress_payload_rejects_raw_or_unbounded_fields(
    extra: dict[str, object],
) -> None:
    with pytest.raises(ValidationError):
        AgentProgressPayload.model_validate(
            {
                "phase": "tool",
                "summary": "工具调用已完成",
                **extra,
            }
        )


@pytest.mark.parametrize(
    ("message", "expected"),
    [
        ("帮我创建一个数据源", "数据源创建需求"),
        ("列出现有的数据源", "需要查找的数据源"),
        ("向校园招聘数据源导入这条岗位 JD", "岗位描述导入需求"),
        ("分析这份简历和后端岗位的匹配程度", "人岗匹配需求"),
        ("生成 AI 工程师的岗位图谱", "岗位知识图谱"),
        ("运行新兴岗位发现分析", "新兴岗位发现需求"),
        ("查找新兴岗位候选", "新兴岗位候选"),
        ("搜索 AI Agent 工程师岗位", "岗位名称、领域和技能"),
        ("查询已发布的 Python 技能及别名", "技能名称、登记别名"),
        ("联网搜索公开招聘趋势", "公开网页资料"),
    ],
)
def test_progress_planning_summarizes_the_actual_task(
    message: str,
    expected: str,
) -> None:
    summary = AgentProgressNarrator().planning(user_message=message)

    assert expected in summary
    assert message not in summary


@pytest.mark.parametrize(
    ("tool_name", "arguments", "expected"),
    [
        (
            "jobs.search",
            {"name_query": "AI Agent 算法工程师"},
            "正在搜索与「AI Agent 算法工程师」相关的已发布岗位",
        ),
        (
            "jobs.search",
            {"skill_names": ["Python", "机器学习", "SQL"]},
            "正在按「Python、机器学习」等 3 项技能筛选已发布岗位",
        ),
        (
            "data_sources.search",
            {"name_query": "校园招聘"},
            "正在查找名称包含「校园招聘」的现有数据源",
        ),
        (
            "data_sources.create",
            {"name": "企业官网"},
            "正在准备创建数据源「企业官网」，并核对审批要求",
        ),
        (
            "resumes.search",
            {"name_query": "张三 13800138000"},
            "正在查找解析完成、可以参与匹配的简历",
        ),
        (
            "matching.create_match",
            {"resume_id": "resume_private", "target_job_id": "job_private"},
            "正在核对目标岗位和已解析简历，准备人岗匹配分析",
        ),
        (
            "graphs.generate_job",
            {"job_id": "job_private"},
            "正在为已发布岗位准备知识图谱生成任务",
        ),
        (
            "job_postings.import",
            {
                "source_id": "src_private",
                "items": [
                    {"raw_jd": "绝密岗位正文，候选人邮箱 private@example.com"},
                    {"raw_jd": "另一条不能出现在进度事件中的完整岗位描述"},
                ],
            },
            "正在核对目标数据源，并准备导入 2 条岗位描述",
        ),
        (
            "emerging_jobs.candidates",
            {"name_query": "AI Agent"},
            "正在查找与「AI Agent」相关的新兴岗位候选",
        ),
        (
            "emerging_jobs.analyze",
            {"novelty_threshold": 0.65},
            "正在按新颖度阈值 0.65 准备新兴岗位发现分析",
        ),
        (
            "web.search",
            {"query": "AI Agent 招聘趋势"},
            "正在搜索与「AI Agent 招聘趋势」相关的公开网页资料",
        ),
    ],
)
def test_progress_tool_calls_describe_domain_work_without_raw_arguments(
    tool_name: str,
    arguments: dict[str, object],
    expected: str,
) -> None:
    call = ProposedToolCall.model_validate(
        {
            "call_id": "call_1",
            "tool_name": tool_name,
            "tool_version": "1",
            "arguments": arguments,
        }
    )

    summary = AgentProgressNarrator().tool_call(call)

    assert summary == expected
    assert "private@example.com" not in summary
    assert "13800138000" not in summary
    assert "src_private" not in summary
    assert "resume_private" not in summary
    AgentProgressPayload.model_validate({"phase": "tool", "summary": summary})


@pytest.mark.parametrize(
    "private_topic",
    [
        "private@example.com",
        "联系private@example.com",
        "+86 13800138000",
        "联系13800138000",
        "api_key=highly-private-value",
        "https://user:password@example.com/private",
        "resume_123456",
        "密码：hunter2",
        "令牌 abc123",
        "sk-abc123456789private",
        "岗位职责：负责 AI 系统研发",
        "岗位描述\n绝密内容",
        "不可见\u200b字符",
        "包含整段岗位描述" * 20,
    ],
)
def test_progress_never_echoes_private_or_unbounded_search_topics(
    private_topic: str,
) -> None:
    call = ProposedToolCall(
        call_id="call_1",
        tool_name="jobs.search",
        tool_version="1",
        arguments={"name_query": private_topic},
    )

    summary = AgentProgressNarrator().tool_call(call)

    assert summary == "正在根据已知条件定位当前工作区的已发布岗位"
    assert private_topic not in summary


@pytest.mark.parametrize(
    ("tool_name", "output", "expected"),
    [
        ("jobs.search", {"items": [{}, {}]}, "已找到 2 个相关的已发布岗位"),
        ("data_sources.search", {"items": [{}], "total": 7}, "已找到 7 个匹配的数据源"),
        ("resumes.search", {"items": [{}], "total": 1}, "已找到 1 份可用于匹配的简历"),
        (
            "emerging_jobs.candidates",
            {"items": [], "total": 0},
            "已找到 0 个符合条件的新兴岗位候选",
        ),
        (
            "web.search",
            {"results": [{}, {}], "result_count": 2},
            "已获得 2 条公开网页搜索结果",
        ),
        ("data_sources.create", {"name": "校园招聘"}, "已创建数据源「校园招聘」"),
        (
            "job_postings.import",
            {"submitted_count": 3, "status": "queued"},
            "已创建 3 条岗位描述的导入任务",
        ),
        (
            "graphs.generate_job",
            {"status": "queued"},
            "岗位知识图谱生成任务已入队",
        ),
        (
            "matching.create_match",
            {"overall_score": 0.86, "resume_text": "绝密简历正文"},
            "已完成人岗匹配分析，综合匹配度为 86%",
        ),
        (
            "emerging_jobs.analyze",
            {"candidate_count": 4},
            "已完成新兴岗位发现分析，识别出 4 个候选",
        ),
    ],
)
def test_progress_tool_results_report_observed_safe_facts(
    tool_name: str,
    output: dict[str, object],
    expected: str,
) -> None:
    observation = ToolObservation.model_validate(
        {
            "call_id": "call_1",
            "tool_name": tool_name,
            "tool_version": "1",
            "status": "succeeded",
            "output": output,
        }
    )

    summary = AgentProgressNarrator().tool_result(observation)

    assert summary == expected
    assert "绝密简历正文" not in summary


def test_progress_chains_discovery_results_into_the_actual_next_step() -> None:
    observation = ToolObservation(
        call_id="call_1",
        tool_name="data_sources.search",
        tool_version="1",
        status=ObservationStatus.SUCCEEDED,
        output={"items": [{"source_id": "src_private"}], "total": 1},
    )

    summary = AgentProgressNarrator().planning(
        user_message="把绝密岗位描述导入校园招聘数据源",
        observations=(observation,),
    )

    assert summary == "已找到 1 个匹配的数据源，正在准备岗位描述导入"
    assert "src_private" not in summary
    assert "绝密岗位描述" not in summary


def test_progress_chains_skill_results_into_skill_specific_follow_up() -> None:
    observation = ToolObservation(
        call_id="call_1",
        tool_name="skills.search",
        tool_version="1",
        status=ObservationStatus.SUCCEEDED,
        output={"items": [{"skill_id": "skill_private"}], "total": 7},
    )

    summary = AgentProgressNarrator().planning(
        user_message="查询已发布的 Python 技能及别名",
        observations=(observation,),
    )

    assert summary == "已找到 7 项匹配技能及登记别名，正在整理技能名称与登记别名"
    assert "skill_private" not in summary


@pytest.mark.parametrize(
    ("total", "expected"),
    [
        (0, "已找到 0 个匹配的数据源，正在判断是否调整查询条件或补充信息"),
        (3, "已找到 3 个匹配的数据源，正在确认是否能够唯一定位任务目标"),
    ],
)
def test_progress_does_not_claim_a_missing_or_ambiguous_target_is_ready(
    total: int,
    expected: str,
) -> None:
    observation = ToolObservation(
        call_id="call_1",
        tool_name="data_sources.search",
        tool_version="1",
        status=ObservationStatus.SUCCEEDED,
        output={"items": [], "total": total},
    )

    summary = AgentProgressNarrator().planning(
        user_message="向现有数据源导入岗位 JD",
        observations=(observation,),
    )

    assert summary == expected


def test_progress_distinguishes_approval_from_completed_import() -> None:
    pending = AgentPendingAction(
        action_id="action_1",
        action_version=1,
        action_digest="a" * 64,
        invocation_id="invocation_1",
        call_id="call_1",
        tool_name="job_postings.import",
        tool_version="1",
        input_digest="b" * 64,
        risk_level=RiskLevel.R2,
        summary={"submitted_count": 2, "raw_jd": "绝密岗位正文"},
    )
    observation = ToolObservation(
        call_id="call_1",
        tool_name="job_postings.import",
        tool_version="1",
        status=ObservationStatus.WAITING_HUMAN,
        error_code="HUMAN_APPROVAL_REQUIRED",
        pending_action=pending,
    )

    summary = AgentProgressNarrator().tool_result(observation)

    assert summary == "导入 2 条岗位描述前需要你的确认"
    assert "绝密岗位正文" not in summary


@pytest.mark.parametrize(
    ("status", "expected"),
    [
        (ObservationStatus.FAILED, "岗位检索未能完成"),
        (ObservationStatus.DENIED, "岗位检索被权限或安全策略拒绝"),
        (ObservationStatus.INVALID, "岗位检索的参数未通过校验"),
        (ObservationStatus.WAITING_AI, "岗位检索已准备好，正在等待授权决策"),
    ],
)
def test_progress_failure_messages_do_not_echo_provider_details(
    status: ObservationStatus,
    expected: str,
) -> None:
    observation = ToolObservation(
        call_id="call_1",
        tool_name="jobs.search",
        tool_version="1",
        status=status,
        error_code="TOOL_UNAVAILABLE",
        message="provider=private endpoint token=secret",
    )

    summary = AgentProgressNarrator().tool_result(observation)

    assert summary == expected
    assert "provider" not in summary
    assert "secret" not in summary


def test_progress_waits_for_named_missing_information_without_echoing_prompts() -> None:
    questions = (
        AgentInputQuestion(question_id="source_type", prompt="请选择数据源类型"),
        AgentInputQuestion(
            question_id="trust_level",
            prompt="可信度是什么？不要泄露 api_key=secret",
        ),
    )
    narrator = AgentProgressNarrator()

    assert narrator.waiting_input(questions, requested=True) == (
        "需要你补充数据源类型、数据源可信度后才能继续"
    )
    assert narrator.waiting_input(questions, requested=False) == (
        "正在等待你补充数据源类型、数据源可信度"
    )


def test_progress_finalization_uses_the_real_result_count() -> None:
    observation = ToolObservation(
        call_id="call_1",
        tool_name="jobs.search",
        tool_version="1",
        status=ObservationStatus.SUCCEEDED,
        output={"items": [{}, {}, {}]},
    )

    summary = AgentProgressNarrator().finalizing(
        user_message="查找 AI 岗位",
        observations=(observation,),
    )

    assert summary == "正在整理 3 个相关岗位的职责与技能信息"


def test_progress_after_user_input_reports_resumption_without_echoing_answers() -> None:
    summary = AgentProgressNarrator().planning(
        user_message="帮我创建一个数据源",
        resumed_input=True,
    )

    assert summary == "正在根据补充信息继续准备数据源创建"


@pytest.mark.parametrize(
    ("tool_name", "arguments", "expected"),
    [
        ("skills.search", {"name_query": "Python"}, "正在查找与「Python」相关的技能名称及已登记别名"),
        ("fields.search", {"name_query": "人工智能"}, "正在查找与「人工智能」相关的已发布职业领域"),
        ("imports.status", {"task_id": "task_private"}, "正在查询岗位导入任务的真实执行状态、进度和失败数量"),
        ("source_discovery.runs", {"source_id": "src_private"}, "正在查询数据源探测与岗位发现任务的真实执行状态"),
        ("matching.search", {"resume_id": "resume_private"}, "正在查询已有的人岗匹配记录与真实匹配得分"),
        ("recommendations.get", {"match_id": "match_private"}, "正在读取已有匹配分析对应的能力提升建议"),
        ("learning_paths.get", {"match_id": "match_private"}, "正在读取学习路径、目标技能及真实完成进度"),
        ("resumes.profile", {"resume_id": "resume_private"}, "正在读取已解析简历的技能、等级和可信度"),
        ("jobs.quality", {"job_id": "job_private"}, "正在读取已发布岗位的五维质量评分与图谱准入状态"),
        ("jobs.status", {"job_id": "job_private"}, "正在核对已发布岗位最近一次有依据的在招状态观察"),
        ("jobs.evolution.get", {"job_id": "job_private"}, "正在读取岗位能力演化分析、样本诊断和候选技能"),
        ("ecosystem.trends", {"name_query": "LangGraph"}, "正在查找与「LangGraph」相关的技术生态趋势主题"),
        ("graphs.get_job", {"job_id": "job_private"}, "正在读取已发布岗位的技能关系、重要程度和证据数量"),
        ("graphs.get_field", {"field_code": "ai"}, "正在读取职业领域内已发布岗位及其核心技能关系"),
        ("evaluations.get", {"run_id": "run_private"}, "正在读取指定评测任务的状态、样本量与实际指标"),
    ],
)
def test_progress_describes_all_extended_tools_without_private_identifiers(
    tool_name: str,
    arguments: dict[str, object],
    expected: str,
) -> None:
    summary = AgentProgressNarrator().tool_call(
        ProposedToolCall(
            call_id="call_1",
            tool_name=tool_name,
            tool_version="1",
            arguments=arguments,
        )
    )

    assert summary == expected
    assert "_private" not in summary
    AgentProgressPayload.model_validate({"phase": "tool", "summary": summary})


@pytest.mark.parametrize(
    ("tool_name", "output", "expected"),
    [
        ("skills.search", {"items": [{}, {}], "total": 2}, "已找到 2 项匹配技能及登记别名"),
        ("imports.status", {"items": [{}], "total": 1}, "已查到 1 个岗位导入任务"),
        ("matching.search", {"items": [], "total": 0}, "已查到 0 条已有的人岗匹配记录"),
        ("jobs.quality", {"found": False, "job_id": "job_private"}, "未找到对应的岗位质量评分查询记录"),
        ("jobs.status", {"found": True, "observed_status": "unknown"}, "已读取岗位最近一次有依据的在招状态观察"),
        ("learning_paths.get", {"found": True, "steps": []}, "已读取学习路径及步骤完成情况"),
    ],
)
def test_progress_uses_observed_extended_tool_results(
    tool_name: str,
    output: dict[str, object],
    expected: str,
) -> None:
    summary = AgentProgressNarrator().tool_result(
        ToolObservation(
            call_id="call_1",
            tool_name=tool_name,
            tool_version="1",
            status=ObservationStatus.SUCCEEDED,
            output=output,
        )
    )

    assert summary == expected
