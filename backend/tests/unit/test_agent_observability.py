from __future__ import annotations

from datetime import UTC, datetime
from decimal import Decimal
from pathlib import Path

import pytest

from artifex.agent.observability import (
    CostCalculator,
    ObservationAggregator,
    PriceTable,
    TokenPrice,
    UnknownPriceError,
    UsageRecord,
    UsageRecordReader,
    UsageRecordSink,
)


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

    def test_from_yaml(self, tmp_path: Path) -> None:
        path = tmp_path / "prices.yaml"
        path.write_text(
            "version: '1.0'\n"
            "default:\n"
            "  input_per_million: 1.0\n"
            "  output_per_million: 2.0\n"
            "entries:\n"
            "  - provider: deepseek\n"
            "    model: '*'\n"
            "    input_per_million: 0.27\n"
            "    output_per_million: 1.10\n",
            encoding="utf-8",
        )
        table = PriceTable.from_yaml(path)
        assert table.version == "1.0"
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
        assert summary.cost_per_accepted_usd is not None
        # 1M 输入 * 1 + 100*2/1M*... 用记录值精确断言
        expected = (
            Decimal(5 * 1000) * Decimal("1")
            + Decimal(5 * 100) * Decimal("2")
        ) / Decimal(1_000_000)
        assert summary.total_cost_usd == expected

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
