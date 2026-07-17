import asyncio
from collections.abc import Callable
from dataclasses import dataclass
from io import BytesIO
from zipfile import ZIP_DEFLATED, ZipFile

from openpyxl import Workbook
import pytest
from pptx import Presentation

from artifex.cleaning import (
    DocumentCleaningService,
    JobCleaningResult,
    JobPostingCleaner,
    MarkItDownDocumentConverter,
)


@dataclass(frozen=True, slots=True)
class LocalShowcaseCase:
    name: str
    title: str
    raw_text: str
    content_type: str
    expected_title: str
    expected_fragments: tuple[str, ...]
    forbidden_fragments: tuple[str, ...]
    duplicate_count: int


LOCAL_CASES = (
    LocalShowcaseCase(
        name="招聘网站 HTML / 中文 AI 岗位",
        title="　高级ＡＩ算法工程师​ ",
        content_type="text/html; charset=utf-8",
        raw_text="""
        <article class="job-detail">
          <h1>高级 AI 算法工程师</h1>
          <p>上海&nbsp;·&nbsp;全职　｜　经验 ５ 年以上</p>
          <h2>岗位职责</h2>
          <ol>
            <li>负责大模型训练、评估与生产部署；</li>
            <li>负责大模型训练、评估与生产部署；</li>
            <li>建设 RAG 检索链路，并跟踪线上效果。</li>
          </ol>
          <h2>技能要求</h2>
          <table>
            <tr><th>技能</th><th>要求</th></tr>
            <tr><td>Python</td><td>熟练</td></tr>
            <tr><td>PyTorch</td><td>熟练</td></tr>
          </table>
          <p>---</p>
          <script>window.tracking = "noise";</script>
          <style>.advertisement { display: block; }</style>
        </article>
        """,
        expected_title="高级AI算法工程师",
        expected_fragments=(
            "上海 · 全职 | 经验 5 年以上",
            "负责大模型训练、评估与生产部署;",
            "建设 RAG 检索链路,并跟踪线上效果。",
            "| Python | 熟练 |",
            "| PyTorch | 熟练 |",
        ),
        forbidden_fragments=(
            "window.tracking",
            "advertisement",
            "５",
        ),
        duplicate_count=1,
    ),
    LocalShowcaseCase(
        name="Markdown / 中英双语 SRE 岗位",
        title="ＳＲＥ ／ Platform Engineer",
        content_type="text/markdown",
        raw_text="""
        # Role Overview

        Build   reliable, observable cloud platforms.

        ---

        ## Responsibilities / 岗位职责

        * Own production on-call and incident reviews.
        • Own production on-call and incident reviews.
        - 将 SLO、错误预算与发布流程结合。

        ## Required Skills

        ● Kubernetes / Helm
        ▪ Go　or　Python
        - Prometheus + OpenTelemetry
        """,
        expected_title="SRE / Platform Engineer",
        expected_fragments=(
            "# Role Overview",
            "Build reliable, observable cloud platforms.",
            "- Own production on-call and incident reviews.",
            "- 将 SLO、错误预算与发布流程结合。",
            "- Kubernetes / Helm",
            "- Go or Python",
        ),
        forbidden_fragments=("---", "•", "●", "▪"),
        duplicate_count=1,
    ),
    LocalShowcaseCase(
        name="纯文本 / 制造业数据分析岗位",
        title="　数据分析师（智能制造方向）\u200b",
        content_type="text/plain; charset=utf-8",
        raw_text=(
            "岗位职责：\r\n"
            "１．分析 MES、ERP 与设备日志数据\r\n"
            "２．构建良率预测与异常检测看板\r\n"
            "２．构建良率预测与异常检测看板\r\n"
            "\r\n"
            "任职要求：\r\n"
            "Python\t／\tSQL\r\n"
            "熟悉 pandas   、 NumPy\r\n"
            "计划于 ２０２６ 年完成数据治理一期\u200b\r\n"
        ),
        expected_title="数据分析师(智能制造方向)",
        expected_fragments=(
            "岗位职责:",
            "- 分析 MES、ERP 与设备日志数据",
            "- 构建良率预测与异常检测看板",
            "Python / SQL",
            "熟悉 pandas 、 NumPy",
            "计划于 2026 年完成数据治理一期",
        ),
        forbidden_fragments=("２０２６", "\t", "\u200b"),
        duplicate_count=1,
    ),
)


@pytest.mark.parametrize("case", LOCAL_CASES, ids=lambda case: case.name)
def test_local_cleaning_showcase(case: LocalShowcaseCase) -> None:
    result = JobPostingCleaner().clean(
        title=case.title,
        raw_text=case.raw_text,
        content_type=case.content_type,
    )

    _print_result(
        name=case.name,
        raw_title=case.title,
        raw_text=case.raw_text,
        result=result,
    )

    assert result.normalized_title == case.expected_title
    assert result.removed_duplicate_count == case.duplicate_count
    for fragment in case.expected_fragments:
        assert fragment in result.normalized_text
    for fragment in case.forbidden_fragments:
        assert fragment not in result.normalized_text


@dataclass(frozen=True, slots=True)
class DocumentShowcaseCase:
    name: str
    filename: str
    media_type: str
    source_description: str
    content_factory: Callable[[], bytes]
    expected_fragment: str


DOCUMENT_CASES = (
    DocumentShowcaseCase(
        name="PDF 英文机器人岗位简历",
        filename="robotics-resume.pdf",
        media_type="application/pdf",
        source_description="真实 PDF 字节：Robotics Engineer / Python / ROS 2",
        content_factory=lambda: _make_pdf(
            "Robotics Engineer Python Motion Planning ROS 2"
        ),
        expected_fragment="Robotics Engineer Python Motion Planning ROS 2",
    ),
    DocumentShowcaseCase(
        name="DOCX 中文安全工程师简历",
        filename="security-resume.docx",
        media_type=(
            "application/vnd.openxmlformats-officedocument.wordprocessingml.document"
        ),
        source_description="真实 DOCX 字节：安全工程师、SDL、供应链安全",
        content_factory=lambda: _make_docx(),
        expected_fragment="供应链安全治理",
    ),
    DocumentShowcaseCase(
        name="XLSX 多候选人技能表",
        filename="candidate-skills.xlsx",
        media_type=(
            "application/vnd.openxmlformats-officedocument.spreadsheetml.sheet"
        ),
        source_description="真实 XLSX 字节：姓名、方向、核心技能、经验",
        content_factory=lambda: _make_xlsx(),
        expected_fragment="Spark / Flink",
    ),
    DocumentShowcaseCase(
        name="PPTX 候选人项目介绍",
        filename="project-portfolio.pptx",
        media_type=(
            "application/vnd.openxmlformats-officedocument.presentationml.presentation"
        ),
        source_description="真实 PPTX 字节：平台工程、Kubernetes、OpenTelemetry",
        content_factory=lambda: _make_pptx(),
        expected_fragment="Kubernetes / OpenTelemetry",
    ),
)


@pytest.mark.parametrize("case", DOCUMENT_CASES, ids=lambda case: case.name)
def test_markitdown_document_cleaning_showcase(case: DocumentShowcaseCase) -> None:
    content = case.content_factory()
    service = DocumentCleaningService(
        JobPostingCleaner(),
        MarkItDownDocumentConverter(),
    )

    result = asyncio.run(
        service.clean(
            title=case.name,
            content=content,
            filename=case.filename,
            content_type=case.media_type,
        )
    )

    _print_result(
        name=f"{case.name}（MarkItDown 真实转换）",
        raw_title=case.name,
        raw_text=f"{case.source_description}\n二进制大小：{len(content)} bytes",
        result=result,
    )

    assert case.expected_fragment in result.normalized_text
    assert "markitdown_conversion" in result.warnings


def _make_pdf(text: str) -> bytes:
    escaped = text.replace("\\", "\\\\").replace("(", "\\(").replace(")", "\\)")
    stream = f"BT /F1 12 Tf 72 720 Td ({escaped}) Tj ET".encode()
    objects = (
        b"<< /Type /Catalog /Pages 2 0 R >>",
        b"<< /Type /Pages /Kids [3 0 R] /Count 1 >>",
        (
            b"<< /Type /Page /Parent 2 0 R /MediaBox [0 0 612 792] "
            b"/Resources << /Font << /F1 4 0 R >> >> /Contents 5 0 R >>"
        ),
        b"<< /Type /Font /Subtype /Type1 /BaseFont /Helvetica >>",
        (
            b"<< /Length "
            + str(len(stream)).encode()
            + b" >>\nstream\n"
            + stream
            + b"\nendstream"
        ),
    )
    output = bytearray(b"%PDF-1.4\n")
    offsets = [0]
    for index, obj in enumerate(objects, start=1):
        offsets.append(len(output))
        output.extend(f"{index} 0 obj\n".encode())
        output.extend(obj)
        output.extend(b"\nendobj\n")

    xref_offset = len(output)
    output.extend(f"xref\n0 {len(objects) + 1}\n".encode())
    output.extend(b"0000000000 65535 f \n")
    for offset in offsets[1:]:
        output.extend(f"{offset:010d} 00000 n \n".encode())
    output.extend(
        (
            f"trailer\n<< /Size {len(objects) + 1} /Root 1 0 R >>\n"
            f"startxref\n{xref_offset}\n%%EOF\n"
        ).encode()
    )
    return bytes(output)


def _make_docx() -> bytes:
    buffer = BytesIO()
    with ZipFile(buffer, mode="w", compression=ZIP_DEFLATED) as archive:
        archive.writestr(
            "[Content_Types].xml",
            """<?xml version="1.0" encoding="UTF-8"?>
            <Types xmlns="http://schemas.openxmlformats.org/package/2006/content-types">
              <Default Extension="rels" ContentType="application/vnd.openxmlformats-package.relationships+xml"/>
              <Default Extension="xml" ContentType="application/xml"/>
              <Override PartName="/word/document.xml" ContentType="application/vnd.openxmlformats-officedocument.wordprocessingml.document.main+xml"/>
            </Types>""",
        )
        archive.writestr(
            "_rels/.rels",
            """<?xml version="1.0" encoding="UTF-8"?>
            <Relationships xmlns="http://schemas.openxmlformats.org/package/2006/relationships">
              <Relationship Id="rId1" Type="http://schemas.openxmlformats.org/officeDocument/2006/relationships/officeDocument" Target="word/document.xml"/>
            </Relationships>""",
        )
        archive.writestr(
            "word/document.xml",
            """<?xml version="1.0" encoding="UTF-8" standalone="yes"?>
            <w:document xmlns:w="http://schemas.openxmlformats.org/wordprocessingml/2006/main">
              <w:body>
                <w:p><w:r><w:t>安全工程师</w:t></w:r></w:p>
                <w:p><w:r><w:t>建设 SDL 流程</w:t></w:r></w:p>
                <w:p><w:r><w:t>开展供应链安全治理</w:t></w:r></w:p>
              </w:body>
            </w:document>""",
        )
    return buffer.getvalue()


def _make_xlsx() -> bytes:
    workbook = Workbook()
    sheet = workbook.active
    sheet.title = "候选人技能"
    sheet.append(("姓名", "方向", "核心技能", "经验"))
    sheet.append(("张三", "数据工程", "Spark / Flink", "5 年"))
    sheet.append(("李四", "机器学习", "PyTorch / RAG", "3 年"))
    buffer = BytesIO()
    workbook.save(buffer)
    workbook.close()
    return buffer.getvalue()


def _make_pptx() -> bytes:
    presentation = Presentation()
    slide = presentation.slides.add_slide(presentation.slide_layouts[1])
    slide.shapes.title.text = "平台工程项目"
    slide.placeholders[1].text = "Kubernetes / OpenTelemetry\nSLO 与错误预算"
    buffer = BytesIO()
    presentation.save(buffer)
    return buffer.getvalue()


def _print_result(
    *,
    name: str,
    raw_title: str,
    raw_text: str,
    result: JobCleaningResult,
) -> None:
    print(f"\n\n{'=' * 24} {name} {'=' * 24}")
    print("\n[原始标题]")
    print(repr(raw_title))
    print("\n[原始内容]")
    print(raw_text.strip())
    print("\n[清洗后标题]")
    print(result.normalized_title)
    print("\n[清洗后正文]")
    print(result.normalized_text)
    print("\n[证据片段]")
    for segment in result.segments:
        print(
            f"- {segment.segment_id} | {segment.kind} | "
            f"source_order={segment.source_order} | {segment.text}"
        )
    print("\n[统计]")
    print(f"- 去重片段数: {result.removed_duplicate_count}")
    print(f"- 警告: {', '.join(result.warnings) or '无'}")
    print(f"- 内容哈希: {result.content_hash}")
