from __future__ import annotations

import asyncio
import json
from unittest.mock import AsyncMock, MagicMock

import pytest
from fastapi.responses import JSONResponse
from fastapi.testclient import TestClient
from sqlalchemy.exc import IntegrityError
from sqlalchemy.ext.asyncio import AsyncSession

from artifex.api.routers.fields import (
    archive_occupation_field,
    create_occupation_field,
    get_occupation_field,
    list_occupation_fields,
    publish_occupation_field,
    update_occupation_field,
)
from artifex.api.schemas.field import (
    CreateOccupationFieldRequest,
    UpdateOccupationFieldRequest,
)
from artifex.main import create_app
from artifex.models import Base
from artifex.models.enums import ReviewStatus
from artifex.models.occupation_field import OccupationField
from artifex.ontology.field_service import (
    CreateOccupationFieldCommand,
    OccupationFieldAlreadyExistsError,
    OccupationFieldNotFoundError,
    OccupationFieldPageResult,
    OccupationFieldResult,
    OccupationFieldService,
    OccupationFieldTransitionError,
    UpdateOccupationFieldCommand,
)
from artifex.storage.postgres.fields import OccupationFieldRepository


def make_field(**overrides: str | None) -> OccupationField:
    values: dict[str, str | None] = {
        "code": "cyber_security",
        "display_name": "网络安全",
        "description": "网络攻防和安全工程",
        "status": ReviewStatus.DRAFT.value,
    }
    values.update(overrides)
    return OccupationField(**values)


def make_result(**overrides: str | None) -> OccupationFieldResult:
    field = make_field(**overrides)
    return OccupationFieldResult(
        code=field.code,
        display_name=field.display_name,
        description=field.description,
        status=field.status,
    )


def test_occupation_fields_are_registered_in_metadata() -> None:
    assert "occupation_fields" in Base.metadata.tables
    foreign_keys = Base.metadata.tables["jobs"].c.field.foreign_keys
    assert {foreign_key.target_fullname for foreign_key in foreign_keys} == {
        "occupation_fields.code"
    }


def test_service_creates_draft_field() -> None:
    session = MagicMock(spec=AsyncSession)
    repository = MagicMock(spec=OccupationFieldRepository)
    repository.flush = AsyncMock()

    result = asyncio.run(
        OccupationFieldService(repository, session).create(
            CreateOccupationFieldCommand(
                code="cyber_security",
                display_name="网络安全",
                description=None,
            )
        )
    )

    assert result.status == ReviewStatus.DRAFT.value
    persisted = repository.add.call_args.args[0]
    assert persisted.code == "cyber_security"
    repository.flush.assert_awaited_once_with()


def test_service_rolls_back_duplicate_field() -> None:
    session = MagicMock(spec=AsyncSession)
    session.rollback = AsyncMock()
    repository = MagicMock(spec=OccupationFieldRepository)
    repository.flush = AsyncMock(
        side_effect=IntegrityError("INSERT", {}, Exception("duplicate"))
    )

    with pytest.raises(OccupationFieldAlreadyExistsError):
        asyncio.run(
            OccupationFieldService(repository, session).create(
                CreateOccupationFieldCommand(
                    code="cyber_security",
                    display_name="网络安全",
                    description=None,
                )
            )
        )

    session.rollback.assert_awaited_once_with()


def test_service_publishes_and_archives_field_under_lock() -> None:
    session = MagicMock(spec=AsyncSession)
    repository = MagicMock(spec=OccupationFieldRepository)
    field = make_field()
    repository.get_for_update = AsyncMock(return_value=field)
    repository.flush = AsyncMock()
    service = OccupationFieldService(repository, session)

    published = asyncio.run(service.publish(field.code))
    archived = asyncio.run(service.archive(field.code))

    assert published.status == ReviewStatus.PUBLISHED.value
    assert archived.status == ReviewStatus.ARCHIVED.value
    assert repository.flush.await_count == 2


def test_service_rejects_invalid_field_transition() -> None:
    session = MagicMock(spec=AsyncSession)
    repository = MagicMock(spec=OccupationFieldRepository)
    repository.get_for_update = AsyncMock(
        return_value=make_field(status=ReviewStatus.ARCHIVED.value)
    )

    with pytest.raises(OccupationFieldTransitionError, match="不能发布"):
        asyncio.run(
            OccupationFieldService(repository, session).publish("cyber_security")
        )


def test_repository_lists_published_fields_in_code_order() -> None:
    session = MagicMock(spec=AsyncSession)
    scalar_result = MagicMock()
    scalar_result.all.return_value = [
        make_field(status=ReviewStatus.PUBLISHED.value)
    ]
    session.scalars = AsyncMock(return_value=scalar_result)

    result = asyncio.run(OccupationFieldRepository(session).list_published())

    assert result[0].code == "cyber_security"
    query = str(session.scalars.await_args.args[0])
    assert "occupation_fields.status" in query
    assert "ORDER BY occupation_fields.code" in query


def test_list_endpoint_returns_field_page() -> None:
    service = MagicMock(spec=OccupationFieldService)
    service.list = AsyncMock(
        return_value=OccupationFieldPageResult(
            items=[make_result(status=ReviewStatus.PUBLISHED.value)],
            page=1,
            page_size=20,
            total=1,
            has_next=False,
        )
    )

    result = asyncio.run(
        list_occupation_fields(
            service=service,
            page=1,
            page_size=20,
            field_status=ReviewStatus.PUBLISHED,
        )
    )

    assert result["data"]["items"][0]["code"] == "cyber_security"
    service.list.assert_awaited_once_with(
        page=1,
        page_size=20,
        status=ReviewStatus.PUBLISHED,
    )


def test_create_endpoint_returns_conflict_for_duplicate_code() -> None:
    service = MagicMock(spec=OccupationFieldService)
    service.create = AsyncMock(side_effect=OccupationFieldAlreadyExistsError())
    payload = CreateOccupationFieldRequest(
        code="cyber_security",
        display_name="网络安全",
    )

    result = asyncio.run(create_occupation_field(payload, service))

    assert isinstance(result, JSONResponse)
    assert result.status_code == 409
    assert json.loads(result.body)["error"]["code"] == "FIELD_CODE_CONFLICT"


def test_get_endpoint_returns_not_found() -> None:
    service = MagicMock(spec=OccupationFieldService)
    service.get = AsyncMock(side_effect=OccupationFieldNotFoundError())

    result = asyncio.run(get_occupation_field("missing", service))

    assert isinstance(result, JSONResponse)
    assert result.status_code == 404
    assert json.loads(result.body)["error"]["code"] == "FIELD_NOT_FOUND"


def test_update_endpoint_can_clear_description() -> None:
    service = MagicMock(spec=OccupationFieldService)
    service.update = AsyncMock(return_value=make_result(description=None))
    payload = UpdateOccupationFieldRequest(description=None)

    result = asyncio.run(update_occupation_field("cyber_security", payload, service))

    assert result["data"]["description"] is None
    command = service.update.await_args.args[1]
    assert isinstance(command, UpdateOccupationFieldCommand)
    assert command.description_provided is True


def test_publish_and_archive_endpoints_map_transition_conflicts() -> None:
    service = MagicMock(spec=OccupationFieldService)
    service.publish = AsyncMock(
        side_effect=OccupationFieldTransitionError("不能发布")
    )
    service.archive = AsyncMock(
        side_effect=OccupationFieldTransitionError("不能归档")
    )

    publish_result = asyncio.run(
        publish_occupation_field("cyber_security", service)
    )
    archive_result = asyncio.run(
        archive_occupation_field("cyber_security", service)
    )

    assert publish_result.status_code == 409
    assert archive_result.status_code == 409


def test_invalid_field_code_uses_validation_error_envelope() -> None:
    client = TestClient(create_app())

    response = client.post(
        "/api/v1/fields",
        json={"code": "Cyber-Security", "display_name": "网络安全"},
    )

    assert response.status_code == 400
    assert response.json()["error"]["code"] == "VALIDATION_ERROR"
