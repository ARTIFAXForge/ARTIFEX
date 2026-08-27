from __future__ import annotations

import asyncio
import json
from unittest.mock import AsyncMock, MagicMock

import pytest
from fastapi.responses import JSONResponse
from fastapi.testclient import TestClient
from pydantic import ValidationError
from sqlalchemy.dialects import postgresql
from sqlalchemy.exc import IntegrityError
from sqlalchemy.ext.asyncio import AsyncSession

from artifex.api.routers.fields import (
    create_occupation_field,
    get_occupation_field,
    list_occupation_fields,
    unarchive_occupation_field,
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
from artifex.ontology.field_limits import MAX_FIELD_DESCRIPTION_CHARS
from artifex.ontology.field_service import (
    CreateOccupationFieldCommand,
    OccupationFieldAlreadyExistsError,
    OccupationFieldNotFoundError,
    OccupationFieldPageResult,
    OccupationFieldResult,
    OccupationFieldService,
    OccupationFieldTransitionError,
    OccupationFieldValidationError,
    UpdateOccupationFieldCommand,
)
from artifex.storage.postgres.fields import OccupationFieldRepository
from artifex.storage.postgres.workspace_scope import SKIP_WORKSPACE_SCOPE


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
    fields_table = Base.metadata.tables["occupation_fields"]
    assert tuple(fields_table.primary_key.columns.keys()) == (
        "workspace_id",
        "code",
    )
    foreign_keys = Base.metadata.tables["jobs"].c.field.foreign_keys
    assert {foreign_key.target_fullname for foreign_key in foreign_keys} == {
        "occupation_fields.code"
    }


@pytest.mark.parametrize(
    ("request_model", "payload"),
    [
        (
            CreateOccupationFieldRequest,
            {
                "code": "cyber_security",
                "display_name": "网络安全",
                "display_nmae": "拼写错误",
            },
        ),
        (
            UpdateOccupationFieldRequest,
            {
                "display_name": "网络与信息安全",
                "display_nmae": "拼写错误",
            },
        ),
    ],
)
def test_field_mutation_requests_reject_unknown_keys(
    request_model: type[CreateOccupationFieldRequest]
    | type[UpdateOccupationFieldRequest],
    payload: dict[str, str],
) -> None:
    with pytest.raises(ValidationError):
        request_model.model_validate(payload)


@pytest.mark.parametrize(
    "request_model",
    [CreateOccupationFieldRequest, UpdateOccupationFieldRequest],
)
def test_field_mutation_requests_reject_oversized_descriptions(
    request_model: type[CreateOccupationFieldRequest]
    | type[UpdateOccupationFieldRequest],
) -> None:
    payload: dict[str, str] = {
        "description": "领" * (MAX_FIELD_DESCRIPTION_CHARS + 1)
    }
    if request_model is CreateOccupationFieldRequest:
        payload.update(code="cyber_security", display_name="网络安全")

    with pytest.raises(ValidationError, match="description"):
        request_model.model_validate(payload)


def test_service_creates_published_field() -> None:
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

    assert result.status == ReviewStatus.PUBLISHED.value
    persisted = repository.add.call_args.args[0]
    assert persisted.code == "cyber_security"
    repository.flush.assert_awaited_once_with()


def test_service_rejects_oversized_description_before_writing() -> None:
    repository = MagicMock(spec=OccupationFieldRepository)

    with pytest.raises(OccupationFieldValidationError, match="description"):
        asyncio.run(
            OccupationFieldService(repository, MagicMock()).create(
                CreateOccupationFieldCommand(
                    code="cyber_security",
                    display_name="网络安全",
                    description="领" * (MAX_FIELD_DESCRIPTION_CHARS + 1),
                )
            )
        )

    repository.add.assert_not_called()


def test_service_rejects_invalid_update_before_database_read() -> None:
    repository = MagicMock(spec=OccupationFieldRepository)
    repository.get_for_update = AsyncMock()

    with pytest.raises(OccupationFieldValidationError, match="description"):
        asyncio.run(
            OccupationFieldService(repository, MagicMock()).update(
                "cyber_security",
                UpdateOccupationFieldCommand(
                    display_name=None,
                    description="领" * (MAX_FIELD_DESCRIPTION_CHARS + 1),
                    description_provided=True,
                ),
            )
        )

    repository.get_for_update.assert_not_awaited()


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


def test_service_publishes_rejected_field_when_edited() -> None:
    session = MagicMock(spec=AsyncSession)
    repository = MagicMock(spec=OccupationFieldRepository)
    field = make_field(status=ReviewStatus.REJECTED.value)
    repository.get_for_update = AsyncMock(return_value=field)
    repository.flush = AsyncMock()
    service = OccupationFieldService(repository, session)

    result = asyncio.run(
        service.update(
            field.code,
            UpdateOccupationFieldCommand(
                display_name="网络与信息安全",
                description=None,
                description_provided=False,
            ),
        )
    )

    assert result.status == ReviewStatus.PUBLISHED.value
    assert result.display_name == "网络与信息安全"
    repository.flush.assert_awaited_once_with()


def test_service_rejects_editing_archived_field() -> None:
    session = MagicMock(spec=AsyncSession)
    repository = MagicMock(spec=OccupationFieldRepository)
    repository.get_for_update = AsyncMock(
        return_value=make_field(status=ReviewStatus.ARCHIVED.value)
    )

    with pytest.raises(OccupationFieldTransitionError, match="不能修改"):
        asyncio.run(
            OccupationFieldService(repository, session).update(
                "cyber_security",
                UpdateOccupationFieldCommand(
                    display_name="网络安全",
                    description=None,
                    description_provided=False,
                ),
            )
        )


def test_service_unarchives_field() -> None:
    session = MagicMock(spec=AsyncSession)
    repository = MagicMock(spec=OccupationFieldRepository)
    field = make_field(status=ReviewStatus.ARCHIVED.value)
    repository.get_for_update = AsyncMock(return_value=field)
    repository.flush = AsyncMock()

    result = asyncio.run(OccupationFieldService(repository, session).unarchive(field.code))

    assert result.status == ReviewStatus.PUBLISHED.value
    assert field.status == ReviewStatus.PUBLISHED.value
    repository.flush.assert_awaited_once_with()


def test_service_unarchive_field_is_idempotent_for_published_field() -> None:
    session = MagicMock(spec=AsyncSession)
    repository = MagicMock(spec=OccupationFieldRepository)
    repository.get_for_update = AsyncMock(
        return_value=make_field(status=ReviewStatus.PUBLISHED.value)
    )
    repository.flush = AsyncMock()

    result = asyncio.run(
        OccupationFieldService(repository, session).unarchive("cyber_security")
    )

    assert result.status == ReviewStatus.PUBLISHED.value
    repository.flush.assert_not_awaited()


def test_service_unarchive_field_rejects_non_archived_field() -> None:
    session = MagicMock(spec=AsyncSession)
    repository = MagicMock(spec=OccupationFieldRepository)
    repository.get_for_update = AsyncMock(
        return_value=make_field(status=ReviewStatus.DRAFT.value)
    )

    with pytest.raises(OccupationFieldTransitionError, match="不能取消归档"):
        asyncio.run(
            OccupationFieldService(repository, session).unarchive("cyber_security")
        )


def test_unarchive_field_endpoint_maps_transition_conflict() -> None:
    service = MagicMock(spec=OccupationFieldService)
    service.unarchive = AsyncMock(
        side_effect=OccupationFieldTransitionError("领域不能取消归档")
    )

    response = asyncio.run(unarchive_occupation_field("cyber_security", service))

    assert isinstance(response, JSONResponse)
    assert response.status_code == 409
    assert json.loads(response.body)["error"]["code"] == "FIELD_INVALID_TRANSITION"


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


def test_repository_lists_archived_fields_last_before_pagination() -> None:
    session = MagicMock(spec=AsyncSession)
    session.scalar = AsyncMock(return_value=0)
    scalar_result = MagicMock()
    scalar_result.all.return_value = []
    session.scalars = AsyncMock(return_value=scalar_result)

    items, total = asyncio.run(
        OccupationFieldRepository(session).list(
            page=1,
            page_size=20,
            status=None,
        )
    )

    assert items == []
    assert total == 0
    statement = session.scalars.await_args.args[0]
    compiled = statement.compile(dialect=postgresql.dialect())
    sql = " ".join(str(compiled).split())
    assert "ORDER BY CASE WHEN" in sql
    assert sql.index("ORDER BY CASE WHEN") < sql.index("LIMIT")
    assert ReviewStatus.ARCHIVED.value in compiled.params.values()


def test_repository_clones_catalog_with_explicit_cross_workspace_filter() -> None:
    session = MagicMock(spec=AsyncSession)
    session.scalars = AsyncMock(return_value=["field_a", "field_b"])

    cloned = asyncio.run(
        OccupationFieldRepository(session).clone_published_catalog(
            source_workspace_id="ws_default",
            target_workspace_id="ws_new",
        )
    )

    assert cloned == 2
    statement = session.scalars.await_args.args[0]
    sql = str(statement.compile(dialect=postgresql.dialect()))
    assert "INSERT INTO occupation_fields" in sql
    assert "source_field.workspace_id" in sql
    assert "ON CONFLICT (workspace_id, code) DO NOTHING" in sql
    assert statement.get_execution_options()[SKIP_WORKSPACE_SCOPE] is True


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


def test_unauthenticated_field_create_is_rejected_before_validation() -> None:
    client = TestClient(create_app())

    response = client.post(
        "/api/v1/fields",
        json={"code": "Cyber-Security", "display_name": "网络安全"},
    )

    assert response.status_code == 401
    assert response.json()["error"]["code"] == "HTTP_401"
