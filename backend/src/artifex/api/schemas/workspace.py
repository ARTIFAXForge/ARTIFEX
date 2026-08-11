from __future__ import annotations

from datetime import datetime
from typing import Annotated, Literal

from pydantic import BaseModel, ConfigDict, EmailStr, Field, StringConstraints

from artifex.api.schemas.data_source import ApiMeta
from artifex.identity.permissions import (
    ApiKeyRole,
    AssignableWorkspaceRole,
    WorkspaceRole,
)


RequiredName = Annotated[
    str,
    StringConstraints(strip_whitespace=True, min_length=1, max_length=200),
]


class StrictRequestModel(BaseModel):
    model_config = ConfigDict(extra="forbid")


class CreateOrganizationRequest(StrictRequestModel):
    organization_name: RequiredName
    workspace_name: RequiredName


class UpdateWorkspaceRequest(StrictRequestModel):
    name: RequiredName | None = None
    reviewer_can_run_agent: bool | None = None


class TransferWorkspaceRequest(StrictRequestModel):
    target_user_id: str = Field(min_length=1)


class ChangeMemberRoleRequest(StrictRequestModel):
    role: AssignableWorkspaceRole


class InviteMemberRequest(StrictRequestModel):
    email: EmailStr
    role: AssignableWorkspaceRole


class CreateApiKeyRequest(StrictRequestModel):
    name: RequiredName
    role: ApiKeyRole
    expires_at: datetime | None = None


class WorkspaceData(BaseModel):
    workspace_id: str
    organization_id: str
    name: str
    slug: str
    reviewer_can_run_agent: bool
    role: WorkspaceRole | None = None


class OrganizationData(BaseModel):
    organization_id: str
    name: str
    slug: str
    workspaces: list[WorkspaceData]


class OrganizationListResponse(BaseModel):
    success: Literal[True]
    data: list[OrganizationData]
    error: None
    meta: ApiMeta


class OrganizationCreatedData(BaseModel):
    organization: OrganizationData


class OrganizationCreatedResponse(BaseModel):
    success: Literal[True]
    data: OrganizationCreatedData
    error: None
    meta: ApiMeta


class WorkspaceResponse(BaseModel):
    success: Literal[True]
    data: WorkspaceData
    error: None
    meta: ApiMeta


class MemberData(BaseModel):
    user_id: str
    email: EmailStr
    display_name: str
    role: WorkspaceRole
    joined_at: datetime


class MemberListResponse(BaseModel):
    success: Literal[True]
    data: list[MemberData]
    error: None
    meta: ApiMeta


class InvitationData(BaseModel):
    invitation_id: str
    email: EmailStr
    role: AssignableWorkspaceRole
    token: str
    expires_at: datetime


class InvitationResponse(BaseModel):
    success: Literal[True]
    data: InvitationData
    error: None
    meta: ApiMeta


class ApiKeyData(BaseModel):
    api_key_id: str
    name: str
    token_prefix: str
    role: ApiKeyRole
    expires_at: datetime | None
    revoked_at: datetime | None
    last_used_at: datetime | None
    created_at: datetime


class ApiKeyCreatedData(ApiKeyData):
    token: str


class ApiKeyResponse(BaseModel):
    success: Literal[True]
    data: ApiKeyCreatedData
    error: None
    meta: ApiMeta


class ApiKeyListResponse(BaseModel):
    success: Literal[True]
    data: list[ApiKeyData]
    error: None
    meta: ApiMeta


__all__ = [
    "ApiKeyListResponse",
    "ApiKeyResponse",
    "ChangeMemberRoleRequest",
    "CreateApiKeyRequest",
    "CreateOrganizationRequest",
    "InvitationResponse",
    "InviteMemberRequest",
    "MemberListResponse",
    "OrganizationCreatedResponse",
    "OrganizationListResponse",
    "TransferWorkspaceRequest",
    "UpdateWorkspaceRequest",
    "WorkspaceResponse",
]
