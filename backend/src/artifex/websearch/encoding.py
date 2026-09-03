"""HTTP 响应正文的字符集协商。

国内招聘站大量使用 GBK/GB2312，把正文一律按 UTF-8 解码会让整页中文变成 U+FFFD，
且 ``errors="replace"`` 永不抛错——乱码会被当成正常 JD 走完清洗、抽取、图谱全链路。
这里统一按「响应头 charset → HTML ``<meta charset>`` → UTF-8」协商，并把 GB2312/GBK
提升为超集 GB18030；所有抓取路径（来源发现、岗位详情、既有岗位补充检索）共用同一套规则。
"""

from __future__ import annotations

import re

_HEADER_CHARSET_RE = re.compile(r"charset\s*=\s*[\"']?([\w.:-]+)", re.IGNORECASE)
_META_CHARSET_RE = re.compile(rb"charset\s*=\s*[\"']?([\w.:-]+)", re.IGNORECASE)
_META_SNIFF_BYTES = 8_192
_GB_SUPERSET = "gb18030"


def resolve_http_charset(content: bytes, content_type: str | None) -> str:
    """按响应头、再按正文前 8 KiB 的 ``<meta>`` 声明确定字符集；都没有则 UTF-8。"""
    match = _HEADER_CHARSET_RE.search(content_type or "")
    if match is None:
        meta = _META_CHARSET_RE.search(content[:_META_SNIFF_BYTES])
        encoding = meta.group(1).decode("ascii", errors="ignore") if meta else "utf-8"
    else:
        encoding = match.group(1)
    encoding = encoding.strip().strip("\"'") or "utf-8"
    if encoding.casefold() in {"gb2312", "gbk", "gb_2312", "gb_2312-80", "x-gbk"}:
        return _GB_SUPERSET
    return encoding


def decode_http_body(content: bytes, content_type: str | None) -> str:
    """解码 HTTP 正文；未知/非法字符集回退 UTF-8，无法解码的字节用 U+FFFD 替换。"""
    encoding = resolve_http_charset(content, content_type)
    try:
        return content.decode(encoding, errors="replace")
    except LookupError:
        return content.decode("utf-8", errors="replace")


__all__ = ["decode_http_body", "resolve_http_charset"]
