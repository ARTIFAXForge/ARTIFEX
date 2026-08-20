"""Model price tables and cost calculation for Agent observability.

Prices live in a versioned, user-editable table (default
``configs/agent_prices.yaml``). The calculator resolves ``provider/model`` with
wildcard fallbacks (``provider/*`` then ``*/model`` then ``default``) so cost
reports never silently drop unknown models: unless ``allow_unknown`` is set, an
unpriced model raises :class:`UnknownPriceError` instead of hiding a missing
price as zero cost.
"""

from __future__ import annotations

from dataclasses import dataclass
from decimal import Decimal, InvalidOperation
from pathlib import Path
from typing import Any

import yaml

from artifex.agent.observability.records import UsageRecord
from artifex.llm import LLMUsage


PRICE_TABLE_SCHEMA_VERSION = "artifex-prices/1.0"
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
    currency: str = "USD"
    notes: str = ""

    @classmethod
    def from_mapping(cls, raw: dict[str, Any]) -> "TokenPrice":
        try:
            return cls(
                input_per_million=_to_decimal(raw["input_per_million"]),
                output_per_million=_to_decimal(raw["output_per_million"]),
                cache_read_per_million=_to_decimal(
                    raw.get("cache_read_per_million", "0")
                ),
                cache_write_per_million=_to_decimal(
                    raw.get("cache_write_per_million", "0")
                ),
                currency=str(raw.get("currency", "USD")),
                notes=str(raw.get("notes", "")),
            )
        except KeyError as error:
            raise PriceTableError(
                f"price entry 缺少字段: {error}"
            ) from error
        except (TypeError, InvalidOperation) as error:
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
    """Versioned lookup from ``provider/model`` keys to token prices."""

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
    def from_yaml(cls, path: Path) -> "PriceTable":
        raw = yaml.safe_load(path.read_text(encoding="utf-8"))
        if not isinstance(raw, dict):
            raise PriceTableError(f"{path} 顶层必须是对象")
        version = str(raw.get("version", PRICE_TABLE_SCHEMA_VERSION))
        default = (
            TokenPrice.from_mapping(raw["default"])
            if isinstance(raw.get("default"), dict)
            else None
        )
        entries: dict[str, TokenPrice] = {}
        for entry in raw.get("entries", []) or []:
            if not isinstance(entry, dict):
                raise PriceTableError("entries 中的每一项必须是对象")
            provider = str(entry.get("provider", "*"))
            model = str(entry.get("model", "*"))
            entries[f"{provider}/{model}"] = TokenPrice.from_mapping(entry)
        return cls(
            version=version,
            entries=entries,
            default=default,
            source=str(path),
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
                notes="未知价格按 0 计，请补充价格表",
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
