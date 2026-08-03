from __future__ import annotations

import asyncio
from functools import wraps
import json
from pathlib import Path
import sys
from types import SimpleNamespace
from typing import Any

import pytest

sys.path.insert(0, str(Path(__file__).parents[2] / "tools"))
import reclassify_training_labels as relabel  # noqa: E402


def async_test(function: Any) -> Any:
    @wraps(function)
    def wrapped(*args: Any, **kwargs: Any) -> Any:
        return asyncio.run(function(*args, **kwargs))

    return wrapped


def make_record(position: int, *, skill_count: int = 2) -> relabel.RecordInput:
    record_id = f"job_test_{position}"
    fields = (
        {
            "code": "software_development",
            "display_name": "软件开发",
            "description": "软件开发岗位",
        },
        {
            "code": "marketing",
            "display_name": "市场与品牌",
            "description": "市场营销岗位",
        },
    )
    skills = [
        {
            "name": f"技能{index}",
            "category": "software_development",
            "evidence_segment_ids": ["seg_1"],
        }
        for index in range(skill_count)
    ]
    assistant = {
        "schema_version": "1.2.0",
        "field": "software_development",
        "skills": skills,
    }
    payload = {
        "available_fields": list(fields),
        "job_posting": {
            "normalized_title": "后端工程师",
            "segments": [
                {"segment_id": "seg_1", "text": "负责软件开发与系统维护。"},
                {"segment_id": "seg_title", "text": "后端工程师"},
            ],
        },
    }
    record = {
        "messages": [
            {"role": "system", "content": "system"},
            {"role": "user", "content": "请分类：" + json.dumps(payload, ensure_ascii=False)},
            {"role": "assistant", "content": json.dumps(assistant, ensure_ascii=False)},
        ],
        "metadata": {"record_id": record_id},
    }
    request_item = {
        "id": f"r{position}",
        "t": f"后端工程师{position}",
        "f": "后端工程师",
        "s": [{"n": skill["name"], "e": "负责软件开发与系统维护。"} for skill in skills],
    }
    return relabel.RecordInput(
        position=position,
        line=position + 1,
        record_id=record_id,
        record=record,
        assistant=assistant,
        allowed_fields=fields,
        request_item=request_item,
    )


def valid_item(record: relabel.RecordInput) -> dict[str, Any]:
    return {
        "id": record.alias,
        "field": "software_development",
        "categories": ["software_development"] * len(record.assistant["skills"]),
    }


class FakeCompletions:
    def __init__(self, handler: Any) -> None:
        self.handler = handler
        self.payloads: list[dict[str, Any]] = []
        self.calls = 0

    async def create(self, **kwargs: Any) -> Any:
        self.calls += 1
        payload = json.loads(kwargs["messages"][1]["content"])
        self.payloads.append(payload)
        content = self.handler(payload, self.calls)
        return SimpleNamespace(
            choices=[
                SimpleNamespace(
                    finish_reason="stop",
                    message=SimpleNamespace(content=content),
                )
            ],
            usage=SimpleNamespace(prompt_tokens=100, completion_tokens=20),
        )


class FakeClient:
    def __init__(self, handler: Any) -> None:
        completions = FakeCompletions(handler)
        self.completions = completions
        self.chat = SimpleNamespace(completions=completions)


class BalanceError(RuntimeError):
    status_code = 402


@async_test
async def test_partial_response_retries_only_invalid_record() -> None:
    first = [make_record(0), make_record(1)]

    def handler(payload: dict[str, Any], call_number: int) -> str:
        ids = [item["id"] for item in payload["records"]]
        if call_number == 1:
            return json.dumps(
                {"items": [valid_item(first[0]), {"id": ids[1], "field": "bad", "categories": []}]}
            )
        assert ids == [first[1].alias]
        return json.dumps({"items": [valid_item(first[1])]})

    client = FakeClient(handler)
    result = await relabel.run_api(
        first,
        concurrency=2,
        batch_size=30,
        max_retries=1,
        retry_base_seconds=0,
        max_output_tokens=1000,
        client=client,
        model_name="test-model",
        base_url="https://example.test",
    )

    assert not result.failures
    assert set(result.classifications) == {item.record_id for item in first}
    assert client.completions.calls == 2
    assert [item["id"] for item in client.completions.payloads[1]["records"]] == [
        first[1].alias
    ]
    assert result.metrics.retried_records == 1


@async_test
async def test_invalid_json_batch_is_split_and_retried() -> None:
    records = [make_record(0), make_record(1)]

    def handler(payload: dict[str, Any], call_number: int) -> str:
        if len(payload["records"]) == 2:
            return "not json"
        alias = payload["records"][0]["id"]
        record = records[int(alias[1:])]
        return json.dumps({"items": [valid_item(record)]})

    client = FakeClient(handler)
    result = await relabel.run_api(
        records,
        concurrency=2,
        batch_size=30,
        max_retries=1,
        retry_base_seconds=0,
        max_output_tokens=1000,
        client=client,
        model_name="test-model",
        base_url="https://example.test",
    )

    assert not result.failures
    assert client.completions.calls == 3
    assert all(len(payload["records"]) == 1 for payload in client.completions.payloads[1:])


@async_test
async def test_cache_hit_avoids_llm_call(tmp_path: Path) -> None:
    record = make_record(0)
    cache = relabel.ClassificationCache(tmp_path / "cache.sqlite3")
    key = relabel.cache_material(
        record,
        model_name="test-model",
        base_url="https://example.test",
    )
    cache.put_many(
        {key: {"field": "software_development", "skill_categories": [
            "software_development",
            "software_development",
        ]}},
        model_name="test-model",
    )
    cache.close()
    cache = relabel.ClassificationCache(tmp_path / "cache.sqlite3")
    client = FakeClient(lambda _payload, _call: pytest.fail("cache miss"))

    result = await relabel.run_api(
        [record],
        concurrency=1,
        batch_size=30,
        max_retries=0,
        max_output_tokens=1000,
        cache=cache,
        client=client,
        model_name="test-model",
        base_url="https://example.test",
    )
    cache.close()

    assert not result.failures
    assert result.metrics.cache_hits == 1
    assert result.metrics.cache_misses == 0
    assert result.metrics.api_calls == 0


def test_prompt_is_stable_and_request_is_compact() -> None:
    records = [make_record(0), make_record(1)]
    first = relabel.system_prompt(records[0].allowed_fields)
    second = relabel.system_prompt(records[1].allowed_fields)
    assert first == second
    payload = relabel.request_payload(records)
    assert set(payload) == {"records"}
    assert "metadata" not in json.dumps(payload, ensure_ascii=False)
    assert "available_fields" not in json.dumps(payload, ensure_ascii=False)


def test_token_budget_splits_batches() -> None:
    records = [make_record(index) for index in range(5)]
    for record in records:
        record.request_item["f"] = "岗位证据" * 500
    batches = relabel.build_batches(
        records,
        batch_size=30,
        max_input_tokens_per_batch=1000,
    )
    assert len(batches) > 1
    assert all(len(batch.records) == 1 for batch in batches)


def test_string_index_dictionary_is_normalized() -> None:
    assert relabel.normalize_skill_categories(
        {"0": "software_development", "1": "data_ai"},
        2,
    ) == ["software_development", "data_ai"]


def test_cache_key_changes_with_prompt_version(monkeypatch: pytest.MonkeyPatch) -> None:
    record = make_record(0)
    first = relabel.cache_material(
        record,
        model_name="test-model",
        base_url="https://example.test",
    )
    monkeypatch.setattr(relabel, "PROMPT_VERSION", "field-skill-reclassify-test")
    second = relabel.cache_material(
        record,
        model_name="test-model",
        base_url="https://example.test",
    )
    assert first != second


def test_output_validation_reports_missing_id(tmp_path: Path) -> None:
    records = [make_record(0), make_record(1)]
    classifications = {
        record.record_id: {
            "field": "software_development",
            "skill_categories": ["software_development"] * 2,
        }
        for record in records
    }
    training_tmp = tmp_path / "training.jsonl.tmp"
    audit_tmp = tmp_path / "audit.jsonl.tmp"
    relabel.write_outputs_temp(
        records[:1],
        classifications,
        training_tmp,
        audit_tmp,
    )

    validation = relabel.validate_outputs(
        records,
        classifications,
        training_tmp,
        audit_tmp,
    )

    assert records[1].record_id in validation.missing_record_ids
    assert validation.errors


def test_atomic_pair_commit_rolls_back_on_second_replace(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    training = tmp_path / "training.jsonl"
    audit = tmp_path / "audit.jsonl"
    training_tmp = tmp_path / "training.jsonl.tmp"
    audit_tmp = tmp_path / "audit.jsonl.tmp"
    training.write_text("old-training", encoding="utf-8")
    audit.write_text("old-audit", encoding="utf-8")
    training_tmp.write_text("new-training", encoding="utf-8")
    audit_tmp.write_text("new-audit", encoding="utf-8")
    original_replace = relabel.os.replace

    def failing_replace(source: str | bytes, destination: str | bytes) -> None:
        if str(source) == str(audit_tmp) and str(destination) == str(audit):
            raise OSError("simulated second commit failure")
        original_replace(source, destination)

    monkeypatch.setattr(relabel.os, "replace", failing_replace)
    with pytest.raises(OSError, match="second commit"):
        relabel.commit_output_pair(training_tmp, audit_tmp, training, audit)

    assert training.read_text(encoding="utf-8") == "old-training"
    assert audit.read_text(encoding="utf-8") == "old-audit"
    assert not training_tmp.exists()
    assert not audit_tmp.exists()


def test_duplicate_input_record_id_is_rejected(tmp_path: Path) -> None:
    record = make_record(0).record
    path = tmp_path / "records.jsonl"
    line = json.dumps(record, ensure_ascii=False)
    path.write_text(line + "\n" + line + "\n", encoding="utf-8")

    records, errors = relabel.load_records(path)

    assert len(records) == 1
    assert errors and "duplicate record_id" in errors[0]["error"]


@async_test
async def test_non_retryable_error_is_not_repeated() -> None:
    class RaisingCompletions:
        calls = 0

        async def create(self, **_kwargs: Any) -> Any:
            self.calls += 1
            raise BalanceError("Insufficient Balance")

    completions = RaisingCompletions()
    client = SimpleNamespace(chat=SimpleNamespace(completions=completions))
    result = await relabel.run_api(
        [make_record(0), make_record(1)],
        concurrency=2,
        batch_size=30,
        max_retries=5,
        retry_base_seconds=0,
        max_output_tokens=1000,
        client=client,
        model_name="test-model",
        base_url="https://example.test",
    )

    assert len(result.failures) == 2
    assert completions.calls == 1
    assert result.metrics.retry_requests == 0
