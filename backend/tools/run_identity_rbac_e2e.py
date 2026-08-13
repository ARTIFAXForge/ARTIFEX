"""Run the account, Organization, Workspace, and RBAC HTTP E2E on PostgreSQL.

The target may be an existing non-production database. An existing owner logs
in, creates an isolated run namespace, and invites six new accounts covering all
Workspace roles. The tool always removes rows created by the run in ``finally``
and verifies targeted zero residue. It never truncates a table or deletes rows
by a fuzzy name match.

Run from ``backend/`` with operator credentials supplied through the process
environment (the password is intentionally not accepted as a CLI argument)::

    ARTIFEX_E2E_OPERATOR_EMAIL=owner@example.com \
    ARTIFEX_E2E_OPERATOR_PASSWORD='...' \
      uv run python tools/run_identity_rbac_e2e.py -y

The report never includes operator credentials, generated passwords, session
cookies, invitation tokens, CSRF tokens, or API Key plaintext.
"""

from __future__ import annotations

import argparse
from collections.abc import Mapping, Sequence
from contextlib import redirect_stderr, redirect_stdout
from dataclasses import asdict, dataclass, field
from datetime import datetime
import io
import json
import os
from pathlib import Path
import secrets
import sys
import time
from typing import Any
from uuid import uuid4

from alembic.config import Config as AlembicConfig
from alembic.script import ScriptDirectory
from fastapi import FastAPI
from fastapi.testclient import TestClient
import psycopg
from psycopg import sql

from artifex.core.settings import Settings
from artifex.identity.permissions import (
    ApiKeyRole,
    Permission,
    WorkspaceRole,
)
from artifex.identity.security import hash_secret, normalize_email
from artifex.models.base import DEFAULT_WORKSPACE_ID


BACKEND_ROOT = Path(__file__).resolve().parents[1]
REPOSITORY_ROOT = BACKEND_ROOT.parent
DEFAULT_OUTPUT_ROOT = REPOSITORY_ROOT / "outputs" / "identity-rbac-e2e"
PRODUCTION_ENVIRONMENTS = frozenset({"production", "prod"})
LOCAL_POSTGRES_HOSTS = frozenset({"127.0.0.1", "::1", "localhost"})
TEST_DATABASE_MARKERS = ("e2e", "test")
OPERATOR_EMAIL_ENV = "ARTIFEX_E2E_OPERATOR_EMAIL"
OPERATOR_PASSWORD_ENV = "ARTIFEX_E2E_OPERATOR_PASSWORD"
TESTCLIENT_IP_THROTTLE_KEY = hash_secret("ip:testclient")
ROLE_ORDER = tuple(WorkspaceRole)
API_KEY_ROLE_ORDER = tuple(ApiKeyRole)
_UNSET = object()


EXPECTED_ROLE_PERMISSIONS: dict[WorkspaceRole, frozenset[Permission]] = {
    WorkspaceRole.OWNER: frozenset(Permission),
    WorkspaceRole.ADMIN: frozenset(Permission)
    - {Permission.WORKSPACE_DELETE, Permission.WORKSPACE_TRANSFER},
    WorkspaceRole.DATA_MANAGER: frozenset(
        {
            Permission.WORKSPACE_READ,
            Permission.DATA_READ,
            Permission.DATA_MANAGE,
            Permission.CATALOG_READ,
            Permission.CATALOG_EDIT,
            Permission.KNOWLEDGE_REBUILD,
            Permission.ANALYSIS_RUN,
            Permission.AGENT_RUN,
        }
    ),
    WorkspaceRole.REVIEWER: frozenset(
        {
            Permission.WORKSPACE_READ,
            Permission.DATA_READ,
            Permission.CATALOG_READ,
            Permission.CATALOG_REVIEW,
            Permission.ANALYSIS_RUN,
        }
    ),
    WorkspaceRole.ANALYST: frozenset(
        {
            Permission.WORKSPACE_READ,
            Permission.DATA_READ,
            Permission.CATALOG_READ,
            Permission.ANALYSIS_RUN,
            Permission.AGENT_RUN,
        }
    ),
    WorkspaceRole.VIEWER: frozenset(
        {
            Permission.WORKSPACE_READ,
            Permission.DATA_READ,
            Permission.CATALOG_READ,
        }
    ),
}


@dataclass(frozen=True, slots=True)
class PermissionProbe:
    permission: Permission
    method: str
    path: str
    allowed_status: int
    workspace_header: bool = False
    csrf: bool = False
    json_body: object = _UNSET


PERMISSION_PROBES = (
    PermissionProbe(
        Permission.WORKSPACE_READ,
        "GET",
        "/api/v1/workspaces/{workspace_id}",
        200,
    ),
    PermissionProbe(
        Permission.WORKSPACE_CONFIGURE,
        "PATCH",
        "/api/v1/workspaces/{workspace_id}",
        400,
        csrf=True,
        json_body={"unexpected": True},
    ),
    PermissionProbe(
        Permission.WORKSPACE_TRANSFER,
        "POST",
        "/api/v1/workspaces/{workspace_id}/transfer",
        400,
        csrf=True,
        json_body={},
    ),
    PermissionProbe(
        Permission.MEMBER_MANAGE,
        "GET",
        "/api/v1/workspaces/{workspace_id}/members",
        200,
    ),
    PermissionProbe(
        Permission.DATA_READ,
        "GET",
        "/api/v1/data-sources?page_size=1",
        200,
        workspace_header=True,
    ),
    PermissionProbe(
        Permission.DATA_MANAGE,
        "POST",
        "/api/v1/data-sources",
        400,
        workspace_header=True,
        csrf=True,
        json_body={},
    ),
    PermissionProbe(
        Permission.CATALOG_READ,
        "GET",
        "/api/v1/fields?page_size=1",
        200,
        workspace_header=True,
    ),
    PermissionProbe(
        Permission.CATALOG_EDIT,
        "POST",
        "/api/v1/fields",
        400,
        workspace_header=True,
        csrf=True,
        json_body={},
    ),
    PermissionProbe(
        Permission.CATALOG_REVIEW,
        "POST",
        "/api/v1/resume-skill-candidates/e2e_missing/reject",
        400,
        workspace_header=True,
        csrf=True,
        json_body={},
    ),
    PermissionProbe(
        Permission.KNOWLEDGE_REBUILD,
        "POST",
        "/api/v1/graphs/snapshots",
        400,
        workspace_header=True,
        csrf=True,
        json_body={"label": "x" * 201},
    ),
    PermissionProbe(
        Permission.ANALYSIS_RUN,
        "POST",
        "/api/v1/matches",
        400,
        workspace_header=True,
        csrf=True,
        json_body={},
    ),
    PermissionProbe(
        Permission.AGENT_RUN,
        "POST",
        "/api/v1/agent/sessions",
        400,
        workspace_header=True,
        csrf=True,
        json_body={"title": "x" * 201},
    ),
    PermissionProbe(
        Permission.AUDIT_READ,
        "GET",
        "/api/v1/audit-logs?page_size=1",
        200,
        workspace_header=True,
    ),
    PermissionProbe(
        Permission.API_KEY_MANAGE,
        "GET",
        "/api/v1/workspaces/{workspace_id}/api-keys",
        200,
    ),
)


class IdentityRbacE2EError(RuntimeError):
    """A redaction-safe, user-actionable identity E2E failure."""


@dataclass(slots=True)
class Actor:
    role: WorkspaceRole
    email: str
    display_name: str
    user_id: str
    password: str = field(repr=False)
    session_cookie: str = field(repr=False)
    csrf_token: str = field(repr=False)


@dataclass(frozen=True, slots=True)
class ApiKeyActor:
    role: ApiKeyRole
    api_key_id: str
    token: str = field(repr=False)


@dataclass(frozen=True, slots=True)
class CheckResult:
    operation: str
    status_code: int
    expected_status: int
    outcome: str
    error_code: str | None = None


@dataclass(frozen=True, slots=True)
class DatabaseState:
    migration_revision: str
    users: int
    organizations: int
    workspaces_total: int
    workspaces_active: int
    organization_memberships: int
    workspace_memberships: int
    auth_sessions: int
    auth_login_throttles: int
    invitations: int
    accepted_invitations: int
    api_keys: int
    revoked_api_keys: int
    audit_logs: int
    bootstrap_credentials: int
    occupation_fields_total: int
    published_default_fields: int


@dataclass(frozen=True, slots=True)
class ThrottleSnapshot:
    throttle_key: str
    attempt_count: int
    window_started_at: datetime
    blocked_until: datetime | None
    updated_at: datetime


@dataclass(frozen=True, slots=True)
class OperatorSnapshot:
    user_id: str
    email_normalized: str
    status: str
    identity_id: str
    last_login_at: datetime | None
    throttles: tuple[ThrottleSnapshot, ...]


@dataclass(frozen=True, slots=True)
class PlannedOrganization:
    key: str
    organization_name: str
    workspace_name: str


@dataclass(slots=True)
class RunArtifacts:
    run_id: str
    started_at: datetime
    planned_user_emails: dict[WorkspaceRole, str]
    planned_organizations: dict[str, PlannedOrganization]
    request_ids: set[str] = field(default_factory=set)
    session_token_hashes: set[str] = field(default_factory=set)
    throttle_keys: set[str] = field(default_factory=set)
    created_user_ids: dict[str, str] = field(default_factory=dict)
    created_organization_ids: dict[str, str] = field(default_factory=dict)
    created_workspace_ids: dict[str, str] = field(default_factory=dict)
    invitation_ids: set[str] = field(default_factory=set)
    api_key_ids: set[str] = field(default_factory=set)

    @classmethod
    def plan(cls, run_id: str) -> RunArtifacts:
        run_slug = run_id.casefold()
        return cls(
            run_id=run_id,
            started_at=datetime.now().astimezone(),
            planned_user_emails={
                role: f"e2e.{run_slug}.{role.value}@example.com"
                for role in ROLE_ORDER
            },
            planned_organizations={
                key: PlannedOrganization(
                    key=key,
                    organization_name=f"E2E {label} Organization {run_id}",
                    workspace_name=f"E2E {label} Workspace {run_id}",
                )
                for key, label in (
                    ("seed", "Seed"),
                    ("primary", "Primary"),
                    ("secondary", "Secondary"),
                    ("viewer", "Viewer"),
                )
            },
        )

    def report_summary(self) -> dict[str, Any]:
        return {
            "planned_accounts": len(self.planned_user_emails),
            "planned_organizations": len(self.planned_organizations),
            "captured_user_ids": len(self.created_user_ids),
            "captured_organization_ids": len(self.created_organization_ids),
            "captured_workspace_ids": len(self.created_workspace_ids),
            "captured_invitation_ids": len(self.invitation_ids),
            "captured_api_key_ids": len(self.api_key_ids),
            "captured_session_tokens": len(self.session_token_hashes),
            "captured_request_ids": len(self.request_ids),
        }


@dataclass(frozen=True, slots=True)
class CleanupResult:
    status: str
    deleted_rows: dict[str, int]
    verified_zero_residue: bool
    operator_state_restored: bool


class ApiDriver:
    """Call TestClient with explicit credentials and retain no secrets."""

    def __init__(
        self,
        client: TestClient,
        settings: Settings,
        artifacts: RunArtifacts,
    ) -> None:
        self._client = client
        self._settings = settings
        self._artifacts = artifacts
        self._request_counter = 0
        self.checks: list[CheckResult] = []

    @property
    def settings(self) -> Settings:
        return self._settings

    @property
    def artifacts(self) -> RunArtifacts:
        return self._artifacts

    def request(
        self,
        operation: str,
        method: str,
        path: str,
        *,
        expected_status: int,
        actor: Actor | None = None,
        api_key: ApiKeyActor | None = None,
        workspace_id: str | None = None,
        csrf: bool = False,
        json_body: object = _UNSET,
        extra_headers: Mapping[str, str] | None = None,
    ) -> tuple[Any, dict[str, Any] | None]:
        headers = dict(extra_headers or {})
        self._request_counter += 1
        request_id = (
            f"req_identity_e2e_{self._artifacts.run_id}_"
            f"{self._request_counter:04d}"
        )
        headers["X-Request-ID"] = request_id
        self._artifacts.request_ids.add(request_id)
        if actor is not None:
            headers["Cookie"] = (
                f"{self._settings.auth_session_cookie_name}="
                f"{actor.session_cookie}"
            )
        if api_key is not None:
            headers["Authorization"] = f"Bearer {api_key.token}"
        if workspace_id is not None:
            headers["X-Workspace-ID"] = workspace_id
        if csrf:
            if actor is None:
                raise IdentityRbacE2EError(
                    f"{operation} 配置了 CSRF，但没有会话账号"
                )
            headers["X-CSRF-Token"] = actor.csrf_token

        kwargs: dict[str, Any] = {"headers": headers}
        if json_body is not _UNSET:
            kwargs["json"] = json_body

        self._client.cookies.clear()
        response = self._client.request(method, path, **kwargs)
        self._client.cookies.clear()
        session_cookie = response.cookies.get(
            self._settings.auth_session_cookie_name
        )
        if isinstance(session_cookie, str) and session_cookie:
            self._artifacts.session_token_hashes.add(hash_secret(session_cookie))
        if response.headers.get("X-Request-ID") != request_id:
            raise IdentityRbacE2EError(
                f"{operation} 未回显本次唯一 request_id"
            )
        payload = None if response.status_code == 204 else _response_payload(
            response,
            operation=operation,
        )
        if payload is not None:
            meta = payload.get("meta")
            if not isinstance(meta, Mapping) or meta.get("request_id") != request_id:
                raise IdentityRbacE2EError(
                    f"{operation} 响应 meta.request_id 与请求不一致"
                )
        error_code = _error_code(payload)
        outcome = "passed" if response.status_code == expected_status else "failed"
        self.checks.append(
            CheckResult(
                operation=operation,
                status_code=response.status_code,
                expected_status=expected_status,
                outcome=outcome,
                error_code=error_code,
            )
        )
        if response.status_code != expected_status:
            raise IdentityRbacE2EError(
                f"{operation} HTTP {response.status_code}，"
                f"期望 {expected_status}: {_safe_error_message(payload)}"
            )

        if expected_status == 204:
            if response.content:
                raise IdentityRbacE2EError(f"{operation} 的 204 响应不应包含正文")
            return response, None

        if payload is None:
            raise IdentityRbacE2EError(f"{operation} 缺少 JSON 响应")
        expected_success = expected_status < 400
        if payload.get("success") is not expected_success:
            raise IdentityRbacE2EError(
                f"{operation} 响应 envelope 与 HTTP 状态不一致"
            )
        return response, payload


def _response_payload(response: Any, *, operation: str) -> dict[str, Any]:
    try:
        payload = response.json()
    except ValueError as error:
        raise IdentityRbacE2EError(f"{operation} 返回了非 JSON 响应") from error
    if not isinstance(payload, dict):
        raise IdentityRbacE2EError(f"{operation} 响应不是 JSON 对象")
    return payload


def _error_code(payload: Mapping[str, Any] | None) -> str | None:
    if payload is None:
        return None
    error = payload.get("error")
    return str(error.get("code")) if isinstance(error, Mapping) else None


def _safe_error_message(payload: Mapping[str, Any] | None) -> str:
    if payload is None:
        return "无响应正文"
    error = payload.get("error")
    if isinstance(error, Mapping):
        return f"{error.get('code')}: {error.get('message')}"
    return (
        f"success={payload.get('success')!r}, "
        f"data_type={type(payload.get('data')).__name__}"
    )


def _success_data(payload: Mapping[str, Any] | None, *, operation: str) -> Any:
    if payload is None or payload.get("success") is not True:
        raise IdentityRbacE2EError(f"{operation} 缺少成功响应")
    return payload.get("data")


def _mapping_data(payload: Mapping[str, Any] | None, *, operation: str) -> dict[str, Any]:
    data = _success_data(payload, operation=operation)
    if not isinstance(data, dict):
        raise IdentityRbacE2EError(f"{operation} 的 data 不是对象")
    return data


def _list_data(payload: Mapping[str, Any] | None, *, operation: str) -> list[Any]:
    data = _success_data(payload, operation=operation)
    if not isinstance(data, list):
        raise IdentityRbacE2EError(f"{operation} 的 data 不是数组")
    return data


def make_run_id(now: datetime | None = None) -> str:
    timestamp = (now or datetime.now().astimezone()).strftime("%Y%m%dT%H%M%S")
    return f"{timestamp}-{uuid4().hex[:8]}"


def make_password() -> str:
    return f"E2E!{secrets.token_urlsafe(24)}"


def create_output_directory(output_root: Path, run_id: str) -> Path:
    output_dir = output_root.expanduser().resolve() / run_id
    try:
        output_dir.mkdir(parents=True, exist_ok=False)
    except FileExistsError as error:
        raise IdentityRbacE2EError(
            f"输出目录已存在，拒绝覆盖: {output_dir}"
        ) from error
    output_dir.chmod(0o700)
    return output_dir


def write_json(path: Path, payload: Mapping[str, Any]) -> None:
    path.write_text(
        json.dumps(payload, ensure_ascii=False, indent=2, default=str) + "\n",
        encoding="utf-8",
    )
    path.chmod(0o600)


def expected_migration_head() -> str:
    config = AlembicConfig(str(BACKEND_ROOT / "alembic.ini"))
    head = ScriptDirectory.from_config(config).get_current_head()
    if head is None:
        raise IdentityRbacE2EError("Alembic 没有可用的 migration head")
    return head


def inspect_database(settings: Settings) -> DatabaseState:
    try:
        with psycopg.connect(
            host=settings.postgres_host,
            port=settings.postgres_port,
            dbname=settings.postgres_db,
            user=settings.postgres_user,
            password=settings.postgres_password.get_secret_value(),
        ) as connection:
            with connection.cursor() as cursor:
                cursor.execute("SELECT version_num FROM alembic_version")
                revision_row = cursor.fetchone()
                if revision_row is None:
                    raise IdentityRbacE2EError("目标数据库没有 Alembic revision")
                cursor.execute("SELECT count(*) FROM users")
                users = int(cursor.fetchone()[0])
                cursor.execute("SELECT count(*) FROM organizations")
                organizations = int(cursor.fetchone()[0])
                cursor.execute("SELECT count(*) FROM workspaces")
                workspaces_total = int(cursor.fetchone()[0])
                cursor.execute(
                    "SELECT count(*) FROM workspaces WHERE deleted_at IS NULL"
                )
                workspaces_active = int(cursor.fetchone()[0])
                cursor.execute("SELECT count(*) FROM organization_memberships")
                organization_memberships = int(cursor.fetchone()[0])
                cursor.execute("SELECT count(*) FROM workspace_memberships")
                workspace_memberships = int(cursor.fetchone()[0])
                cursor.execute("SELECT count(*) FROM auth_sessions")
                auth_sessions = int(cursor.fetchone()[0])
                cursor.execute("SELECT count(*) FROM auth_login_throttles")
                auth_login_throttles = int(cursor.fetchone()[0])
                cursor.execute("SELECT count(*) FROM workspace_invitations")
                invitations = int(cursor.fetchone()[0])
                cursor.execute(
                    "SELECT count(*) FROM workspace_invitations "
                    "WHERE accepted_at IS NOT NULL"
                )
                accepted_invitations = int(cursor.fetchone()[0])
                cursor.execute("SELECT count(*) FROM workspace_api_keys")
                api_keys = int(cursor.fetchone()[0])
                cursor.execute(
                    "SELECT count(*) FROM workspace_api_keys "
                    "WHERE revoked_at IS NOT NULL"
                )
                revoked_api_keys = int(cursor.fetchone()[0])
                cursor.execute("SELECT count(*) FROM audit_logs")
                audit_logs = int(cursor.fetchone()[0])
                cursor.execute(
                    "SELECT count(*) FROM local_password_credentials "
                    "WHERE bootstrap"
                )
                bootstrap_credentials = int(cursor.fetchone()[0])
                cursor.execute("SELECT count(*) FROM occupation_fields")
                occupation_fields_total = int(cursor.fetchone()[0])
                cursor.execute(
                    "SELECT count(*) FROM occupation_fields "
                    "WHERE workspace_id = %s AND status = 'published'",
                    (DEFAULT_WORKSPACE_ID,),
                )
                published_default_fields = int(cursor.fetchone()[0])
    except IdentityRbacE2EError:
        raise
    except Exception as error:
        raise IdentityRbacE2EError(
            "无法读取目标 PostgreSQL；请确认数据库已创建且 migration 已执行"
        ) from error

    return DatabaseState(
        migration_revision=str(revision_row[0]),
        users=users,
        organizations=organizations,
        workspaces_total=workspaces_total,
        workspaces_active=workspaces_active,
        organization_memberships=organization_memberships,
        workspace_memberships=workspace_memberships,
        auth_sessions=auth_sessions,
        auth_login_throttles=auth_login_throttles,
        invitations=invitations,
        accepted_invitations=accepted_invitations,
        api_keys=api_keys,
        revoked_api_keys=revoked_api_keys,
        audit_logs=audit_logs,
        bootstrap_credentials=bootstrap_credentials,
        occupation_fields_total=occupation_fields_total,
        published_default_fields=published_default_fields,
    )


def assert_safe_target(
    settings: Settings,
    *,
    allow_non_test_database: bool,
    allow_remote_postgres: bool,
) -> None:
    environment = settings.environment.strip().lower()
    if environment in PRODUCTION_ENVIRONMENTS:
        raise IdentityRbacE2EError("拒绝在生产环境运行账号与 RBAC E2E")
    if settings.auth_mode != "required":
        raise IdentityRbacE2EError(
            "账号 E2E 要求 ARTIFEX_AUTH_MODE=required，不能使用 dev_auto_login"
        )
    if not any(
        method.value == "password" for method in settings.enabled_auth_methods
    ):
        raise IdentityRbacE2EError("账号 E2E 要求启用 password 登录方式")
    postgres_host = settings.postgres_host.strip().casefold()
    if postgres_host not in LOCAL_POSTGRES_HOSTS and not allow_remote_postgres:
        raise IdentityRbacE2EError(
            "默认拒绝连接远程 PostgreSQL；确认目标后需显式传入 "
            "--allow-remote-postgres"
        )
    database_name = settings.postgres_db.casefold()
    if (
        not any(marker in database_name for marker in TEST_DATABASE_MARKERS)
        and not allow_non_test_database
    ):
        raise IdentityRbacE2EError(
            "目标数据库名称不含 test/e2e；已有开发库需显式传入 "
            "--allow-non-test-database"
        )


def snapshot_operator(
    settings: Settings,
    *,
    operator_email: str,
    artifacts: RunArtifacts,
) -> OperatorSnapshot:
    try:
        email_normalized = normalize_email(operator_email)
    except Exception as error:
        raise IdentityRbacE2EError(
            f"{OPERATOR_EMAIL_ENV} 不是有效邮箱"
        ) from error

    account_throttle_key = hash_secret(f"account:{email_normalized}")
    artifacts.throttle_keys.update(
        {account_throttle_key, TESTCLIENT_IP_THROTTLE_KEY}
    )
    try:
        with psycopg.connect(
            host=settings.postgres_host,
            port=settings.postgres_port,
            dbname=settings.postgres_db,
            user=settings.postgres_user,
            password=settings.postgres_password.get_secret_value(),
        ) as connection:
            with connection.cursor() as cursor:
                cursor.execute(
                    """
                    SELECT u.user_id, u.email_normalized, u.status,
                           i.identity_id, i.last_login_at, c.bootstrap
                    FROM users AS u
                    JOIN auth_identities AS i
                      ON i.user_id = u.user_id AND i.provider = 'local'
                    JOIN local_password_credentials AS c
                      ON c.identity_id = i.identity_id
                    WHERE u.email_normalized = %s
                    """,
                    (email_normalized,),
                )
                row = cursor.fetchone()
                if row is None:
                    raise IdentityRbacE2EError(
                        "E2E 操作账号不存在或没有本地密码凭据"
                    )
                if str(row[2]) != "active" or bool(row[5]):
                    raise IdentityRbacE2EError(
                        "E2E 操作账号必须是已完成初始化的 active 本地账号"
                    )
                cursor.execute(
                    """
                    SELECT count(*)
                    FROM workspace_memberships AS membership
                    JOIN workspaces AS workspace
                      ON workspace.workspace_id = membership.workspace_id
                    WHERE membership.user_id = %s
                      AND membership.role = 'owner'
                      AND workspace.deleted_at IS NULL
                    """,
                    (row[0],),
                )
                if int(cursor.fetchone()[0]) < 1:
                    raise IdentityRbacE2EError(
                        "E2E 操作账号必须已经是至少一个 active Workspace 的 owner"
                    )
                cursor.execute(
                    """
                    SELECT throttle_key, attempt_count, window_started_at,
                           blocked_until, updated_at
                    FROM auth_login_throttles
                    WHERE throttle_key = ANY(%s)
                    ORDER BY throttle_key
                    """,
                    ([account_throttle_key, TESTCLIENT_IP_THROTTLE_KEY],),
                )
                throttle_rows = cursor.fetchall()
    except IdentityRbacE2EError:
        raise
    except Exception as error:
        raise IdentityRbacE2EError("无法读取 E2E 操作账号状态") from error

    return OperatorSnapshot(
        user_id=str(row[0]),
        email_normalized=str(row[1]),
        status=str(row[2]),
        identity_id=str(row[3]),
        last_login_at=row[4],
        throttles=tuple(
            ThrottleSnapshot(
                throttle_key=str(item[0]),
                attempt_count=int(item[1]),
                window_started_at=item[2],
                blocked_until=item[3],
                updated_at=item[4],
            )
            for item in throttle_rows
        ),
    )


def assert_existing_database_ready(
    settings: Settings,
    state: DatabaseState,
    artifacts: RunArtifacts,
) -> None:
    expected_head = expected_migration_head()
    if state.migration_revision != expected_head:
        raise IdentityRbacE2EError(
            f"数据库 revision={state.migration_revision}，代码 head={expected_head}"
        )
    if state.published_default_fields <= 0:
        raise IdentityRbacE2EError(
            "默认 Workspace 没有 published 领域；请先运行 "
            "uv run python tools/seed_occupation_fields.py -y"
        )
    planned_emails = list(artifacts.planned_user_emails.values())
    planned_org_names = [
        item.organization_name for item in artifacts.planned_organizations.values()
    ]
    planned_workspace_names = [
        item.workspace_name for item in artifacts.planned_organizations.values()
    ]
    try:
        with psycopg.connect(
            host=settings.postgres_host,
            port=settings.postgres_port,
            dbname=settings.postgres_db,
            user=settings.postgres_user,
            password=settings.postgres_password.get_secret_value(),
        ) as connection:
            with connection.cursor() as cursor:
                cursor.execute(
                    "SELECT count(*) FROM users WHERE email_normalized = ANY(%s)",
                    (planned_emails,),
                )
                user_collisions = int(cursor.fetchone()[0])
                cursor.execute(
                    "SELECT count(*) FROM organizations WHERE name = ANY(%s)",
                    (planned_org_names,),
                )
                organization_collisions = int(cursor.fetchone()[0])
                cursor.execute(
                    "SELECT count(*) FROM workspaces WHERE name = ANY(%s)",
                    (planned_workspace_names,),
                )
                workspace_collisions = int(cursor.fetchone()[0])
    except Exception as error:
        raise IdentityRbacE2EError("无法检查 E2E 唯一命名空间") from error
    if user_collisions or organization_collisions or workspace_collisions:
        raise IdentityRbacE2EError(
            "本次 run ID 对应的账号或 Organization/Workspace 已存在，拒绝运行"
        )


def confirm_target(settings: Settings) -> bool:
    token = (
        f"{settings.postgres_host}:{settings.postgres_port}/"
        f"{settings.postgres_db}"
    )
    print("本次 E2E 会创建 6 个账号、4 个 Organization/Workspace 和 4 个 API Key。")
    print("无论成功或失败，脚本都会按本次精确 ID 清理并验证零残留；不会清库。")
    return input(f"请输入“{token}”确认：").strip() == token


def registered_http_permissions(app: FastAPI) -> frozenset[Permission]:
    permissions: set[Permission] = set()

    def visit(routes: Sequence[Any]) -> None:
        for route in routes:
            requirement = getattr(route, "_access_requirement", None)
            if requirement is not None:
                permissions.update(requirement.permissions)
            original_router = getattr(route, "original_router", None)
            if original_router is not None:
                visit(original_router.routes)

    visit(app.routes)
    return frozenset(permissions)


def assert_http_probe_coverage(app: FastAPI) -> tuple[list[str], list[str]]:
    registered = registered_http_permissions(app)
    covered = {probe.permission for probe in PERMISSION_PROBES}
    covered.add(Permission.WORKSPACE_DELETE)
    missing = sorted(permission.value for permission in registered - covered)
    stale = sorted(permission.value for permission in covered - registered)
    if missing or stale:
        raise IdentityRbacE2EError(
            f"HTTP 权限探针与已注册路由不一致: missing={missing}, stale={stale}"
        )
    unexposed = sorted(permission.value for permission in set(Permission) - registered)
    return sorted(permission.value for permission in registered), unexposed


def _session_values(
    settings: Settings,
    response: Any,
    data: Mapping[str, Any],
    *,
    operation: str,
) -> tuple[str, str]:
    session_cookie = response.cookies.get(settings.auth_session_cookie_name)
    csrf_token = data.get("csrf_token")
    if not isinstance(session_cookie, str) or not session_cookie:
        raise IdentityRbacE2EError(f"{operation} 未签发会话 Cookie")
    if not isinstance(csrf_token, str) or not csrf_token:
        raise IdentityRbacE2EError(f"{operation} 未返回 CSRF token")
    return session_cookie, csrf_token


def _replace_actor_session(
    actor: Actor,
    settings: Settings,
    response: Any,
    data: Mapping[str, Any],
    *,
    operation: str,
) -> None:
    actor.session_cookie, actor.csrf_token = _session_values(
        settings,
        response,
        data,
        operation=operation,
    )


def actor_me(
    driver: ApiDriver,
    actor: Actor,
    *,
    operation: str,
) -> dict[str, Any]:
    _, payload = driver.request(
        operation,
        "GET",
        "/api/v1/auth/me",
        expected_status=200,
        actor=actor,
    )
    return _mapping_data(payload, operation=operation)


def assert_workspace_role(
    me: Mapping[str, Any],
    workspace_id: str,
    role: WorkspaceRole,
) -> None:
    workspaces = me.get("workspaces")
    if not isinstance(workspaces, list) or not any(
        isinstance(item, Mapping)
        and item.get("workspace_id") == workspace_id
        and item.get("role") == role.value
        for item in workspaces
    ):
        raise IdentityRbacE2EError(
            f"账号缺少 Workspace 角色: workspace={workspace_id}, role={role.value}"
        )


def create_organization(
    driver: ApiDriver,
    actor: Actor,
    *,
    plan_key: str,
    operation: str,
) -> tuple[str, str]:
    plan = driver.artifacts.planned_organizations[plan_key]
    _, payload = driver.request(
        operation,
        "POST",
        "/api/v1/organizations",
        expected_status=201,
        actor=actor,
        csrf=True,
        json_body={
            "organization_name": plan.organization_name,
            "workspace_name": plan.workspace_name,
        },
    )
    data = _mapping_data(payload, operation=operation)
    organization = data.get("organization")
    if not isinstance(organization, Mapping):
        raise IdentityRbacE2EError(f"{operation} 缺少 Organization")
    organization_id = organization.get("organization_id")
    workspaces = organization.get("workspaces")
    if (
        organization.get("name") != plan.organization_name
        or not isinstance(organization_id, str)
        or not isinstance(workspaces, list)
        or len(workspaces) != 1
        or not isinstance(workspaces[0], Mapping)
    ):
        raise IdentityRbacE2EError(f"{operation} 返回的 Organization 不完整")
    workspace = workspaces[0]
    workspace_id = workspace.get("workspace_id")
    if (
        workspace.get("name") != plan.workspace_name
        or not isinstance(workspace_id, str)
    ):
        raise IdentityRbacE2EError(f"{operation} 返回的 Workspace 不完整")
    driver.artifacts.created_organization_ids[plan_key] = organization_id
    driver.artifacts.created_workspace_ids[plan_key] = workspace_id
    return organization_id, workspace_id


def invite(
    driver: ApiDriver,
    inviter: Actor,
    *,
    workspace_id: str,
    email: str,
    role: WorkspaceRole,
    operation: str,
) -> str:
    _, payload = driver.request(
        operation,
        "POST",
        f"/api/v1/workspaces/{workspace_id}/invitations",
        expected_status=201,
        actor=inviter,
        csrf=True,
        json_body={"email": email, "role": role.value},
    )
    data = _mapping_data(payload, operation=operation)
    token = data.get("token")
    invitation_id = data.get("invitation_id")
    if (
        data.get("role") != role.value
        or not isinstance(invitation_id, str)
        or not invitation_id
        or not isinstance(token, str)
        or len(token) < 32
    ):
        raise IdentityRbacE2EError(f"{operation} 未返回有效的一次性邀请")
    driver.artifacts.invitation_ids.add(invitation_id)
    return token


def accept_new_account(
    driver: ApiDriver,
    settings: Settings,
    *,
    token: str,
    role: WorkspaceRole,
    email: str,
    password: str,
    display_name: str,
) -> Actor:
    operation = f"accept invitation for {role.value}"
    response, payload = driver.request(
        operation,
        "POST",
        "/api/v1/auth/invitations/accept",
        expected_status=200,
        json_body={
            "token": token,
            "password": password,
            "display_name": display_name,
        },
    )
    data = _mapping_data(payload, operation=operation)
    if data.get("email") != email:
        raise IdentityRbacE2EError(f"{operation} 返回了错误邮箱")
    session_cookie, csrf_token = _session_values(
        settings,
        response,
        data,
        operation=operation,
    )
    user_id = data.get("user_id")
    if not isinstance(user_id, str) or not user_id:
        raise IdentityRbacE2EError(f"{operation} 缺少 user_id")
    planned_email = driver.artifacts.planned_user_emails.get(role)
    if planned_email != email:
        raise IdentityRbacE2EError(f"{operation} 不在本次预先声明的账号计划中")
    driver.artifacts.created_user_ids[user_id] = email
    driver.artifacts.throttle_keys.add(
        hash_secret(f"account:{normalize_email(email)}")
    )
    return Actor(
        role=role,
        email=email,
        display_name=display_name,
        user_id=user_id,
        password=password,
        session_cookie=session_cookie,
        csrf_token=csrf_token,
    )


def create_role_actor(
    driver: ApiDriver,
    settings: Settings,
    inviter: Actor,
    *,
    workspace_id: str,
    role: WorkspaceRole,
) -> Actor:
    email = driver.artifacts.planned_user_emails[role]
    password = make_password()
    display_name = f"E2E {role.value}"
    token = invite(
        driver,
        inviter,
        workspace_id=workspace_id,
        email=email,
        role=role,
        operation=f"invite {role.value}",
    )
    actor = accept_new_account(
        driver,
        settings,
        token=token,
        role=role,
        email=email,
        password=password,
        display_name=display_name,
    )
    me = actor_me(driver, actor, operation=f"current user for {role.value}")
    assert_workspace_role(me, workspace_id, role)
    driver.request(
        f"replay invitation for {role.value}",
        "POST",
        "/api/v1/auth/invitations/accept",
        expected_status=410,
        json_body={
            "token": token,
            "password": make_password(),
            "display_name": "Replay",
        },
    )
    return actor


def create_owner_actor(
    driver: ApiDriver,
    settings: Settings,
    inviter: Actor,
    *,
    seed_workspace_id: str,
) -> Actor:
    role = WorkspaceRole.OWNER
    email = driver.artifacts.planned_user_emails[role]
    password = make_password()
    display_name = "E2E owner"
    token = invite(
        driver,
        inviter,
        workspace_id=seed_workspace_id,
        email=email,
        role=WorkspaceRole.VIEWER,
        operation="invite future owner account to seed workspace",
    )
    operation = "accept invitation for future owner account"
    response, payload = driver.request(
        operation,
        "POST",
        "/api/v1/auth/invitations/accept",
        expected_status=200,
        json_body={
            "token": token,
            "password": password,
            "display_name": display_name,
        },
    )
    data = _mapping_data(payload, operation=operation)
    if data.get("email") != email:
        raise IdentityRbacE2EError(f"{operation} 返回了错误邮箱")
    session_cookie, csrf_token = _session_values(
        settings,
        response,
        data,
        operation=operation,
    )
    user_id = data.get("user_id")
    if not isinstance(user_id, str) or not user_id:
        raise IdentityRbacE2EError(f"{operation} 缺少 user_id")
    driver.artifacts.created_user_ids[user_id] = email
    driver.artifacts.throttle_keys.add(
        hash_secret(f"account:{normalize_email(email)}")
    )
    owner = Actor(
        role=role,
        email=email,
        display_name=display_name,
        user_id=user_id,
        password=password,
        session_cookie=session_cookie,
        csrf_token=csrf_token,
    )
    me = actor_me(driver, owner, operation="future owner current user")
    assert_workspace_role(me, seed_workspace_id, WorkspaceRole.VIEWER)
    driver.request(
        "replay invitation for future owner account",
        "POST",
        "/api/v1/auth/invitations/accept",
        expected_status=410,
        json_body={
            "token": token,
            "password": make_password(),
            "display_name": "Replay",
        },
    )
    return owner


def accept_existing_account(
    driver: ApiDriver,
    settings: Settings,
    actor: Actor,
    *,
    token: str,
    password: str,
    expected_status: int,
    operation: str,
) -> None:
    response, payload = driver.request(
        operation,
        "POST",
        "/api/v1/auth/invitations/accept",
        expected_status=expected_status,
        json_body={
            "token": token,
            "password": password,
            "display_name": actor.display_name,
        },
    )
    if expected_status == 200:
        data = _mapping_data(payload, operation=operation)
        _replace_actor_session(
            actor,
            settings,
            response,
            data,
            operation=operation,
        )


def run_role_permission_probes(
    driver: ApiDriver,
    actors: Mapping[WorkspaceRole, Actor],
    *,
    workspace_id: str,
) -> None:
    for role in ROLE_ORDER:
        actor = actors[role]
        allowed_permissions = EXPECTED_ROLE_PERMISSIONS[role]
        for probe in PERMISSION_PROBES:
            expected_status = (
                probe.allowed_status
                if probe.permission in allowed_permissions
                else 403
            )
            path = probe.path.format(workspace_id=workspace_id)
            driver.request(
                f"session role={role.value} permission={probe.permission.value}",
                probe.method,
                path,
                expected_status=expected_status,
                actor=actor,
                workspace_id=workspace_id if probe.workspace_header else None,
                csrf=probe.csrf,
                json_body=probe.json_body,
            )


def create_api_keys(
    driver: ApiDriver,
    owner: Actor,
    *,
    workspace_id: str,
    run_slug: str,
) -> list[ApiKeyActor]:
    keys: list[ApiKeyActor] = []
    for role in API_KEY_ROLE_ORDER:
        operation = f"create API Key role={role.value}"
        _, payload = driver.request(
            operation,
            "POST",
            f"/api/v1/workspaces/{workspace_id}/api-keys",
            expected_status=201,
            actor=owner,
            csrf=True,
            json_body={"name": f"e2e-{run_slug}-{role.value}", "role": role.value},
        )
        data = _mapping_data(payload, operation=operation)
        api_key_id = data.get("api_key_id")
        token = data.get("token")
        if not isinstance(api_key_id, str) or not isinstance(token, str):
            raise IdentityRbacE2EError(f"{operation} 未返回一次性 token")
        driver.artifacts.api_key_ids.add(api_key_id)
        keys.append(ApiKeyActor(role=role, api_key_id=api_key_id, token=token))
    return keys


def run_api_key_probes(
    driver: ApiDriver,
    api_keys: Sequence[ApiKeyActor],
    *,
    workspace_id: str,
    other_workspace_id: str,
) -> None:
    for api_key in api_keys:
        prefix = f"API Key role={api_key.role.value}"
        driver.request(
            f"{prefix} workspace.read",
            "GET",
            f"/api/v1/workspaces/{workspace_id}",
            expected_status=200,
            api_key=api_key,
        )
        driver.request(
            f"{prefix} cross-workspace denied",
            "GET",
            f"/api/v1/workspaces/{other_workspace_id}",
            expected_status=403,
            api_key=api_key,
        )
        driver.request(
            f"{prefix} account management denied",
            "GET",
            f"/api/v1/workspaces/{workspace_id}/members",
            expected_status=403,
            api_key=api_key,
        )
        driver.request(
            f"{prefix} data.read",
            "GET",
            "/api/v1/data-sources?page_size=1",
            expected_status=200,
            api_key=api_key,
            workspace_id=workspace_id,
        )
        driver.request(
            f"{prefix} data.manage",
            "POST",
            "/api/v1/data-sources",
            expected_status=400 if api_key.role is ApiKeyRole.DATA_MANAGER else 403,
            api_key=api_key,
            workspace_id=workspace_id,
            json_body={},
        )
        driver.request(
            f"{prefix} catalog.review",
            "POST",
            "/api/v1/resume-skill-candidates/e2e_missing/reject",
            expected_status=400 if api_key.role is ApiKeyRole.REVIEWER else 403,
            api_key=api_key,
            workspace_id=workspace_id,
            json_body={},
        )
        driver.request(
            f"{prefix} analysis.run",
            "POST",
            "/api/v1/matches",
            expected_status=403 if api_key.role is ApiKeyRole.VIEWER else 400,
            api_key=api_key,
            workspace_id=workspace_id,
            json_body={},
        )


def login_actor(driver: ApiDriver, settings: Settings, actor: Actor) -> None:
    operation = f"formal login role={actor.role.value}"
    response, payload = driver.request(
        operation,
        "POST",
        "/api/v1/auth/login",
        expected_status=200,
        json_body={"email": actor.email, "password": actor.password},
    )
    data = _mapping_data(payload, operation=operation)
    if data.get("requires_bootstrap_completion") is not False:
        raise IdentityRbacE2EError(f"{operation} 错误进入 bootstrap 状态")
    _replace_actor_session(
        actor,
        settings,
        response,
        data,
        operation=operation,
    )


def run_http_e2e(
    settings: Settings,
    *,
    run_id: str,
    artifacts: RunArtifacts,
    operator_email: str,
    operator_password: str,
    operator_snapshot: OperatorSnapshot,
) -> dict[str, Any]:
    captured_logs = io.StringIO()
    with redirect_stdout(captured_logs), redirect_stderr(captured_logs):
        # Import only after main() has forced the E2E settings. Importing
        # artifex.main constructs its module-level app and Dishka container.
        from artifex.main import app

        registered_permissions, unexposed_permissions = assert_http_probe_coverage(app)
        # Identity/RBAC E2E deliberately skips the application lifespan: startup
        # health checks call Neo4j, Qdrant and the configured LLM, none of which
        # belongs to this database-only test. The module-level Dishka container
        # is already attached to the app and serves the complete HTTP request
        # stack without those unrelated external probes.
        client = TestClient(app)
        try:
            driver = ApiDriver(client, settings, artifacts)

            driver.request(
                "public auth methods",
                "GET",
                "/api/v1/auth/methods",
                expected_status=200,
            )
            driver.request(
                "anonymous organization denied",
                "GET",
                "/api/v1/organizations",
                expected_status=401,
            )
            driver.request(
                "malformed authorization denied",
                "GET",
                "/api/v1/data-sources",
                expected_status=401,
                workspace_id=DEFAULT_WORKSPACE_ID,
                extra_headers={"Authorization": "Basic invalid"},
            )

            response, payload = driver.request(
                "existing owner operator login",
                "POST",
                "/api/v1/auth/login",
                expected_status=200,
                json_body={
                    "email": operator_email,
                    "password": operator_password,
                },
            )
            data = _mapping_data(payload, operation="existing owner operator login")
            if data.get("requires_bootstrap_completion") is not False:
                raise IdentityRbacE2EError("E2E 操作账号错误进入 bootstrap 状态")
            if data.get("user_id") != operator_snapshot.user_id:
                raise IdentityRbacE2EError("E2E 操作账号与数据库预检结果不一致")
            session_cookie, csrf_token = _session_values(
                settings,
                response,
                data,
                operation="existing owner operator login",
            )
            run_slug = run_id.casefold()
            operator = Actor(
                role=WorkspaceRole.OWNER,
                email=operator_snapshot.email_normalized,
                display_name=str(data["display_name"]),
                user_id=operator_snapshot.user_id,
                password=operator_password,
                session_cookie=session_cookie,
                csrf_token=csrf_token,
            )
            operator_me = actor_me(
                driver,
                operator,
                operation="existing owner operator current user",
            )
            existing_workspaces = operator_me.get("workspaces")
            if not isinstance(existing_workspaces, list) or not any(
                isinstance(item, Mapping) and item.get("role") == "owner"
                for item in existing_workspaces
            ):
                raise IdentityRbacE2EError("E2E 操作账号没有可见的 owner Workspace")

            seed_plan = artifacts.planned_organizations["seed"]
            driver.request(
                "organization mutation requires CSRF",
                "POST",
                "/api/v1/organizations",
                expected_status=403,
                actor=operator,
                json_body={
                    "organization_name": seed_plan.organization_name,
                    "workspace_name": seed_plan.workspace_name,
                },
            )
            _, seed_workspace_id = create_organization(
                driver,
                operator,
                plan_key="seed",
                operation="operator creates isolated seed organization",
            )
            owner = create_owner_actor(
                driver,
                settings,
                operator,
                seed_workspace_id=seed_workspace_id,
            )
            _, primary_workspace_id = create_organization(
                driver,
                actor=owner,
                plan_key="primary",
                operation="new owner account creates primary organization",
            )
            owner_me = actor_me(
                driver,
                owner,
                operation="new owner current user after organization creation",
            )
            assert_workspace_role(
                owner_me,
                seed_workspace_id,
                WorkspaceRole.VIEWER,
            )
            assert_workspace_role(
                owner_me,
                primary_workspace_id,
                WorkspaceRole.OWNER,
            )
            _, secondary_workspace_id = create_organization(
                driver,
                owner,
                plan_key="secondary",
                operation="new owner creates secondary organization",
            )

            actors: dict[WorkspaceRole, Actor] = {WorkspaceRole.OWNER: owner}
            admin = create_role_actor(
                driver,
                settings,
                owner,
                workspace_id=primary_workspace_id,
                role=WorkspaceRole.ADMIN,
            )
            actors[WorkspaceRole.ADMIN] = admin
            actors[WorkspaceRole.DATA_MANAGER] = create_role_actor(
                driver,
                settings,
                admin,
                workspace_id=primary_workspace_id,
                role=WorkspaceRole.DATA_MANAGER,
            )
            for role in (
                WorkspaceRole.REVIEWER,
                WorkspaceRole.ANALYST,
                WorkspaceRole.VIEWER,
            ):
                actors[role] = create_role_actor(
                    driver,
                    settings,
                    owner,
                    workspace_id=primary_workspace_id,
                    role=role,
                )

            driver.request(
                "owner role cannot be invited",
                "POST",
                f"/api/v1/workspaces/{primary_workspace_id}/invitations",
                expected_status=400,
                actor=owner,
                csrf=True,
                json_body={
                    "email": f"e2e.{run_slug}.second-owner@example.com",
                    "role": "owner",
                },
            )
            driver.request(
                "existing member cannot be invited twice",
                "POST",
                f"/api/v1/workspaces/{primary_workspace_id}/invitations",
                expected_status=409,
                actor=owner,
                csrf=True,
                json_body={
                    "email": actors[WorkspaceRole.VIEWER].email,
                    "role": WorkspaceRole.VIEWER.value,
                },
            )
            _, members_payload = driver.request(
                "owner lists all primary members",
                "GET",
                f"/api/v1/workspaces/{primary_workspace_id}/members",
                expected_status=200,
                actor=owner,
            )
            members = _list_data(
                members_payload,
                operation="owner lists all primary members",
            )
            if len(members) != len(ROLE_ORDER):
                raise IdentityRbacE2EError(
                    f"主 Workspace 成员数错误: {len(members)}"
                )

            for role in ROLE_ORDER[1:]:
                driver.request(
                    f"role={role.value} cross-workspace denied",
                    "GET",
                    f"/api/v1/workspaces/{secondary_workspace_id}",
                    expected_status=403,
                    actor=actors[role],
                )

            secondary_admin_token = invite(
                driver,
                owner,
                workspace_id=secondary_workspace_id,
                email=admin.email,
                role=WorkspaceRole.REVIEWER,
                operation="invite existing admin to secondary workspace",
            )
            accept_existing_account(
                driver,
                settings,
                admin,
                token=secondary_admin_token,
                password=admin.password,
                expected_status=200,
                operation="existing admin accepts secondary invitation",
            )
            assert_workspace_role(
                actor_me(
                    driver,
                    admin,
                    operation="admin current user after secondary invitation",
                ),
                secondary_workspace_id,
                WorkspaceRole.REVIEWER,
            )

            analyst = actors[WorkspaceRole.ANALYST]
            secondary_analyst_token = invite(
                driver,
                owner,
                workspace_id=secondary_workspace_id,
                email=analyst.email,
                role=WorkspaceRole.VIEWER,
                operation="invite existing analyst to secondary workspace",
            )
            accept_existing_account(
                driver,
                settings,
                analyst,
                token=secondary_analyst_token,
                password=make_password(),
                expected_status=401,
                operation="existing analyst wrong password denied",
            )
            accept_existing_account(
                driver,
                settings,
                analyst,
                token=secondary_analyst_token,
                password=analyst.password,
                expected_status=200,
                operation="existing analyst accepts secondary invitation",
            )
            driver.request(
                "existing-account invitation is one-time",
                "POST",
                "/api/v1/auth/invitations/accept",
                expected_status=410,
                json_body={
                    "token": secondary_analyst_token,
                    "password": analyst.password,
                    "display_name": analyst.display_name,
                },
            )

            viewer = actors[WorkspaceRole.VIEWER]
            _, viewer_workspace_id = create_organization(
                driver,
                viewer,
                plan_key="viewer",
                operation="viewer creates own organization and workspace",
            )
            viewer_me = actor_me(
                driver,
                viewer,
                operation="viewer current user after organization creation",
            )
            assert_workspace_role(
                viewer_me,
                primary_workspace_id,
                WorkspaceRole.VIEWER,
            )
            assert_workspace_role(
                viewer_me,
                viewer_workspace_id,
                WorkspaceRole.OWNER,
            )

            driver.request(
                "workspace header is required",
                "GET",
                "/api/v1/data-sources",
                expected_status=400,
                actor=owner,
            )
            driver.request(
                "session cross-workspace header denied",
                "GET",
                "/api/v1/data-sources",
                expected_status=403,
                actor=actors[WorkspaceRole.DATA_MANAGER],
                workspace_id=secondary_workspace_id,
            )

            run_role_permission_probes(
                driver,
                actors,
                workspace_id=primary_workspace_id,
            )

            api_keys = create_api_keys(
                driver,
                owner,
                workspace_id=primary_workspace_id,
                run_slug=run_slug,
            )
            run_api_key_probes(
                driver,
                api_keys,
                workspace_id=primary_workspace_id,
                other_workspace_id=secondary_workspace_id,
            )
            driver.request(
                "cookie and API Key cannot be combined",
                "GET",
                "/api/v1/data-sources",
                expected_status=400,
                actor=owner,
                api_key=api_keys[0],
                workspace_id=primary_workspace_id,
            )
            for api_key in api_keys:
                driver.request(
                    f"revoke API Key role={api_key.role.value}",
                    "DELETE",
                    f"/api/v1/workspaces/{primary_workspace_id}/api-keys/"
                    f"{api_key.api_key_id}",
                    expected_status=204,
                    actor=owner,
                    csrf=True,
                )
                driver.request(
                    f"revoked API Key role={api_key.role.value} denied",
                    "GET",
                    "/api/v1/data-sources",
                    expected_status=401,
                    api_key=api_key,
                    workspace_id=primary_workspace_id,
                )

            for role in ROLE_ORDER[1:]:
                driver.request(
                    f"primary delete denied for role={role.value}",
                    "DELETE",
                    f"/api/v1/workspaces/{primary_workspace_id}",
                    expected_status=403,
                    actor=actors[role],
                    csrf=True,
                )
            driver.request(
                "owner deletes secondary workspace",
                "DELETE",
                f"/api/v1/workspaces/{secondary_workspace_id}",
                expected_status=204,
                actor=owner,
                csrf=True,
            )
            driver.request(
                "viewer account deletes workspace where it is owner",
                "DELETE",
                f"/api/v1/workspaces/{viewer_workspace_id}",
                expected_status=204,
                actor=viewer,
                csrf=True,
            )
            driver.request(
                "operator deletes isolated seed workspace",
                "DELETE",
                f"/api/v1/workspaces/{seed_workspace_id}",
                expected_status=204,
                actor=operator,
                csrf=True,
            )

            for role in ROLE_ORDER:
                actor = actors[role]
                driver.request(
                    f"logout role={role.value}",
                    "POST",
                    "/api/v1/auth/logout",
                    expected_status=204,
                    actor=actor,
                    csrf=True,
                )
                driver.request(
                    f"revoked session denied role={role.value}",
                    "GET",
                    "/api/v1/auth/me",
                    expected_status=401,
                    actor=actor,
                )
                login_actor(driver, settings, actor)
                me = actor_me(
                    driver,
                    actor,
                    operation=f"current user after relogin role={role.value}",
                )
                assert_workspace_role(me, primary_workspace_id, role)

            driver.request(
                "operator logout",
                "POST",
                "/api/v1/auth/logout",
                expected_status=204,
                actor=operator,
                csrf=True,
            )
            driver.request(
                "revoked operator session denied",
                "GET",
                "/api/v1/auth/me",
                expected_status=401,
                actor=operator,
            )

            checks = [asdict(check) for check in driver.checks]
            failed_checks = [check for check in checks if check["outcome"] != "passed"]
            if failed_checks:
                raise IdentityRbacE2EError(
                    f"存在 {len(failed_checks)} 个失败 HTTP 检查"
                )
            return {
                "registered_http_permissions": registered_permissions,
                "permissions_without_registered_http_route": unexposed_permissions,
                "seed_workspace_id": seed_workspace_id,
                "primary_workspace_id": primary_workspace_id,
                "secondary_workspace_id": secondary_workspace_id,
                "viewer_workspace_id": viewer_workspace_id,
                "actors": {
                    role.value: {
                        "user_id": actors[role].user_id,
                        "email": actors[role].email,
                        "primary_role": role.value,
                    }
                    for role in ROLE_ORDER
                },
                "api_key_roles": [api_key.role.value for api_key in api_keys],
                "checks": checks,
            }
        finally:
            client.close()


def _resolve_created_ids(cursor: Any, artifacts: RunArtifacts) -> None:
    planned_emails = set(artifacts.planned_user_emails.values())
    cursor.execute(
        """
        SELECT user_id, email_normalized
        FROM users
        WHERE email_normalized = ANY(%s)
        ORDER BY email_normalized
        """,
        (list(planned_emails),),
    )
    users_by_email: dict[str, str] = {}
    for user_id, email in cursor.fetchall():
        normalized = str(email)
        if normalized in users_by_email:
            raise IdentityRbacE2EError(
                "同一本次测试邮箱匹配到多个账号，拒绝清理"
            )
        users_by_email[normalized] = str(user_id)
    for user_id, expected_email in artifacts.created_user_ids.items():
        if users_by_email.get(expected_email) != user_id:
            raise IdentityRbacE2EError(
                "已捕获账号 ID 与本次精确邮箱不一致，拒绝清理"
            )
    artifacts.created_user_ids = {
        user_id: email for email, user_id in users_by_email.items()
    }

    plans_by_org_name = {
        plan.organization_name: plan
        for plan in artifacts.planned_organizations.values()
    }
    cursor.execute(
        """
        SELECT organization_id, name
        FROM organizations
        WHERE name = ANY(%s)
        ORDER BY name
        """,
        (list(plans_by_org_name),),
    )
    resolved_organizations: dict[str, str] = {}
    for organization_id, name in cursor.fetchall():
        plan = plans_by_org_name[str(name)]
        if plan.key in resolved_organizations:
            raise IdentityRbacE2EError(
                "同一本次测试名称匹配到多个 Organization，拒绝清理"
            )
        resolved_organizations[plan.key] = str(organization_id)
    for key, organization_id in artifacts.created_organization_ids.items():
        if resolved_organizations.get(key) != organization_id:
            raise IdentityRbacE2EError(
                "已捕获 Organization ID 与本次精确名称不一致，拒绝清理"
            )
    artifacts.created_organization_ids = resolved_organizations

    plans_by_workspace_name = {
        plan.workspace_name: plan
        for plan in artifacts.planned_organizations.values()
    }
    cursor.execute(
        """
        SELECT workspace_id, organization_id, name
        FROM workspaces
        WHERE name = ANY(%s)
        ORDER BY name
        """,
        (list(plans_by_workspace_name),),
    )
    resolved_workspaces: dict[str, str] = {}
    for workspace_id, organization_id, name in cursor.fetchall():
        plan = plans_by_workspace_name[str(name)]
        if plan.key in resolved_workspaces:
            raise IdentityRbacE2EError(
                "同一本次测试名称匹配到多个 Workspace，拒绝清理"
            )
        expected_organization_id = resolved_organizations.get(plan.key)
        if expected_organization_id != str(organization_id):
            raise IdentityRbacE2EError(
                "本次 Workspace 不属于对应的本次 Organization，拒绝清理"
            )
        resolved_workspaces[plan.key] = str(workspace_id)
    for key, workspace_id in artifacts.created_workspace_ids.items():
        if resolved_workspaces.get(key) != workspace_id:
            raise IdentityRbacE2EError(
                "已捕获 Workspace ID 与本次精确名称不一致，拒绝清理"
            )
    artifacts.created_workspace_ids = resolved_workspaces


def _workspace_scoped_delete_order(cursor: Any) -> list[str]:
    cursor.execute(
        """
        SELECT column_name.table_name
        FROM information_schema.columns AS column_name
        JOIN information_schema.tables AS table_name
          ON table_name.table_schema = column_name.table_schema
         AND table_name.table_name = column_name.table_name
        WHERE column_name.table_schema = 'public'
          AND column_name.column_name = 'workspace_id'
          AND table_name.table_type = 'BASE TABLE'
          AND column_name.table_name <> 'workspaces'
        ORDER BY column_name.table_name
        """
    )
    tables = {str(row[0]) for row in cursor.fetchall()}
    cursor.execute(
        """
        SELECT child.relname, parent.relname
        FROM pg_constraint AS constraint_row
        JOIN pg_class AS child
          ON child.oid = constraint_row.conrelid
        JOIN pg_namespace AS child_namespace
          ON child_namespace.oid = child.relnamespace
        JOIN pg_class AS parent
          ON parent.oid = constraint_row.confrelid
        JOIN pg_namespace AS parent_namespace
          ON parent_namespace.oid = parent.relnamespace
        WHERE constraint_row.contype = 'f'
          AND child_namespace.nspname = 'public'
          AND parent_namespace.nspname = 'public'
        """
    )
    edges: dict[str, set[str]] = {table: set() for table in tables}
    indegree = {table: 0 for table in tables}
    for child, parent in cursor.fetchall():
        child_name = str(child)
        parent_name = str(parent)
        if (
            child_name in tables
            and parent_name in tables
            and parent_name not in edges[child_name]
        ):
            edges[child_name].add(parent_name)
            indegree[parent_name] += 1
    ready = sorted(table for table, degree in indegree.items() if degree == 0)
    result: list[str] = []
    while ready:
        table = ready.pop(0)
        result.append(table)
        for parent in sorted(edges[table]):
            indegree[parent] -= 1
            if indegree[parent] == 0:
                ready.append(parent)
                ready.sort()
    remaining = sorted(tables - set(result))
    return result + remaining


def _add_deleted(
    deleted_rows: dict[str, int],
    table_name: str,
    rowcount: int,
) -> None:
    if rowcount > 0:
        deleted_rows[table_name] = deleted_rows.get(table_name, 0) + rowcount


def _verify_cleanup(
    cursor: Any,
    artifacts: RunArtifacts,
    operator_snapshot: OperatorSnapshot,
) -> None:
    residuals: dict[str, int] = {}

    def count_query(label: str, statement: str, values: list[str]) -> None:
        if not values:
            return
        cursor.execute(statement, (values,))
        count = int(cursor.fetchone()[0])
        if count:
            residuals[label] = count

    created_user_ids = list(artifacts.created_user_ids)
    created_organization_ids = list(artifacts.created_organization_ids.values())
    created_workspace_ids = list(artifacts.created_workspace_ids.values())
    count_query(
        "users_by_id",
        "SELECT count(*) FROM users WHERE user_id = ANY(%s)",
        created_user_ids,
    )
    count_query(
        "users_by_email",
        "SELECT count(*) FROM users WHERE email_normalized = ANY(%s)",
        list(artifacts.planned_user_emails.values()),
    )
    count_query(
        "organizations_by_id",
        "SELECT count(*) FROM organizations WHERE organization_id = ANY(%s)",
        created_organization_ids,
    )
    count_query(
        "organizations_by_name",
        "SELECT count(*) FROM organizations WHERE name = ANY(%s)",
        [
            plan.organization_name
            for plan in artifacts.planned_organizations.values()
        ],
    )
    count_query(
        "workspaces_by_id",
        "SELECT count(*) FROM workspaces WHERE workspace_id = ANY(%s)",
        created_workspace_ids,
    )
    count_query(
        "workspaces_by_name",
        "SELECT count(*) FROM workspaces WHERE name = ANY(%s)",
        [
            plan.workspace_name
            for plan in artifacts.planned_organizations.values()
        ],
    )
    count_query(
        "invitations_by_id",
        "SELECT count(*) FROM workspace_invitations "
        "WHERE invitation_id = ANY(%s)",
        list(artifacts.invitation_ids),
    )
    count_query(
        "invitations_by_email",
        "SELECT count(*) FROM workspace_invitations "
        "WHERE email_normalized = ANY(%s)",
        list(artifacts.planned_user_emails.values()),
    )
    count_query(
        "api_keys_by_id",
        "SELECT count(*) FROM workspace_api_keys WHERE api_key_id = ANY(%s)",
        list(artifacts.api_key_ids),
    )
    count_query(
        "sessions_by_token",
        "SELECT count(*) FROM auth_sessions WHERE token_hash = ANY(%s)",
        list(artifacts.session_token_hashes),
    )
    count_query(
        "audit_logs_by_request",
        "SELECT count(*) FROM audit_logs WHERE request_id = ANY(%s)",
        list(artifacts.request_ids),
    )
    if residuals:
        raise IdentityRbacE2EError(
            "清理后仍有本次精确标识残留: "
            + ", ".join(
                f"{label}={count}" for label, count in sorted(residuals.items())
            )
        )

    cursor.execute(
        """
        SELECT u.email_normalized, u.status, i.last_login_at
        FROM users AS u
        JOIN auth_identities AS i ON i.identity_id = %s
        WHERE u.user_id = %s AND i.user_id = u.user_id
        """,
        (operator_snapshot.identity_id, operator_snapshot.user_id),
    )
    operator_row = cursor.fetchone()
    if operator_row is None or (
        str(operator_row[0]),
        str(operator_row[1]),
        operator_row[2],
    ) != (
        operator_snapshot.email_normalized,
        operator_snapshot.status,
        operator_snapshot.last_login_at,
    ):
        raise IdentityRbacE2EError("E2E 操作账号状态没有恢复")

    cursor.execute(
        """
        SELECT throttle_key, attempt_count, window_started_at,
               blocked_until, updated_at
        FROM auth_login_throttles
        WHERE throttle_key = ANY(%s)
        ORDER BY throttle_key
        """,
        (sorted(artifacts.throttle_keys),),
    )
    actual_throttles = tuple(
        ThrottleSnapshot(
            throttle_key=str(item[0]),
            attempt_count=int(item[1]),
            window_started_at=item[2],
            blocked_until=item[3],
            updated_at=item[4],
        )
        for item in cursor.fetchall()
    )
    if actual_throttles != operator_snapshot.throttles:
        raise IdentityRbacE2EError("登录限流状态没有恢复到运行前快照")


def cleanup_run(
    settings: Settings,
    artifacts: RunArtifacts,
    operator_snapshot: OperatorSnapshot,
) -> CleanupResult:
    deleted_rows: dict[str, int] = {}
    try:
        with psycopg.connect(
            host=settings.postgres_host,
            port=settings.postgres_port,
            dbname=settings.postgres_db,
            user=settings.postgres_user,
            password=settings.postgres_password.get_secret_value(),
        ) as connection:
            with connection.cursor() as cursor:
                _resolve_created_ids(cursor, artifacts)
                workspace_ids = list(artifacts.created_workspace_ids.values())

                if artifacts.request_ids:
                    cursor.execute(
                        "DELETE FROM audit_logs WHERE request_id = ANY(%s)",
                        (list(artifacts.request_ids),),
                    )
                    _add_deleted(
                        deleted_rows,
                        "audit_logs",
                        cursor.rowcount,
                    )
                if artifacts.session_token_hashes:
                    cursor.execute(
                        "DELETE FROM auth_sessions WHERE token_hash = ANY(%s)",
                        (list(artifacts.session_token_hashes),),
                    )
                    _add_deleted(
                        deleted_rows,
                        "auth_sessions",
                        cursor.rowcount,
                    )

                if workspace_ids:
                    for table_name in _workspace_scoped_delete_order(cursor):
                        cursor.execute(
                            sql.SQL(
                                "DELETE FROM {} WHERE workspace_id = ANY(%s)"
                            ).format(sql.Identifier(table_name)),
                            (workspace_ids,),
                        )
                        _add_deleted(
                            deleted_rows,
                            table_name,
                            cursor.rowcount,
                        )

                organization_ids = list(
                    artifacts.created_organization_ids.values()
                )
                if organization_ids:
                    cursor.execute(
                        "DELETE FROM organizations "
                        "WHERE organization_id = ANY(%s)",
                        (organization_ids,),
                    )
                    _add_deleted(
                        deleted_rows,
                        "organizations",
                        cursor.rowcount,
                    )
                created_user_ids = list(artifacts.created_user_ids)
                if created_user_ids:
                    cursor.execute(
                        "DELETE FROM users WHERE user_id = ANY(%s)",
                        (created_user_ids,),
                    )
                    _add_deleted(deleted_rows, "users", cursor.rowcount)

                if artifacts.throttle_keys:
                    cursor.execute(
                        "DELETE FROM auth_login_throttles "
                        "WHERE throttle_key = ANY(%s)",
                        (list(artifacts.throttle_keys),),
                    )
                    _add_deleted(
                        deleted_rows,
                        "auth_login_throttles",
                        cursor.rowcount,
                    )
                if operator_snapshot.throttles:
                    cursor.executemany(
                        """
                        INSERT INTO auth_login_throttles (
                            throttle_key,
                            attempt_count,
                            window_started_at,
                            blocked_until,
                            updated_at
                        ) VALUES (%s, %s, %s, %s, %s)
                        """,
                        [
                            (
                                item.throttle_key,
                                item.attempt_count,
                                item.window_started_at,
                                item.blocked_until,
                                item.updated_at,
                            )
                            for item in operator_snapshot.throttles
                        ],
                    )
                cursor.execute(
                    """
                    UPDATE auth_identities
                    SET last_login_at = %s
                    WHERE identity_id = %s AND user_id = %s
                    """,
                    (
                        operator_snapshot.last_login_at,
                        operator_snapshot.identity_id,
                        operator_snapshot.user_id,
                    ),
                )
                if cursor.rowcount != 1:
                    raise IdentityRbacE2EError(
                        "无法恢复 E2E 操作账号的登录时间"
                    )
                _verify_cleanup(cursor, artifacts, operator_snapshot)

        with psycopg.connect(
            host=settings.postgres_host,
            port=settings.postgres_port,
            dbname=settings.postgres_db,
            user=settings.postgres_user,
            password=settings.postgres_password.get_secret_value(),
        ) as verification_connection:
            with verification_connection.cursor() as verification_cursor:
                _verify_cleanup(
                    verification_cursor,
                    artifacts,
                    operator_snapshot,
                )
    except IdentityRbacE2EError:
        raise
    except Exception as error:
        raise IdentityRbacE2EError(
            "本次 E2E 精确清理失败；事务已回滚，请按失败报告中的 run_id 排查"
        ) from error
    return CleanupResult(
        status="succeeded",
        deleted_rows=dict(sorted(deleted_rows.items())),
        verified_zero_residue=True,
        operator_state_restored=True,
    )


def parse_args(argv: Sequence[str] | None = None) -> argparse.Namespace:
    parser = argparse.ArgumentParser(
        description="运行真实账号、Organization、Workspace 与全角色 RBAC E2E"
    )
    parser.add_argument(
        "--output-root",
        type=Path,
        default=DEFAULT_OUTPUT_ROOT,
        help="报告输出根目录；每次运行创建唯一子目录",
    )
    parser.add_argument(
        "-y",
        "--yes",
        action="store_true",
        help="跳过目标确认；仍保留生产、远程和数据库命名安全检查",
    )
    parser.add_argument(
        "--allow-non-test-database",
        action="store_true",
        help="允许数据库名不含 test/e2e 的已有非生产数据库",
    )
    parser.add_argument(
        "--allow-remote-postgres",
        action="store_true",
        help="允许远程非生产 PostgreSQL；仍执行精确清理与零残留验证",
    )
    return parser.parse_args(argv)


def main(argv: Sequence[str] | None = None) -> int:
    args = parse_args(argv)
    run_id = make_run_id()
    artifacts = RunArtifacts.plan(run_id)
    output_dir: Path | None = None
    settings: Settings | None = None
    operator_snapshot: OperatorSnapshot | None = None
    before: DatabaseState | None = None
    http_result: dict[str, Any] | None = None
    run_error: BaseException | None = None
    cleanup_error: BaseException | None = None
    interrupted = False
    report: dict[str, Any] = {
        "run_id": run_id,
        "status": "running",
        "started_at": datetime.now().astimezone(),
        "artifact_plan": artifacts.report_summary(),
    }
    started = time.monotonic()
    try:
        output_dir = create_output_directory(args.output_root, run_id)
        operator_email = os.environ.get(OPERATOR_EMAIL_ENV, "").strip()
        operator_password = os.environ.get(OPERATOR_PASSWORD_ENV, "")
        if not operator_email or not operator_password:
            raise IdentityRbacE2EError(
                f"必须通过 {OPERATOR_EMAIL_ENV} 和 {OPERATOR_PASSWORD_ENV} "
                "提供已有 owner 凭据"
            )
        os.environ["ARTIFEX_AUTH_MODE"] = "required"
        os.environ["ARTIFEX_AUTH_ENABLED_METHODS"] = "password"
        os.environ["ARTIFEX_EMBEDDED_WORKERS_ENABLED"] = "false"
        os.environ["ARTIFEX_LOG_FILE_ENABLED"] = "false"
        settings = Settings()
        assert_safe_target(
            settings,
            allow_non_test_database=args.allow_non_test_database,
            allow_remote_postgres=args.allow_remote_postgres,
        )
        before = inspect_database(settings)
        assert_existing_database_ready(settings, before, artifacts)
        operator_snapshot = snapshot_operator(
            settings,
            operator_email=operator_email,
            artifacts=artifacts,
        )
        if not args.yes and not confirm_target(settings):
            raise IdentityRbacE2EError("目标确认不匹配，操作已取消")

        report["target"] = {
            "environment": settings.environment,
            "postgres_host": settings.postgres_host,
            "postgres_port": settings.postgres_port,
            "postgres_db": settings.postgres_db,
        }
        report["database_before"] = asdict(before)
        http_result = run_http_e2e(
            settings,
            run_id=run_id,
            artifacts=artifacts,
            operator_email=operator_email,
            operator_password=operator_password,
            operator_snapshot=operator_snapshot,
        )
        report.update(http_result)
        report["database_after_http"] = asdict(inspect_database(settings))
    except KeyboardInterrupt as error:
        interrupted = True
        run_error = error
    except Exception as error:
        run_error = error
    finally:
        if settings is not None and operator_snapshot is not None:
            try:
                cleanup_result = cleanup_run(
                    settings,
                    artifacts,
                    operator_snapshot,
                )
                report["cleanup"] = asdict(cleanup_result)
                report["database_after_cleanup"] = asdict(
                    inspect_database(settings)
                )
            except Exception as error:
                cleanup_error = error
                report["cleanup"] = {
                    "status": "failed",
                    "verified_zero_residue": False,
                    "error": {
                        "type": type(error).__name__,
                        "message": str(error),
                    },
                }

    report["artifact_result"] = artifacts.report_summary()
    report["finished_at"] = datetime.now().astimezone()
    report["duration_seconds"] = round(time.monotonic() - started, 3)
    if run_error is None and cleanup_error is None:
        report["status"] = "succeeded"
    else:
        report["status"] = "failed"
        if run_error is not None:
            report["error"] = {
                "type": type(run_error).__name__,
                "message": str(run_error) or "操作被中断",
            }
        if cleanup_error is not None:
            report["cleanup_error"] = {
                "type": type(cleanup_error).__name__,
                "message": str(cleanup_error),
            }

    if output_dir is not None:
        write_json(output_dir / "report.json", report)
    if report["status"] == "succeeded" and http_result is not None:
        print(
            "账号与 RBAC E2E 通过且已清理："
            f"accounts={len(ROLE_ORDER)}, "
            f"http_checks={len(http_result['checks'])}, "
            f"api_key_roles={len(API_KEY_ROLE_ORDER)}"
        )
        print(
            "未注册 HTTP 路由的权限："
            + ", ".join(http_result["permissions_without_registered_http_route"])
        )
        if output_dir is not None:
            print(f"报告：{output_dir / 'report.json'}")
        return 0

    if cleanup_error is None and operator_snapshot is not None:
        print("本次 E2E 创建的数据已完成精确清理。", file=sys.stderr)
    if output_dir is not None:
        print(f"失败报告：{output_dir / 'report.json'}", file=sys.stderr)
    failure = cleanup_error or run_error
    print(f"账号与 RBAC E2E 失败：{failure}", file=sys.stderr)
    return 130 if interrupted else 1


if __name__ == "__main__":
    raise SystemExit(main())
