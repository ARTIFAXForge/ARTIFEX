from typing import Annotated

from pydantic import BaseModel, ConfigDict, StringConstraints

from artifex.core.query_limits import (
    MAX_AUDIT_RESOURCE_TYPE_CHARS,
    MAX_QUERY_CODE_CHARS,
    MAX_QUERY_TEXT_CHARS,
)


NonEmptyString = Annotated[str, StringConstraints(strip_whitespace=True, min_length=1)]
RequiredName = Annotated[
    str,
    StringConstraints(strip_whitespace=True, min_length=1, max_length=200),
]
BoundedQueryText = Annotated[
    str,
    StringConstraints(
        strip_whitespace=True,
        min_length=1,
        max_length=MAX_QUERY_TEXT_CHARS,
    ),
]
BoundedQueryCode = Annotated[
    str,
    StringConstraints(
        strip_whitespace=True,
        min_length=1,
        max_length=MAX_QUERY_CODE_CHARS,
    ),
]
AuditResourceTypeFilter = Annotated[
    str,
    StringConstraints(
        strip_whitespace=True,
        min_length=1,
        max_length=MAX_AUDIT_RESOURCE_TYPE_CHARS,
    ),
]


class StrictRequestModel(BaseModel):
    model_config = ConfigDict(extra="forbid")


__all__ = [
    "AuditResourceTypeFilter",
    "BoundedQueryCode",
    "BoundedQueryText",
    "NonEmptyString",
    "RequiredName",
    "StrictRequestModel",
]
