from __future__ import annotations

from types import SimpleNamespace

from artifex.rag.evidence_projection_worker import (
    _derive_canal_event_id,
    _extract_pk,
    _is_valid_json,
)


def _record(offset: int) -> SimpleNamespace:
    return SimpleNamespace(topic="artifex.canal.binlog", partition=0, offset=offset)


def test_event_id_prefers_binlog_coordinates() -> None:
    msg = {
        "database": "artifex",
        "table": "jobs",
        "type": "UPDATE",
        "pkNames": ["job_id"],
        "logfileName": "mysql-bin.000001",
        "logfileOffset": 123,
    }
    row = {"workspace_id": "ws_a", "job_id": "job_1"}
    first = _derive_canal_event_id(msg, 0, row, _record(1))
    second = _derive_canal_event_id(msg, 0, row, _record(99))
    assert first == second
    assert "mysql-bin.000001:123" in first


def test_event_id_uses_deterministic_adapter_id_across_kafka_offsets() -> None:
    msg = {
        "id": 4242,
        "es": 1700000000000,
        "database": "artifex",
        "table": "jobs",
        "type": "UPDATE",
        "pkNames": ["job_id"],
    }
    row = {"workspace_id": "ws_a", "job_id": "job_1"}
    first = _derive_canal_event_id(msg, 0, row, _record(1))
    second = _derive_canal_event_id(msg, 0, row, _record(2))
    assert first == second
    assert "id=4242:es=1700000000000" in first


def test_event_id_falls_back_to_kafka_coordinate_without_ids() -> None:
    msg = {
        "database": "artifex",
        "table": "jobs",
        "type": "INSERT",
        "pkNames": ["job_id"],
    }
    row = {"workspace_id": "ws_a", "job_id": "job_1"}
    first = _derive_canal_event_id(msg, 0, row, _record(1))
    second = _derive_canal_event_id(msg, 0, row, _record(2))
    assert first != second
    assert "artifex.canal.binlog:0:1" in first


def test_extract_pk_and_json_validation() -> None:
    assert _extract_pk(["job_id"], {"job_id": "job_1"}) == "job_1"
    assert _extract_pk(None, {"skill_id": "skill_1"}) == "skill_1"
    assert _is_valid_json('{"a": 1}') is True
    assert _is_valid_json("not-json") is False
