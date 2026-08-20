from typing import Annotated

from pydantic import BaseModel, ConfigDict, StringConstraints


NonEmptyString = Annotated[str, StringConstraints(strip_whitespace=True, min_length=1)]
RequiredName = Annotated[
    str,
    StringConstraints(strip_whitespace=True, min_length=1, max_length=200),
]


class StrictRequestModel(BaseModel):
    model_config = ConfigDict(extra="forbid")


__all__ = ["NonEmptyString", "RequiredName", "StrictRequestModel"]
