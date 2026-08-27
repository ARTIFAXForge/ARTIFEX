"""Shared bounds and normalization for database-backed query filters."""

MAX_QUERY_TEXT_CHARS = 200
MAX_QUERY_CODE_CHARS = 64
MAX_AUDIT_RESOURCE_TYPE_CHARS = 50


class QueryInputValidationError(ValueError):
    pass


def normalize_optional_query_text(
    value: str | None,
    *,
    field_name: str,
    max_length: int,
) -> str | None:
    if value is None:
        return None
    if not isinstance(value, str):
        raise QueryInputValidationError(f"{field_name} 必须是字符串")
    normalized = value.strip()
    if not normalized or len(normalized) > max_length:
        raise QueryInputValidationError(
            f"{field_name} 必须为 1-{max_length} 个字符"
        )
    return normalized


__all__ = [
    "MAX_AUDIT_RESOURCE_TYPE_CHARS",
    "MAX_QUERY_CODE_CHARS",
    "MAX_QUERY_TEXT_CHARS",
    "QueryInputValidationError",
    "normalize_optional_query_text",
]
