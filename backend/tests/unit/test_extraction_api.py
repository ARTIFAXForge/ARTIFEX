from __future__ import annotations

import asyncio
import re
import json
from datetime import UTC, datetime
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import AsyncMock, MagicMock

import pytest
import yaml

from artifex.api.routers.extractions import (
    _parse_if_match,
    get_current_extraction,
    get_current_extraction_evidence,
    get_extraction_revision,
    list_extraction_revisions,
    restore_extraction_revision,
    update_current_extraction,
)
from artifex.api.schemas.extraction import (
    ExtractionMutationRequest,
    ExtractionRestoreRequest,
)
from artifex.extraction.limits import (
    MAX_EXTRACTION_EVIDENCE_REFERENCES,
    MAX_EXTRACTION_MUTATION_REASON_CHARS,
    MAX_EXTRACTION_RESPONSIBILITIES,
)
from artifex.extraction.revisions import build_diff
from artifex.main import create_app
from artifex.models.extraction import ExtractionRevision
from artifex.ontology.extraction_revision import (
    ExtractionMutationResult,
    ExtractionNotFoundError,
    ExtractionPageResult,
    ExtractionRevisionConflictError,
    ExtractionRevisionIdempotencyConflictError,
    ExtractionRevisionNotFoundError,
    ExtractionRevisionService,
    ExtractionSourceChangedError,
    ExtractionValidationError,
)


def _payload() -> dict[str, object]:
    return {
        "title": "Python 工程师",
        "field": "software_development",
        "level": "senior",
        "definition": {
            "text": "负责后端服务。",
            "confidence": 0.9,
            "evidence_ids": ["ev_1"],
        },
        "responsibilities": [
            {
                "text": "开发服务",
                "confidence": 0.8,
                "evidence_ids": ["ev_1"],
            }
        ],
        "application_scenarios": [],
        "skills": [
            {
                "skill_id": "skill_python",
                "name": "Python",
                "required": True,
                "weight": 0.9,
                "confidence": 0.95,
                "evidence_ids": ["ev_1"],
                "category": "software_development",
            }
        ],
        "overall_confidence": 0.9,
        "warnings": [],
    }


def _revision(*, revision_no: int = 2) -> ExtractionRevision:
    return ExtractionRevision(
        revision_id=f"exrev_{revision_no}",
        job_id="job_1",
        resource_type="job",
        resource_id="job_1",
        revision_no=revision_no,
        source="human",
        created_by="user_1",
        created_at=datetime(2026, 8, 20, tzinfo=UTC),
        change_reason="人工修订",
        payload=_payload(),
        payload_digest="a" * 64,
        schema_version="2.0.0",
        normalizer_version="extraction-normalizer/1.0",
        diff_version="extraction-diff/1.0",
        diff_from_parent={},
        diff_summary="岗位内容已更新。",
    )


def _request() -> MagicMock:
    request = MagicMock()
    request.state.principal = SimpleNamespace(actor_id="user_1")
    return request


def test_extraction_mutation_request_rejects_oversized_reason() -> None:
    with pytest.raises(ValueError, match="reason"):
        ExtractionMutationRequest(
            payload=_payload(),
            reason="修" * (MAX_EXTRACTION_MUTATION_REASON_CHARS + 1),
        )


def test_extraction_openapi_exposes_payload_collection_limits() -> None:
    schemas = create_app().openapi()["components"]["schemas"]
    payload = schemas["ExtractionPayload"]["properties"]
    text = schemas["ExtractionText"]["properties"]

    assert payload["responsibilities"]["maxItems"] == MAX_EXTRACTION_RESPONSIBILITIES
    assert text["evidence_ids"]["maxItems"] == MAX_EXTRACTION_EVIDENCE_REFERENCES


@pytest.mark.parametrize(
    ("value", "expected"),
    [
        ("0", 0),
        ("1", 1),
        ('"7"', 7),
        ('W/"9"', 9),
        ('  "12"  ', 12),
    ],
)
def test_parse_if_match_accepts_complete_revision_tags(
    value: str,
    expected: int,
) -> None:
    assert _parse_if_match(value) == expected


@pytest.mark.parametrize(
    "value",
    [
        None,
        "",
        "01",
        '"1',
        '1"',
        'W/"1',
        'W/1"',
        "W/1",
        "*",
        '"1", "2"',
    ],
)
def test_parse_if_match_rejects_malformed_or_ambiguous_tags(
    value: str | None,
) -> None:
    assert _parse_if_match(value) is None


def test_static_if_match_pattern_rejects_unbalanced_tags() -> None:
    contract_path = Path(__file__).resolve().parents[3] / "contracts/api/openapi.yaml"
    contract = yaml.safe_load(contract_path.read_text(encoding="utf-8"))
    pattern = contract["components"]["parameters"]["IfMatchRevision"]["schema"][
        "pattern"
    ]
    matcher = re.compile(pattern)

    assert matcher.fullmatch('"7"') is not None
    assert matcher.fullmatch('W/"7"') is not None
    assert matcher.fullmatch('"7') is None
    assert matcher.fullmatch('7"') is None
    assert matcher.fullmatch("W/7") is None


def test_get_current_extraction_returns_etag_and_snapshot() -> None:
    service = MagicMock(spec=ExtractionRevisionService)
    service.get_current = AsyncMock(return_value=_revision())

    response = asyncio.run(get_current_extraction("job_1", service))

    assert response.headers["etag"] == '"2"'
    body = json.loads(response.body)
    assert body["data"]["revision_id"] == "exrev_2"
    assert body["data"]["payload"]["title"] == "Python 工程师"

    service.get_current = AsyncMock(side_effect=ExtractionNotFoundError("job_1"))
    missing = asyncio.run(get_current_extraction("job_1", service))
    assert missing.status_code == 404
    assert json.loads(missing.body)["error"]["code"] == "EXTRACTION_NOT_FOUND"


def test_get_current_extraction_rebuilds_compact_summary_for_legacy_rows() -> None:
    before = _payload()
    after = _payload()
    after["title"] = "Python 工程师2"
    revision = _revision()
    revision.diff_from_parent = build_diff(before, after)
    revision.diff_summary = "旧版摘要包含完整结构化对象"
    service = MagicMock(spec=ExtractionRevisionService)
    service.get_current = AsyncMock(return_value=revision)

    response = asyncio.run(get_current_extraction("job_1", service))

    body = json.loads(response.body)
    assert body["data"]["diff_summary"] == (
        "岗位名称由“Python 工程师”修改为“Python 工程师2”。"
    )


def test_get_current_extraction_evidence_returns_claim_to_original_mapping() -> None:
    service = MagicMock(spec=ExtractionRevisionService)
    service.get_current_evidence_claims = AsyncMock(
        return_value=[
            {
                "claim_type": "title",
                "text": "Python 工程师",
                "requirement_type": None,
                "evidence": [
                    {
                        "evidence_id": "ev_1",
                        "segment_id": "seg_title",
                        "text_span": "Python 工程师",
                        "source_text": "招聘岗位：Python 工程师",
                    }
                ],
            }
        ]
    )

    response = asyncio.run(get_current_extraction_evidence("job_1", service))

    assert response["data"]["claims"][0]["claim_type"] == "title"
    assert response["data"]["claims"][0]["evidence"][0]["source_text"] == (
        "招聘岗位：Python 工程师"
    )

    service.get_current_evidence_claims = AsyncMock(
        side_effect=ExtractionNotFoundError("job_1")
    )
    missing = asyncio.run(get_current_extraction_evidence("job_1", service))
    assert missing.status_code == 404
    assert json.loads(missing.body)["error"]["code"] == "EXTRACTION_NOT_FOUND"


@pytest.mark.parametrize("if_match", [None, '"1', "W/1"])
def test_update_extraction_requires_valid_if_match_without_calling_service(
    if_match: str | None,
) -> None:
    service = MagicMock(spec=ExtractionRevisionService)
    service.create_human_revision = AsyncMock()

    response = asyncio.run(
        update_current_extraction(
            "job_1",
            _request(),
            ExtractionMutationRequest(payload=_payload(), reason="人工修订"),
            service,
            "request-1",
            if_match,
        )
    )

    assert response.status_code == 428
    assert json.loads(response.body)["error"]["code"] == "EXTRACTION_REVISION_REQUIRED"
    service.create_human_revision.assert_not_awaited()


def test_update_extraction_forwards_identity_and_returns_etag() -> None:
    revision = _revision()
    service = MagicMock(spec=ExtractionRevisionService)
    service.create_human_revision = AsyncMock(
        return_value=ExtractionMutationResult(
            changed=True,
            current=revision,
            revision=revision,
            job_version_id="jobv_2",
        )
    )

    response = asyncio.run(
        update_current_extraction(
            "job_1",
            _request(),
            ExtractionMutationRequest(payload=_payload(), reason="人工修订"),
            service,
            "request-1",
            'W/"1"',
        )
    )

    assert response.headers["etag"] == '"2"'
    assert json.loads(response.body)["data"]["changed"] is True
    call = service.create_human_revision.await_args.kwargs
    assert call["expected_revision_no"] == 1
    assert call["idempotency_key"] == "request-1"
    assert call["actor_id"] == "user_1"
    assert call["change_reason"] == "人工修订"


@pytest.mark.parametrize(
    ("error", "expected_status", "expected_code"),
    [
        (ExtractionNotFoundError("job_1"), 404, "EXTRACTION_NOT_FOUND"),
        (
            ExtractionRevisionConflictError("冲突"),
            409,
            "EXTRACTION_REVISION_CONFLICT",
        ),
        (
            ExtractionRevisionIdempotencyConflictError("冲突"),
            409,
            "EXTRACTION_IDEMPOTENCY_CONFLICT",
        ),
        (
            ExtractionValidationError("无效"),
            400,
            "EXTRACTION_VALIDATION_FAILED",
        ),
    ],
)
def test_update_extraction_maps_domain_errors(
    error: Exception,
    expected_status: int,
    expected_code: str,
) -> None:
    service = MagicMock(spec=ExtractionRevisionService)
    service.create_human_revision = AsyncMock(side_effect=error)

    response = asyncio.run(
        update_current_extraction(
            "job_1",
            _request(),
            ExtractionMutationRequest(payload=_payload(), reason="人工修订"),
            service,
            "request-1",
            '"1"',
        )
    )

    assert response.status_code == expected_status
    assert json.loads(response.body)["error"]["code"] == expected_code


def test_restore_extraction_forwards_reason_and_returns_etag() -> None:
    revision = _revision(revision_no=3)
    service = MagicMock(spec=ExtractionRevisionService)
    service.restore_revision = AsyncMock(
        return_value=ExtractionMutationResult(
            changed=True,
            current=revision,
            revision=revision,
            job_version_id="jobv_3",
        )
    )

    response = asyncio.run(
        restore_extraction_revision(
            "job_1",
            1,
            _request(),
            service,
            "request-2",
            ExtractionRestoreRequest(reason="恢复基线"),
            '"2"',
        )
    )

    assert response.headers["etag"] == '"3"'
    call = service.restore_revision.await_args.kwargs
    assert call["target_revision_no"] == 1
    assert call["expected_revision_no"] == 2
    assert call["change_reason"] == "恢复基线"
    assert call["actor_id"] == "user_1"


def test_restore_extraction_requires_valid_if_match_without_calling_service() -> None:
    service = MagicMock(spec=ExtractionRevisionService)
    service.restore_revision = AsyncMock()

    response = asyncio.run(
        restore_extraction_revision(
            "job_1",
            1,
            _request(),
            service,
            "request-2",
            None,
            'W/1"',
        )
    )

    assert response.status_code == 428
    assert json.loads(response.body)["error"]["code"] == "EXTRACTION_REVISION_REQUIRED"
    service.restore_revision.assert_not_awaited()


@pytest.mark.parametrize(
    ("error", "expected_status", "expected_code"),
    [
        (ExtractionNotFoundError("job_1"), 404, "EXTRACTION_NOT_FOUND"),
        (
            ExtractionRevisionNotFoundError("job_1@1"),
            404,
            "EXTRACTION_REVISION_NOT_FOUND",
        ),
        (
            ExtractionRevisionConflictError("冲突"),
            409,
            "EXTRACTION_REVISION_CONFLICT",
        ),
        (ExtractionSourceChangedError("job_1"), 409, "EXTRACTION_SOURCE_CHANGED"),
        (
            ExtractionRevisionIdempotencyConflictError("冲突"),
            409,
            "EXTRACTION_IDEMPOTENCY_CONFLICT",
        ),
        (
            ExtractionValidationError("无效"),
            400,
            "EXTRACTION_VALIDATION_FAILED",
        ),
    ],
)
def test_restore_extraction_maps_domain_errors(
    error: Exception,
    expected_status: int,
    expected_code: str,
) -> None:
    service = MagicMock(spec=ExtractionRevisionService)
    service.restore_revision = AsyncMock(side_effect=error)

    response = asyncio.run(
        restore_extraction_revision(
            "job_1",
            1,
            _request(),
            service,
            "request-2",
            None,
            '"2"',
        )
    )

    assert response.status_code == expected_status
    assert json.loads(response.body)["error"]["code"] == expected_code


def test_list_and_get_revision_map_missing_resources() -> None:
    revision = _revision()
    service = MagicMock(spec=ExtractionRevisionService)
    service.list_history = AsyncMock(
        return_value=ExtractionPageResult(
            items=(revision,),
            page=1,
            page_size=20,
            total=1,
            has_next=False,
        )
    )
    listed = asyncio.run(
        list_extraction_revisions("job_1", service, 1, 20)
    )
    assert listed["data"]["items"][0]["revision_id"] == "exrev_2"

    service.list_history = AsyncMock(side_effect=ExtractionNotFoundError("job_1"))
    missing_list = asyncio.run(
        list_extraction_revisions("job_1", service, 1, 20)
    )
    assert missing_list.status_code == 404

    service.get_revision = AsyncMock(return_value=revision)
    found_revision = asyncio.run(get_extraction_revision("job_1", 2, service))
    assert found_revision.headers["etag"] == '"2"'

    service.get_revision = AsyncMock(
        side_effect=ExtractionRevisionNotFoundError("job_1@2")
    )
    missing_revision = asyncio.run(
        get_extraction_revision("job_1", 2, service)
    )
    assert missing_revision.status_code == 404
    assert (
        json.loads(missing_revision.body)["error"]["code"]
        == "EXTRACTION_REVISION_NOT_FOUND"
    )
