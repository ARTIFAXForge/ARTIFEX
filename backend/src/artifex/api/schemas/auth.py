from __future__ import annotations

from datetime import datetime
from typing import Annotated, Literal

from pydantic import BaseModel, EmailStr, Field, StringConstraints

from artifex.api.schemas.common import RequiredName, StrictRequestModel
from artifex.api.schemas.data_source import ApiMeta
from artifex.identity.permissions import WorkspaceRole
from artifex.identity.security import PASSWORD_MAX_LENGTH, PASSWORD_MIN_LENGTH


Password = Annotated[
    str,
    StringConstraints(min_length=PASSWORD_MIN_LENGTH, max_length=PASSWORD_MAX_LENGTH),
]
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


# 邀请码是 `il_` + 32 字节随机串的十六进制/URL-safe 表示，长度固定在这个区间内；
# 放宽到任意长度只会让爆破者能用超长串探测服务端行为。
InviteLinkCode = Annotated[str, StringConstraints(min_length=32, max_length=200)]


class InviteLinkPreviewRequest(StrictRequestModel):
    """用 POST 而不是 GET：邀请码是凭据，放进 URL 会被网关日志和浏览器历史留底。"""

    code: InviteLinkCode


class InviteLinkJoinRequest(StrictRequestModel):
    code: InviteLinkCode
    email: EmailStr
    password: Password
    display_name: RequiredName


class InviteLinkPreviewData(BaseModel):
    workspace_name: str
    role: WorkspaceRole
    expires_at: datetime | None


class InviteLinkPreviewResponse(BaseModel):
    success: Literal[True]
    data: InviteLinkPreviewData
    error: None
    meta: ApiMeta


class SessionData(BaseModel):
    user_id: str
    email: EmailStr | None
    display_name: str
    csrf_token: str
    expires_at: datetime
    requires_bootstrap_completion: bool


class SessionResponse(BaseModel):
    success: Literal[True]
    data: SessionData
    error: None
    meta: ApiMeta


class AuthMethodItem(BaseModel):
    id: str
    type: Literal["local", "sso"]
    display_name: str


class AuthMethodsData(BaseModel):
    methods: list[AuthMethodItem]


class AuthMethodsResponse(BaseModel):
    success: Literal[True]
    data: AuthMethodsData
    error: None
    meta: ApiMeta


class SSOAuthorizationData(BaseModel):
    provider: str
    operation: Literal["login", "bind"]
    authorization_url: str
    expires_at: datetime


class SSOAuthorizationResponse(BaseModel):
    success: Literal[True]
    data: SSOAuthorizationData
    error: None
    meta: ApiMeta


class SSOCallbackData(BaseModel):
    provider: str
    operation: Literal["login", "bind"]
    account_created: bool
    identity_created: bool
    redirect_target: str | None
    session: SessionData | None


class SSOCallbackResponse(BaseModel):
    success: Literal[True]
    data: SSOCallbackData
    error: None
    meta: ApiMeta


class SSOIdentitySummary(BaseModel):
    display_name: str | None
    bound_at: datetime


class SSOIdentityItem(BaseModel):
    provider: str
    display_name: str
    enabled: bool
    bound: bool
    identity: SSOIdentitySummary | None


class SSOIdentitiesData(BaseModel):
    identities: list[SSOIdentityItem]


class SSOIdentitiesResponse(BaseModel):
    success: Literal[True]
    data: SSOIdentitiesData
    error: None
    meta: ApiMeta


class SSOUnbindData(BaseModel):
    provider: str
    removed: bool


class SSOUnbindResponse(BaseModel):
    success: Literal[True]
    data: SSOUnbindData
    error: None
    meta: ApiMeta


class WorkspaceAccessItem(BaseModel):
    organization_id: str
    organization_name: str
    workspace_id: str
    workspace_name: str
    role: WorkspaceRole
    reviewer_can_run_agent: bool


class CurrentUserData(BaseModel):
    auth_kind: Literal["session", "development"]
    user_id: str
    email: EmailStr | None
    display_name: str
    avatar_url: str | None
    bootstrap_restricted: bool
    workspaces: list[WorkspaceAccessItem]


class CurrentUserResponse(BaseModel):
    success: Literal[True]
    data: CurrentUserData
    error: None
    meta: ApiMeta


class UserAvatarData(BaseModel):
    avatar_url: str
    content_type: Literal["image/jpeg", "image/png", "image/webp"]
    size_bytes: int
    updated_at: datetime


class UserAvatarResponse(BaseModel):
    success: Literal[True]
    data: UserAvatarData
    error: None
    meta: ApiMeta


__all__ = [
    "AuthMethodsResponse",
    "BootstrapCompleteRequest",
    "CurrentUserResponse",
    "InvitationAcceptRequest",
    "InviteLinkJoinRequest",
    "InviteLinkPreviewRequest",
    "InviteLinkPreviewResponse",
    "LoginRequest",
    "SSOAuthorizationResponse",
    "SSOCallbackResponse",
    "SSOIdentitiesResponse",
    "SSOUnbindResponse",
    "SessionResponse",
    "UserAvatarResponse",
]
