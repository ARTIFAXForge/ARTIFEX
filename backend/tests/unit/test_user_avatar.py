from __future__ import annotations

import asyncio
from datetime import UTC, datetime
from io import BytesIO
from unittest.mock import AsyncMock, MagicMock

from fastapi import HTTPException
from PIL import Image
import pytest
from starlette.datastructures import Headers, UploadFile
from starlette.requests import Request

from artifex.api.routers.auth import (
    delete_current_user_avatar,
    get_current_user_avatar,
    upload_current_user_avatar,
)
from artifex.api.schemas.auth import UserAvatarResponse
from artifex.identity.avatar import (
    AvatarValidationError,
    MAX_AVATAR_UPLOAD_BYTES,
    normalize_avatar,
)
from artifex.identity.types import Principal
from artifex.models.identity import User, UserAvatar
from artifex.storage.postgres.identity import IdentityRepository


def _png(*, width: int = 32, height: int = 32) -> bytes:
    output = BytesIO()
    Image.new("RGB", (width, height), color=(40, 90, 160)).save(
        output,
        format="PNG",
    )
    return output.getvalue()


def _request(method: str = "GET", *, headers: list[tuple[bytes, bytes]] | None = None) -> Request:
    request = Request(
        {
            "type": "http",
            "http_version": "1.1",
            "method": method,
            "scheme": "http",
            "path": "/api/v1/auth/me/avatar",
            "raw_path": b"/api/v1/auth/me/avatar",
            "query_string": b"",
            "headers": headers or [],
            "client": ("127.0.0.1", 50000),
            "server": ("testserver", 80),
        }
    )
    request.state.principal = Principal(
        auth_kind="session",
        actor_id="usr_1",
        user_id="usr_1",
        session_id="ses_1",
    )
    return request


def _avatar() -> UserAvatar:
    content = _png()
    return UserAvatar(
        user_id="usr_1",
        content_type="image/png",
        content=content,
        size_bytes=len(content),
        checksum_sha256="a" * 64,
        updated_at=datetime(2026, 9, 2, 1, 2, 3, tzinfo=UTC),
    )


def test_normalize_avatar_validates_type_and_limits_dimensions() -> None:
    normalized = normalize_avatar(_png(width=1024, height=768), "image/png")

    assert normalized.content_type == "image/png"
    assert len(normalized.content) <= MAX_AVATAR_UPLOAD_BYTES
    with Image.open(BytesIO(normalized.content)) as image:
        assert image.width == 512
        assert image.height == 384

    with pytest.raises(AvatarValidationError) as mismatch:
        normalize_avatar(_png(), "image/jpeg")
    assert mismatch.value.code == "unsupported_type"

    with pytest.raises(AvatarValidationError) as too_large:
        normalize_avatar(b"x" * (MAX_AVATAR_UPLOAD_BYTES + 1), "image/png")
    assert too_large.value.code == "file_too_large"


def test_upload_avatar_persists_normalized_content_and_returns_versioned_url() -> None:
    user = User(
        user_id="usr_1",
        email="owner@example.com",
        email_normalized="owner@example.com",
        display_name="Owner",
        status="active",
    )
    avatar = _avatar()
    repository = MagicMock(spec=IdentityRepository)
    repository.get_user = AsyncMock(return_value=user)
    repository.upsert_user_avatar = AsyncMock(return_value=avatar)
    upload = UploadFile(
        filename="avatar.png",
        file=BytesIO(_png()),
        headers=Headers({"content-type": "image/png"}),
    )

    payload = asyncio.run(
        upload_current_user_avatar(_request("PUT"), upload, repository)
    )
    response = UserAvatarResponse.model_validate(payload)

    assert response.data.avatar_url == "/api/v1/auth/me/avatar?v=1788310923000000"
    assert response.data.content_type == "image/png"
    repository.upsert_user_avatar.assert_awaited_once()


def test_upload_avatar_rejects_unsupported_content() -> None:
    repository = MagicMock(spec=IdentityRepository)
    upload = UploadFile(
        filename="avatar.svg",
        file=BytesIO(b"<svg></svg>"),
        headers=Headers({"content-type": "image/svg+xml"}),
    )

    with pytest.raises(HTTPException) as error:
        asyncio.run(upload_current_user_avatar(_request("PUT"), upload, repository))

    assert error.value.status_code == 415
    repository.upsert_user_avatar.assert_not_called()


def test_avatar_binary_supports_private_cache_and_etag() -> None:
    avatar = _avatar()
    repository = MagicMock(spec=IdentityRepository)
    repository.get_user_avatar = AsyncMock(return_value=avatar)

    response = asyncio.run(get_current_user_avatar(_request(), repository))

    assert response.status_code == 200
    assert response.body == avatar.content
    assert response.media_type == "image/png"
    assert response.headers["etag"] == f'"{avatar.checksum_sha256}"'
    assert response.headers["cache-control"].startswith("private")
    assert response.headers["x-content-type-options"] == "nosniff"

    conditional = _request(
        headers=[(b"if-none-match", f'"{avatar.checksum_sha256}"'.encode())]
    )
    not_modified = asyncio.run(get_current_user_avatar(conditional, repository))
    assert not_modified.status_code == 304


def test_delete_avatar_is_idempotent() -> None:
    repository = MagicMock(spec=IdentityRepository)
    repository.delete_user_avatar = AsyncMock(return_value=False)

    response = asyncio.run(delete_current_user_avatar(_request("DELETE"), repository))

    assert response.status_code == 204
    repository.delete_user_avatar.assert_awaited_once_with("usr_1")
