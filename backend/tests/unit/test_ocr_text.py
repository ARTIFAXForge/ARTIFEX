from artifex.cleaning import compact_ocr_markdown


def test_compact_ocr_markdown_collapses_empty_lines_and_redundant_spaces() -> None:
    source = """## PERSONAL  RESUME

    姓名：苏 简 浅

    求职岗位：市场营销 / 本科

    - Python   FastAPI

    | 技能 | 熟练度 |
    | --- | --- |
    """

    assert compact_ocr_markdown(source) == (
        "## PERSONAL RESUME\n"
        "\n"
        "姓名：苏简浅\n"
        "\n"
        "求职岗位：市场营销/本科\n"
        "\n"
        "- Python FastAPI\n"
        "\n"
        "| 技能 | 熟练度 |\n"
        "| --- | --- |"
    )


def test_compact_ocr_markdown_preserves_nonempty_markdown_structure() -> None:
    source = "## Skills\n\n1. Python / SQL\n\n<!-- image -->\n\n正文； paragraph"

    assert compact_ocr_markdown(source) == (
        "## Skills\n\n1. Python / SQL\n\n<!-- image -->\n\n正文；paragraph"
    )


def test_compact_ocr_markdown_collapses_repeated_paragraph_breaks() -> None:
    source = "\n\n## Skills\n\n\n\nPython\n\n"

    assert compact_ocr_markdown(source) == "## Skills\n\nPython"
