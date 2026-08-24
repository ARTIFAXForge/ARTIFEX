"""Cost calculation backed by the single LLM catalogue.

Prices come from ``cost`` on each configured ``providers.<id>.models`` entry,
in RMB per million tokens.  There is deliberately no second YAML price table.
Unknown models remain explicit errors unless a caller deliberately opts into a
zero-valued fallback for an offline diagnostic.
"""

from __future__ import annotations

from dataclasses import dataclass
from decimal import Decimal, InvalidOperation
from typing import Any

from artifex.agent.observability.records import UsageRecord
from artifex.core.llm_config import LLMCatalog
from artifex.llm import LLMUsage


PRICE_TABLE_SCHEMA_VERSION = "artifex-llm-cost/1.0"
_DECIMAL_UNITS = Decimal("1000000")


class PriceTableError(ValueError):
    """The price table is malformed or a price is missing."""


class UnknownPriceError(PriceTableError, KeyError):
    """No price entry matches the requested provider/model."""


@dataclass(frozen=True, slots=True)
class TokenPrice:
    """Per-million-token price in one currency."""

    input_per_million: Decimal
    output_per_million: Decimal
    cache_read_per_million: Decimal = Decimal("0")
    cache_write_per_million: Decimal = Decimal("0")
    currency: str = "CNY"
    notes: str = ""

    def __post_init__(self) -> None:
        currency = self.currency.upper()
        if currency not in {"CNY", "RMB"}:
            raise PriceTableError("TokenPrice.currency 必须为 CNY（人民币/百万 Token）")
        object.__setattr__(self, "currency", "CNY")

    @classmethod
    def from_mapping(cls, raw: dict[str, Any]) -> "TokenPrice":
        try:
            currency = str(raw.get("currency", "CNY")).upper()
            if currency not in {"CNY", "RMB"}:
                raise PriceTableError("price entry.currency 必须为 CNY（人民币/百万 Token）")
            return cls(
                input_per_million=_to_decimal(raw["input_per_million"]),
                output_per_million=_to_decimal(raw["output_per_million"]),
                cache_read_per_million=_to_decimal(
                    raw.get("cache_read_per_million", "0")
                ),
                cache_write_per_million=_to_decimal(
                    raw.get("cache_write_per_million", "0")
                ),
                currency="CNY",
                notes=str(raw.get("notes", "")),
            )
        except KeyError as error:
            raise PriceTableError(
                f"price entry 缺少字段: {error}"
            ) from error
        except (TypeError, InvalidOperation, ValueError) as error:
            raise PriceTableError(f"price entry 数值非法: {raw!r}") from error

    def to_mapping(self) -> dict[str, Any]:
        return {
            "input_per_million": str(self.input_per_million),
            "output_per_million": str(self.output_per_million),
            "cache_read_per_million": str(self.cache_read_per_million),
            "cache_write_per_million": str(self.cache_write_per_million),
            "currency": self.currency,
            "notes": self.notes,
        }


@dataclass(frozen=True, slots=True)
class PriceTable:
    """Lookup derived exclusively from ``LLMCatalog`` model costs."""

    version: str
    entries: dict[str, TokenPrice]
    default: TokenPrice | None = None
    source: str | None = None

    @classmethod
    def empty(cls, *, version: str = PRICE_TABLE_SCHEMA_VERSION) -> "PriceTable":
        return cls(version=version, entries={})

    def price_for(self, *, provider: str, model: str) -> TokenPrice:
        candidates = (
            f"{provider}/{model}",
            f"{provider}/*",
            f"*/{model}",
        )
        for key in candidates:
            price = self.entries.get(key)
            if price is not None:
                return price
        if self.default is not None:
            return self.default
        raise UnknownPriceError(
            f"价格表 {self.version} 中没有 {provider}/{model} 的条目"
        )

    def with_entry(
        self,
        *,
        provider: str,
        model: str,
        price: TokenPrice,
    ) -> "PriceTable":
        entries = dict(self.entries)
        entries[f"{provider}/{model}"] = price
        return PriceTable(
            version=self.version,
            entries=entries,
            default=self.default,
            source=self.source,
        )

    @classmethod
    def from_catalog(cls, catalog: LLMCatalog) -> "PriceTable":
        """Build a cost lookup from one validated LLM configuration file."""
        entries = {
            f"{provider}/{model}": TokenPrice(
                input_per_million=cost.input_per_million,
                output_per_million=cost.output_per_million,
                cache_read_per_million=cost.cache_read_per_million,
                cache_write_per_million=cost.cache_write_per_million,
                currency=cost.currency,
            )
            for provider, model, cost in catalog.price_entries()
        }
        return cls(
            version=PRICE_TABLE_SCHEMA_VERSION,
            entries=entries,
            source=str(catalog.source),
        )

    def to_dict(self) -> dict[str, Any]:
        return {
            "schema_version": PRICE_TABLE_SCHEMA_VERSION,
            "version": self.version,
            "default": self.default.to_mapping() if self.default else None,
            "entries": [
                {
                    "provider": key.split("/", 1)[0],
                    "model": key.split("/", 1)[1],
                    **price.to_mapping(),
                }
                for key, price in sorted(self.entries.items())
            ],
        }


class CostCalculator:
    """Turn usage counters into currency amounts via a :class:`PriceTable`."""

    def __init__(
        self,
        table: PriceTable,
        *,
        allow_unknown: bool = False,
        unknown_price: TokenPrice | None = None,
    ) -> None:
        self._table = table
        self._allow_unknown = allow_unknown
        self._unknown_price = unknown_price

    def _resolve(self, *, provider: str, model: str) -> TokenPrice:
        try:
            return self._table.price_for(provider=provider, model=model)
        except UnknownPriceError:
            if not self._allow_unknown:
                raise
            return self._unknown_price or TokenPrice(
                input_per_million=Decimal("0"),
                output_per_million=Decimal("0"),
                currency="CNY",
                notes="未知价格按 0 计，请补充 llm.json 的模型 cost",
            )

    def calculate(
        self,
        *,
        provider: str,
        model: str,
        input_tokens: int,
        output_tokens: int,
        cache_read_tokens: int = 0,
        cache_write_tokens: int = 0,
        requests: int = 1,
    ) -> Decimal:
        price = self._resolve(provider=provider, model=model)
        return (
            Decimal(input_tokens) * price.input_per_million
            + Decimal(output_tokens) * price.output_per_million
            + Decimal(cache_read_tokens) * price.cache_read_per_million
            + Decimal(cache_write_tokens) * price.cache_write_per_million
        ) / _DECIMAL_UNITS

    def usage_cost(
        self,
        *,
        provider: str,
        model: str,
        usage: LLMUsage,
    ) -> Decimal:
        return self.calculate(
            provider=provider,
            model=model,
            input_tokens=usage.input_tokens,
            output_tokens=usage.output_tokens,
            cache_read_tokens=usage.cache_read_tokens,
            cache_write_tokens=usage.cache_write_tokens,
            requests=usage.requests,
        )

    def record_cost(self, record: UsageRecord) -> Decimal:
        return self.calculate(
            provider=record.provider,
            model=record.model,
            input_tokens=record.input_tokens,
            output_tokens=record.output_tokens,
            cache_read_tokens=record.cache_read_tokens,
            cache_write_tokens=record.cache_write_tokens,
            requests=record.requests,
        )


def _to_decimal(value: Any) -> Decimal:
    if isinstance(value, Decimal):
        return value
    if isinstance(value, int | float):
        return Decimal(str(value))
    if isinstance(value, str):
        return Decimal(value)
    raise TypeError(f"无法转换为 Decimal: {value!r}")


__all__ = [
    "PRICE_TABLE_SCHEMA_VERSION",
    "CostCalculator",
    "PriceTable",
    "PriceTableError",
    "TokenPrice",
    "UnknownPriceError",
]
