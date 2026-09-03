from __future__ import annotations

import asyncio
from datetime import UTC, datetime, timedelta
import json
import logging
import os
from pathlib import Path
import stat
from unittest.mock import AsyncMock, MagicMock, call, patch

from fastapi import HTTPException
from pydantic import ValidationError
import pytest
from sqlalchemy import create_engine, insert, select, update
from sqlalchemy.ext.asyncio import AsyncSession
from sqlalchemy.orm import Session
from starlette.requests import Request
from starlette.websockets import WebSocket

from artifex.core.auth_methods import AuthMethod, AuthMethodPolicy
from artifex.core.settings import Settings
from artifex.api.routers.auth import get_current_user
from artifex.api.routers.workspaces import create_workspace as create_workspace_endpoint
from artifex.identity.access import (
    AccessRequirement,
    RequestAuthorizer,
    WorkspaceSource,
)
from artifex.api.schemas.auth import CurrentUserResponse, LoginRequest
from artifex.api.schemas.workspace import (
    ChangeMemberRoleRequest,
    CreateApiKeyRequest,
    CreateWorkspaceRequest,
    UpdateWorkspaceRequest,
)
from artifex.identity.auth import (
    AuthService,
    InvalidCredentialsError,
    InvitationError,
    LoginRateLimitExceededError,
    LoginRateLimiter,
)
from artifex.identity.bootstrap import (
    BootstrapCredentials,
    BootstrapCredentialsLogHandler,
    OwnerBootstrapService,
)
from artifex.identity.permissions import (
    OrganizationPermission,
    OrganizationRole,
    Permission,
    WorkspaceRole,
    organization_role_has_permission,
    role_has_permission,
)
from artifex.identity.security import (
    InvalidPasswordError,
    PasswordHasher,
    hash_secret,
    normalize_email,
    validate_password,
)
from artifex.identity.types import Principal
from artifex.identity.workspaces import (
    OrganizationConflictError,
    OrganizationIdempotencyConflictError,
    OrganizationNotFoundError,
    OrganizationPermissionDeniedError,
    WorkspaceConflictError,
    WorkspaceIdempotencyConflictError,
    WorkspaceNotFoundError,
    WorkspacePermissionDeniedError,
    WorkspaceRequestValidationError,
    WorkspaceService,
    invitation_status,
    invite_link_status,
)
from artifex.main import create_app
from artifex.models.base import Base, DEFAULT_ORGANIZATION_ID, DEFAULT_WORKSPACE_ID
from artifex.models.data_source import DataSource
from artifex.models.identity import (
    AuthIdentity,
    AuthLoginThrottle,
    AuthSession,
    LocalPasswordCredential,
    Organization,
    OrganizationAuditLog,
    OrganizationCreationIdempotency,
    OrganizationMembership,
    User,
    Workspace,
    WorkspaceCreationIdempotency,
    WorkspaceInvitation,
    WorkspaceInviteLink,
    WorkspaceMembership,
)
from artifex.storage.postgres.audit import AuditLogRepository
from artifex.storage.postgres.identity import (
    IdentityRepository,
    LoginThrottleRepository,
    LocalLoginRecord,
    OrganizationAccessRecord,
    OrganizationWorkspaceRow,
    SessionRecord,
    WorkspaceAccessRecord,
)
from artifex.storage.postgres.workspace_scope import (
    WorkspaceScopeViolation,
    set_workspace_scope,
    set_workspace_scope_bypass,
)


EXPECTED_PERMISSIONS = {
    WorkspaceRole.OWNER: set(Permission),
    WorkspaceRole.ADMIN: set(Permission)
    - {Permission.WORKSPACE_DELETE, Permission.WORKSPACE_TRANSFER},
    WorkspaceRole.DATA_MANAGER: {
        Permission.WORKSPACE_READ,
        Permission.DATA_READ,
        Permission.DATA_MANAGE,
        Permission.CATALOG_READ,
        Permission.CATALOG_EDIT,
        Permission.KNOWLEDGE_REBUILD,
        Permission.ANALYSIS_RUN,
        Permission.AGENT_RUN,
    },
    WorkspaceRole.REVIEWER: {
        Permission.WORKSPACE_READ,
        Permission.DATA_READ,
        Permission.CATALOG_READ,
        Permission.CATALOG_REVIEW,
        Permission.ANALYSIS_RUN,
    },
    WorkspaceRole.ANALYST: {
        Permission.WORKSPACE_READ,
        Permission.DATA_READ,
        Permission.CATALOG_READ,
        Permission.ANALYSIS_RUN,
        Permission.AGENT_RUN,
    },
    WorkspaceRole.VIEWER: {
        Permission.WORKSPACE_READ,
        Permission.DATA_READ,
        Permission.CATALOG_READ,
    },
}


@pytest.mark.parametrize("role", list(WorkspaceRole))
def test_permission_matrix_matches_product_roles(role: WorkspaceRole) -> None:
    actual = {
        permission
        for permission in Permission
        if role_has_permission(role, permission)
    }

    assert actual == EXPECTED_PERMISSIONS[role]


@pytest.mark.parametrize(
    ("role", "allowed"),
    (
        (OrganizationRole.OWNER, True),
        (OrganizationRole.ADMIN, True),
        (OrganizationRole.MEMBER, False),
    ),
)
def test_only_organization_owner_or_admin_can_create_workspaces(
    role: OrganizationRole,
    allowed: bool,
) -> None:
    assert (
        organization_role_has_permission(
            role,
            OrganizationPermission.WORKSPACE_CREATE,
        )
        is allowed
    )


def test_identity_throttle_and_invitation_constraints_are_registered() -> None:
    assert "auth_login_throttles" in Base.metadata.tables
    invitation_table = Base.metadata.tables["workspace_invitations"]
    unique_constraints = {
        constraint.name
        for constraint in invitation_table.constraints
        if constraint.name is not None
    }
    assert "uq_workspace_invitations_workspace_email" in unique_constraints


def test_reviewer_agent_permission_is_workspace_configurable() -> None:
    assert not role_has_permission(WorkspaceRole.REVIEWER, Permission.AGENT_RUN)
    assert role_has_permission(
        WorkspaceRole.REVIEWER,
        Permission.AGENT_RUN,
        reviewer_can_run_agent=True,
    )


@pytest.mark.parametrize(
    "payload",
    (
        {},
        {"name": None},
        {"reviewer_can_run_agent": None},
        {"name": None, "reviewer_can_run_agent": None},
    ),
)
def test_update_workspace_request_requires_non_null_change(
    payload: dict[str, object],
) -> None:
    with pytest.raises(ValidationError, match="至少提供一个"):
        UpdateWorkspaceRequest.model_validate(payload)


@pytest.mark.parametrize(
    "payload",
    ({}, {"name": ""}, {"name": "Research", "organization_id": "org_1"}),
)
def test_create_workspace_request_requires_only_a_non_empty_name(
    payload: dict[str, object],
) -> None:
    with pytest.raises(ValidationError):
        CreateWorkspaceRequest.model_validate(payload)


def test_current_user_workspace_exposes_reviewer_agent_flag() -> None:
    user = User(
        user_id="usr_reviewer",
        email="reviewer@example.com",
        email_normalized="reviewer@example.com",
        display_name="Reviewer",
        status="active",
    )
    organization = Organization(
        organization_id="org_1",
        name="Example Org",
        slug="example-org",
    )
    workspace = Workspace(
        workspace_id="ws_1",
        organization_id=organization.organization_id,
        name="Review Workspace",
        slug="review-workspace",
        reviewer_can_run_agent=True,
    )
    repository = MagicMock(spec=IdentityRepository)
    repository.get_user = AsyncMock(return_value=user)
    repository.get_user_avatar_updated_at = AsyncMock(
        return_value=datetime(2026, 9, 2, 1, 2, 3, tzinfo=UTC)
    )
    workspace_service = MagicMock(spec=WorkspaceService)
    workspace_service.list_for_user = AsyncMock(
        return_value=(
            OrganizationWorkspaceRow(
                organization=organization,
                workspace=workspace,
                role=WorkspaceRole.REVIEWER.value,
            ),
        )
    )
    request = _request(method="GET", cookie="artifex_session=session")
    request.state.principal = Principal(
        auth_kind="session",
        actor_id=user.user_id,
        user_id=user.user_id,
        session_id="ses_1",
    )

    payload = asyncio.run(
        get_current_user(
            request,
            repository,
            workspace_service,
            _settings(),
        )
    )
    response = CurrentUserResponse.model_validate(payload)

    assert response.data.workspaces[0].role is WorkspaceRole.REVIEWER
    assert response.data.workspaces[0].reviewer_can_run_agent is True
    assert response.data.avatar_url == "/api/v1/auth/me/avatar?v=1788310923000000"


def test_passwords_use_argon2id_and_email_is_normalized() -> None:
    hasher = PasswordHasher()
    password = "a-secure-password"

    encoded = hasher.hash(password)

    assert encoded.startswith("$argon2id$")
    assert password not in encoded
    assert hasher.verify(password, encoded)
    assert not hasher.verify("not-the-password", encoded)
    assert normalize_email(" User@Example.COM ") == "user@example.com"
    with pytest.raises(InvalidPasswordError):
        validate_password("too-short")


def test_bootstrap_credentials_file_has_private_permissions(tmp_path: Path) -> None:
    path = tmp_path / "private" / "owner-credentials.json"
    expires_at = datetime.now(UTC) + timedelta(hours=2)

    OwnerBootstrapService._write_credentials(
        path,
        email="owner@example.com",
        password="a-secure-password",
        expires_at=expires_at,
    )

    payload = json.loads(path.read_text(encoding="utf-8"))
    assert payload == {
        "email": "owner@example.com",
        "password": "a-secure-password",
        "expires_at": expires_at.isoformat(),
        "one_time": True,
        "next_step": "POST /api/v1/auth/bootstrap/complete",
    }
    if os.name != "nt":
        assert stat.S_IMODE(path.parent.stat().st_mode) == 0o700
        assert stat.S_IMODE(path.stat().st_mode) == 0o600


def test_bootstrap_flushes_owner_records_in_foreign_key_order(
    tmp_path: Path,
) -> None:
    organization = Organization(
        organization_id="org_default",
        name="ARTIFEX",
        slug="default",
    )
    workspace = Workspace(
        workspace_id="ws_default",
        organization_id=organization.organization_id,
        name="Default Workspace",
        slug="default",
    )
    repository = MagicMock(spec=IdentityRepository)
    repository.get_organization = AsyncMock(return_value=organization)
    repository.get_workspace = AsyncMock(return_value=workspace)
    repository.get_workspace_owner = AsyncMock(return_value=None)
    events: list[tuple[str, tuple[type[object], ...]]] = []

    def record_add(*instances: object) -> None:
        events.append(("add", tuple(type(instance) for instance in instances)))

    async def record_flush() -> None:
        events.append(("flush", ()))

    repository.add.side_effect = record_add
    repository.flush.side_effect = record_flush

    session = MagicMock()
    session.execute = AsyncMock()
    transaction_context = MagicMock()
    transaction_context.__aenter__ = AsyncMock(return_value=None)
    transaction_context.__aexit__ = AsyncMock(return_value=None)
    session.begin.return_value = transaction_context
    session_context = MagicMock()
    session_context.__aenter__ = AsyncMock(return_value=session)
    session_context.__aexit__ = AsyncMock(return_value=None)
    session_factory = MagicMock(return_value=session_context)
    settings = _settings().model_copy(
        update={
            "auth_bootstrap_credential_ttl_seconds": 2 * 60 * 60,
            "auth_bootstrap_credentials_path": (
                tmp_path / "bootstrap" / "owner-credentials.json"
            ),
        }
    )
    service = OwnerBootstrapService(
        session_factory,
        PasswordHasher(),
        settings,
    )

    with patch(
        "artifex.identity.bootstrap.IdentityRepository",
        return_value=repository,
    ):
        credentials = asyncio.run(service.ensure_initial_owner())

    assert credentials is not None
    assert credentials.path == settings.auth_bootstrap_credentials_path
    assert organization.initial_owner_generated_at is not None
    assert events == [
        ("add", (User,)),
        ("flush", ()),
        ("add", (AuthIdentity,)),
        ("flush", ()),
        (
            "add",
            (
                LocalPasswordCredential,
                OrganizationMembership,
                WorkspaceMembership,
            ),
        ),
        ("flush", ()),
    ]


def test_fresh_install_rejects_disabling_password_before_owner_exists() -> None:
    organization = Organization(
        organization_id="org_default",
        name="ARTIFEX",
        slug="default",
    )
    workspace = Workspace(
        workspace_id="ws_default",
        organization_id=organization.organization_id,
        name="Default Workspace",
        slug="default",
    )
    repository = MagicMock(spec=IdentityRepository)
    repository.get_organization = AsyncMock(return_value=organization)
    repository.get_workspace = AsyncMock(return_value=workspace)
    repository.get_workspace_owner = AsyncMock(return_value=None)
    session = MagicMock()
    session.execute = AsyncMock()
    transaction = MagicMock()
    transaction.__aenter__ = AsyncMock(return_value=None)
    transaction.__aexit__ = AsyncMock(return_value=None)
    session.begin.return_value = transaction
    session_context = MagicMock()
    session_context.__aenter__ = AsyncMock(return_value=session)
    session_context.__aexit__ = AsyncMock(return_value=None)
    session_factory = MagicMock(return_value=session_context)
    service = OwnerBootstrapService(
        session_factory,
        PasswordHasher(),
        _settings(),
        AuthMethodPolicy((AuthMethod.WECHAT,)),
    )

    with patch(
        "artifex.identity.bootstrap.IdentityRepository",
        return_value=repository,
    ), pytest.raises(RuntimeError, match="AUTH_METHOD_CONFIGURATION_INVALID"):
        asyncio.run(service.ensure_initial_owner())

    repository.add.assert_not_called()


def test_bootstrap_does_not_reprint_or_invalidate_on_restart(tmp_path: Path) -> None:
    email = "owner@example.com"
    password = "owner-bootstrap-password"
    expires_at = datetime.now(UTC) + timedelta(hours=2)
    generated_at = datetime.now(UTC) - timedelta(minutes=5)
    path = tmp_path / "bootstrap" / "owner-credentials.json"
    OwnerBootstrapService._write_credentials(
        path,
        email=email,
        password=password,
        expires_at=expires_at,
    )
    original_file = path.read_bytes()
    organization = Organization(
        organization_id="org_default",
        name="ARTIFEX",
        slug="default",
        initial_owner_generated_at=generated_at,
    )
    workspace = Workspace(
        workspace_id="ws_default",
        organization_id=organization.organization_id,
        name="Default Workspace",
        slug="default",
    )
    repository = MagicMock(spec=IdentityRepository)
    repository.get_organization = AsyncMock(return_value=organization)
    repository.get_workspace = AsyncMock(return_value=workspace)
    repository.get_workspace_owner = AsyncMock(return_value=None)
    session = MagicMock()
    session.execute = AsyncMock()
    transaction_context = MagicMock()
    transaction_context.__aenter__ = AsyncMock(return_value=None)
    transaction_context.__aexit__ = AsyncMock(return_value=None)
    session.begin.return_value = transaction_context
    session_context = MagicMock()
    session_context.__aenter__ = AsyncMock(return_value=session)
    session_context.__aexit__ = AsyncMock(return_value=None)
    session_factory = MagicMock(return_value=session_context)
    settings = _settings().model_copy(
        update={"auth_bootstrap_credentials_path": path}
    )

    with patch(
        "artifex.identity.bootstrap.IdentityRepository",
        return_value=repository,
    ):
        before_restart = asyncio.run(
            OwnerBootstrapService(
                session_factory,
                PasswordHasher(),
                settings,
            ).ensure_initial_owner()
        )
        after_restart = asyncio.run(
            OwnerBootstrapService(
                session_factory,
                PasswordHasher(),
                settings,
            ).ensure_initial_owner()
        )

    assert before_restart is None
    assert after_restart is None
    assert path.read_bytes() == original_file
    assert organization.initial_owner_generated_at == generated_at
    repository.get_workspace_owner.assert_not_awaited()
    assert repository.add.call_count == 0


def test_bootstrap_marks_existing_workspace_owner_without_printing() -> None:
    organization = Organization(
        organization_id="org_default",
        name="ARTIFEX",
        slug="default",
    )
    workspace = Workspace(
        workspace_id="ws_default",
        organization_id=organization.organization_id,
        name="Default Workspace",
        slug="default",
    )
    owner = WorkspaceMembership(
        workspace_id=workspace.workspace_id,
        user_id="usr_existing_owner",
        role="owner",
    )
    repository = MagicMock(spec=IdentityRepository)
    repository.get_organization = AsyncMock(return_value=organization)
    repository.get_workspace = AsyncMock(return_value=workspace)
    repository.get_workspace_owner = AsyncMock(return_value=owner)
    session = MagicMock()
    session.execute = AsyncMock()
    transaction_context = MagicMock()
    transaction_context.__aenter__ = AsyncMock(return_value=None)
    transaction_context.__aexit__ = AsyncMock(return_value=None)
    session.begin.return_value = transaction_context
    session_context = MagicMock()
    session_context.__aenter__ = AsyncMock(return_value=session)
    session_context.__aexit__ = AsyncMock(return_value=None)
    session_factory = MagicMock(return_value=session_context)

    with patch(
        "artifex.identity.bootstrap.IdentityRepository",
        return_value=repository,
    ):
        credentials = asyncio.run(
            OwnerBootstrapService(
                session_factory,
                PasswordHasher(),
                _settings(),
            ).ensure_initial_owner()
        )

    assert credentials is None
    assert organization.initial_owner_generated_at is not None
    repository.flush.assert_awaited_once_with()
    assert repository.add.call_count == 0


def test_new_organization_can_be_created_without_a_workspace() -> None:
    repository = MagicMock(spec=IdentityRepository)
    repository.flush = AsyncMock()
    field_repository = MagicMock()
    field_repository.clone_published_catalog = AsyncMock(return_value=31)
    service = WorkspaceService(repository, field_repository, _settings())

    result = asyncio.run(
        service.create_organization(
            user_id="usr_owner",
            organization_name="Example Org",
        )
    )

    assert result.workspace is None
    assert result.replayed is False
    assert result.role is OrganizationRole.OWNER
    added = [
        instance
        for repository_call in repository.add.call_args_list
        for instance in repository_call.args
    ]
    assert any(isinstance(instance, Organization) for instance in added)
    assert any(isinstance(instance, OrganizationMembership) for instance in added)
    assert any(isinstance(instance, OrganizationAuditLog) for instance in added)
    assert not any(isinstance(instance, Workspace) for instance in added)
    field_repository.clone_published_catalog.assert_not_awaited()
    assert repository.flush.await_count == 2


def test_organization_creation_is_idempotent_when_a_key_is_supplied() -> None:
    repository = MagicMock(spec=IdentityRepository)
    repository.flush = AsyncMock()
    repository.get_organization_creation_idempotency = AsyncMock(return_value=None)
    repository.lock_organization_creation = AsyncMock()
    field_repository = MagicMock()
    field_repository.clone_published_catalog = AsyncMock(return_value=31)
    service = WorkspaceService(repository, field_repository, _settings())
    arguments = {
        "user_id": "usr_owner",
        "organization_name": "Example Org",
        "idempotency_key": "create-org-1",
    }

    first = asyncio.run(service.create_organization(**arguments))
    receipt = next(
        instance
        for repository_call in repository.add.call_args_list
        for instance in repository_call.args
        if isinstance(instance, OrganizationCreationIdempotency)
    )
    membership = OrganizationMembership(
        organization_id=first.organization.organization_id,
        user_id="usr_owner",
        role=OrganizationRole.OWNER.value,
    )
    repository.get_organization_creation_idempotency.return_value = receipt
    repository.get_organization = AsyncMock(return_value=first.organization)
    repository.get_organization_membership = AsyncMock(return_value=membership)
    add_count = repository.add.call_count

    replay = asyncio.run(service.create_organization(**arguments))

    assert replay.organization is first.organization
    assert replay.workspace is None
    assert replay.replayed is True
    assert repository.add.call_count == add_count
    with pytest.raises(OrganizationIdempotencyConflictError):
        asyncio.run(
            service.create_organization(
                **{**arguments, "organization_name": "Different Org"}
            )
        )
    assert repository.add.call_count == add_count


def test_legacy_organization_creation_replay_does_not_depend_on_first_workspace() -> None:
    repository = MagicMock(spec=IdentityRepository)
    organization = Organization(
        organization_id="org_replayed",
        name="Example Org",
        slug="example-org",
    )
    membership = OrganizationMembership(
        organization_id=organization.organization_id,
        user_id="usr_owner",
        role=OrganizationRole.OWNER.value,
    )
    receipt = OrganizationCreationIdempotency(
        idempotency_id="oci_replayed",
        created_by_user_id="usr_owner",
        idempotency_key="create-org-legacy",
        request_digest=WorkspaceService._organization_creation_digest(
            "Example Org",
            "Initial Workspace",
        ),
        organization_id=organization.organization_id,
    )
    repository.lock_organization_creation = AsyncMock()
    repository.get_organization_creation_idempotency = AsyncMock(
        return_value=receipt
    )
    repository.get_organization = AsyncMock(return_value=organization)
    repository.get_organization_membership = AsyncMock(return_value=membership)
    service = WorkspaceService(repository, MagicMock(), _settings())

    replay = asyncio.run(
        service.create_organization(
            user_id="usr_owner",
            organization_name="Example Org",
            workspace_name="Initial Workspace",
            idempotency_key="create-org-legacy",
        )
    )

    assert replay.organization is organization
    assert replay.workspace is None
    assert replay.replayed is True
    repository.list_organization_workspaces_for_user.assert_not_awaited()


def test_bootstrap_credentials_print_after_uvicorn_startup_log() -> None:
    credentials = BootstrapCredentials(
        path=Path("owner-credentials.json"),
        email="owner@example.com",
        password="owner-bootstrap-password",
        expires_at=datetime.now(UTC) + timedelta(hours=2),
    )
    events: list[str] = []

    class CaptureHandler(logging.Handler):
        def emit(self, record: logging.LogRecord) -> None:
            events.append(record.getMessage())

    root_logger = logging.getLogger()
    capture_handler = CaptureHandler()
    credentials_handler = BootstrapCredentialsLogHandler(
        credentials,
        printer=lambda value: events.append(f"credentials:{value.email}"),
    )
    root_logger.addHandler(capture_handler)
    root_logger.addHandler(credentials_handler)
    try:
        root_logger.handle(
            logging.LogRecord(
                name="uvicorn.error",
                level=logging.INFO,
                pathname=__file__,
                lineno=0,
                msg="Application startup complete.",
                args=(),
                exc_info=None,
            )
        )
        root_logger.handle(
            logging.LogRecord(
                name="uvicorn.error",
                level=logging.INFO,
                pathname=__file__,
                lineno=0,
                msg="Application startup complete.",
                args=(),
                exc_info=None,
            )
        )
    finally:
        root_logger.removeHandler(credentials_handler)
        credentials_handler.close()
        root_logger.removeHandler(capture_handler)
        capture_handler.close()

    assert events == [
        "Application startup complete.",
        "credentials:owner@example.com",
        "Application startup complete.",
    ]


def test_bootstrap_owner_password_can_create_only_one_session() -> None:
    hasher = PasswordHasher()
    password = "owner-bootstrap-password"
    user = User(
        user_id="usr_owner",
        email="owner@example.com",
        email_normalized="owner@example.com",
        display_name="Initial Owner",
        status="active",
    )
    identity = AuthIdentity(
        identity_id="idn_owner",
        user_id=user.user_id,
        provider="local",
        subject=user.email,
    )
    credential = LocalPasswordCredential(
        identity_id=identity.identity_id,
        password_hash=hasher.hash(password),
        bootstrap=True,
        bootstrap_expires_at=datetime.now(UTC) + timedelta(hours=2),
    )
    repository = MagicMock(spec=IdentityRepository)
    repository.get_local_login.return_value = LocalLoginRecord(
        user,
        identity,
        credential,
    )
    service = AuthService(repository, hasher, _settings())

    issued = asyncio.run(service.login(user.email, password))

    assert issued.bootstrap_restricted is True
    assert credential.bootstrap_consumed_at is not None
    assert repository.add.call_count == 1
    with pytest.raises(InvalidCredentialsError, match="已失效"):
        asyncio.run(service.login(user.email, password))
    assert repository.add.call_count == 1


def test_bootstrap_owner_password_expires_two_hours_after_generation() -> None:
    hasher = PasswordHasher()
    password = "owner-bootstrap-password"
    user = User(
        user_id="usr_owner",
        email="owner@example.com",
        email_normalized="owner@example.com",
        display_name="Initial Owner",
        status="active",
    )
    identity = AuthIdentity(
        identity_id="idn_owner",
        user_id=user.user_id,
        provider="local",
        subject=user.email,
    )
    credential = LocalPasswordCredential(
        identity_id=identity.identity_id,
        password_hash=hasher.hash(password),
        bootstrap=True,
        bootstrap_expires_at=datetime.now(UTC) - timedelta(microseconds=1),
    )
    repository = MagicMock(spec=IdentityRepository)
    repository.get_local_login.return_value = LocalLoginRecord(
        user,
        identity,
        credential,
    )
    service = AuthService(repository, hasher, _settings())

    with pytest.raises(InvalidCredentialsError, match="已失效"):
        asyncio.run(service.login(user.email, password))

    assert credential.bootstrap_consumed_at is None
    assert repository.add.call_count == 0


def test_bootstrap_credentials_are_deleted_only_after_database_commit(
    tmp_path: Path,
) -> None:
    credentials_path = tmp_path / "owner-credentials.json"
    credentials_path.write_text("one-time credentials", encoding="utf-8")
    user = User(
        user_id="usr_owner",
        email="initial-owner@example.com",
        email_normalized="initial-owner@example.com",
        display_name="Initial Owner",
        status="active",
    )
    identity = AuthIdentity(
        identity_id="idn_owner",
        user_id=user.user_id,
        provider="local",
        subject=user.email,
    )
    credential = LocalPasswordCredential(
        identity_id=identity.identity_id,
        password_hash=PasswordHasher().hash("owner-bootstrap-password"),
        bootstrap=True,
    )
    bootstrap_session = AuthSession(
        session_id="ses_bootstrap",
        user_id=user.user_id,
        token_hash="a" * 64,
        csrf_token_hash="b" * 64,
        bootstrap_restricted=True,
        expires_at=datetime.now(UTC) + timedelta(hours=1),
        last_seen_at=datetime.now(UTC),
    )
    organization = Organization(
        organization_id="org_default",
        name="ARTIFEX",
        slug="default",
    )
    workspace = Workspace(
        workspace_id="ws_default",
        organization_id=organization.organization_id,
        name="Default Workspace",
        slug="default",
    )
    repository = MagicMock(spec=IdentityRepository)
    repository.get_session = AsyncMock(return_value=bootstrap_session)
    repository.get_local_login_by_user_id = AsyncMock(
        return_value=LocalLoginRecord(user, identity, credential)
    )
    repository.get_user_by_email = AsyncMock(return_value=None)
    repository.list_user_workspaces = AsyncMock(
        return_value=(
            OrganizationWorkspaceRow(
                organization=organization,
                workspace=workspace,
                role="owner",
            ),
        )
    )
    settings = _settings().model_copy(
        update={"auth_bootstrap_credentials_path": credentials_path}
    )
    service = AuthService(repository, PasswordHasher(), settings)

    asyncio.run(
        service.complete_bootstrap(
            session_id=bootstrap_session.session_id,
            email="owner@example.com",
            password="new-owner-password",
            display_name="Owner",
            organization_name="Example Org",
            workspace_name="Production",
        )
    )

    assert credentials_path.exists()
    repository.add_after_commit.assert_called_once()
    repository.add_after_commit.call_args.args[0]()
    assert not credentials_path.exists()


def test_complete_bootstrap_locks_email_before_account_lookup() -> None:
    user = User(
        user_id="usr_owner",
        email="initial-owner@example.com",
        email_normalized="initial-owner@example.com",
        display_name="Initial Owner",
        status="active",
    )
    identity = AuthIdentity(
        identity_id="idn_owner",
        user_id=user.user_id,
        provider="local",
        subject=user.email,
    )
    credential = LocalPasswordCredential(
        identity_id=identity.identity_id,
        password_hash=PasswordHasher().hash("owner-bootstrap-password"),
        bootstrap=True,
    )
    bootstrap_session = AuthSession(
        session_id="ses_bootstrap",
        user_id=user.user_id,
        token_hash="a" * 64,
        csrf_token_hash="b" * 64,
        bootstrap_restricted=True,
        expires_at=datetime.now(UTC) + timedelta(hours=1),
        last_seen_at=datetime.now(UTC),
    )
    organization = Organization(
        organization_id="org_default",
        name="ARTIFEX",
        slug="default",
    )
    workspace = Workspace(
        workspace_id="ws_default",
        organization_id=organization.organization_id,
        name="Default Workspace",
        slug="default",
    )
    repository = MagicMock(spec=IdentityRepository)
    repository.get_session = AsyncMock(return_value=bootstrap_session)
    repository.get_local_login_by_user_id = AsyncMock(
        return_value=LocalLoginRecord(user, identity, credential)
    )
    repository.lock_email_identity = AsyncMock()

    async def lookup_after_email_lock(
        email_normalized: str,
        *,
        for_update: bool = False,
    ) -> None:
        assert email_normalized == "owner@example.com"
        assert for_update is True
        repository.lock_email_identity.assert_awaited_once_with(email_normalized)
        return None

    repository.get_user_by_email = AsyncMock(side_effect=lookup_after_email_lock)
    repository.list_user_workspaces = AsyncMock(
        return_value=(
            OrganizationWorkspaceRow(
                organization=organization,
                workspace=workspace,
                role=WorkspaceRole.OWNER.value,
            ),
        )
    )
    service = AuthService(repository, PasswordHasher(), _settings())

    asyncio.run(
        service.complete_bootstrap(
            session_id=bootstrap_session.session_id,
            email="Owner@Example.COM",
            password="new-owner-password",
            display_name="Owner",
            organization_name="Example Org",
            workspace_name="Production",
        )
    )

    repository.lock_email_identity.assert_awaited_once_with("owner@example.com")


def test_login_rate_limiter_uses_shared_account_and_ip_buckets() -> None:
    repository = MagicMock(spec=LoginThrottleRepository)
    repository.reserve_attempt = AsyncMock(return_value=None)
    repository.clear_account = AsyncMock()
    session = MagicMock()
    transaction_context = MagicMock()
    transaction_context.__aenter__ = AsyncMock(return_value=None)
    transaction_context.__aexit__ = AsyncMock(return_value=None)
    session.begin.return_value = transaction_context
    session_context = MagicMock()
    session_context.__aenter__ = AsyncMock(return_value=session)
    session_context.__aexit__ = AsyncMock(return_value=None)
    session_factory = MagicMock(return_value=session_context)
    limiter = LoginRateLimiter(
        session_factory,
        _settings(),
        repository_factory=lambda _session: repository,
    )

    asyncio.run(
        limiter.reserve(email="User@Example.COM", client_ip="127.0.0.1")
    )
    asyncio.run(limiter.clear_account("User@Example.COM"))

    reserve = repository.reserve_attempt.await_args.kwargs
    assert reserve["account_limit"] == 5
    assert reserve["ip_limit"] == 30
    assert reserve["window"] == timedelta(minutes=5)
    assert reserve["lockout"] == timedelta(minutes=15)
    assert len(reserve["account_key"]) == 64
    assert len(reserve["ip_key"]) == 64
    repository.clear_account.assert_awaited_once_with(reserve["account_key"])


def test_login_rate_limiter_gives_invitation_tokens_their_own_account_bucket() -> None:
    repository = MagicMock(spec=LoginThrottleRepository)
    repository.reserve_attempt = AsyncMock(return_value=None)
    repository.clear_account = AsyncMock()
    session = MagicMock()
    transaction_context = MagicMock()
    transaction_context.__aenter__ = AsyncMock(return_value=None)
    transaction_context.__aexit__ = AsyncMock(return_value=None)
    session.begin.return_value = transaction_context
    session_context = MagicMock()
    session_context.__aenter__ = AsyncMock(return_value=session)
    session_context.__aexit__ = AsyncMock(return_value=None)
    session_factory = MagicMock(return_value=session_context)
    limiter = LoginRateLimiter(
        session_factory,
        _settings(),
        repository_factory=lambda _session: repository,
    )

    asyncio.run(limiter.reserve_subject(subject="invitation:tok_1", client_ip="10.0.0.9"))
    asyncio.run(limiter.reserve_subject(subject="invitation:tok_2", client_ip="10.0.0.9"))
    asyncio.run(limiter.clear_subject("invitation:tok_1"))

    first, second = (c.kwargs for c in repository.reserve_attempt.await_args_list)
    # 每个邀请令牌一个账号桶（不像无效邮箱那样全部落进同一个兜底桶），IP 桶共用
    assert first["account_key"] != second["account_key"]
    assert first["ip_key"] == second["ip_key"]
    assert first["account_limit"] == 5
    repository.clear_account.assert_awaited_once_with(first["account_key"])


def test_login_rate_limiter_returns_retry_after_when_bucket_is_blocked() -> None:
    repository = MagicMock(spec=LoginThrottleRepository)

    async def blocked(**kwargs: object) -> datetime:
        now = kwargs["now"]
        assert isinstance(now, datetime)
        return now + timedelta(seconds=61)

    repository.reserve_attempt = AsyncMock(side_effect=blocked)
    session = MagicMock()
    transaction_context = MagicMock()
    transaction_context.__aenter__ = AsyncMock(return_value=None)
    transaction_context.__aexit__ = AsyncMock(return_value=None)
    session.begin.return_value = transaction_context
    session_context = MagicMock()
    session_context.__aenter__ = AsyncMock(return_value=session)
    session_context.__aexit__ = AsyncMock(return_value=None)
    limiter = LoginRateLimiter(
        MagicMock(return_value=session_context),
        _settings(),
        repository_factory=lambda _session: repository,
    )

    with pytest.raises(LoginRateLimitExceededError) as error:
        asyncio.run(
            limiter.reserve(email="user@example.com", client_ip="127.0.0.1")
        )

    assert error.value.retry_after_seconds == 61


def test_login_throttle_repository_blocks_the_sixth_account_attempt() -> None:
    started_at = datetime.now(UTC)
    account = AuthLoginThrottle(
        throttle_key="account",
        attempt_count=0,
        window_started_at=started_at,
    )
    source_ip = AuthLoginThrottle(
        throttle_key="ip",
        attempt_count=0,
        window_started_at=started_at,
    )
    session = MagicMock(spec=AsyncSession)
    session.execute = AsyncMock()
    session.scalars = AsyncMock(return_value=[account, source_ip])
    repository = LoginThrottleRepository(session)
    kwargs = {
        "account_key": "account",
        "ip_key": "ip",
        "account_limit": 5,
        "ip_limit": 30,
        "window": timedelta(minutes=5),
        "lockout": timedelta(minutes=15),
    }

    for offset in range(5):
        blocked_until = asyncio.run(
            repository.reserve_attempt(
                **kwargs,
                now=started_at + timedelta(seconds=offset),
            )
        )
        assert blocked_until is None

    sixth_at = started_at + timedelta(seconds=5)
    blocked_until = asyncio.run(
        repository.reserve_attempt(**kwargs, now=sixth_at)
    )

    assert blocked_until == sixth_at + timedelta(minutes=15)
    assert account.attempt_count == 6
    assert source_ip.attempt_count == 6

    retry = asyncio.run(
        repository.reserve_attempt(
            **kwargs,
            now=sixth_at + timedelta(seconds=1),
        )
    )
    assert retry == blocked_until
    assert account.attempt_count == 6

    after_lockout = blocked_until + timedelta(seconds=1)
    assert (
        asyncio.run(
            repository.reserve_attempt(**kwargs, now=after_lockout)
        )
        is None
    )
    assert account.attempt_count == 1
    assert source_ip.attempt_count == 1


def test_identity_request_models_reject_extra_fields_and_forbidden_roles() -> None:
    with pytest.raises(ValidationError, match="extra_forbidden"):
        LoginRequest(
            email="user@example.com",
            password="password",
            ignored=True,
        )
    with pytest.raises(ValidationError):
        ChangeMemberRoleRequest(role="owner")
    with pytest.raises(ValidationError):
        CreateApiKeyRequest(name="automation", role="admin")


def test_cookie_session_requires_csrf_for_state_changing_requests() -> None:
    now = datetime.now(UTC)
    user = User(
        user_id="usr_1",
        email="user@example.com",
        email_normalized="user@example.com",
        display_name="User",
        status="active",
    )
    session = AuthSession(
        session_id="ses_1",
        user_id=user.user_id,
        token_hash=hash_secret("raw-session"),
        csrf_token_hash=hash_secret("csrf-token"),
        expires_at=now + timedelta(hours=1),
        last_seen_at=now,
    )
    repository = MagicMock(spec=IdentityRepository)
    repository.get_session_by_token_hash.return_value = SessionRecord(session, user)
    authorizer = RequestAuthorizer(repository, _settings())

    with pytest.raises(HTTPException) as error:
        asyncio.run(
            authorizer.authorize(
                _request(method="POST", cookie="artifex_session=raw-session"),
                AccessRequirement(),
            )
        )
    assert error.value.status_code == 403

    principal, workspace = asyncio.run(
        authorizer.authorize(
            _request(
                method="POST",
                cookie="artifex_session=raw-session",
                csrf_token="csrf-token",
            ),
            AccessRequirement(),
        )
    )
    assert principal.user_id == user.user_id
    assert principal.auth_kind == "session"
    assert workspace is None


def test_websocket_authorization_uses_session_cookie_and_workspace_membership() -> None:
    now = datetime.now(UTC)
    user = User(
        user_id="usr_1",
        email="user@example.com",
        email_normalized="user@example.com",
        display_name="User",
        status="active",
    )
    session = AuthSession(
        session_id="ses_1",
        user_id=user.user_id,
        token_hash=hash_secret("raw-session"),
        csrf_token_hash=hash_secret("csrf-token"),
        expires_at=now + timedelta(hours=1),
        last_seen_at=now,
    )
    workspace = Workspace(
        workspace_id="ws_1",
        organization_id="org_1",
        name="One",
        slug="one",
    )
    membership = WorkspaceMembership(
        workspace_id="ws_1",
        user_id="usr_1",
        role=WorkspaceRole.OWNER.value,
    )
    repository = MagicMock(spec=IdentityRepository)
    repository.get_session_by_token_hash = AsyncMock(
        return_value=SessionRecord(session, user)
    )
    repository.get_workspace_access = AsyncMock(
        return_value=WorkspaceAccessRecord(workspace, membership)
    )
    authorizer = RequestAuthorizer(repository, _settings())
    websocket = _websocket(cookie="artifex_session=raw-session")

    principal, context = asyncio.run(
        authorizer.authorize_websocket(
            websocket,
            AccessRequirement(
                permissions=frozenset({Permission.AGENT_RUN}),
            ),
            workspace_id="ws_1",
        )
    )

    assert principal.auth_kind == "session"
    assert principal.user_id == "usr_1"
    assert context.workspace_id == "ws_1"
    assert websocket.state.principal is principal
    assert websocket.state.workspace_context is context
    repository.set_workspace_scope.assert_called_once_with("ws_1")


@pytest.mark.parametrize(
    ("origin", "authorization", "expected_message"),
    [
        ("https://example.com", None, "Origin"),
        ("http://example.test", "Bearer api-token", "API Key"),
    ],
)
def test_websocket_authorization_rejects_cross_origin_and_api_keys(
    origin: str,
    authorization: str | None,
    expected_message: str,
) -> None:
    repository = MagicMock(spec=IdentityRepository)
    authorizer = RequestAuthorizer(repository, _settings())
    websocket = _websocket(
        origin=origin,
        authorization=authorization,
    )

    with pytest.raises(HTTPException, match=expected_message) as error:
        asyncio.run(
            authorizer.authorize_websocket(
                websocket,
                AccessRequirement(
                    permissions=frozenset({Permission.AGENT_RUN}),
                ),
                workspace_id="ws_1",
            )
        )

    assert error.value.status_code == 403
    repository.get_session_by_token_hash.assert_not_called()


def test_dev_auto_login_ignores_loopback_claims_that_came_through_a_proxy() -> None:
    # uvicorn --proxy-headers 会按 X-Forwarded-For 改写 request.client；信任整个网段时，
    # 一行伪造的 `X-Forwarded-For: 127.0.0.1` 就能让任意内网调用方看起来像本机。
    repository = MagicMock(spec=IdentityRepository)
    authorizer = RequestAuthorizer(
        repository,
        _settings(auth_mode="dev_auto_login"),
    )

    with pytest.raises(HTTPException) as excinfo:
        asyncio.run(
            authorizer.authorize(
                _request(method="GET", cookie="", forwarded_for="127.0.0.1"),
                AccessRequirement(
                    permissions=frozenset({Permission.AUDIT_READ}),
                    workspace_source=WorkspaceSource.HEADER,
                    allow_api_key=True,
                ),
            )
        )

    assert excinfo.value.status_code == 401
    assert repository.mock_calls == []


def test_dev_auto_login_uses_zero_query_workspace_fast_path() -> None:
    repository = MagicMock(spec=IdentityRepository)
    authorizer = RequestAuthorizer(
        repository,
        _settings(auth_mode="dev_auto_login"),
    )

    principal, workspace = asyncio.run(
        authorizer.authorize(
            _request(method="GET", cookie=""),
            AccessRequirement(
                permissions=frozenset({Permission.AUDIT_READ}),
                workspace_source=WorkspaceSource.HEADER,
                allow_api_key=True,
            ),
        )
    )

    assert principal == Principal(
        auth_kind="development",
        actor_id="dev:local",
    )
    assert principal.audit_actor_type == "development"
    assert workspace is not None
    assert workspace.workspace_id == "ws_default"
    assert workspace.organization_id == "org_default"
    assert workspace.role is WorkspaceRole.OWNER
    assert repository.mock_calls == [call.set_workspace_scope("ws_default")]


def test_dev_auto_login_can_explicitly_expose_frontend_identity_context() -> None:
    repository = MagicMock(spec=IdentityRepository)
    authorizer = RequestAuthorizer(
        repository,
        _settings(auth_mode="dev_auto_login"),
    )

    principal, workspace = asyncio.run(
        authorizer.authorize(
            _request(method="GET", cookie=""),
            AccessRequirement(allow_development=True),
        )
    )

    assert principal == Principal(
        auth_kind="development",
        actor_id="dev:local",
    )
    assert workspace is not None
    assert workspace.workspace_id == "ws_default"
    assert workspace.organization_id == "org_default"
    assert workspace.role is WorkspaceRole.OWNER
    assert repository.mock_calls == [call.set_workspace_scope("ws_default")]


def test_dev_auto_login_never_replaces_invalid_credentials() -> None:
    repository = MagicMock(spec=IdentityRepository)
    repository.get_api_key_by_token_hash = AsyncMock(return_value=None)
    authorizer = RequestAuthorizer(
        repository,
        _settings(auth_mode="dev_auto_login"),
    )

    with pytest.raises(HTTPException) as error:
        asyncio.run(
            authorizer.authorize(
                _request(
                    method="GET",
                    cookie="",
                    authorization="Bearer invalid-api-key",
                ),
                AccessRequirement(
                    workspace_source=WorkspaceSource.HEADER,
                    allow_api_key=True,
                ),
            )
        )

    assert error.value.status_code == 401
    repository.get_api_key_by_token_hash.assert_awaited_once()
    repository.set_workspace_scope.assert_not_called()


def test_dev_auto_login_rejects_non_loopback_requests() -> None:
    repository = MagicMock(spec=IdentityRepository)
    authorizer = RequestAuthorizer(
        repository,
        _settings(auth_mode="dev_auto_login"),
    )

    with pytest.raises(HTTPException) as error:
        asyncio.run(
            authorizer.authorize(
                _request(
                    method="GET",
                    cookie="",
                    client_host="192.0.2.10",
                ),
                AccessRequirement(
                    workspace_source=WorkspaceSource.HEADER,
                    allow_api_key=True,
                ),
            )
        )

    assert error.value.status_code == 401
    assert repository.mock_calls == []


def test_dev_auto_login_rejects_other_workspaces_without_querying() -> None:
    repository = MagicMock(spec=IdentityRepository)
    authorizer = RequestAuthorizer(
        repository,
        _settings(auth_mode="dev_auto_login"),
    )

    with pytest.raises(HTTPException, match="配置的 Workspace") as error:
        asyncio.run(
            authorizer.authorize(
                _request(
                    method="GET",
                    cookie="",
                    workspace_id="ws_other",
                ),
                AccessRequirement(
                    workspace_source=WorkspaceSource.HEADER,
                    allow_api_key=True,
                ),
            )
        )

    assert error.value.status_code == 403
    assert repository.mock_calls == []


def test_dev_auto_login_does_not_open_account_management() -> None:
    repository = MagicMock(spec=IdentityRepository)
    authorizer = RequestAuthorizer(
        repository,
        _settings(auth_mode="dev_auto_login"),
    )

    with pytest.raises(HTTPException) as error:
        asyncio.run(
            authorizer.authorize(
                _request(method="GET", cookie=""),
                AccessRequirement(),
            )
        )

    assert error.value.status_code == 401
    assert repository.mock_calls == []


@pytest.mark.parametrize(
    ("cookie", "authorization", "expected_status"),
    [
        ("artifex_session=raw-session", "Bearer api-token", 400),
        ("", None, 401),
        ("", "Basic api-token", 401),
        ("", "Bearer", 401),
    ],
)
def test_request_authorizer_rejects_ambiguous_or_malformed_credentials(
    cookie: str,
    authorization: str | None,
    expected_status: int,
) -> None:
    repository = MagicMock(spec=IdentityRepository)
    authorizer = RequestAuthorizer(repository, _settings())

    with pytest.raises(HTTPException) as error:
        asyncio.run(
            authorizer.authorize(
                _request(
                    method="GET",
                    cookie=cookie,
                    authorization=authorization,
                ),
                AccessRequirement(),
            )
        )

    assert error.value.status_code == expected_status
    if expected_status == 401:
        assert error.value.headers == {"WWW-Authenticate": "Bearer"}


@pytest.mark.parametrize("session_state", ["missing", "revoked", "expired", "inactive"])
def test_request_authorizer_rejects_invalid_session_states(
    session_state: str,
) -> None:
    now = datetime.now(UTC)
    user = User(
        user_id="usr_1",
        email="user@example.com",
        email_normalized="user@example.com",
        display_name="User",
        status="inactive" if session_state == "inactive" else "active",
    )
    session = AuthSession(
        session_id="ses_1",
        user_id=user.user_id,
        token_hash=hash_secret("raw-session"),
        csrf_token_hash=hash_secret("csrf-token"),
        expires_at=(
            now - timedelta(seconds=1)
            if session_state == "expired"
            else now + timedelta(hours=1)
        ),
        revoked_at=now if session_state == "revoked" else None,
        last_seen_at=now,
    )
    record = None if session_state == "missing" else SessionRecord(session, user)
    repository = MagicMock(spec=IdentityRepository)
    repository.get_session_by_token_hash = AsyncMock(return_value=record)
    authorizer = RequestAuthorizer(repository, _settings())

    with pytest.raises(HTTPException) as error:
        asyncio.run(
            authorizer.authorize(
                _request(method="GET", cookie="artifex_session=raw-session"),
                AccessRequirement(),
            )
        )

    assert error.value.status_code == 401
    assert error.value.headers == {"WWW-Authenticate": "Bearer"}
    repository.get_session_by_token_hash.assert_awaited_once_with(
        hash_secret("raw-session")
    )


@pytest.mark.parametrize(
    ("any_permission", "expected_status"),
    [(True, None), (False, 403)],
)
def test_request_authorizer_enforces_all_or_any_workspace_permissions(
    any_permission: bool,
    expected_status: int | None,
) -> None:
    workspace = Workspace(
        workspace_id="ws_1",
        organization_id="org_1",
        name="One",
        slug="one",
    )
    membership = WorkspaceMembership(
        workspace_id=workspace.workspace_id,
        user_id="usr_1",
        role="viewer",
    )
    repository = MagicMock(spec=IdentityRepository)
    repository.get_workspace_access = AsyncMock(
        return_value=WorkspaceAccessRecord(workspace, membership)
    )
    authorizer = RequestAuthorizer(repository, _settings())
    authorizer._authenticate = AsyncMock(  # type: ignore[method-assign]
        return_value=(
            Principal(
                auth_kind="session",
                actor_id="usr_1",
                user_id="usr_1",
                session_id="ses_1",
            ),
            None,
        )
    )
    request = _request(method="GET", cookie="", workspace_id="ws_1")
    requirement = AccessRequirement(
        permissions=frozenset({Permission.DATA_READ, Permission.DATA_MANAGE}),
        workspace_source=WorkspaceSource.HEADER,
        any_permission=any_permission,
    )

    if expected_status is not None:
        with pytest.raises(HTTPException) as error:
            asyncio.run(authorizer.authorize(request, requirement))
        assert error.value.status_code == expected_status
        repository.set_workspace_scope.assert_not_called()
        return

    principal, context = asyncio.run(authorizer.authorize(request, requirement))

    assert principal.user_id == "usr_1"
    assert context is not None
    assert context.workspace_id == "ws_1"
    assert context.role is WorkspaceRole.VIEWER
    assert request.state.principal is principal
    assert request.state.workspace_context is context
    repository.set_workspace_scope.assert_called_once_with("ws_1")


def test_request_authorizer_rejects_cross_workspace_api_key() -> None:
    repository = MagicMock(spec=IdentityRepository)
    authorizer = RequestAuthorizer(repository, _settings())
    authorizer._authenticate = AsyncMock(  # type: ignore[method-assign]
        return_value=(
            Principal(
                auth_kind="api_key",
                actor_id="api_key:key_1",
                api_key_id="key_1",
            ),
            "ws_allowed",
        )
    )

    with pytest.raises(HTTPException, match="不属于当前 Workspace") as error:
        asyncio.run(
            authorizer.authorize(
                _request(method="GET", cookie="", workspace_id="ws_other"),
                AccessRequirement(
                    workspace_source=WorkspaceSource.HEADER,
                    allow_api_key=True,
                ),
            )
        )

    assert error.value.status_code == 403
    repository.get_api_key.assert_not_called()
    repository.set_workspace_scope.assert_not_called()


def test_request_authorizer_requires_explicit_bootstrap_route_opt_in() -> None:
    repository = MagicMock(spec=IdentityRepository)
    authorizer = RequestAuthorizer(repository, _settings())
    principal = Principal(
        auth_kind="session",
        actor_id="usr_owner",
        user_id="usr_owner",
        session_id="ses_bootstrap",
        bootstrap_restricted=True,
    )
    authorizer._authenticate = AsyncMock(  # type: ignore[method-assign]
        return_value=(principal, None)
    )
    request = _request(method="POST", cookie="")

    with pytest.raises(HTTPException, match="首次登录") as error:
        asyncio.run(authorizer.authorize(request, AccessRequirement()))
    assert error.value.status_code == 403

    returned_principal, workspace = asyncio.run(
        authorizer.authorize(
            request,
            AccessRequirement(bootstrap_allowed=True),
        )
    )
    assert returned_principal is principal
    assert workspace is None


def test_account_management_requirement_rejects_api_keys_before_workspace_access(
) -> None:
    repository = MagicMock(spec=IdentityRepository)
    authorizer = RequestAuthorizer(repository, _settings())
    authorizer._authenticate = AsyncMock(  # type: ignore[method-assign]
        return_value=(
            Principal(
                auth_kind="api_key",
                actor_id="api_key:key_1",
                api_key_id="key_1",
            ),
            "ws_1",
        )
    )

    with pytest.raises(HTTPException, match="API Key") as error:
        asyncio.run(
            authorizer.authorize(
                _request(method="GET", cookie=""),
                AccessRequirement(
                    workspace_source=WorkspaceSource.PATH,
                    allow_api_key=False,
                ),
            )
        )

    assert error.value.status_code == 403
    repository.get_workspace.assert_not_called()


def test_workspace_scope_filters_reads_and_rejects_cross_scope_writes() -> None:
    engine = create_engine("sqlite+pysqlite:///:memory:")
    Base.metadata.create_all(
        engine,
        tables=[
            Organization.__table__,
            Workspace.__table__,
            DataSource.__table__,
        ],
    )
    with Session(engine) as session:
        set_workspace_scope_bypass(session)
        session.add(Organization(organization_id="org_1", name="Org", slug="org"))
        session.add_all(
            [
                Workspace(
                    workspace_id="ws_1",
                    organization_id="org_1",
                    name="One",
                    slug="one",
                ),
                Workspace(
                    workspace_id="ws_2",
                    organization_id="org_1",
                    name="Two",
                    slug="two",
                ),
                _data_source("source_1", "ws_1"),
                _data_source("source_2", "ws_2"),
            ]
        )
        session.commit()

    with Session(engine) as session:
        set_workspace_scope(session, "ws_1")
        rows = tuple(session.scalars(select(DataSource)))
        assert [row.source_id for row in rows] == ["source_1"]
        assert session.get(DataSource, "source_2") is None
        created = _data_source("source_3", "ws_2")
        session.add(created)
        session.flush()
        assert created.workspace_id == "ws_1"

    with Session(engine) as session:
        with pytest.raises(WorkspaceScopeViolation, match="显式设置"):
            tuple(session.scalars(select(DataSource)))
        set_workspace_scope_bypass(session)
        foreign = session.get(DataSource, "source_2")
        assert foreign is not None
        set_workspace_scope(session, "ws_1")
        foreign.description = "cross-workspace mutation"
        with pytest.raises(WorkspaceScopeViolation):
            session.flush()


def test_workspace_scope_rejects_cross_scope_core_writes() -> None:
    engine = create_engine("sqlite+pysqlite:///:memory:")
    Base.metadata.create_all(
        engine,
        tables=[
            Organization.__table__,
            Workspace.__table__,
            DataSource.__table__,
        ],
    )
    with Session(engine) as session:
        set_workspace_scope_bypass(session)
        session.add(Organization(organization_id="org_1", name="Org", slug="org"))
        session.add_all(
            [
                Workspace(
                    workspace_id="ws_1",
                    organization_id="org_1",
                    name="One",
                    slug="one",
                ),
                Workspace(
                    workspace_id="ws_2",
                    organization_id="org_1",
                    name="Two",
                    slug="two",
                ),
            ]
        )
        session.commit()

    values = {
        "source_id": "source_1",
        "name": "source_1",
        "source_type": "manual",
        "trust_level": "medium",
    }
    with Session(engine) as session:
        set_workspace_scope(session, "ws_1")
        with pytest.raises(WorkspaceScopeViolation, match="Core INSERT"):
            session.execute(insert(DataSource).values(**values))
        with pytest.raises(WorkspaceScopeViolation, match="Core INSERT"):
            session.execute(
                insert(DataSource).values(**values, workspace_id="ws_2")
            )
        session.execute(
            insert(DataSource).values(**values, workspace_id="ws_1")
        )
        with pytest.raises(WorkspaceScopeViolation, match="Core UPDATE"):
            session.execute(
                update(DataSource)
                .where(DataSource.source_id == "source_1")
                .values(workspace_id="ws_2")
            )
        session.commit()

    with Session(engine) as session:
        set_workspace_scope_bypass(session)
        source = session.get(DataSource, "source_1")
        assert source is not None
        assert source.workspace_id == "ws_1"


def test_user_organization_listing_keeps_an_empty_organization() -> None:
    engine = create_engine("sqlite://")
    Base.metadata.create_all(
        engine,
        tables=[
            User.__table__,
            Organization.__table__,
            OrganizationMembership.__table__,
        ],
    )

    with Session(engine) as session:
        user = User(
            user_id="usr_owner",
            email="owner@example.com",
            email_normalized="owner@example.com",
            display_name="Owner",
        )
        organization = Organization(
            organization_id="org_empty",
            name="Empty Organization",
            slug="empty-organization",
            created_by_user_id=user.user_id,
        )
        session.add_all(
            [
                user,
                organization,
                OrganizationMembership(
                    organization_id=organization.organization_id,
                    user_id=user.user_id,
                    role=OrganizationRole.OWNER.value,
                ),
            ]
        )
        session.commit()

        async_session = MagicMock(spec=AsyncSession)
        async_session.execute = AsyncMock(side_effect=session.execute)
        repository = IdentityRepository(async_session)
        records = asyncio.run(repository.list_user_organizations(user.user_id))
        record_organization_id = records[0].organization.organization_id
        record_role = records[0].membership.role
        organization.deleted_at = datetime.now(UTC)
        session.commit()
        hidden_records = asyncio.run(
            repository.list_user_organizations(user.user_id)
        )

    assert records == (
        OrganizationAccessRecord(
            organization=organization,
            membership=records[0].membership,
        ),
    )
    assert record_organization_id == "org_empty"
    assert record_role == OrganizationRole.OWNER.value
    assert hidden_records == ()


def test_new_organization_clones_published_default_field_catalog() -> None:
    repository = MagicMock(spec=IdentityRepository)
    repository.flush = AsyncMock()
    field_repository = MagicMock()
    field_repository.clone_published_catalog = AsyncMock(return_value=31)
    service = WorkspaceService(repository, field_repository, _settings())

    result = asyncio.run(
        service.create_organization(
            user_id="usr_owner",
            organization_name="Example Org",
            workspace_name="Production",
        )
    )

    field_repository.clone_published_catalog.assert_awaited_once_with(
        source_workspace_id="ws_default",
        target_workspace_id=result.workspace.workspace_id,
    )
    assert repository.flush.await_count == 2


def test_new_organization_fails_when_default_field_catalog_is_missing() -> None:
    repository = MagicMock(spec=IdentityRepository)
    repository.flush = AsyncMock()
    field_repository = MagicMock()
    field_repository.clone_published_catalog = AsyncMock(return_value=0)
    service = WorkspaceService(repository, field_repository, _settings())

    with pytest.raises(WorkspaceConflictError, match="领域目录"):
        asyncio.run(
            service.create_organization(
                user_id="usr_owner",
                organization_name="Example Org",
                workspace_name="Production",
            )
        )


def test_new_organization_records_the_first_workspace_audit() -> None:
    repository = MagicMock(spec=IdentityRepository)
    repository.flush = AsyncMock()
    field_repository = MagicMock()
    field_repository.clone_published_catalog = AsyncMock(return_value=31)
    audit_repository = MagicMock(spec=AuditLogRepository)
    service = WorkspaceService(
        repository,
        field_repository,
        _settings(),
        audit_repository,
    )

    result = asyncio.run(
        service.create_organization(
            user_id="usr_owner",
            organization_name="Example Org",
            workspace_name="Production",
            request_id="req_org",
        )
    )

    repository.set_workspace_scope.assert_called_once_with(
        result.workspace.workspace_id
    )
    audit_repository.record_workspace_created.assert_called_once_with(
        workspace_id=result.workspace.workspace_id,
        organization_id=result.organization.organization_id,
        name="Production",
        actor_id="usr_owner",
        request_id="req_org",
    )
    assert repository.flush.await_count == 2


def _workspace_creation_service(
    *,
    organization_role: OrganizationRole | None,
) -> tuple[WorkspaceService, MagicMock, MagicMock, Organization]:
    organization = Organization(
        organization_id="org_1",
        name="Example Org",
        slug="example-org",
    )
    membership = (
        OrganizationMembership(
            organization_id=organization.organization_id,
            user_id="usr_creator",
            role=organization_role.value,
        )
        if organization_role is not None
        else None
    )
    repository = MagicMock(spec=IdentityRepository)
    repository.get_organization = AsyncMock(return_value=organization)
    repository.get_organization_membership = AsyncMock(return_value=membership)
    repository.lock_workspace_creation = AsyncMock()
    repository.get_workspace_creation_idempotency = AsyncMock(return_value=None)
    repository.flush = AsyncMock()
    field_repository = MagicMock()
    field_repository.clone_published_catalog = AsyncMock(return_value=31)
    return (
        WorkspaceService(repository, field_repository, _settings()),
        repository,
        field_repository,
        organization,
    )


@pytest.mark.parametrize(
    "organization_role",
    (OrganizationRole.OWNER, OrganizationRole.ADMIN),
)
def test_organization_owner_and_admin_can_create_a_workspace(
    organization_role: OrganizationRole,
) -> None:
    service, repository, field_repository, organization = _workspace_creation_service(
        organization_role=organization_role
    )

    created = asyncio.run(
        service.create_workspace(
            organization_id=organization.organization_id,
            user_id="usr_creator",
            name="Research",
            idempotency_key="create-workspace-1",
        )
    )

    assert created.replayed is False
    assert created.workspace.organization_id == organization.organization_id
    assert created.workspace.name == "Research"
    added = [
        instance
        for repository_call in repository.add.call_args_list
        for instance in repository_call.args
    ]
    owner_membership = next(
        instance for instance in added if isinstance(instance, WorkspaceMembership)
    )
    assert owner_membership.workspace_id == created.workspace.workspace_id
    assert owner_membership.user_id == "usr_creator"
    assert owner_membership.role == WorkspaceRole.OWNER.value
    idempotency = next(
        instance
        for instance in added
        if isinstance(instance, WorkspaceCreationIdempotency)
    )
    assert idempotency.organization_id == organization.organization_id
    assert idempotency.created_by_user_id == "usr_creator"
    assert idempotency.idempotency_key == "create-workspace-1"
    assert idempotency.workspace_id == created.workspace.workspace_id
    field_repository.clone_published_catalog.assert_awaited_once_with(
        source_workspace_id=DEFAULT_WORKSPACE_ID,
        target_workspace_id=created.workspace.workspace_id,
    )
    assert repository.flush.await_count == 2


def test_workspace_creation_sets_scope_and_records_the_audit_event() -> None:
    _, repository, field_repository, organization = _workspace_creation_service(
        organization_role=OrganizationRole.OWNER
    )
    audit_repository = MagicMock(spec=AuditLogRepository)
    service = WorkspaceService(
        repository,
        field_repository,
        _settings(),
        audit_repository,
    )

    created = asyncio.run(
        service.create_workspace(
            organization_id=organization.organization_id,
            user_id="usr_creator",
            name="Research",
            idempotency_key="create-workspace-audit",
            request_id="req_1",
        )
    )

    repository.set_workspace_scope.assert_called_once_with(
        created.workspace.workspace_id
    )
    audit_repository.record_workspace_created.assert_called_once_with(
        workspace_id=created.workspace.workspace_id,
        organization_id=organization.organization_id,
        name="Research",
        actor_id="usr_creator",
        request_id="req_1",
    )


def test_organization_member_cannot_create_a_workspace() -> None:
    service, repository, field_repository, organization = _workspace_creation_service(
        organization_role=OrganizationRole.MEMBER
    )

    with pytest.raises(OrganizationPermissionDeniedError):
        asyncio.run(
            service.create_workspace(
                organization_id=organization.organization_id,
                user_id="usr_creator",
                name="Research",
                idempotency_key="create-workspace-denied",
            )
        )

    repository.get_organization_membership.assert_awaited_once_with(
        organization.organization_id,
        "usr_creator",
        for_update=True,
    )
    repository.lock_workspace_creation.assert_not_awaited()
    repository.add.assert_not_called()
    field_repository.clone_published_catalog.assert_not_awaited()


def test_cross_organization_user_is_hidden_as_not_found() -> None:
    service, repository, field_repository, organization = _workspace_creation_service(
        organization_role=None
    )

    with pytest.raises(OrganizationNotFoundError):
        asyncio.run(
            service.create_workspace(
                organization_id=organization.organization_id,
                user_id="usr_creator",
                name="Research",
                idempotency_key="create-workspace-hidden",
            )
        )

    repository.lock_workspace_creation.assert_not_awaited()
    repository.add.assert_not_called()
    field_repository.clone_published_catalog.assert_not_awaited()


def test_workspace_creation_is_idempotent_and_rejects_payload_reuse() -> None:
    service, repository, field_repository, organization = _workspace_creation_service(
        organization_role=OrganizationRole.OWNER
    )
    arguments = {
        "organization_id": organization.organization_id,
        "user_id": "usr_creator",
        "name": "Research",
        "idempotency_key": "create-workspace-replay",
    }

    first = asyncio.run(service.create_workspace(**arguments))
    idempotency = next(
        instance
        for repository_call in repository.add.call_args_list
        for instance in repository_call.args
        if isinstance(instance, WorkspaceCreationIdempotency)
    )
    repository.get_workspace_creation_idempotency.return_value = idempotency
    repository.get_workspace = AsyncMock(return_value=first.workspace)
    repository.get_membership = AsyncMock(
        return_value=WorkspaceMembership(
            workspace_id=first.workspace.workspace_id,
            user_id="usr_creator",
            role=WorkspaceRole.ADMIN.value,
        )
    )

    replay = asyncio.run(service.create_workspace(**arguments))

    assert replay.replayed is True
    assert replay.workspace is first.workspace
    assert replay.role is WorkspaceRole.ADMIN
    assert repository.add.call_count == 3
    field_repository.clone_published_catalog.assert_awaited_once()
    repository.get_membership.return_value = None
    with pytest.raises(WorkspacePermissionDeniedError):
        asyncio.run(service.create_workspace(**arguments))
    assert repository.add.call_count == 3
    field_repository.clone_published_catalog.assert_awaited_once()
    with pytest.raises(WorkspaceIdempotencyConflictError):
        asyncio.run(
            service.create_workspace(**{**arguments, "name": "A Different Workspace"})
        )
    assert repository.add.call_count == 3
    field_repository.clone_published_catalog.assert_awaited_once()


def test_blank_idempotency_key_is_rejected_before_authorization() -> None:
    service, repository, field_repository, organization = _workspace_creation_service(
        organization_role=OrganizationRole.OWNER
    )

    with pytest.raises(WorkspaceRequestValidationError, match="不能为空"):
        asyncio.run(
            service.create_workspace(
                organization_id=organization.organization_id,
                user_id="usr_creator",
                name="Research",
                idempotency_key="   ",
            )
        )

    repository.get_organization.assert_not_awaited()
    field_repository.clone_published_catalog.assert_not_awaited()


def test_workspace_creation_endpoint_maps_invalid_idempotency_key_to_400() -> None:
    request = _request(method="POST", cookie="")
    request.state.principal = Principal(
        auth_kind="session",
        actor_id="usr_owner",
        user_id="usr_owner",
        session_id="ses_1",
    )
    service = MagicMock(spec=WorkspaceService)
    service.create_workspace = AsyncMock(
        side_effect=WorkspaceRequestValidationError("Idempotency-Key 不能为空")
    )

    with pytest.raises(HTTPException) as error_info:
        asyncio.run(
            create_workspace_endpoint(
                organization_id="org_1",
                payload=CreateWorkspaceRequest(name="Research"),
                request=request,
                service=service,
                idempotency_key="   ",
            )
        )

    assert error_info.value.status_code == 400


def test_workspace_creation_does_not_recreate_a_deleted_idempotent_target() -> None:
    service, repository, field_repository, organization = _workspace_creation_service(
        organization_role=OrganizationRole.OWNER
    )
    arguments = {
        "organization_id": organization.organization_id,
        "user_id": "usr_creator",
        "name": "Research",
        "idempotency_key": "create-workspace-deleted-replay",
    }
    first = asyncio.run(service.create_workspace(**arguments))
    idempotency = next(
        instance
        for repository_call in repository.add.call_args_list
        for instance in repository_call.args
        if isinstance(instance, WorkspaceCreationIdempotency)
    )
    first.workspace.deleted_at = datetime.now(UTC)
    repository.get_workspace_creation_idempotency.return_value = idempotency
    repository.get_workspace = AsyncMock(return_value=first.workspace)

    with pytest.raises(WorkspaceIdempotencyConflictError, match="已被删除"):
        asyncio.run(service.create_workspace(**arguments))

    assert repository.add.call_count == 3
    field_repository.clone_published_catalog.assert_awaited_once()


def test_organization_listing_includes_an_organization_without_workspaces() -> None:
    organization = Organization(
        organization_id="org_empty",
        name="Empty Organization",
        slug="empty-organization",
    )
    membership = OrganizationMembership(
        organization_id=organization.organization_id,
        user_id="usr_owner",
        role=OrganizationRole.OWNER.value,
    )
    repository = MagicMock(spec=IdentityRepository)
    repository.list_user_organizations = AsyncMock(
        return_value=(OrganizationAccessRecord(organization, membership),)
    )
    repository.list_user_workspaces = AsyncMock(return_value=())
    service = WorkspaceService(repository, MagicMock(), _settings())

    result = asyncio.run(service.list_organizations_for_user("usr_owner"))

    assert len(result) == 1
    assert result[0].organization is organization
    assert result[0].role is OrganizationRole.OWNER
    assert result[0].can_create_workspace is True
    assert result[0].workspaces == ()


def test_organization_membership_does_not_grant_workspace_membership() -> None:
    organization = Organization(
        organization_id="org_1",
        name="Example Org",
        slug="example-org",
    )
    membership = OrganizationMembership(
        organization_id=organization.organization_id,
        user_id="usr_member",
        role=OrganizationRole.MEMBER.value,
    )
    repository = MagicMock(spec=IdentityRepository)
    repository.get_organization = AsyncMock(return_value=organization)
    repository.get_organization_membership = AsyncMock(return_value=membership)
    repository.list_organization_workspaces_for_user = AsyncMock(return_value=())
    service = WorkspaceService(repository, MagicMock(), _settings())

    access = asyncio.run(
        service.get_organization_for_user(organization.organization_id, "usr_member")
    )

    assert access.role is OrganizationRole.MEMBER
    assert access.can_create_workspace is False
    assert access.workspaces == ()


def test_organization_admin_can_rename_and_member_cannot() -> None:
    organization = Organization(
        organization_id="org_1",
        name="Before",
        slug="example-org",
    )
    membership = OrganizationMembership(
        organization_id=organization.organization_id,
        user_id="usr_admin",
        role=OrganizationRole.ADMIN.value,
    )
    repository = MagicMock(spec=IdentityRepository)
    repository.get_organization = AsyncMock(return_value=organization)
    repository.get_organization_membership = AsyncMock(return_value=membership)
    repository.list_organization_workspaces_for_user = AsyncMock(return_value=())
    repository.flush = AsyncMock()
    service = WorkspaceService(repository, MagicMock(), _settings())

    result = asyncio.run(
        service.update_organization(
            organization.organization_id,
            "usr_admin",
            name="After",
            request_id="req_update_org",
        )
    )

    assert result.organization.name == "After"
    audit = next(
        instance
        for repository_call in repository.add.call_args_list
        for instance in repository_call.args
        if isinstance(instance, OrganizationAuditLog)
    )
    assert audit.action == "organization.updated"
    assert audit.before_data["name"] == "Before"
    assert audit.after_data["name"] == "After"
    membership.role = OrganizationRole.MEMBER.value
    add_count = repository.add.call_count
    with pytest.raises(OrganizationPermissionDeniedError):
        asyncio.run(
            service.update_organization(
                organization.organization_id,
                "usr_admin",
                name="Denied",
            )
        )
    assert repository.add.call_count == add_count
    assert organization.name == "After"


def test_organization_delete_requires_owner_confirmation_and_no_workspaces() -> None:
    organization = Organization(
        organization_id="org_1",
        name="Example Org",
        slug="example-org",
    )
    membership = OrganizationMembership(
        organization_id=organization.organization_id,
        user_id="usr_owner",
        role=OrganizationRole.OWNER.value,
    )
    repository = MagicMock(spec=IdentityRepository)
    repository.get_organization = AsyncMock(return_value=organization)
    repository.get_organization_membership = AsyncMock(return_value=membership)
    repository.count_active_organization_workspaces = AsyncMock(return_value=1)
    repository.flush = AsyncMock()
    service = WorkspaceService(repository, MagicMock(), _settings())

    with pytest.raises(OrganizationConflictError, match="确认名称"):
        asyncio.run(
            service.delete_organization(
                organization.organization_id,
                "usr_owner",
                confirmation_name="Wrong",
            )
        )
    repository.count_active_organization_workspaces.assert_not_awaited()
    with pytest.raises(OrganizationConflictError, match="Workspace"):
        asyncio.run(
            service.delete_organization(
                organization.organization_id,
                "usr_owner",
                confirmation_name=organization.name,
            )
        )
    assert organization.deleted_at is None

    repository.count_active_organization_workspaces.return_value = 0
    asyncio.run(
        service.delete_organization(
            organization.organization_id,
            "usr_owner",
            confirmation_name=organization.name,
            request_id="req_delete_org",
        )
    )

    assert organization.deleted_at is not None
    audit = next(
        instance
        for repository_call in reversed(repository.add.call_args_list)
        for instance in repository_call.args
        if isinstance(instance, OrganizationAuditLog)
    )
    assert audit.action == "organization.deleted"
    assert audit.after_data["deleted_at"] == organization.deleted_at.isoformat()
    repository.flush.assert_awaited_once_with()


def test_default_organization_delete_hides_resource_from_non_member() -> None:
    organization = Organization(
        organization_id=DEFAULT_ORGANIZATION_ID,
        name="Default Organization",
        slug="default",
    )
    repository = MagicMock(spec=IdentityRepository)
    repository.get_organization = AsyncMock(return_value=organization)
    repository.get_organization_membership = AsyncMock(return_value=None)
    service = WorkspaceService(repository, MagicMock(), _settings())

    with pytest.raises(OrganizationNotFoundError):
        asyncio.run(
            service.delete_organization(
                organization.organization_id,
                "usr_outsider",
                confirmation_name=organization.name,
            )
        )

    repository.count_active_organization_workspaces.assert_not_awaited()


def test_default_workspace_cannot_be_deleted() -> None:
    workspace = Workspace(
        workspace_id=DEFAULT_WORKSPACE_ID,
        organization_id="org_default",
        name="Default Workspace",
        slug="default",
    )
    repository = MagicMock(spec=IdentityRepository)
    repository.get_workspace = AsyncMock(return_value=workspace)
    service = WorkspaceService(repository, MagicMock(), _settings())

    with pytest.raises(WorkspaceConflictError, match="默认 Workspace"):
        asyncio.run(
            service.delete_workspace(
                DEFAULT_WORKSPACE_ID,
                user_id="usr_owner",
            )
        )

    assert workspace.deleted_at is None
    repository.get_workspace.assert_not_awaited()


def test_last_active_workspace_in_an_organization_can_be_deleted() -> None:
    workspace = Workspace(
        workspace_id="ws_only",
        organization_id="org_1",
        name="Only Workspace",
        slug="only-workspace",
    )
    repository = MagicMock(spec=IdentityRepository)
    repository.get_workspace = AsyncMock(return_value=workspace)
    repository.get_organization = AsyncMock(
        return_value=Organization(
            organization_id=workspace.organization_id,
            name="Example Org",
            slug="example-org",
        )
    )
    repository.get_membership = AsyncMock(
        return_value=WorkspaceMembership(
            workspace_id=workspace.workspace_id,
            user_id="usr_owner",
            role=WorkspaceRole.OWNER.value,
        )
    )
    repository.count_active_organization_workspaces = AsyncMock(return_value=1)
    repository.flush = AsyncMock()
    service = WorkspaceService(repository, MagicMock(), _settings())

    asyncio.run(
        service.delete_workspace(
            workspace.workspace_id,
            user_id="usr_owner",
        )
    )

    assert workspace.deleted_at is not None
    repository.count_active_organization_workspaces.assert_not_awaited()
    repository.flush.assert_awaited_once_with()


def test_workspace_delete_rechecks_owner_under_lock() -> None:
    workspace = Workspace(
        workspace_id="ws_two",
        organization_id="org_1",
        name="Second Workspace",
        slug="second-workspace",
    )
    repository = MagicMock(spec=IdentityRepository)
    repository.get_workspace = AsyncMock(return_value=workspace)
    repository.get_organization = AsyncMock(
        return_value=Organization(
            organization_id=workspace.organization_id,
            name="Example Org",
            slug="example-org",
        )
    )
    repository.get_membership = AsyncMock(
        return_value=WorkspaceMembership(
            workspace_id=workspace.workspace_id,
            user_id="usr_old_owner",
            role=WorkspaceRole.ADMIN.value,
        )
    )
    repository.count_active_organization_workspaces = AsyncMock(return_value=2)
    repository.flush = AsyncMock()
    service = WorkspaceService(repository, MagicMock(), _settings())

    with pytest.raises(WorkspacePermissionDeniedError):
        asyncio.run(
            service.delete_workspace(
                workspace.workspace_id,
                user_id="usr_old_owner",
            )
        )

    assert workspace.deleted_at is None
    repository.get_membership.assert_awaited_once_with(
        workspace.workspace_id,
        "usr_old_owner",
        for_update=True,
    )
    repository.count_active_organization_workspaces.assert_not_awaited()
    repository.flush.assert_not_awaited()


def test_workspace_delete_records_a_scoped_tombstone_audit() -> None:
    workspace = Workspace(
        workspace_id="ws_two",
        organization_id="org_1",
        name="Second Workspace",
        slug="second-workspace",
    )
    repository = MagicMock(spec=IdentityRepository)
    repository.get_workspace = AsyncMock(return_value=workspace)
    repository.get_organization = AsyncMock(
        return_value=Organization(
            organization_id=workspace.organization_id,
            name="Example Org",
            slug="example-org",
        )
    )
    repository.get_membership = AsyncMock(
        return_value=WorkspaceMembership(
            workspace_id=workspace.workspace_id,
            user_id="usr_owner",
            role=WorkspaceRole.OWNER.value,
        )
    )
    repository.count_active_organization_workspaces = AsyncMock(return_value=2)
    repository.flush = AsyncMock()
    audit_repository = MagicMock(spec=AuditLogRepository)
    service = WorkspaceService(
        repository,
        MagicMock(),
        _settings(),
        audit_repository,
    )

    asyncio.run(
        service.delete_workspace(
            workspace.workspace_id,
            user_id="usr_owner",
            request_id="req_2",
        )
    )

    assert workspace.deleted_at is not None
    repository.set_workspace_scope.assert_called_once_with(workspace.workspace_id)
    call_kwargs = audit_repository.record_workspace_deleted.call_args.kwargs
    assert call_kwargs == {
        "workspace_id": workspace.workspace_id,
        "organization_id": workspace.organization_id,
        "name": workspace.name,
        "actor_id": "usr_owner",
        "deleted_at": workspace.deleted_at,
        "request_id": "req_2",
    }
    repository.flush.assert_awaited_once_with()


def _workspace_transfer_service(
    *,
    target_status: str,
) -> tuple[
    WorkspaceService,
    MagicMock,
    WorkspaceMembership,
    WorkspaceMembership,
]:
    current = WorkspaceMembership(
        workspace_id="ws_1",
        user_id="usr_owner",
        role=WorkspaceRole.OWNER.value,
    )
    target = WorkspaceMembership(
        workspace_id="ws_1",
        user_id="usr_disabled",
        role=WorkspaceRole.ADMIN.value,
    )
    disabled_user = User(
        user_id=target.user_id,
        email="disabled@example.com",
        email_normalized="disabled@example.com",
        display_name="Target User",
        status=target_status,
    )
    repository = MagicMock(spec=IdentityRepository)
    repository.get_membership = AsyncMock(side_effect=(current, target))
    repository.get_user = AsyncMock(return_value=disabled_user)
    repository.flush = AsyncMock()
    service = WorkspaceService(repository, MagicMock(), _settings())
    return service, repository, current, target


def test_workspace_ownership_cannot_transfer_to_disabled_user() -> None:
    service, repository, current, target = _workspace_transfer_service(
        target_status="disabled"
    )

    with pytest.raises(WorkspaceConflictError, match="已禁用"):
        asyncio.run(
            service.transfer_ownership(
                "ws_1",
                current_owner_user_id=current.user_id,
                target_user_id=target.user_id,
            )
        )

    assert current.role == WorkspaceRole.OWNER.value
    assert target.role == WorkspaceRole.ADMIN.value
    repository.flush.assert_not_awaited()


def test_workspace_ownership_transfer_updates_both_roles_under_locks() -> None:
    service, repository, current, target = _workspace_transfer_service(
        target_status="active"
    )

    asyncio.run(
        service.transfer_ownership(
            "ws_1",
            current_owner_user_id=current.user_id,
            target_user_id=target.user_id,
        )
    )

    assert current.role == WorkspaceRole.ADMIN.value
    assert target.role == WorkspaceRole.OWNER.value
    assert repository.get_membership.await_args_list == [
        call("ws_1", current.user_id, for_update=True),
        call("ws_1", target.user_id, for_update=True),
    ]
    repository.get_user.assert_awaited_once_with(
        target.user_id,
        for_update=True,
    )
    repository.flush.assert_awaited_once_with()


def test_workspace_invitation_is_reissued_with_atomic_database_upsert() -> None:
    invitation = WorkspaceInvitation(
        invitation_id="inv_existing",
        workspace_id="ws_1",
        email_normalized="member@example.com",
        role="reviewer",
        token_hash="old-token-hash",
        invited_by_user_id="usr_owner",
        expires_at=datetime.now(UTC) + timedelta(days=1),
    )
    repository = MagicMock(spec=IdentityRepository)
    repository.get_user_by_email = AsyncMock(return_value=None)
    repository.upsert_invitation = AsyncMock(return_value=invitation)
    field_repository = MagicMock()
    service = WorkspaceService(repository, field_repository, _settings())

    result = asyncio.run(
        service.invite_member(
            "ws_1",
            email="Member@Example.COM",
            role=WorkspaceRole.REVIEWER,
            invited_by_user_id="usr_owner",
        )
    )

    assert result.invitation is invitation
    upsert = repository.upsert_invitation.await_args.kwargs
    assert upsert["workspace_id"] == "ws_1"
    assert upsert["email_normalized"] == "member@example.com"
    assert upsert["role"] == "reviewer"
    assert upsert["token_hash"] == hash_secret(result.token)


def test_accept_invitation_locks_normalized_email_before_account_lookup() -> None:
    invitation = WorkspaceInvitation(
        invitation_id="inv_1",
        workspace_id="ws_1",
        email_normalized="member@example.com",
        role="reviewer",
        token_hash=hash_secret("invitation-token"),
        invited_by_user_id="usr_owner",
        expires_at=datetime.now(UTC) + timedelta(days=1),
    )
    workspace = Workspace(
        workspace_id="ws_1",
        organization_id="org_1",
        name="One",
        slug="one",
    )
    repository = MagicMock(spec=IdentityRepository)
    repository.get_invitation_by_token_hash = AsyncMock(return_value=invitation)
    repository.get_workspace = AsyncMock(return_value=workspace)
    repository.lock_email_identity = AsyncMock()
    repository.get_user_by_email = AsyncMock(return_value=None)
    repository.flush = AsyncMock()

    async def get_membership_after_account_dependencies(
        workspace_id: str,
        user_id: str,
        *,
        for_update: bool = False,
    ) -> None:
        assert workspace_id == "ws_1"
        assert user_id.startswith("usr_")
        assert for_update is True
        assert repository.flush.await_count == 3
        return None

    repository.get_membership = AsyncMock(
        side_effect=get_membership_after_account_dependencies
    )
    repository.get_organization_membership = AsyncMock(return_value=None)
    service = AuthService(repository, PasswordHasher(), _settings())

    asyncio.run(
        service.accept_invitation(
            token="invitation-token",
            password="a-secure-password",
            display_name="Member",
        )
    )

    repository.lock_email_identity.assert_awaited_once_with(
        "member@example.com"
    )
    assert repository.flush.await_count == 3
    dependency_calls = repository.add.call_args_list[:3]
    assert all(len(item.args) == 1 for item in dependency_calls)
    assert isinstance(dependency_calls[0].args[0], User)
    assert isinstance(dependency_calls[1].args[0], AuthIdentity)
    assert isinstance(
        dependency_calls[2].args[0], LocalPasswordCredential
    )
    assert invitation.accepted_at is not None


def _invitation(
    *,
    invitation_id: str = "inv_1",
    email: str = "member@example.com",
    accepted_at: datetime | None = None,
    revoked_at: datetime | None = None,
    expires_in: timedelta = timedelta(days=1),
) -> WorkspaceInvitation:
    invitation = WorkspaceInvitation(
        invitation_id=invitation_id,
        workspace_id="ws_1",
        email_normalized=email,
        role="reviewer",
        token_hash=hash_secret("old-token"),
        invited_by_user_id="usr_owner",
        expires_at=datetime.now(UTC) + expires_in,
        accepted_at=accepted_at,
        revoked_at=revoked_at,
    )
    invitation.send_count = 1
    invitation.last_sent_at = datetime.now(UTC)
    return invitation


def _invite_link(
    *,
    role: str = "viewer",
    max_uses: int | None = None,
    used_count: int = 0,
    revoked_at: datetime | None = None,
    expires_at: datetime | None = None,
) -> WorkspaceInviteLink:
    return WorkspaceInviteLink(
        invite_link_id="ilk_1",
        workspace_id="ws_1",
        label="秋招宣讲",
        code_hash=hash_secret("invite-code"),
        code_prefix="il_preview_00000",
        role=role,
        max_uses=max_uses,
        used_count=used_count,
        revoked_at=revoked_at,
        expires_at=expires_at,
        created_by_user_id="usr_owner",
    )


def test_invitation_and_invite_link_status_read_from_one_place() -> None:
    now = datetime.now(UTC)

    assert invitation_status(_invitation(), now=now) == "pending"
    assert invitation_status(_invitation(accepted_at=now), now=now) == "accepted"
    assert invitation_status(_invitation(revoked_at=now), now=now) == "revoked"
    assert (
        invitation_status(_invitation(expires_in=-timedelta(minutes=1)), now=now)
        == "expired"
    )
    # 已接受压过已撤销：撤销接口本来就拒绝动已接受的邀请，反过来显示会让
    # 「谁已经在工作区里」这件事说不清。
    assert (
        invitation_status(_invitation(accepted_at=now, revoked_at=now), now=now)
        == "accepted"
    )

    assert invite_link_status(_invite_link(), now=now) == "active"
    assert invite_link_status(_invite_link(revoked_at=now), now=now) == "revoked"
    assert (
        invite_link_status(
            _invite_link(expires_at=now - timedelta(minutes=1)), now=now
        )
        == "expired"
    )
    assert (
        invite_link_status(_invite_link(max_uses=2, used_count=2), now=now)
        == "exhausted"
    )


def test_batch_invitation_skips_conflicts_without_dropping_the_rest() -> None:
    member = User(
        user_id="usr_member",
        email="taken@example.com",
        email_normalized="taken@example.com",
        display_name="Taken",
    )

    async def get_user_by_email(email: str, *, for_update: bool = False) -> User | None:
        return member if email == "taken@example.com" else None

    repository = MagicMock(spec=IdentityRepository)
    repository.get_user_by_email = AsyncMock(side_effect=get_user_by_email)
    repository.get_membership = AsyncMock(return_value=MagicMock())
    repository.upsert_invitation = AsyncMock(
        side_effect=lambda **kwargs: _invitation(
            invitation_id=kwargs["invitation_id"],
            email=kwargs["email_normalized"],
        )
    )
    service = WorkspaceService(repository, MagicMock(), _settings())

    outcomes = asyncio.run(
        service.invite_members(
            "ws_1",
            emails=[
                "First@Example.com",
                "taken@example.com",
                "first@example.com",
            ],
            role=WorkspaceRole.ANALYST,
            invited_by_user_id="usr_owner",
        )
    )

    assert [outcome.email for outcome in outcomes] == [
        "first@example.com",
        "taken@example.com",
        "first@example.com",
    ]
    assert [outcome.issued for outcome in outcomes] == [True, False, False]
    assert outcomes[1].reason == "该用户已经是 Workspace 成员"
    # 同一批里的重复必须被拦下：邮箱在工作区内唯一，第二次会覆盖第一次的令牌，
    # 而管理员手上却握着两条链接。
    assert outcomes[2].reason == "本次名单中重复出现"
    assert repository.upsert_invitation.await_count == 1


def test_resend_rotates_the_token_and_undoes_a_revocation() -> None:
    invitation = _invitation(revoked_at=datetime.now(UTC))
    invitation.expires_at = datetime.now(UTC) + timedelta(minutes=1)
    previous_hash = invitation.token_hash
    repository = MagicMock(spec=IdentityRepository)
    repository.get_invitation = AsyncMock(return_value=invitation)
    repository.flush = AsyncMock()
    service = WorkspaceService(repository, MagicMock(), _settings())

    issued = asyncio.run(
        service.resend_invitation(
            "ws_1",
            "inv_1",
            invited_by_user_id="usr_admin",
        )
    )

    assert invitation.token_hash == hash_secret(issued.token)
    assert invitation.token_hash != previous_hash
    assert invitation.revoked_at is None
    assert invitation.send_count == 2
    assert invitation.invited_by_user_id == "usr_admin"
    assert invitation.expires_at > datetime.now(UTC) + timedelta(days=1)
    repository.get_invitation.assert_awaited_once_with(
        "ws_1", "inv_1", for_update=True
    )


def test_accepted_invitations_can_be_neither_resent_nor_revoked() -> None:
    invitation = _invitation(accepted_at=datetime.now(UTC))
    repository = MagicMock(spec=IdentityRepository)
    repository.get_invitation = AsyncMock(return_value=invitation)
    repository.flush = AsyncMock()
    service = WorkspaceService(repository, MagicMock(), _settings())

    with pytest.raises(WorkspaceConflictError):
        asyncio.run(
            service.resend_invitation(
                "ws_1", "inv_1", invited_by_user_id="usr_admin"
            )
        )
    with pytest.raises(WorkspaceConflictError):
        asyncio.run(service.revoke_invitation("ws_1", "inv_1"))

    assert invitation.revoked_at is None


def test_accept_invitation_refuses_a_revoked_invitation() -> None:
    invitation = _invitation(revoked_at=datetime.now(UTC))
    repository = MagicMock(spec=IdentityRepository)
    repository.get_invitation_by_token_hash = AsyncMock(return_value=invitation)
    repository.get_workspace = AsyncMock(return_value=None)
    service = AuthService(repository, PasswordHasher(), _settings())

    with pytest.raises(InvitationError):
        asyncio.run(
            service.accept_invitation(
                token="old-token",
                password="a-secure-password",
                display_name="Member",
            )
        )

    # 撤销必须在查 Workspace 之前就把人挡下来，否则「已撤销」只是个显示状态。
    repository.get_workspace.assert_not_awaited()


def test_invite_links_never_mint_owners_or_admins() -> None:
    repository = MagicMock(spec=IdentityRepository)
    repository.flush = AsyncMock()
    service = WorkspaceService(repository, MagicMock(), _settings())

    for role in (WorkspaceRole.OWNER, WorkspaceRole.ADMIN):
        with pytest.raises(WorkspaceConflictError):
            asyncio.run(
                service.create_invite_link(
                    "ws_1",
                    label="秋招宣讲",
                    role=role,
                    max_uses=None,
                    expires_at=None,
                    created_by_user_id="usr_owner",
                )
            )
    repository.add.assert_not_called()


def test_create_invite_link_issues_a_one_time_code() -> None:
    repository = MagicMock(spec=IdentityRepository)
    repository.flush = AsyncMock()
    service = WorkspaceService(repository, MagicMock(), _settings())
    expires_at = datetime.now(UTC) + timedelta(days=7)

    issued = asyncio.run(
        service.create_invite_link(
            "ws_1",
            label="  秋招宣讲  ",
            role=WorkspaceRole.VIEWER,
            max_uses=30,
            expires_at=expires_at,
            created_by_user_id="usr_owner",
        )
    )

    assert issued.code.startswith("il_")
    assert issued.invite_link.label == "秋招宣讲"
    assert issued.invite_link.role == WorkspaceRole.VIEWER.value
    assert issued.invite_link.max_uses == 30
    assert issued.invite_link.expires_at == expires_at
    assert issued.invite_link.code_prefix == issued.code[:16]
    assert issued.invite_link.code_hash == hash_secret(issued.code)
    repository.add.assert_called_once_with(issued.invite_link)
    repository.flush.assert_awaited_once()


def test_rotating_a_revoked_invite_link_is_refused() -> None:
    invite_link = _invite_link(revoked_at=datetime.now(UTC))
    repository = MagicMock(spec=IdentityRepository)
    repository.get_invite_link = AsyncMock(return_value=invite_link)
    repository.flush = AsyncMock()
    service = WorkspaceService(repository, MagicMock(), _settings())

    with pytest.raises(WorkspaceConflictError):
        asyncio.run(service.rotate_invite_link("ws_1", "ilk_1"))

    assert invite_link.code_hash == hash_secret("invite-code")

    repository.get_invite_link = AsyncMock(return_value=None)
    with pytest.raises(WorkspaceNotFoundError):
        asyncio.run(service.rotate_invite_link("ws_1", "missing"))


def _join_repository(invite_link: WorkspaceInviteLink) -> MagicMock:
    workspace = Workspace(
        workspace_id="ws_1",
        organization_id="org_1",
        name="One",
        slug="one",
    )
    repository = MagicMock(spec=IdentityRepository)
    repository.get_invite_link_by_code_hash = AsyncMock(return_value=invite_link)
    repository.get_workspace = AsyncMock(return_value=workspace)
    repository.lock_email_identity = AsyncMock()
    repository.get_user_by_email = AsyncMock(return_value=None)
    repository.get_membership = AsyncMock(return_value=None)
    repository.get_organization_membership = AsyncMock(return_value=None)
    repository.flush = AsyncMock()
    return repository


def test_join_via_invite_link_claims_a_seat_under_the_row_lock() -> None:
    invite_link = _invite_link(max_uses=1)
    repository = _join_repository(invite_link)
    service = AuthService(repository, PasswordHasher(), _settings())

    asyncio.run(
        service.join_via_invite_link(
            code="invite-code",
            email="Newcomer@Example.COM",
            password="a-secure-password",
            display_name="Newcomer",
        )
    )

    assert invite_link.used_count == 1
    assert invite_link.last_used_at is not None
    # 名额判断必须发生在行锁之内，否则最后一个位置会被两个人同时抢到。
    repository.get_invite_link_by_code_hash.assert_awaited_once_with(
        hash_secret("invite-code"), for_update=True
    )
    repository.lock_email_identity.assert_awaited_once_with("newcomer@example.com")

    with pytest.raises(InvitationError):
        asyncio.run(
            service.join_via_invite_link(
                code="invite-code",
                email="second@example.com",
                password="a-secure-password",
                display_name="Second",
            )
        )
    assert invite_link.used_count == 1


def test_rejoining_as_an_existing_member_does_not_spend_a_seat() -> None:
    invite_link = _invite_link(max_uses=5)
    repository = _join_repository(invite_link)
    member = User(
        user_id="usr_member",
        email="member@example.com",
        email_normalized="member@example.com",
        display_name="Member",
        status="active",
    )
    identity = AuthIdentity(
        identity_id="idn_member",
        user_id="usr_member",
        provider="local",
        subject="member@example.com",
        email_at_link="member@example.com",
    )
    hasher = PasswordHasher()
    credential = LocalPasswordCredential(
        identity_id="idn_member",
        password_hash=hasher.hash("a-secure-password"),
        password_changed_at=datetime.now(UTC),
    )
    repository.get_user_by_email = AsyncMock(return_value=member)
    repository.get_local_login_by_user_id = AsyncMock(
        return_value=LocalLoginRecord(
            user=member, identity=identity, credential=credential
        )
    )
    repository.get_membership = AsyncMock(
        return_value=WorkspaceMembership(
            workspace_id="ws_1",
            user_id="usr_member",
            role="viewer",
        )
    )
    service = AuthService(repository, hasher, _settings())

    asyncio.run(
        service.join_via_invite_link(
            code="invite-code",
            email="member@example.com",
            password="a-secure-password",
            display_name="Member",
        )
    )

    assert invite_link.used_count == 0
    assert invite_link.last_used_at is None


def test_join_via_invite_link_requires_the_existing_account_password() -> None:
    invite_link = _invite_link()
    repository = _join_repository(invite_link)
    hasher = PasswordHasher()
    member = User(
        user_id="usr_member",
        email="member@example.com",
        email_normalized="member@example.com",
        display_name="Member",
        status="active",
    )
    identity = AuthIdentity(
        identity_id="idn_member",
        user_id="usr_member",
        provider="local",
        subject="member@example.com",
        email_at_link="member@example.com",
    )
    credential = LocalPasswordCredential(
        identity_id="idn_member",
        password_hash=hasher.hash("the-real-password"),
        password_changed_at=datetime.now(UTC),
    )
    repository.get_user_by_email = AsyncMock(return_value=member)
    repository.get_local_login_by_user_id = AsyncMock(
        return_value=LocalLoginRecord(
            user=member, identity=identity, credential=credential
        )
    )
    service = AuthService(repository, hasher, _settings())

    # 否则任何拿到群发链接的人，都能用一个已存在的邮箱把自己塞进工作区。
    with pytest.raises(InvalidCredentialsError):
        asyncio.run(
            service.join_via_invite_link(
                code="invite-code",
                email="member@example.com",
                password="a-guessed-password",
                display_name="Impostor",
            )
        )
    assert invite_link.used_count == 0


def test_invite_link_preview_hides_why_a_code_is_unusable() -> None:
    repository = MagicMock(spec=IdentityRepository)
    repository.get_workspace = AsyncMock(return_value=None)
    service = AuthService(repository, PasswordHasher(), _settings())

    unusable = [
        None,
        _invite_link(revoked_at=datetime.now(UTC)),
        _invite_link(expires_at=datetime.now(UTC) - timedelta(minutes=1)),
        _invite_link(max_uses=1, used_count=1),
    ]
    messages = set()
    for invite_link in unusable:
        repository.get_invite_link_by_code_hash = AsyncMock(return_value=invite_link)
        with pytest.raises(InvitationError) as error:
            asyncio.run(service.preview_invite_link(code="invite-code"))
        messages.add(str(error.value))

    # 四种失效原因回同一句话：区分它们等于给爆破者一个「码对不对」的判据。
    assert messages == {"邀请码无效或已失效"}


def test_runtime_openapi_exposes_auth_schemes_and_server_side_actors() -> None:
    schema = create_app().openapi()
    security_schemes = schema["components"]["securitySchemes"]

    assert security_schemes["SessionCookie"] == {
        "type": "apiKey",
        "in": "cookie",
        "name": "artifex_session",
        "description": "浏览器登录后签发的 HttpOnly 服务端会话 Cookie",
    }
    assert security_schemes["ApiKeyBearer"]["scheme"] == "bearer"
    assert security_schemes["WorkspaceHeader"]["name"] == "X-Workspace-ID"
    assert schema["paths"]["/api/v1/auth/login"]["post"].get("security") is None
    assert "429" in schema["paths"]["/api/v1/auth/login"]["post"]["responses"]
    assert schema["paths"]["/api/v1/auth/me"]["get"]["security"] == [
        {"SessionCookie": []}
    ]
    assert schema["components"]["schemas"]["CurrentUserData"]["properties"][
        "auth_kind"
    ]["enum"] == ["session", "development"]
    workspace_access_schema = schema["components"]["schemas"][
        "WorkspaceAccessItem"
    ]
    assert "reviewer_can_run_agent" in workspace_access_schema["required"]
    assert workspace_access_schema["properties"]["reviewer_can_run_agent"] == {
        "type": "boolean",
        "title": "Reviewer Can Run Agent",
    }
    assert schema["paths"]["/api/v1/data-sources"]["get"]["security"] == [
        {"SessionCookie": [], "WorkspaceHeader": []},
        {"ApiKeyBearer": [], "WorkspaceHeader": []},
    ]
    assert schema["paths"]["/api/v1/workspaces/{workspace_id}"]["patch"][
        "security"
    ] == [{"SessionCookie": []}]
    create_workspace_operation = schema["paths"][
        "/api/v1/organizations/{organization_id}/workspaces"
    ]["post"]
    assert create_workspace_operation["security"] == [{"SessionCookie": []}]
    assert {
        parameter["name"]: (parameter["in"], parameter.get("required", False))
        for parameter in create_workspace_operation["parameters"]
    } == {
        "organization_id": ("path", True),
        "Idempotency-Key": ("header", True),
    }
    assert set(create_workspace_operation["responses"]) >= {
        "201",
        "400",
        "401",
        "403",
        "404",
        "409",
    }
    assert schema["components"]["schemas"]["LoginRequest"][
        "additionalProperties"
    ] is False
    assert schema["components"]["schemas"]["AssignableWorkspaceRole"][
        "enum"
    ] == ["admin", "data_manager", "reviewer", "analyst", "viewer"]
    assert schema["components"]["schemas"]["ApiKeyRole"]["enum"] == [
        "data_manager",
        "reviewer",
        "analyst",
        "viewer",
    ]
    assert "ReviewTransitionRequest" not in schema["components"]["schemas"]
    assert "/api/v1/review-items" not in schema["paths"]
    assert "/api/v1/resume-skill-candidates" not in schema["paths"]
    assert "ArchiveResponse" in schema["components"]["schemas"]


def _settings(**overrides: object) -> Settings:
    values: dict[str, object] = {
        "auth_mode": "required",
        "auth_dev_workspace_id": "ws_default",
        "auth_dev_organization_id": "org_default",
        "auth_session_cookie_name": "artifex_session",
        "auth_session_ttl_seconds": 12 * 60 * 60,
        "auth_bootstrap_session_ttl_seconds": 15 * 60,
        "auth_invitation_ttl_seconds": 7 * 24 * 60 * 60,
    }
    values.update(overrides)
    return Settings.model_construct(**values)


def _request(
    *,
    method: str,
    cookie: str,
    csrf_token: str | None = None,
    authorization: str | None = None,
    workspace_id: str | None = None,
    path_workspace_id: str | None = None,
    client_host: str = "127.0.0.1",
    forwarded_for: str | None = None,
) -> Request:
    headers: list[tuple[bytes, bytes]] = []
    if forwarded_for is not None:
        headers.append((b"x-forwarded-for", forwarded_for.encode("ascii")))
    if cookie:
        headers.append((b"cookie", cookie.encode("ascii")))
    if csrf_token is not None:
        headers.append((b"x-csrf-token", csrf_token.encode("ascii")))
    if authorization is not None:
        headers.append((b"authorization", authorization.encode("ascii")))
    if workspace_id is not None:
        headers.append((b"x-workspace-id", workspace_id.encode("ascii")))
    return Request(
        {
            "type": "http",
            "method": method,
            "path": "/api/v1/auth/logout",
            "headers": headers,
            "client": (client_host, 50000),
            "path_params": (
                {"workspace_id": path_workspace_id}
                if path_workspace_id is not None
                else {}
            ),
        }
    )


def _websocket(
    *,
    cookie: str = "",
    origin: str = "http://example.test",
    authorization: str | None = None,
) -> WebSocket:
    headers: list[tuple[bytes, bytes]] = [
        (b"host", b"example.test"),
        (b"origin", origin.encode("ascii")),
    ]
    if cookie:
        headers.append((b"cookie", cookie.encode("ascii")))
    if authorization is not None:
        headers.append((b"authorization", authorization.encode("ascii")))

    async def receive() -> dict[str, str]:
        return {"type": "websocket.disconnect"}

    async def send(_message: object) -> None:
        return None

    return WebSocket(
        {
            "type": "websocket",
            "scheme": "ws",
            "path": "/api/v1/agent/events",
            "query_string": b"workspace_id=ws_1",
            "headers": headers,
            "client": ("127.0.0.1", 50000),
            "server": ("example.test", 80),
            "subprotocols": [],
        },
        receive=receive,
        send=send,
    )


def _data_source(source_id: str, workspace_id: str) -> DataSource:
    return DataSource(
        source_id=source_id,
        workspace_id=workspace_id,
        name=source_id,
        source_type="manual",
        trust_level="medium",
    )
