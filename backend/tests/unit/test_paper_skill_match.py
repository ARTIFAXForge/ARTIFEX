from __future__ import annotations

import asyncio
import json
from pathlib import Path
import re
import sys
from types import SimpleNamespace
from typing import Any

import pytest

sys.path.insert(0, str(Path(__file__).parents[2] / "tools"))
import evaluate_paper_skill_match as paper  # noqa: E402


def make_rows(*case_ids: str) -> list[dict[str, Any]]:
    return [
        {
            "case_id": case_id,
            "left": f"技能 A {case_id}",
            "right": f"技能 B {case_id}",
            "candidates": [
                {"name": f"ESCO {case_id}", "retrieved_for": ["A", "B"]}
            ],
        }
        for case_id in case_ids
    ]


class FakeAsyncOpenAI:
    instances: list[FakeAsyncOpenAI] = []
    invalid_first_default = False

    def __init__(self, **_: Any) -> None:
        self.calls: list[dict[str, Any]] = []
        self.invalid_first = self.__class__.invalid_first_default
        self.chat = SimpleNamespace(completions=self)
        self.__class__.instances.append(self)

    async def create(self, **kwargs: Any) -> Any:
        self.calls.append(kwargs)
        if self.invalid_first and len(self.calls) == 1:
            payload: dict[str, Any] = {"items": []}
        else:
            prompt = kwargs["messages"][1]["content"]
            case_ids = re.findall(r"^Case ID: ([^\n]+)$", prompt, re.MULTILINE)
            relations = {
                "a": "EXACT",
                "b": "RELATED",
                "c": "DIFFERENT",
            }
            payload = {
                "items": [
                    {
                        "case_id": case_id,
                        "relation": relations.get(case_id, "DIFFERENT"),
                        "reason": f"reason-{case_id}",
                    }
                    for case_id in reversed(case_ids)
                ]
            }
        return SimpleNamespace(
            choices=[
                SimpleNamespace(
                    message=SimpleNamespace(content=json.dumps(payload))
                )
            ]
        )

    async def close(self) -> None:
        return None


def install_fake_openai(
    monkeypatch: pytest.MonkeyPatch, *, invalid_first: bool = False
) -> None:
    FakeAsyncOpenAI.instances.clear()
    monkeypatch.setattr(FakeAsyncOpenAI, "invalid_first_default", invalid_first)
    monkeypatch.setitem(
        sys.modules,
        "openai",
        SimpleNamespace(AsyncOpenAI=FakeAsyncOpenAI),
    )


def test_llm_classifier_batches_and_maps_items(monkeypatch: pytest.MonkeyPatch) -> None:
    install_fake_openai(monkeypatch)
    rows = make_rows("a", "b", "c")

    stats = asyncio.run(
        paper.classify_skill_pairs(
            rows,
            base_url="https://example.test/v1",
            api_key="test-key",
            model_name="test-model",
            concurrency=2,
            retries=0,
            batch_size=2,
        )
    )

    assert stats == {
        "eligible": 3,
        "success": 3,
        "failed": 0,
        "requests": 2,
        "batch_count": 2,
        "batch_size": 2,
    }
    assert [row["llm_relation"] for row in rows] == ["EXACT", "RELATED", "DIFFERENT"]
    assert len(FakeAsyncOpenAI.instances) == 1
    assert len(FakeAsyncOpenAI.instances[0].calls) == 2


def test_invalid_batch_is_split_and_retried_per_pair(monkeypatch: pytest.MonkeyPatch) -> None:
    install_fake_openai(monkeypatch, invalid_first=True)
    rows = make_rows("a", "b")
    stats = asyncio.run(
        paper.classify_skill_pairs(
            rows,
            base_url="https://example.test/v1",
            api_key="test-key",
            model_name="test-model",
            concurrency=1,
            retries=0,
            batch_size=2,
        )
    )

    assert stats["requests"] == 3
    assert stats["success"] == 2
    assert stats["failed"] == 0
    assert all(row["llm_status"] == "ok" for row in rows)


def test_llm_batch_size_reads_env_with_default(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.delenv(paper.LLM_BATCH_SIZE_ENV, raising=False)
    assert paper.llm_batch_size_from_env(tmp_path / "missing.env") == 16

    env_file = tmp_path / ".env"
    env_file.write_text(f"{paper.LLM_BATCH_SIZE_ENV}=7\n", encoding="utf-8")
    assert paper.llm_batch_size_from_env(env_file) == 7

    monkeypatch.setenv(paper.LLM_BATCH_SIZE_ENV, "9")
    assert paper.llm_batch_size_from_env(env_file) == 9

    monkeypatch.setenv(paper.LLM_BATCH_SIZE_ENV, "33")
    with pytest.raises(ValueError, match="between 1 and 32"):
        paper.llm_batch_size_from_env(env_file)
