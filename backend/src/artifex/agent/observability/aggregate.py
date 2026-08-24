"""Statistical aggregation over Agent usage records.

Produces the observability口径 the rollout gates consume: p50/p95/p99 latency,
token totals, cache hit rate, empty-result rate, success rate, expert
intervention rate, total cost, and — the business-level metric that guards
releases — **cost per accepted outcome** (all attempts, including failures and
retries, divided by the number of accepted results).
"""

from __future__ import annotations

from collections import defaultdict
from dataclasses import dataclass, field
from decimal import Decimal
import math
from typing import Any, Iterable

from artifex.agent.observability.cost import CostCalculator, UnknownPriceError
from artifex.agent.observability.records import UsageRecord


@dataclass(frozen=True, slots=True)
class ModelSummary:
    model: str
    provider: str
    records: int = 0
    requests: int = 0
    input_tokens: int = 0
    output_tokens: int = 0
    cache_read_tokens: int = 0
    cache_write_tokens: int = 0
    latency_ms: tuple[int | None, int | None, int | None] = (None, None, None)
    cost_rmb: Decimal = Decimal("0")
    accepted: int = 0
    cost_per_accepted_rmb: Decimal | None = None


@dataclass(frozen=True, slots=True)
class ObservationSummary:
    total_records: int = 0
    total_requests: int = 0
    total_input_tokens: int = 0
    total_output_tokens: int = 0
    total_cache_read_tokens: int = 0
    total_cache_write_tokens: int = 0
    latency_ms: tuple[int | None, int | None, int | None] = (None, None, None)
    cache_hit_rate: float | None = None
    empty_result_rate: float | None = None
    success_rate: float | None = None
    expert_intervention_rate: float | None = None
    accepted_count: int = 0
    total_cost_rmb: Decimal = Decimal("0")
    cost_per_accepted_rmb: Decimal | None = None
    unpriced_models: tuple[str, ...] = ()
    per_model: tuple[ModelSummary, ...] = ()
    per_workspace_cost_rmb: dict[str, Decimal] = field(default_factory=dict)

    @classmethod
    def from_dict(cls, data: dict[str, Any]) -> "ObservationSummary":
        """Rebuild a summary from :meth:`to_dict` output (JSON round-trip).

        Accepts both the nested ``latency_ms`` dict emitted by ``to_dict`` and
        a plain ``(p50, p95, p99)`` tuple, so persisted summaries can be loaded
        back for rollout decisions and reports.
        """
        latency = _coerce_latency(data.get("latency_ms"))
        per_model = tuple(
            _model_summary_from_dict(item)
            for item in data.get("per_model") or []
        )
        return cls(
            total_records=int(data.get("total_records") or 0),
            total_requests=int(data.get("total_requests") or 0),
            total_input_tokens=int(data.get("total_input_tokens") or 0),
            total_output_tokens=int(data.get("total_output_tokens") or 0),
            total_cache_read_tokens=int(data.get("total_cache_read_tokens") or 0),
            total_cache_write_tokens=int(data.get("total_cache_write_tokens") or 0),
            latency_ms=latency,
            cache_hit_rate=_optional_float(data.get("cache_hit_rate")),
            empty_result_rate=_optional_float(data.get("empty_result_rate")),
            success_rate=_optional_float(data.get("success_rate")),
            expert_intervention_rate=_optional_float(
                data.get("expert_intervention_rate")
            ),
            accepted_count=int(data.get("accepted_count") or 0),
            total_cost_rmb=Decimal(str(data.get("total_cost_rmb") or 0)),
            cost_per_accepted_rmb=_optional_decimal(
                data.get("cost_per_accepted_rmb")
            ),
            unpriced_models=tuple(
                str(item) for item in data.get("unpriced_models") or []
            ),
            per_model=per_model,
            per_workspace_cost_rmb={
                str(key): Decimal(str(value))
                for key, value in (data.get("per_workspace_cost_rmb") or {}).items()
            },
        )

    def to_dict(self) -> dict[str, object]:
        return {
            "total_records": self.total_records,
            "total_requests": self.total_requests,
            "total_input_tokens": self.total_input_tokens,
            "total_output_tokens": self.total_output_tokens,
            "total_cache_read_tokens": self.total_cache_read_tokens,
            "total_cache_write_tokens": self.total_cache_write_tokens,
            "latency_ms": {
                "p50": self.latency_ms[0],
                "p95": self.latency_ms[1],
                "p99": self.latency_ms[2],
            },
            "cache_hit_rate": _round_ratio(self.cache_hit_rate),
            "empty_result_rate": _round_ratio(self.empty_result_rate),
            "success_rate": _round_ratio(self.success_rate),
            "expert_intervention_rate": _round_ratio(self.expert_intervention_rate),
            "accepted_count": self.accepted_count,
            "total_cost_rmb": _decimal_to_float(self.total_cost_rmb),
            "cost_per_accepted_rmb": (
                _decimal_to_float(self.cost_per_accepted_rmb)
                if self.cost_per_accepted_rmb is not None
                else None
            ),
            "unpriced_models": list(self.unpriced_models),
            "per_model": [
                {
                    "model": item.model,
                    "provider": item.provider,
                    "records": item.records,
                    "requests": item.requests,
                    "input_tokens": item.input_tokens,
                    "output_tokens": item.output_tokens,
                    "cache_read_tokens": item.cache_read_tokens,
                    "cache_write_tokens": item.cache_write_tokens,
                    "latency_ms": {
                        "p50": item.latency_ms[0],
                        "p95": item.latency_ms[1],
                        "p99": item.latency_ms[2],
                    },
                    "cost_rmb": _decimal_to_float(item.cost_rmb),
                    "accepted": item.accepted,
                    "cost_per_accepted_rmb": (
                        _decimal_to_float(item.cost_per_accepted_rmb)
                        if item.cost_per_accepted_rmb is not None
                        else None
                    ),
                }
                for item in self.per_model
            ],
            "per_workspace_cost_rmb": {
                key: _decimal_to_float(value)
                for key, value in self.per_workspace_cost_rmb.items()
            },
        }


class ObservationAggregator:
    """Consume usage records once and compute all summary metrics."""

    def __init__(
        self,
        records: Iterable[UsageRecord],
        cost_calculator: CostCalculator | None = None,
    ) -> None:
        self._records = list(records)
        self._cost = cost_calculator

    def summarize(self) -> ObservationSummary:
        latencies: list[int] = []
        cost_total = Decimal("0")
        cost_by_workspace: dict[str, Decimal] = defaultdict(Decimal)
        unpriced: set[str] = set()
        accepted = 0
        empty = 0
        expert_reviewed = 0
        succeeded = 0
        totals = {
            "records": 0,
            "requests": 0,
            "input": 0,
            "output": 0,
            "cache_read": 0,
            "cache_write": 0,
        }
        per_model: dict[tuple[str, str], _ModelAccumulator] = defaultdict(
            _ModelAccumulator
        )

        for record in self._records:
            totals["records"] += 1
            totals["requests"] += record.requests
            totals["input"] += record.input_tokens
            totals["output"] += record.output_tokens
            totals["cache_read"] += record.cache_read_tokens
            totals["cache_write"] += record.cache_write_tokens
            if record.latency_ms is not None:
                latencies.append(record.latency_ms)
            if record.accepted:
                accepted += 1
            if record.empty_result:
                empty += 1
            if record.expert_reviewed:
                expert_reviewed += 1
            if record.outcome in ("succeeded", "completed"):
                succeeded += 1
            key = (record.provider, record.model)
            per_model[key].add(record)

            if self._cost is not None:
                try:
                    cost = self._cost.record_cost(record)
                except UnknownPriceError:
                    unpriced.add(f"{record.provider}/{record.model}")
                    cost = Decimal("0")
                cost_total += cost
                workspace = record.workspace_id or "default"
                cost_by_workspace[workspace] += cost

        latency_tuple = _percentiles(latencies, (50, 95, 99))
        cache_denominator = totals["input"] + totals["cache_read"]
        cache_hit_rate = (
            totals["cache_read"] / cache_denominator if cache_denominator else None
        )
        total = totals["records"]
        empty_rate = empty / total if total else None
        success_rate = succeeded / total if total else None
        intervention_rate = expert_reviewed / total if total else None
        cost_per_accepted = (
            cost_total / Decimal(accepted) if accepted and self._cost else None
        )

        models = tuple(
            item.summarize(self._cost)
            for item in sorted(
                per_model.values(),
                key=lambda acc: (acc.provider, acc.model),
            )
        )

        return ObservationSummary(
            total_records=totals["records"],
            total_requests=totals["requests"],
            total_input_tokens=totals["input"],
            total_output_tokens=totals["output"],
            total_cache_read_tokens=totals["cache_read"],
            total_cache_write_tokens=totals["cache_write"],
            latency_ms=latency_tuple,
            cache_hit_rate=cache_hit_rate,
            empty_result_rate=empty_rate,
            success_rate=success_rate,
            expert_intervention_rate=intervention_rate,
            accepted_count=accepted,
            total_cost_rmb=cost_total,
            cost_per_accepted_rmb=cost_per_accepted,
            unpriced_models=tuple(sorted(unpriced)),
            per_model=models,
            per_workspace_cost_rmb=dict(cost_by_workspace),
        )


class _ModelAccumulator:
    """Mutable per-model aggregation buffer."""

    __slots__ = (
        "provider",
        "model",
        "records",
        "requests",
        "input_tokens",
        "output_tokens",
        "cache_read_tokens",
        "cache_write_tokens",
        "latencies",
        "accepted",
        "cost",
    )

    def __init__(self) -> None:
        self.provider = ""
        self.model = ""
        self.records = 0
        self.requests = 0
        self.input_tokens = 0
        self.output_tokens = 0
        self.cache_read_tokens = 0
        self.cache_write_tokens = 0
        self.latencies: list[int] = []
        self.accepted = 0
        self.cost: Decimal = Decimal("0")

    def add(self, record: UsageRecord) -> None:
        self.provider = record.provider
        self.model = record.model
        self.records += 1
        self.requests += record.requests
        self.input_tokens += record.input_tokens
        self.output_tokens += record.output_tokens
        self.cache_read_tokens += record.cache_read_tokens
        self.cache_write_tokens += record.cache_write_tokens
        if record.latency_ms is not None:
            self.latencies.append(record.latency_ms)
        if record.accepted:
            self.accepted += 1

    def summarize(self, cost: CostCalculator | None) -> ModelSummary:
        model_cost = Decimal("0")
        if cost is not None:
            try:
                model_cost = cost.calculate(
                    provider=self.provider,
                    model=self.model,
                    input_tokens=self.input_tokens,
                    output_tokens=self.output_tokens,
                    cache_read_tokens=self.cache_read_tokens,
                    cache_write_tokens=self.cache_write_tokens,
                    requests=self.requests,
                )
            except UnknownPriceError:
                model_cost = Decimal("0")
        return ModelSummary(
            model=self.model,
            provider=self.provider,
            records=self.records,
            requests=self.requests,
            input_tokens=self.input_tokens,
            output_tokens=self.output_tokens,
            cache_read_tokens=self.cache_read_tokens,
            cache_write_tokens=self.cache_write_tokens,
            latency_ms=_percentiles(self.latencies, (50, 95, 99)),
            cost_rmb=model_cost,
            accepted=self.accepted,
            cost_per_accepted_rmb=(
                model_cost / Decimal(self.accepted) if self.accepted else None
            ),
        )


def _percentiles(values: list[int], points: tuple[int, int, int]) -> tuple[int | None, int | None, int | None]:
    if not values:
        return (None, None, None)
    ordered = sorted(values)
    size = len(ordered)
    result: list[int | None] = []
    for point in points:
        index = max(0, min(size - 1, math.ceil(point / 100 * size) - 1))
        result.append(ordered[index])
    return (result[0], result[1], result[2])


def _round_ratio(value: float | None) -> float | None:
    return round(value, 4) if value is not None else None


def _decimal_to_float(value: Decimal) -> float:
    return round(float(value), 6)


def _optional_float(value: Any) -> float | None:
    return float(value) if value is not None else None


def _optional_decimal(value: Any) -> Decimal | None:
    return Decimal(str(value)) if value is not None else None


def _coerce_latency(value: Any) -> tuple[int | None, int | None, int | None]:
    """Accept either a ``(p50, p95, p99)`` tuple or the nested dict of ``to_dict``."""
    if value is None:
        return (None, None, None)
    if isinstance(value, dict):
        return (
            _optional_int(value.get("p50")),
            _optional_int(value.get("p95")),
            _optional_int(value.get("p99")),
        )
    if isinstance(value, (tuple, list)) and len(value) == 3:
        return (
            _optional_int(value[0]),
            _optional_int(value[1]),
            _optional_int(value[2]),
        )
    return (None, None, None)


def _optional_int(value: Any) -> int | None:
    return int(value) if value is not None else None


def _model_summary_from_dict(data: dict[str, Any]) -> ModelSummary:
    """Rebuild one :class:`ModelSummary` from its ``to_dict`` shape."""
    return ModelSummary(
        model=str(data.get("model") or ""),
        provider=str(data.get("provider") or ""),
        records=int(data.get("records") or 0),
        requests=int(data.get("requests") or 0),
        input_tokens=int(data.get("input_tokens") or 0),
        output_tokens=int(data.get("output_tokens") or 0),
        cache_read_tokens=int(data.get("cache_read_tokens") or 0),
        cache_write_tokens=int(data.get("cache_write_tokens") or 0),
        latency_ms=_coerce_latency(data.get("latency_ms")),
        cost_rmb=Decimal(str(data.get("cost_rmb") or 0)),
        accepted=int(data.get("accepted") or 0),
        cost_per_accepted_rmb=_optional_decimal(
            data.get("cost_per_accepted_rmb")
        ),
    )


__all__ = [
    "ModelSummary",
    "ObservationAggregator",
    "ObservationSummary",
]
