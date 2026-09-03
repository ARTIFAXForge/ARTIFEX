import json
from pathlib import Path
import unicodedata
from unittest.mock import MagicMock

import pytest

from artifex.cleaning import EmptyJobPostingError, JobPostingCleaner, SegmentKind


FIXTURES = Path(__file__).resolve().parents[1] / "fixtures"


def test_cleaner_normalizes_and_deduplicates_fixture() -> None:
    payload = json.loads(
        (FIXTURES / "job_cleaning_input.json").read_text(encoding="utf-8")
    )
    expected = json.loads(
        (FIXTURES / "job_cleaning_result.json").read_text(encoding="utf-8")
    )

    result = JobPostingCleaner().clean(**payload)

    assert result.to_dict() == expected
    assert result.normalized_title == "高级AI工程师"
    assert result.normalized_text == (
        "职位描述:\n- 负责 AI 模型训练与部署。\n任职要求:\nPython 3.12"
    )
    assert result.removed_duplicate_count == 1
    assert result.warnings == ("duplicate_segments_removed",)
    assert result.segments[0].segment_id == "seg_title"
    assert result.segments[0].kind is SegmentKind.TITLE
    assert all(segment.kind is SegmentKind.BODY for segment in result.segments[1:])
    assert len({segment.segment_id for segment in result.segments}) == len(
        result.segments
    )


def test_cleaner_derives_title_from_full_raw_jd() -> None:
    result = JobPostingCleaner().clean(
        raw_text="Python 后端工程师\n负责 API 服务开发。\n要求熟悉 Python。"
    )

    assert result.normalized_title == "Python 后端工程师"
    assert result.normalized_text == "负责 API 服务开发。\n要求熟悉 Python。"


def test_cleaner_produces_stable_hashes_for_equivalent_formatting() -> None:
    cleaner = JobPostingCleaner()

    first = cleaner.clean(
        title="ＡＩ Engineer",
        raw_text="• Build   models\n\nDeploy systems",
    )
    second = cleaner.clean(
        title="AI Engineer",
        raw_text="- Build models\r\nDeploy systems",
    )

    assert first.content_hash == second.content_hash
    assert [segment.segment_id for segment in first.segments] == [
        segment.segment_id for segment in second.segments
    ]


def test_cleaner_normalizes_ordered_and_unordered_list_markers() -> None:
    result = JobPostingCleaner().clean(
        title="Platform Engineer",
        raw_text=(
            "1. Build reliable systems\n"
            "2. Build reliable systems\n"
            "● Improve observability"
        ),
    )

    assert result.normalized_text == (
        "- Build reliable systems\n- Improve observability"
    )
    assert result.removed_duplicate_count == 1


def test_cleaner_splits_inline_job_structure_into_evidence_segments() -> None:
    result = JobPostingCleaner().clean(
        title="游戏投放资深/负责人-内投",
        raw_text=(
            "工作职责: 1.核心渠道广告投放与全盘增长策略 "
            "●策略制定与操盘：全面负责核心渠道的广告投放与用户增长策略。"
            "对整体获客成本、新增用户量级及商业化指标负责。 "
            "●预算与流量规划：制定预算分配矩阵与流量获取节奏。 "
            "2. 深度流量挖掘与广告效果数据分析（核心） "
            "●全链路数据与归因分析：科学评估各渠道及素材的真实流量价值。 "
            "工作要求: 任职要求 "
            "1.核心经验：3-5年以上游戏广告投放或用户增长经验。 "
            "2.流量与数据能力（关键）： "
            "●对数据极度敏感，能独立完成 ROI/LTV 测算与分析。"
        ),
    )

    assert [segment.text for segment in result.segments[1:]] == [
        "工作职责:",
        "- 核心渠道广告投放与全盘增长策略",
        "- 策略制定与操盘:全面负责核心渠道的广告投放与用户增长策略。"
        "对整体获客成本、新增用户量级及商业化指标负责。",
        "- 预算与流量规划:制定预算分配矩阵与流量获取节奏。",
        "- 深度流量挖掘与广告效果数据分析(核心)",
        "- 全链路数据与归因分析:科学评估各渠道及素材的真实流量价值。",
        "工作要求:",
        "任职要求",
        "- 核心经验:3-5年以上游戏广告投放或用户增长经验。",
        "- 流量与数据能力(关键):",
        "- 对数据极度敏感,能独立完成 ROI/LTV 测算与分析。",
    ]
    source_orders = [segment.source_order for segment in result.segments[1:]]
    assert source_orders == sorted(set(source_orders))


def test_cleaner_inline_and_multiline_job_structure_are_equivalent() -> None:
    cleaner = JobPostingCleaner()
    inline = cleaner.clean(
        title="增长负责人",
        raw_text=(
            "工作职责: 1.制定增长策略 ●跟踪投放效果 2.复盘渠道数据 ●优化归因模型"
        ),
    )
    multiline = cleaner.clean(
        title="增长负责人",
        raw_text=(
            "工作职责:\n1.制定增长策略\n●跟踪投放效果\n2.复盘渠道数据\n●优化归因模型"
        ),
    )

    assert inline.normalized_text == multiline.normalized_text
    assert inline.content_hash == multiline.content_hash
    assert [segment.segment_id for segment in inline.segments] == [
        segment.segment_id for segment in multiline.segments
    ]


def test_cleaner_splits_graduation_year_and_bonus_sections() -> None:
    result = JobPostingCleaner().clean(
        title="视频生成 Agent 工程师",
        raw_text=(
            "工作要求: 1.2027届本科及以上学历，熟练掌握 Python "
            "2.熟悉 Agent Loop、Multi-Agent、RAG、MCP 及 Function Calling "
            "3.理解任务规划、上下文与状态管理及工具路由 "
            "加分项1.有视频生成 Agent 或智能剪辑系统开发经验 "
            "2.有 LangGraph、AutoGen、CrewAI 或 OpenAI Agents SDK 实践"
        ),
    )

    assert [segment.text for segment in result.segments[1:]] == [
        "工作要求:",
        "- 2027届本科及以上学历,熟练掌握 Python",
        "- 熟悉 Agent Loop、Multi-Agent、RAG、MCP 及 Function Calling",
        "- 理解任务规划、上下文与状态管理及工具路由",
        "加分项",
        "- 有视频生成 Agent 或智能剪辑系统开发经验",
        "- 有 LangGraph、AutoGen、CrewAI 或 OpenAI Agents SDK 实践",
    ]


def test_cleaner_does_not_split_decimal_or_wildcard_versions() -> None:
    result = JobPostingCleaner().clean(
        title="平台工程师",
        raw_text=(
            "工作要求: 1.熟悉 Python 3.12、Node.js 20.x 和 HTTP/2 2.掌握服务端调试方法"
        ),
    )

    assert [segment.text for segment in result.segments[1:]] == [
        "工作要求:",
        "- 熟悉 Python 3.12、Node.js 20.x 和 HTTP/2",
        "- 掌握服务端调试方法",
    ]


def test_cleaner_bounds_unstructured_long_segments_at_sentence_boundaries() -> None:
    raw_text = "".join(
        f"负责渠道{index}的投放策略、预算分配及效果复盘，持续改善获客成本。"
        for index in range(30)
    )

    result = JobPostingCleaner().clean(title="增长负责人", raw_text=raw_text)
    body_segments = result.segments[1:]

    assert len(body_segments) > 1
    assert all(len(segment.text) <= 500 for segment in body_segments)
    assert "".join(segment.text for segment in body_segments) == unicodedata.normalize(
        "NFKC", raw_text
    )


def test_cleaner_removes_html_and_ignored_content() -> None:
    result = JobPostingCleaner().clean(
        title="Data Engineer",
        raw_text=(
            "<div>Build &amp; maintain pipelines</div>"
            "<script>do not include me</script>"
            "<ul><li>Python</li><li>SQL</li></ul>"
        ),
    )

    assert result.normalized_text == "Build & maintain pipelines\n- Python\n- SQL"
    assert "do not include me" not in result.normalized_text
    assert result.warnings == ("html_markup_removed",)


def test_cleaner_uses_injected_html_to_markdown_converter() -> None:
    converter = MagicMock()
    converter.return_value = "Python\nSQL"

    result = JobPostingCleaner(html_converter=converter).clean(
        title="Data Engineer",
        raw_text="<p>Python</p><p>SQL</p>",
        content_type="text/html; charset=utf-8",
    )

    converter.assert_called_once_with("<p>Python</p><p>SQL</p>")
    assert result.normalized_text == "Python\nSQL"


def test_cleaner_recognises_span_and_br_only_markup() -> None:
    result = JobPostingCleaner().clean(
        title="Java 开发工程师",
        raw_text=(
            "<span>岗位职责：</span><br>"
            "<span>1. 负责订单系统开发</span><br/>"
            "<span>2. 参与架构设计</span><br />"
        ),
    )

    assert "<span>" not in result.normalized_text
    assert "负责订单系统开发" in result.normalized_text
    assert "参与架构设计" in result.normalized_text
    assert result.warnings == ("html_markup_removed",)


def test_cleaner_recognises_table_markup() -> None:
    result = JobPostingCleaner().clean(
        title="数据分析师",
        raw_text="<table><tr><td>岗位要求</td><td>熟悉 SQL</td></tr></table>",
    )

    assert "<td>" not in result.normalized_text
    assert "熟悉 SQL" in result.normalized_text
    assert result.warnings == ("html_markup_removed",)


def test_cleaner_keeps_a_single_literal_br_mention() -> None:
    result = JobPostingCleaner().clean(
        title="Frontend Engineer",
        raw_text="Know when to use <br> versus a paragraph",
    )

    assert result.normalized_text == "Know when to use <br> versus a paragraph"
    assert result.warnings == ()


def test_cleaner_preserves_literal_html_tag_names_without_content_type() -> None:
    result = JobPostingCleaner().clean(
        title="Frontend Engineer",
        raw_text="Required knowledge: <div> and <p> tags",
    )

    assert result.normalized_text == "Required knowledge: <div> and <p> tags"
    assert result.warnings == ()


@pytest.mark.parametrize(
    ("title", "raw_text"),
    [
        (" \u200b ", "Valid body"),
        ("Valid title", "\u200b\n---\n"),
    ],
)
def test_cleaner_rejects_empty_normalized_content(
    title: str,
    raw_text: str,
) -> None:
    with pytest.raises(EmptyJobPostingError):
        JobPostingCleaner().clean(title=title, raw_text=raw_text)
