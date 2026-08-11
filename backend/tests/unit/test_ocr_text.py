from artifex.cleaning import compact_ocr_markdown


def test_compact_ocr_markdown_removes_empty_lines_and_redundant_spaces() -> None:
    source = """## PERSONAL  RESUME

    姓名：苏 简 浅

    求职岗位：市场营销 / 本科

    - Python   FastAPI

    | 技能 | 熟练度 |
    | --- | --- |
    """

    assert compact_ocr_markdown(source) == (
        "## PERSONAL RESUME\n"
        "姓名：苏简浅\n"
        "求职岗位：市场营销/本科\n"
        "- Python FastAPI\n"
        "| 技能 | 熟练度 |\n"
        "| --- | --- |"
    )


def test_compact_ocr_markdown_preserves_nonempty_markdown_structure() -> None:
    source = "## Skills\n\n1. Python / SQL\n\n<!-- image -->\n\n正文； paragraph"

    assert compact_ocr_markdown(source) == (
        "## Skills\n1. Python / SQL\n<!-- image -->\n正文；paragraph"
    )
