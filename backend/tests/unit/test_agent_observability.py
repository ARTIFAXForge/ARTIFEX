from __future__ import annotations

import asyncio
from datetime import UTC, datetime
from decimal import Decimal
import json
from pathlib import Path

import pytest

from artifex.agent.observability import (
    CostCalculator,
    ObservationAggregator,
    ObservationSummary,
    PlannerUsageRecorder,
    PriceTable,
    RunEventSource,
    TokenPrice,
    UnknownPriceError,
    UsageRecord,
    UsageRecordReader,
    UsageRecordSink,
    from_run_event,
    records_from_event_file,
    usage_record_from_planner_turn,
)
from artifex.core.llm_config import load_llm_catalog


def _record(
    *,
    record_id: str,
    latency: int,
    accepted: bool = True,
    outcome: str = "succeeded",
    workspace: str = "ws_default",
) -> UsageRecord:
    return UsageRecord(
        record_id=record_id,
        occurred_at=datetime(2026, 8, 13, 8, 0, tzinfo=UTC),
        workspace_id=workspace,
        run_id="run_1",
        model="m1",
        provider="test",
        input_tokens=1000,
        output_tokens=100,
        cache_read_tokens=100,
        latency_ms=latency,
        outcome=outcome,
        accepted=accepted,
    )


class TestPriceTable:
    def test_token_price_rejects_non_rmb_currency(self) -> None:
        with pytest.raises(ValueError, match="必须为 CNY"):
            TokenPrice(
                input_per_million=Decimal("1"),
                output_per_million=Decimal("2"),
                currency="USD",
            )

    def test_exact_and_wildcard_resolution(self) -> None:
        table = PriceTable(
            version="test/1.0",
            entries={
                "deepseek/deepseek-chat": TokenPrice(
                    input_per_million=Decimal("1"),
                    output_per_million=Decimal("2"),
                ),
                "deepseek/*": TokenPrice(
                    input_per_million=Decimal("3"),
                    output_per_million=Decimal("4"),
                ),
            },
            default=TokenPrice(
                input_per_million=Decimal("5"),
                output_per_million=Decimal("6"),
            ),
        )
        exact = table.price_for(provider="deepseek", model="deepseek-chat")
        wildcard = table.price_for(provider="deepseek", model="other")
        fallback = table.price_for(provider="unknown", model="x")
        assert exact.input_per_million == Decimal("1")
        assert wildcard.input_per_million == Decimal("3")
        assert fallback.input_per_million == Decimal("5")

    def test_unknown_raises_without_default(self) -> None:
        table = PriceTable(version="test/1.0", entries={})
        with pytest.raises(UnknownPriceError):
            table.price_for(provider="x", model="y")

    def test_from_catalog(self, tmp_path: Path) -> None:
        path = tmp_path / "llm.json"
        path.write_text(
            json.dumps(
                {
                    "providers": {
                        "deepseek": {
                            "baseUrl": "https://llm.example.test/v1",
                            "apiKey": "literal-key",
                            "models": [
                                {
                                    "id": "v3",
                                    "cost": {
                                        "input": 0.27,
                                        "output": 1.10,
                                        "currency": "CNY",
                                    },
                                }
                            ],
                        }
                    }
                }
            ),
            encoding="utf-8",
        )
        table = PriceTable.from_catalog(load_llm_catalog(path))
        assert table.version == "artifex-llm-cost/1.0"
        assert table.price_for(provider="deepseek", model="v3").input_per_million == Decimal(
            "0.27"
        )


class TestCostCalculator:
    def test_calculate(self) -> None:
        table = PriceTable(
            version="test/1.0",
            entries={
                "test/m1": TokenPrice(
                    input_per_million=Decimal("1"),
                    output_per_million=Decimal("2"),
                    cache_read_per_million=Decimal("0.5"),
                )
            },
        )
        calculator = CostCalculator(table)
        cost = calculator.calculate(
            provider="test",
            model="m1",
            input_tokens=1_000_000,
            output_tokens=1_000_000,
            cache_read_tokens=2_000_000,
        )
        assert cost == Decimal("4.0")

    def test_allow_unknown_zero(self) -> None:
        table = PriceTable(version="test/1.0", entries={})
        calculator = CostCalculator(table, allow_unknown=True)
        cost = calculator.calculate(
            provider="x",
            model="y",
            input_tokens=100,
            output_tokens=100,
        )
        assert cost == Decimal("0")


class TestRecords:
    def test_sink_reader_roundtrip(self, tmp_path: Path) -> None:
        path = tmp_path / "usage.jsonl"
        sink = UsageRecordSink(path)
        sink.append(_record(record_id="r1", latency=100))
        sink.append(_record(record_id="r2", latency=200))
        reader = UsageRecordReader([path])
        records = list(reader.iter_records())
        assert [record.record_id for record in records] == ["r1", "r2"]
        assert reader.skipped_lines == 0

    def test_reader_skips_corrupt_lines(self, tmp_path: Path) -> None:
        path = tmp_path / "usage.jsonl"
        path.write_text(
            _record(record_id="r1", latency=100).model_dump_json() + "\n{broken\n",
            encoding="utf-8",
        )
        reader = UsageRecordReader([path])
        records = list(reader.iter_records())
        assert len(records) == 1
        assert reader.skipped_lines == 1

    def test_shard_by_day(self, tmp_path: Path) -> None:
        sink = UsageRecordSink(tmp_path / "usage.jsonl", shard_by_day=True)
        sink.append(_record(record_id="r1", latency=100))
        files = list(tmp_path.glob("usage-*.jsonl"))
        assert len(files) == 1


class TestAggregator:
    def test_percentiles_and_rates(self) -> None:
        records = [
            _record(
                record_id=f"r{i}",
                latency=latency,
                accepted=i <= 4,
                outcome="succeeded" if i <= 4 else "failed",
            )
            for i, latency in enumerate((100, 200, 300, 400, 500), start=1)
        ]
        table = PriceTable(
            version="test/1.0",
            entries={
                "test/m1": TokenPrice(
                    input_per_million=Decimal("1"),
                    output_per_million=Decimal("2"),
                )
            },
        )
        summary = ObservationAggregator(
            records,
            CostCalculator(table),
        ).summarize()
        assert summary.total_records == 5
        assert summary.latency_ms == (300, 500, 500)
        assert summary.accepted_count == 4
        assert summary.success_rate == 0.8
        assert summary.cache_hit_rate == 100 / (1000 + 100)
        assert summary.cost_per_accepted_rmb is not None
        # 1M 输入 * 1 + 100*2/1M*... 用记录值精确断言
        expected = (
            Decimal(5 * 1000) * Decimal("1")
            + Decimal(5 * 100) * Decimal("2")
        ) / Decimal(1_000_000)
        assert summary.total_cost_rmb == expected

    def test_summary_json_roundtrip(self) -> None:
        records = [
            _record(
                record_id=f"r{i}",
                latency=latency,
                accepted=i <= 4,
                outcome="succeeded" if i <= 4 else "failed",
            )
            for i, latency in enumerate((100, 200, 300, 400, 500), start=1)
        ]
        table = PriceTable(
            version="test/1.0",
            entries={
                "test/m1": TokenPrice(
                    input_per_million=Decimal("1"),
                    output_per_million=Decimal("2"),
                )
            },
        )
        summary = ObservationAggregator(
            records,
            CostCalculator(table),
        ).summarize()
        rebuilt = ObservationSummary.from_dict(summary.to_dict())
        # to_dict 会对比率字段舍入到 4 位，round-trip 后与舍入值一致
        assert rebuilt.total_records == summary.total_records
        assert rebuilt.latency_ms == summary.latency_ms
        assert rebuilt.accepted_count == summary.accepted_count
        assert rebuilt.cache_hit_rate == round(summary.cache_hit_rate or 0, 4)
        assert rebuilt.success_rate == round(summary.success_rate or 0, 4)
        assert rebuilt.total_cost_rmb == summary.total_cost_rmb
        assert rebuilt.cost_per_accepted_rmb == summary.cost_per_accepted_rmb
        assert rebuilt.per_model == summary.per_model
        # 兼容普通元组形式的 latency_ms
        direct = ObservationSummary.from_dict(
            {
                **summary.to_dict(),
                "latency_ms": list(summary.latency_ms),
            }
        )
        assert direct.latency_ms == summary.latency_ms

    def test_empty_result_rate(self) -> None:
        records = [
            _record(record_id="r1", latency=10, outcome="failed"),
            _record(
                record_id="r2",
                latency=20,
                outcome="succeeded",
                accepted=True,
            ).model_copy(update={"empty_result": True}),
        ]
        summary = ObservationAggregator(records).summarize()
        assert summary.empty_result_rate == 0.5


class TestEventAdapterFromRunEvent:
    def test_tool_called_records_invocation_with_tool(self) -> None:
        record = from_run_event(
            RunEventSource(
                event_type="run.tool_called",
                run_id="run_1",
                node="execute_tools",
                payload={"tool_name": "matching.create_match"},
                occurred_at=datetime(2026, 8, 14, 8, 0, tzinfo=UTC),
                event_id="ev_tool",
            )
        )
        assert record is not None
        assert record.node == "tool_call"
        assert record.outcome == "succeeded"
        assert record.metadata == {"tool": "matching.create_match"}
        assert record.accepted is False

    def test_action_requested_marks_waiting_human(self) -> None:
        record = from_run_event(
            RunEventSource(
                event_type="run.action_requested",
                run_id="run_1",
                workspace_id="ws_default",
                actor_id="actor_1",
                node="execute_tools",
                payload={"action_id": "act_1", "summary": "创建匹配"},
                occurred_at=datetime(2026, 8, 14, 8, 0, tzinfo=UTC),
            )
        )
        assert record is not None
        assert record.outcome == "waiting_human"
        assert record.expert_reviewed is True

    def test_action_decided_human_approve_is_accepted(self) -> None:
        record = from_run_event(
            RunEventSource(
                event_type="run.action_decided",
                run_id="run_1",
                node="wait_decision",
                payload={
                    "action_id": "act_1",
                    "outcome": "approve",
                    "decision_source": "human",
                },
                occurred_at=datetime(2026, 8, 14, 8, 0, tzinfo=UTC),
            )
        )
        assert record is not None
        assert record.outcome == "accepted"
        assert record.accepted is True
        assert record.expert_reviewed is True
        assert record.metadata["decision"] == "approve"

    def test_action_decided_deny_is_not_accepted(self) -> None:
        record = from_run_event(
            RunEventSource(
                event_type="run.action_decided",
                run_id="run_1",
                node="wait_decision",
                payload={"action_id": "act_1", "outcome": "deny"},
                occurred_at=datetime(2026, 8, 14, 8, 0, tzinfo=UTC),
            )
        )
        assert record is not None
        assert record.outcome == "denied"
        assert record.accepted is False
        assert record.expert_reviewed is False

    def test_terminal_failed_records_outcome(self) -> None:
        record = from_run_event(
            RunEventSource(
                event_type="run.failed",
                run_id="run_1",
                node="run",
                payload={},
                occurred_at=datetime(2026, 8, 14, 8, 0, tzinfo=UTC),
            )
        )
        assert record is not None
        assert record.outcome == "failed"

    def test_non_observable_event_returns_none(self) -> None:
        record = from_run_event(
            RunEventSource(
                event_type="run.created",
                run_id="run_1",
                occurred_at=datetime(2026, 8, 14, 8, 0, tzinfo=UTC),
            )
        )
        assert record is None


class TestRecordsFromEventFile:
    def test_parses_jsonl_events(self, tmp_path: Path) -> None:
        path = tmp_path / "events.jsonl"
        path.write_text(
            "\n".join(
                [
                    '{"event_type": "run.tool_called", "run_id": "run_1", '
                    '"node": "execute_tools", "payload": {"tool_name": "tool.x"}}',
                    '{"event_type": "run.created", "run_id": "run_1"}',
                    '{"event_type": "run.unknown_type", "run_id": "run_1"}',
                    "not-json-line",
                ]
            ),
            encoding="utf-8",
        )
        records = list(records_from_event_file(path))
        assert len(records) == 1
        assert records[0].metadata == {"tool": "tool.x"}


class TestPlannerUsageRecorder:
    def test_records_each_turn_to_sink(self, tmp_path: Path) -> None:
        path = tmp_path / "usage.jsonl"
        sink = UsageRecordSink(path)
        recorder = PlannerUsageRecorder(_FakePlanner(), sink, node="plan")
        turn = asyncio.run(recorder.plan(_planner_request("run_1")))
        assert turn is not None
        records = list(UsageRecordReader([path]).iter_records())
        assert len(records) == 1
        record = records[0]
        assert record.run_id == "run_1"
        assert record.node == "plan"
        assert record.outcome == "succeeded"
        assert record.model == "fake-model"  # 归因到实际 planner 模型，而非 unknown

    def test_recorder_injects_provider_into_record(self, tmp_path: Path) -> None:
        path = tmp_path / "usage.jsonl"
        sink = UsageRecordSink(path)
        recorder = PlannerUsageRecorder(
            _FakePlanner(),
            sink,
            node="plan",
            provider="deepseek",
        )
        asyncio.run(recorder.plan(_planner_request("run_provider")))
        records = list(UsageRecordReader([path]).iter_records())
        assert len(records) == 1
        assert records[0].provider == "deepseek"

    def test_records_failed_turn_outcome(self, tmp_path: Path) -> None:
        path = tmp_path / "usage.jsonl"
        sink = UsageRecordSink(path)
        recorder = PlannerUsageRecorder(_FakePlanner(fail=True), sink)
        with pytest.raises(RuntimeError):
            asyncio.run(recorder.plan(_planner_request("run_2")))
        records = list(UsageRecordReader([path]).iter_records())
        assert len(records) == 1
        assert records[0].outcome.startswith("failed_")
        assert records[0].run_id == "run_2"

    def test_sink_failure_swallowed_on_success(self, tmp_path: Path) -> None:
        class _ExplodingSink(UsageRecordSink):
            def append(self, record: UsageRecord) -> None:
                raise OSError("disk full")

        recorder = PlannerUsageRecorder(
            _FakePlanner(),
            _ExplodingSink(tmp_path / "usage.jsonl"),
        )
        turn = asyncio.run(recorder.plan(_planner_request("run_3")))
        assert turn is not None

    def test_usage_record_from_planner_turn(self) -> None:
        turn = asyncio.run(_FakePlanner().plan(_planner_request("run_4")))
        record = usage_record_from_planner_turn(turn=turn, node="plan")
        assert record.outcome == "succeeded"
        assert record.model == "fake-model"
        assert record.metadata.get("prompt_version") == "v1"


def _planner_request(run_id: str):
    from artifex.agent.contracts import PlannerRequest, SupervisionMode

    return PlannerRequest(
        run_id=run_id,
        workspace_id="ws_default",
        actor_id="actor_1",
        workflow_name="agent",
        workflow_version="1",
        purpose="测试",
        mode=SupervisionMode.ASK_ME,
        user_message="评估",
        observations=(),
        input_exchanges=(),
        tools=(),
        turn_number=1,
        remaining_llm_requests=10,
    )


class _FakePlanner:
    model_name = "fake-model"
    prompt_version = "v1"

    def __init__(self, *, fail: bool = False) -> None:
        self._fail = fail

    async def plan(self, request, **_kwargs: object):
        from artifex.agent.contracts import PlannerTurn, PlannerTurnKind
        from artifex.agent.planner import PlannedTurn
        from artifex.llm import LLMUsage

        if self._fail:
            from artifex.agent.planner import PlannerExecutionError

            raise PlannerExecutionError("PLANNER_TIMEOUT", LLMUsage(input_tokens=5))
        return PlannedTurn(
            turn=PlannerTurn(kind=PlannerTurnKind.FINAL, final_response="ok"),
            usage=LLMUsage(input_tokens=10, output_tokens=2),
            model_name=self.model_name,
            prompt_version=self.prompt_version,
        )
