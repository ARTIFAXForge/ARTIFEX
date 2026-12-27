from __future__ import annotations

from collections.abc import Callable
from dataclasses import dataclass
from datetime import UTC, datetime, timedelta
import json
import logging
import os
from pathlib import Path
import sys
import tempfile

from sqlalchemy import text

from artifex.core.auth_error_codes import AuthErrorCode
from artifex.core.auth_methods import AuthMethod, AuthMethodPolicy
from artifex.core.settings import Settings
from artifex.identity.security import (
    PasswordHasher,
    new_identifier,
    new_secret,
)
from artifex.models.base import DEFAULT_ORGANIZATION_ID, DEFAULT_WORKSPACE_ID
from artifex.models.identity import (
    AuthIdentity,
    LocalPasswordCredential,
    OrganizationMembership,
    User,
    WorkspaceMembership,
)
from artifex.storage.postgres import AsyncSessionFactory
from artifex.storage.postgres.identity import IdentityRepository
from artifex.storage.postgres.sql_dialect import acquire_transaction_locks, is_mysql


_BOOTSTRAP_ADVISORY_LOCK = 0x41525449464558
_UVICORN_STARTUP_COMPLETE_MESSAGE = "Application startup complete."


@dataclass(frozen=True, slots=True)
class BootstrapCredentials:
    path: Path
    email: str
    password: str
    expires_at: datetime


def print_bootstrap_credentials(credentials: BootstrapCredentials) -> None:
    sys.stderr.write(
        "\nARTIFEX owner 初始化凭证（仅可成功登录一次，生成 2 小时后失效；"
        "重启后端不会失效）\n"
        f"email: {credentials.email}\n"
        f"password: {credentials.password}\n"
        f"expires_at: {credentials.expires_at.isoformat()}\n"
        f"file: {credentials.path}\n\n"
    )
    sys.stderr.flush()


class BootstrapCredentialsLogHandler(logging.Handler):
    """Print pending credentials after Uvicorn confirms startup."""

    def __init__(
        self,
        credentials: BootstrapCredentials,
        *,
        printer: Callable[[BootstrapCredentials], None] = print_bootstrap_credentials,
    ) -> None:
        super().__init__(level=logging.INFO)
        self._credentials: BootstrapCredentials | None = credentials
        self._printer = printer

    def emit(self, record: logging.LogRecord) -> None:
        if (
            self._credentials is None
            or record.name != "uvicorn.error"
            or record.getMessage() != _UVICORN_STARTUP_COMPLETE_MESSAGE
        ):
            return

        credentials = self._credentials
        # Drop the plaintext reference before output so retries cannot print it twice.
        self._credentials = None
        try:
            self._printer(credentials)
        except Exception:
            self.handleError(record)

    def close(self) -> None:
        self._credentials = None
        super().close()


class OwnerBootstrapService:
    def __init__(
        self,
        session_factory: AsyncSessionFactory,
        password_hasher: PasswordHasher,
        settings: Settings,
        method_policy: AuthMethodPolicy | None = None,
    ) -> None:
        self._session_factory = session_factory
        self._password_hasher = password_hasher
        self._settings = settings
        self._method_policy = method_policy or AuthMethodPolicy(
            settings.enabled_auth_methods
        )

    async def ensure_initial_owner(self) -> BootstrapCredentials | None:
        credentials_path = self._settings.auth_bootstrap_credentials_path
        wrote_credentials = False
        try:
            async with self._session_factory() as session:
                async with session.begin():
                    if is_mysql(session):
                        await acquire_transaction_locks(
                            session,
                            [f"artifex:bootstrap:{_BOOTSTRAP_ADVISORY_LOCK}"],
                        )
                    else:
                        await session.execute(
                            text("SELECT pg_advisory_xact_lock(:lock_id)"),
                            {"lock_id": _BOOTSTRAP_ADVISORY_LOCK},
                        )
                    repository = IdentityRepository(session)
                    organization = await repository.get_organization(
                        DEFAULT_ORGANIZATION_ID,
                        for_update=True,
                    )
                    workspace = await repository.get_workspace(
                        DEFAULT_WORKSPACE_ID,
                        for_update=True,
                        include_deleted=True,
                    )
                    if organization is None or workspace is None:
                        raise RuntimeError(
                            "账号系统数据库迁移尚未执行，缺少默认 Organization/Workspace"
                        )

                    now = datetime.now(UTC)
                    if organization.initial_owner_generated_at is not None:
                        return None

                    existing_owner = await repository.get_workspace_owner(
                        DEFAULT_WORKSPACE_ID,
                        for_update=True,
                    )
                    if existing_owner is not None:
                        # Backfill/self-heal databases that already had an owner
                        # before the durable generation marker was introduced.
                        organization.initial_owner_generated_at = now
                        await repository.flush()
                        return None

                    if not self._method_policy.is_enabled(AuthMethod.PASSWORD):
                        raise RuntimeError(
                            f"{AuthErrorCode.AUTH_METHOD_CONFIGURATION_INVALID.value}: "
                            "首次 owner 尚未生成时必须启用 password；完成初始化并绑定其他"
                            "登录方式后可以禁用"
                        )

                    expires_at = now + timedelta(
                        seconds=self._settings.auth_bootstrap_credential_ttl_seconds
                    )
                    user_id = new_identifier("usr")
                    identity_id = new_identifier("idn")
                    email = f"owner+{new_secret(6).lower()}@example.com"
                    password = new_secret(24)
                    credentials = BootstrapCredentials(
                        path=credentials_path,
                        email=email,
                        password=password,
                        expires_at=expires_at,
                    )
                    user = User(
                        user_id=user_id,
                        email=email,
                        email_normalized=email,
                        display_name="Initial Owner",
                    )
                    identity = AuthIdentity(
                        identity_id=identity_id,
                        user_id=user_id,
                        provider="local",
                        subject=email,
                        email_at_link=email,
                    )
                    credential = LocalPasswordCredential(
                        identity_id=identity_id,
                        password_hash=self._password_hasher.hash(password),
                        bootstrap=True,
                        bootstrap_expires_at=expires_at,
                    )

                    # These models deliberately carry foreign-key identifiers
                    # without ORM relationships. Flush each dependency level
                    # explicitly so PostgreSQL sees parent rows first.
                    repository.add(user)
                    await repository.flush()
                    repository.add(identity)
                    await repository.flush()
                    repository.add(
                        credential,
                        OrganizationMembership(
                            organization_id=organization.organization_id,
                            user_id=user_id,
                            role="owner",
                        ),
                        WorkspaceMembership(
                            workspace_id=workspace.workspace_id,
                            user_id=user_id,
                            role="owner",
                        ),
                    )
                    organization.created_by_user_id = user_id
                    organization.initial_owner_generated_at = now
                    await repository.flush()
                    self._write_credentials(
                        credentials_path,
                        email=email,
                        password=password,
                        expires_at=expires_at,
                    )
                    wrote_credentials = True

            return credentials
        except BaseException:
            if wrote_credentials:
                credentials_path.unlink(missing_ok=True)
            raise

    @staticmethod
    def _write_credentials(
        path: Path,
        *,
        email: str,
        password: str,
        expires_at: datetime,
    ) -> None:
        path.parent.mkdir(mode=0o700, parents=True, exist_ok=True)
        path.parent.chmod(0o700)
        payload = {
            "email": email,
            "password": password,
            "expires_at": expires_at.isoformat(),
            "one_time": True,
            "next_step": "POST /api/v1/auth/bootstrap/complete",
        }
        temporary_path: str | None = None
        try:
            with tempfile.NamedTemporaryFile(
                mode="w",
                encoding="utf-8",
                dir=path.parent,
                prefix=".owner-credentials-",
                delete=False,
            ) as file:
                temporary_path = file.name
                json.dump(payload, file, ensure_ascii=False, indent=2)
                file.write("\n")
                file.flush()
                os.fsync(file.fileno())
            os.chmod(temporary_path, 0o600)
            os.replace(temporary_path, path)
            path.chmod(0o600)
        finally:
            if temporary_path is not None and os.path.exists(temporary_path):
                os.unlink(temporary_path)

__all__ = [
    "BootstrapCredentials",
    "BootstrapCredentialsLogHandler",
    "OwnerBootstrapService",
    "print_bootstrap_credentials",
]
