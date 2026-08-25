from pydantic import Field

from artifex.api.schemas.common import StrictRequestModel


class UnifiedRetrievalRequest(StrictRequestModel):
    workspace_id: str = Field(min_length=1)
    query: str = Field(min_length=1, max_length=4000)
    top_k: int = Field(default=10, ge=1, le=100)
    version_id: str | None = None


__all__ = ["UnifiedRetrievalRequest"]
