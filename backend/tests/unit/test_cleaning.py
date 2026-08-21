import json
from pathlib import Path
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
