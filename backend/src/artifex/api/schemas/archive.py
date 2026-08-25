from typing import Literal

from pydantic import BaseModel

from artifex.api.schemas.data_source import ApiMeta


class ArchiveData(BaseModel):
    resource_type: Literal[
        "job", "skill", "occupation_field", "resume", "resume_skill", "match"
    ]
    resource_id: str
    status: Literal["archived"]


class ArchiveResponse(BaseModel):
    success: Literal[True]
    data: ArchiveData
    error: None
    meta: ApiMeta


class UnarchiveData(BaseModel):
    resource_type: Literal[
        "job", "skill", "occupation_field", "resume", "resume_skill", "match"
    ]
    resource_id: str
    status: Literal["published", "active"]


class UnarchiveResponse(BaseModel):
    success: Literal[True]
    data: UnarchiveData
    error: None
    meta: ApiMeta


__all__ = [
    "ArchiveData",
    "ArchiveResponse",
    "UnarchiveData",
    "UnarchiveResponse",
]
