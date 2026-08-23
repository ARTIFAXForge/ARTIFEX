from datetime import datetime

from pydantic import BaseModel, ConfigDict


class GraphEvidenceData(BaseModel):
    model_config = ConfigDict(extra="forbid")

    evidence_id: str
    text: str
    excerpt: str
    source_name: str | None = None
    source_id: str | None = None
    source_url: str | None = None
    published_at: datetime | None = None
    collected_at: datetime | None = None
    created_at: datetime | None = None
