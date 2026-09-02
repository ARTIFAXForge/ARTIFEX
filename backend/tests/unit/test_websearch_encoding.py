from artifex.websearch.encoding import decode_http_body, resolve_http_charset


def test_header_charset_wins_and_gbk_is_widened_to_gb18030() -> None:
    body = "高级 Java 开发工程师".encode("gbk")

    assert resolve_http_charset(body, "text/html; charset=GBK") == "gb18030"
    assert decode_http_body(body, "text/html; charset=gbk") == "高级 Java 开发工程师"


def test_meta_charset_is_used_when_the_header_has_none() -> None:
    body = (
        '<html><head><meta http-equiv="Content-Type" '
        'content="text/html; charset=gb2312"></head>'
        "<body>岗位职责：负责数据平台建设</body></html>"
    ).encode("gb18030")

    decoded = decode_http_body(body, "text/html")

    assert "岗位职责：负责数据平台建设" in decoded
    assert "�" not in decoded


def test_defaults_to_utf8_and_falls_back_on_unknown_charsets() -> None:
    body = "数据分析师".encode("utf-8")

    assert decode_http_body(body, None) == "数据分析师"
    assert decode_http_body(body, "application/json") == "数据分析师"
    # 未知字符集不能抛错，退回 UTF-8
    assert decode_http_body(body, "text/html; charset=x-no-such-charset") == "数据分析师"


def test_undecodable_bytes_are_replaced_instead_of_raising() -> None:
    body = b"\xff\xfe broken"

    decoded = decode_http_body(body, "text/plain; charset=utf-8")

    assert "broken" in decoded
    assert "�" in decoded
