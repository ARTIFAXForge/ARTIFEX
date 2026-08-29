"""简历页面预览与坐标标注。

这条链路的价值全在「位置是真的」上，所以这些用例盯的是三件事：坐标必须归一化到
可直接叠加的形式、匹配不上的片段必须老实地没有框、以及没有版面的格式不能凭空造出
页面来。
"""

from __future__ import annotations

import asyncio
from io import BytesIO

from PIL import Image
import pytest

from artifex.cleaning.conversion import DocumentConversion
from artifex.cleaning.layout import DocumentLayout, LayoutLine, LayoutPage, normalized_line
from artifex.cleaning.page_preview import PREVIEW_MEDIA_TYPE, render_page_previews
from artifex.cleaning.resume import ResumeCleaningService
from artifex.ingestion.resume_service import _cleaning_layout, _cleaning_page_numbers
from artifex.storage.files.resumes import ResumeFileStorage


def _png(width: int, height: int) -> bytes:
    buffer = BytesIO()
    Image.new("RGB", (width, height), "white").save(buffer, format="PNG")
    return buffer.getvalue()


class _StubConverter:
    def __init__(self, markdown: str, layout: DocumentLayout | None) -> None:
        self._markdown = markdown
        self._layout = layout

    async def convert(self, *, content, media_type, filename):
        return DocumentConversion(
            markdown=self._markdown,
            warning="rapidocr_conversion",
            layout=self._layout,
        )


def _layout(*lines: tuple[str, float, float, float, float]) -> DocumentLayout:
    return DocumentLayout(
        source="ocr",
        pages=[
            LayoutPage(
                page_no=1,
                width=595,
                height=842,
                lines=[
                    LayoutLine(text=text, left=left, top=top, width=width, height=height)
                    for text, left, top, width, height in lines
                ],
            )
        ],
    )


def _clean(markdown: str, layout: DocumentLayout | None):
    return asyncio.run(
        ResumeCleaningService(_StubConverter(markdown, layout)).clean(
            content=b"%PDF-stub",
            media_type="application/pdf",
            filename="resume.pdf",
        )
    )


# —— 归一化 ——


def test_normalized_line_maps_absolute_edges_onto_the_page_box() -> None:
    line = normalized_line(
        text="教育背景",
        left=100,
        top=200,
        right=300,
        bottom=240,
        page_width=1000,
        page_height=2000,
    )

    assert line is not None
    assert (line.left, line.top) == (0.1, 0.1)
    assert (line.width, line.height) == pytest.approx((0.2, 0.02))


@pytest.mark.parametrize(
    ("left", "top", "right", "bottom"),
    [
        (10, 10, 10, 20),  # 零宽
        (10, 10, 20, 10),  # 零高
        (30, 10, 20, 20),  # 左右颠倒
        (10, 30, 20, 20),  # 上下颠倒
    ],
)
def test_normalized_line_drops_degenerate_boxes(
    left: float, top: float, right: float, bottom: float
) -> None:
    """画错位置比不画更糟，退化框一律丢弃而不是夹取成一个看起来合理的矩形。"""

    assert (
        normalized_line(
            text="x",
            left=left,
            top=top,
            right=right,
            bottom=bottom,
            page_width=100,
            page_height=100,
        )
        is None
    )


# —— 片段与框的对应 ——


def test_segments_carry_the_box_their_text_was_recognised_in() -> None:
    result = _clean(
        "教育背景\n\n中国科学院 电路与系统",
        _layout(
            ("教育背景", 0.1, 0.2, 0.1, 0.02),
            ("中国科学院 电路与系统", 0.1, 0.25, 0.5, 0.02),
        ),
    )

    boxes = {segment.text: segment.box for segment in result.segments}
    assert boxes["教育背景"] is not None
    assert boxes["教育背景"].page_no == 1
    assert boxes["教育背景"].top == pytest.approx(0.2)
    assert boxes["中国科学院 电路与系统"] is not None
    assert result.layout_source == "ocr"
    assert [page.page_no for page in result.pages] == [1]


def test_a_segment_spanning_several_lines_gets_their_union() -> None:
    result = _clean(
        "第一行内容\n第二行内容",
        _layout(
            ("第一行内容", 0.1, 0.20, 0.30, 0.02),
            ("第二行内容", 0.1, 0.24, 0.50, 0.02),
        ),
    )

    box = result.segments[0].box
    assert box is not None
    assert box.top == pytest.approx(0.20)
    # 覆盖到第二行底部，且取两行里更宽的那个右边界。
    assert box.height == pytest.approx(0.06)
    assert box.width == pytest.approx(0.50)


def test_text_the_converter_never_reported_has_no_box() -> None:
    """匹配不上就留空——不能拿邻近的框凑数。"""

    result = _clean(
        "这段文字不在版面里",
        _layout(("完全不同的一行", 0.1, 0.2, 0.3, 0.02)),
    )

    assert result.segments[0].box is None


def test_a_document_without_layout_keeps_working_without_geometry() -> None:
    result = _clean("纯文本简历内容", None)

    assert result.segments[0].box is None
    assert result.pages == []
    assert result.layout_source is None


# —— 页面预览 ——


def test_image_previews_are_encoded_as_webp_at_the_source_page_size() -> None:
    previews = render_page_previews(
        content=_png(400, 600), media_type="image/png"
    )

    assert len(previews) == 1
    preview = previews[0]
    assert preview.page_no == 1
    assert (preview.width, preview.height) == (400.0, 600.0)
    assert preview.media_type == PREVIEW_MEDIA_TYPE
    assert preview.content[:4] == b"RIFF" and preview.content[8:12] == b"WEBP"


def test_oversized_pages_are_bounded_but_keep_their_aspect_ratio() -> None:
    previews = render_page_previews(
        content=_png(6000, 3000), media_type="image/png", max_edge_pixels=1200
    )

    preview = previews[0]
    assert max(preview.image_width, preview.image_height) <= 1200
    # 页面框仍是源尺寸，叠加层才不会因为缩放而错位。
    assert (preview.width, preview.height) == (6000.0, 3000.0)
    assert preview.image_width / preview.image_height == pytest.approx(2.0, rel=0.01)


def test_formats_without_a_page_box_render_nothing() -> None:
    assert (
        render_page_previews(
            content=b"PK\x03\x04",
            media_type=(
                "application/vnd.openxmlformats-officedocument"
                ".wordprocessingml.document"
            ),
        )
        == []
    )
    assert render_page_previews(content=b"", media_type="application/pdf") == []


# —— 存储与读取 ——


def test_page_images_are_keyed_by_run_so_a_reparse_cannot_resurrect_old_pages() -> None:
    first = ResumeFileStorage.page_image_object_key("resume_1", "rprun_a", 1)
    second = ResumeFileStorage.page_image_object_key("resume_1", "rprun_b", 1)

    assert first != second
    assert first.endswith(".webp")
    with pytest.raises(ValueError):
        ResumeFileStorage.page_image_object_key("resume_1", "rprun_a", 0)
    with pytest.raises(ValueError):
        ResumeFileStorage.page_image_object_key("resume_1", "  ", 1)


def test_runs_cleaned_before_this_feature_read_back_as_no_geometry() -> None:
    """旧 run 的 cleaning_result 没有这些键，必须安静地退化而不是报错。"""

    legacy = {"segments": [{"segment_id": "seg_" + "a" * 16, "text": "x"}]}

    pages, boxes, source = _cleaning_layout(legacy)

    assert (pages, boxes, source) == ([], [], None)
    assert _cleaning_page_numbers(legacy) == []
    assert _cleaning_page_numbers(None) == []


def test_malformed_stored_boxes_are_skipped_rather_than_served() -> None:
    stored = {
        "layout_source": "ocr",
        "pages": [
            {"page_no": 1, "width": 595, "height": 842},
            {"page_no": 0, "width": 1, "height": 1},  # 页码非法
            {"page_no": 2, "width": 0, "height": 842},  # 尺寸非法
        ],
        "segments": [
            {
                "segment_id": "seg_" + "b" * 16,
                "box": {
                    "page_no": 1,
                    "left": 0.1,
                    "top": 0.2,
                    "width": 0.3,
                    "height": 0.04,
                },
            },
            {"segment_id": "seg_" + "c" * 16, "box": {"page_no": 1, "left": 0.1}},
            {"segment_id": "seg_" + "d" * 16, "box": "not-a-box"},
        ],
    }

    pages, boxes, source = _cleaning_layout(stored)

    assert [page["page_no"] for page in pages] == [1]
    assert [box["segment_id"] for box in boxes] == ["seg_" + "b" * 16]
    assert source == "ocr"


# —— 阻塞判定的单一来源 ——


class _Review:
    auto_confirm_threshold = 0.9


class _Skill:
    def __init__(self, confidence, resolution_status, review_status="unreviewed"):
        self.confidence = confidence
        self.resolution_status = resolution_status
        self.review_status = review_status


def test_badge_and_confirm_gate_share_one_blocking_rule() -> None:
    """confirm 的 409 门禁与「待确认 N 项」徽标必须由同一个函数算出来。

    这两处曾各写一份实现，对 review_status 缺失时的判断还相反；一旦分叉，
    界面会说「还有 1 项待确认」而 confirm 却放行（或反过来）。
    """

    from artifex.ingestion.resume_service import ResumeService

    rows = [
        _Skill(0.5, "resolved"),  # 低置信 -> 阻塞
        _Skill(0.99, "unresolved"),  # 未归一 -> 阻塞
        _Skill(0.99, "resolved"),  # 都达标 -> 不阻塞
        _Skill(0.5, "resolved", review_status="confirmed"),  # 已复核 -> 不阻塞
    ]

    assert ResumeService._pending_count_from_rows(rows, _Review()) == 2
    # 没有 review 记录时无从判断阈值，不能凭空拦人。
    assert ResumeService._pending_count_from_rows(rows, None) == 0


def test_a_skill_with_no_review_status_is_treated_as_unreviewed() -> None:
    """读不到复核状态时按未复核处理：宁可多拦一次，也不放低置信技能入库。"""

    from artifex.ingestion.resume_service import ResumeService

    missing = _Skill(0.5, "resolved", review_status=None)

    assert ResumeService._pending_count_from_rows([missing], _Review()) == 1
