from __future__ import annotations

from datetime import datetime
from typing import Literal

from pydantic import BaseModel, ConfigDict, EmailStr, Field, model_validator

from artifex.api.schemas.common import RequiredName, StrictRequestModel
from artifex.api.schemas.data_source import ApiMeta
from artifex.identity.permissions import (
    ApiKeyRole,
    AssignableWorkspaceRole,
    InviteLinkRole,
    OrganizationRole,
    WorkspaceRole,
)
from artifex.identity.workspaces import InvitationStatus, InviteLinkStatus

# 一次群发的上限。响应里每个成功条目都带着一把明文令牌，名单越长，泄漏面越大，
# 而管理员真正需要的是「一个班/一个群」这种量级。
INVITE_BATCH_MAX_EMAILS = 50


class CreateOrganizationRequest(StrictRequestModel):
    organization_name: RequiredName
    workspace_name: RequiredName | None = Field(
        default=None,
        deprecated=True,
        description=(
            "兼容旧版客户端的首个 Workspace 名称；新客户端应在组织创建成功后"
            "调用 Workspace 创建接口"
        ),
    )


class UpdateOrganizationRequest(StrictRequestModel):
    name: RequiredName


class DeleteOrganizationRequest(StrictRequestModel):
    confirmation_name: RequiredName


class CreateWorkspaceRequest(StrictRequestModel):
    name: RequiredName


class UpdateWorkspaceRequest(StrictRequestModel):
    model_config = ConfigDict(
        json_schema_extra={
            "anyOf": [
                {
                    "required": ["name"],
                    "properties": {"name": {"type": "string"}},
                },
                {
                    "required": ["reviewer_can_run_agent"],
                    "properties": {
                        "reviewer_can_run_agent": {"type": "boolean"},
                    },
                },
            ],
        }
    )

    name: RequiredName | None = None
    reviewer_can_run_agent: bool | None = None

    @model_validator(mode="after")
    def validate_non_empty_patch(self) -> "UpdateWorkspaceRequest":
        if self.name is None and self.reviewer_can_run_agent is None:
            raise ValueError("至少提供一个非 null 的修改字段")
        return self


class TransferWorkspaceRequest(StrictRequestModel):
    target_user_id: str = Field(min_length=1)


class ChangeMemberRoleRequest(StrictRequestModel):
    role: AssignableWorkspaceRole


class InviteMemberRequest(StrictRequestModel):
    email: EmailStr
    role: AssignableWorkspaceRole


class InviteMembersBatchRequest(StrictRequestModel):
    emails: list[EmailStr] = Field(min_length=1, max_length=INVITE_BATCH_MAX_EMAILS)
    role: AssignableWorkspaceRole


class CreateInviteLinkRequest(StrictRequestModel):
    label: RequiredName
    role: InviteLinkRole
    max_uses: int | None = Field(default=None, ge=1, le=1000)
    expires_at: datetime | None = None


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
    role: OrganizationRole
    can_create_workspace: bool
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


class OrganizationResponse(BaseModel):
    success: Literal[True]
    data: OrganizationData
    error: None
    meta: ApiMeta


class OrganizationWorkspaceListResponse(BaseModel):
    success: Literal[True]
    data: list[WorkspaceData]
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


class InvitationSummaryData(BaseModel):
    """看板行：不含令牌。

    令牌只在签发那一刻回一次；列表接口再回一次，等于把「一次性」变成「随时可取」，
    任何能读成员页的人都能拿走别人的邀请链接。要重新分发就走 resend。
    """

    invitation_id: str
    email: EmailStr
    role: AssignableWorkspaceRole
    status: InvitationStatus
    send_count: int
    invited_by_user_id: str
    expires_at: datetime
    last_sent_at: datetime
    created_at: datetime
    accepted_at: datetime | None
    revoked_at: datetime | None


class InvitationListResponse(BaseModel):
    success: Literal[True]
    data: list[InvitationSummaryData]
    error: None
    meta: ApiMeta


class SkippedInvitationData(BaseModel):
    email: str
    reason: str


class BatchInvitationData(BaseModel):
    issued: list[InvitationData]
    skipped: list[SkippedInvitationData]


class BatchInvitationResponse(BaseModel):
    success: Literal[True]
    data: BatchInvitationData
    error: None
    meta: ApiMeta


class InviteLinkData(BaseModel):
    invite_link_id: str
    label: str
    code_prefix: str
    role: InviteLinkRole
    status: InviteLinkStatus
    max_uses: int | None
    used_count: int
    expires_at: datetime | None
    revoked_at: datetime | None
    last_used_at: datetime | None
    created_by_user_id: str
    created_at: datetime


class InviteLinkCreatedData(InviteLinkData):
    """明文邀请码只在创建与轮换时出现一次，与 API Key 的处理方式一致。"""

    code: str


class InviteLinkResponse(BaseModel):
    success: Literal[True]
    data: InviteLinkCreatedData
    error: None
    meta: ApiMeta


class InviteLinkListResponse(BaseModel):
    success: Literal[True]
    data: list[InviteLinkData]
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
    "CreateWorkspaceRequest",
    "DeleteOrganizationRequest",
    "InvitationResponse",
    "InviteMemberRequest",
    "MemberListResponse",
    "OrganizationCreatedResponse",
    "OrganizationListResponse",
    "OrganizationResponse",
    "OrganizationWorkspaceListResponse",
    "TransferWorkspaceRequest",
    "UpdateWorkspaceRequest",
    "UpdateOrganizationRequest",
    "WorkspaceResponse",
]
