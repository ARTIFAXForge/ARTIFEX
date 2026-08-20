from __future__ import annotations

from collections import OrderedDict

from dishka.integrations.fastapi import FromDishka
from fastapi import APIRouter, HTTPException, Request, Response, status

from artifex.api.access import (
    AccessControlledRoute,
    require_access,
    require_workspace,
)
from artifex.api.responses import api_success
from artifex.api.schemas.data_source import ErrorResponse
from artifex.api.schemas.workspace import (
    ApiKeyListResponse,
    ApiKeyResponse,
    ChangeMemberRoleRequest,
    CreateApiKeyRequest,
    CreateOrganizationRequest,
    InvitationResponse,
    InviteMemberRequest,
    MemberListResponse,
    OrganizationCreatedResponse,
    OrganizationListResponse,
    TransferWorkspaceRequest,
    UpdateWorkspaceRequest,
    WorkspaceResponse,
)
from artifex.identity.permissions import Permission, WorkspaceRole
from artifex.identity.types import Principal, WorkspaceContext
from artifex.identity.workspaces import (
    MembershipNotFoundError,
    WorkspaceConflictError,
    WorkspaceNotFoundError,
    WorkspaceService,
)


router = APIRouter(tags=["organizations"], route_class=AccessControlledRoute)

_bad_request_response = {
    "model": ErrorResponse,
    "description": "请求参数或资源状态不合法",
}
_not_found_response = {
    "model": ErrorResponse,
    "description": "Workspace、成员或 API Key 不存在",
}
_conflict_response = {
    "model": ErrorResponse,
    "description": "成员关系或 Workspace 状态冲突",
}


@router.get(
    "/organizations",
    operation_id="listOrganizations",
    response_model=OrganizationListResponse,
)
@require_access()
async def list_organizations(
    request: Request,
    service: FromDishka[WorkspaceService],
) -> dict[str, object]:
    principal: Principal = request.state.principal
    rows = await service.list_for_user(principal.user_id or "")
    groups: OrderedDict[str, dict[str, object]] = OrderedDict()
    for row in rows:
        organization = groups.setdefault(
            row.organization.organization_id,
            {
                "organization_id": row.organization.organization_id,
                "name": row.organization.name,
                "slug": row.organization.slug,
                "workspaces": [],
            },
        )
        organization["workspaces"].append(
            {
                "workspace_id": row.workspace.workspace_id,
                "organization_id": row.organization.organization_id,
                "name": row.workspace.name,
                "slug": row.workspace.slug,
                "reviewer_can_run_agent": row.workspace.reviewer_can_run_agent,
                "role": row.role,
            }
        )
    return api_success(list(groups.values()))


@router.post(
    "/organizations",
    operation_id="createOrganization",
    status_code=status.HTTP_201_CREATED,
    response_model=OrganizationCreatedResponse,
    responses={status.HTTP_400_BAD_REQUEST: _bad_request_response},
)
@require_access()
async def create_organization(
    payload: CreateOrganizationRequest,
    request: Request,
    service: FromDishka[WorkspaceService],
) -> dict[str, object]:
    principal: Principal = request.state.principal
    try:
        result = await service.create_organization(
            user_id=principal.user_id or "",
            organization_name=payload.organization_name,
            workspace_name=payload.workspace_name,
        )
    except WorkspaceConflictError as error:
        raise HTTPException(status_code=400, detail=str(error)) from error
    return api_success(
        {
            "organization": {
                "organization_id": result.organization.organization_id,
                "name": result.organization.name,
                "slug": result.organization.slug,
                "workspaces": [
                    {
                        "workspace_id": result.workspace.workspace_id,
                        "organization_id": result.organization.organization_id,
                        "name": result.workspace.name,
                        "slug": result.workspace.slug,
                        "reviewer_can_run_agent": False,
                        "role": "owner",
                    }
                ],
            }
        }
    )


@router.get(
    "/workspaces/{workspace_id}",
    operation_id="getWorkspace",
    response_model=WorkspaceResponse,
    responses={status.HTTP_404_NOT_FOUND: _not_found_response},
)
@require_workspace(Permission.WORKSPACE_READ, path=True)
async def get_workspace(
    workspace_id: str,
    request: Request,
    service: FromDishka[WorkspaceService],
) -> dict[str, object]:
    workspace = await _workspace_or_404(service, workspace_id)
    context: WorkspaceContext = request.state.workspace_context
    return api_success(_workspace_data(workspace, role=context.role.value))


@router.patch(
    "/workspaces/{workspace_id}",
    operation_id="updateWorkspace",
    response_model=WorkspaceResponse,
    responses={
        status.HTTP_400_BAD_REQUEST: _bad_request_response,
        status.HTTP_404_NOT_FOUND: _not_found_response,
    },
)
@require_workspace(
    Permission.WORKSPACE_CONFIGURE,
    path=True,
    allow_api_key=False,
)
async def update_workspace(
    workspace_id: str,
    payload: UpdateWorkspaceRequest,
    service: FromDishka[WorkspaceService],
) -> dict[str, object]:
    try:
        workspace = await service.update_workspace(
            workspace_id,
            name=payload.name,
            reviewer_can_run_agent=payload.reviewer_can_run_agent,
        )
    except WorkspaceNotFoundError as error:
        raise HTTPException(status_code=404, detail="Workspace 不存在") from error
    except WorkspaceConflictError as error:
        raise HTTPException(status_code=400, detail=str(error)) from error
    return api_success(_workspace_data(workspace))


@router.delete(
    "/workspaces/{workspace_id}",
    operation_id="deleteWorkspace",
    status_code=status.HTTP_204_NO_CONTENT,
    response_class=Response,
    response_model=None,
    responses={
        status.HTTP_404_NOT_FOUND: _not_found_response,
        status.HTTP_409_CONFLICT: _conflict_response,
    },
)
@require_workspace(Permission.WORKSPACE_DELETE, path=True, allow_api_key=False)
async def delete_workspace(
    workspace_id: str,
    service: FromDishka[WorkspaceService],
) -> Response:
    try:
        await service.delete_workspace(workspace_id)
    except WorkspaceNotFoundError as error:
        raise HTTPException(status_code=404, detail="Workspace 不存在") from error
    except WorkspaceConflictError as error:
        raise HTTPException(status_code=409, detail=str(error)) from error
    return Response(status_code=status.HTTP_204_NO_CONTENT)


@router.post(
    "/workspaces/{workspace_id}/transfer",
    operation_id="transferWorkspace",
    status_code=status.HTTP_204_NO_CONTENT,
    response_class=Response,
    response_model=None,
    responses={
        status.HTTP_404_NOT_FOUND: _not_found_response,
        status.HTTP_409_CONFLICT: _conflict_response,
    },
)
@require_workspace(Permission.WORKSPACE_TRANSFER, path=True, allow_api_key=False)
async def transfer_workspace(
    workspace_id: str,
    payload: TransferWorkspaceRequest,
    request: Request,
    service: FromDishka[WorkspaceService],
) -> Response:
    principal: Principal = request.state.principal
    try:
        await service.transfer_ownership(
            workspace_id,
            current_owner_user_id=principal.user_id or "",
            target_user_id=payload.target_user_id,
        )
    except MembershipNotFoundError as error:
        raise HTTPException(status_code=404, detail="目标成员不存在") from error
    except WorkspaceConflictError as error:
        raise HTTPException(status_code=409, detail=str(error)) from error
    return Response(status_code=status.HTTP_204_NO_CONTENT)


@router.get(
    "/workspaces/{workspace_id}/members",
    operation_id="listWorkspaceMembers",
    response_model=MemberListResponse,
)
@require_workspace(Permission.MEMBER_MANAGE, path=True, allow_api_key=False)
async def list_workspace_members(
    workspace_id: str,
    service: FromDishka[WorkspaceService],
) -> dict[str, object]:
    rows = await service.list_members(workspace_id)
    return api_success(
        [
            {
                "user_id": row.user.user_id,
                "email": row.user.email,
                "display_name": row.user.display_name,
                "role": row.membership.role,
                "joined_at": row.membership.joined_at,
            }
            for row in rows
        ]
    )


@router.post(
    "/workspaces/{workspace_id}/invitations",
    operation_id="inviteWorkspaceMember",
    status_code=status.HTTP_201_CREATED,
    response_model=InvitationResponse,
    responses={status.HTTP_409_CONFLICT: _conflict_response},
)
@require_workspace(Permission.MEMBER_MANAGE, path=True, allow_api_key=False)
async def invite_workspace_member(
    workspace_id: str,
    payload: InviteMemberRequest,
    request: Request,
    service: FromDishka[WorkspaceService],
) -> dict[str, object]:
    principal: Principal = request.state.principal
    try:
        result = await service.invite_member(
            workspace_id,
            email=str(payload.email),
            role=WorkspaceRole(payload.role.value),
            invited_by_user_id=principal.user_id or "",
        )
    except WorkspaceConflictError as error:
        raise HTTPException(status_code=409, detail=str(error)) from error
    return api_success(
        {
            "invitation_id": result.invitation.invitation_id,
            "email": result.invitation.email_normalized,
            "role": result.invitation.role,
            "token": result.token,
            "expires_at": result.invitation.expires_at,
        }
    )


@router.patch(
    "/workspaces/{workspace_id}/members/{user_id}",
    operation_id="changeWorkspaceMemberRole",
    status_code=status.HTTP_204_NO_CONTENT,
    response_class=Response,
    response_model=None,
    responses={
        status.HTTP_404_NOT_FOUND: _not_found_response,
        status.HTTP_409_CONFLICT: _conflict_response,
    },
)
@require_workspace(Permission.MEMBER_MANAGE, path=True, allow_api_key=False)
async def change_workspace_member_role(
    workspace_id: str,
    user_id: str,
    payload: ChangeMemberRoleRequest,
    service: FromDishka[WorkspaceService],
) -> Response:
    try:
        await service.change_member_role(
            workspace_id,
            user_id,
            WorkspaceRole(payload.role.value),
        )
    except MembershipNotFoundError as error:
        raise HTTPException(status_code=404, detail="成员不存在") from error
    except WorkspaceConflictError as error:
        raise HTTPException(status_code=409, detail=str(error)) from error
    return Response(status_code=status.HTTP_204_NO_CONTENT)


@router.delete(
    "/workspaces/{workspace_id}/members/{user_id}",
    operation_id="removeWorkspaceMember",
    status_code=status.HTTP_204_NO_CONTENT,
    response_class=Response,
    response_model=None,
    responses={
        status.HTTP_404_NOT_FOUND: _not_found_response,
        status.HTTP_409_CONFLICT: _conflict_response,
    },
)
@require_workspace(Permission.MEMBER_MANAGE, path=True, allow_api_key=False)
async def remove_workspace_member(
    workspace_id: str,
    user_id: str,
    service: FromDishka[WorkspaceService],
) -> Response:
    try:
        await service.remove_member(workspace_id, user_id)
    except MembershipNotFoundError as error:
        raise HTTPException(status_code=404, detail="成员不存在") from error
    except WorkspaceConflictError as error:
        raise HTTPException(status_code=409, detail=str(error)) from error
    return Response(status_code=status.HTTP_204_NO_CONTENT)


@router.post(
    "/workspaces/{workspace_id}/api-keys",
    operation_id="createWorkspaceApiKey",
    status_code=status.HTTP_201_CREATED,
    response_model=ApiKeyResponse,
    responses={status.HTTP_400_BAD_REQUEST: _bad_request_response},
)
@require_workspace(Permission.API_KEY_MANAGE, path=True, allow_api_key=False)
async def create_workspace_api_key(
    workspace_id: str,
    payload: CreateApiKeyRequest,
    request: Request,
    service: FromDishka[WorkspaceService],
) -> dict[str, object]:
    principal: Principal = request.state.principal
    try:
        result = await service.create_api_key(
            workspace_id,
            name=payload.name,
            role=WorkspaceRole(payload.role.value),
            created_by_user_id=principal.user_id or "",
            expires_at=payload.expires_at,
        )
    except WorkspaceConflictError as error:
        raise HTTPException(status_code=400, detail=str(error)) from error
    return api_success(_api_key_data(result.api_key, token=result.token))


@router.get(
    "/workspaces/{workspace_id}/api-keys",
    operation_id="listWorkspaceApiKeys",
    response_model=ApiKeyListResponse,
)
@require_workspace(Permission.API_KEY_MANAGE, path=True, allow_api_key=False)
async def list_workspace_api_keys(
    workspace_id: str,
    service: FromDishka[WorkspaceService],
) -> dict[str, object]:
    keys = await service.list_api_keys(workspace_id)
    return api_success([_api_key_data(api_key) for api_key in keys])


@router.delete(
    "/workspaces/{workspace_id}/api-keys/{api_key_id}",
    operation_id="revokeWorkspaceApiKey",
    status_code=status.HTTP_204_NO_CONTENT,
    response_class=Response,
    response_model=None,
    responses={status.HTTP_404_NOT_FOUND: _not_found_response},
)
@require_workspace(Permission.API_KEY_MANAGE, path=True, allow_api_key=False)
async def revoke_workspace_api_key(
    workspace_id: str,
    api_key_id: str,
    service: FromDishka[WorkspaceService],
) -> Response:
    try:
        await service.revoke_api_key(workspace_id, api_key_id)
    except WorkspaceNotFoundError as error:
        raise HTTPException(status_code=404, detail="API Key 不存在") from error
    return Response(status_code=status.HTTP_204_NO_CONTENT)


async def _workspace_or_404(
    service: WorkspaceService,
    workspace_id: str,
) -> object:
    try:
        return await service.get_workspace(workspace_id)
    except WorkspaceNotFoundError as error:
        raise HTTPException(status_code=404, detail="Workspace 不存在") from error


def _workspace_data(workspace: object, *, role: str | None = None) -> dict[str, object]:
    return {
        "workspace_id": workspace.workspace_id,
        "organization_id": workspace.organization_id,
        "name": workspace.name,
        "slug": workspace.slug,
        "reviewer_can_run_agent": workspace.reviewer_can_run_agent,
        "role": role,
    }


def _api_key_data(api_key: object, *, token: str | None = None) -> dict[str, object]:
    result = {
        "api_key_id": api_key.api_key_id,
        "name": api_key.name,
        "token_prefix": api_key.token_prefix,
        "role": api_key.role,
        "expires_at": api_key.expires_at,
        "revoked_at": api_key.revoked_at,
        "last_used_at": api_key.last_used_at,
        "created_at": api_key.created_at,
    }
    if token is not None:
        result["token"] = token
    return result


__all__ = ["router"]
