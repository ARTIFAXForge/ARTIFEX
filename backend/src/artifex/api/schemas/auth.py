from __future__ import annotations

from datetime import datetime
from typing import Annotated, Literal

from pydantic import BaseModel, ConfigDict, EmailStr, Field, StringConstraints

from artifex.api.schemas.data_source import ApiMeta
from artifex.identity.permissions import WorkspaceRole
from artifex.identity.security import PASSWORD_MAX_LENGTH, PASSWORD_MIN_LENGTH


Password = Annotated[
    str,
    StringConstraints(min_length=PASSWORD_MIN_LENGTH, max_length=PASSWORD_MAX_LENGTH),
]
RequiredName = Annotated[
    str,
    StringConstraints(strip_whitespace=True, min_length=1, max_length=200),
]


class StrictRequestModel(BaseModel):
    model_config = ConfigDict(extra="forbid")


class LoginRequest(StrictRequestModel):
    email: EmailStr
    password: str = Field(min_length=1, max_length=PASSWORD_MAX_LENGTH)


class BootstrapCompleteRequest(StrictRequestModel):
    email: EmailStr
    password: Password
    display_name: RequiredName
    organization_name: RequiredName
    workspace_name: RequiredName


class InvitationAcceptRequest(StrictRequestModel):
    token: str = Field(min_length=32, max_length=200)
    password: Password
    display_name: RequiredName


class SessionData(BaseModel):
    user_id: str
    email: EmailStr
    display_name: str
    csrf_token: str
    expires_at: datetime
    requires_bootstrap_completion: bool


class SessionResponse(BaseModel):
    success: Literal[True]
    data: SessionData
    error: None
    meta: ApiMeta


class ProviderData(BaseModel):
    providers: list[str]
    sso_extension_supported: bool


class ProviderResponse(BaseModel):
    success: Literal[True]
    data: ProviderData
    error: None
    meta: ApiMeta


class WorkspaceAccessItem(BaseModel):
    organization_id: str
    organization_name: str
    workspace_id: str
    workspace_name: str
    role: WorkspaceRole


class CurrentUserData(BaseModel):
    user_id: str
    email: EmailStr
    display_name: str
    bootstrap_restricted: bool
    workspaces: list[WorkspaceAccessItem]


class CurrentUserResponse(BaseModel):
    success: Literal[True]
    data: CurrentUserData
    error: None
    meta: ApiMeta


__all__ = [
    "BootstrapCompleteRequest",
    "CurrentUserResponse",
    "InvitationAcceptRequest",
    "LoginRequest",
    "ProviderResponse",
    "SessionResponse",
]
