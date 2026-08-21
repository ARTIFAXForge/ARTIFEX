"""Immutable exact-version Tool registry."""

from __future__ import annotations

from collections.abc import Iterable
from types import MappingProxyType

from artifex.agent.contracts import (
    RiskLevel,
    SupervisionMode,
    ToolCatalogEntry,
)
from artifex.agent.errors import ToolNotFoundError, ToolRegistrationError
from artifex.agent.tools.spec import RegisteredTool, validate_registered_tool
from artifex.identity.permissions import Permission


class ToolRegistry:
    """Resolve Tools only by an immutable exact ``(name, version)`` key."""

    def __init__(
        self,
        tools: Iterable[RegisteredTool] = (),
        *,
        maximum_risk: RiskLevel = RiskLevel.R2,
    ) -> None:
        registered: dict[tuple[str, str], RegisteredTool] = {}
        for tool in tools:
            key = (tool.spec.name, tool.spec.version)
            if key in registered:
                existing = registered[key]
                mismatch = existing.spec.digest != tool.spec.digest
                code = "TOOL_SPEC_MISMATCH" if mismatch else "TOOL_DUPLICATE"
                raise ToolRegistrationError(
                    code,
                    f"Duplicate Tool registration: {key[0]}@{key[1]}",
                )
            if tool.spec.contract.risk_level > maximum_risk:
                raise ToolRegistrationError(
                    "TOOL_RISK_NOT_REGISTERABLE",
                    f"Tool risk exceeds Registry boundary: {key[0]}@{key[1]}",
                )
            try:
                validate_registered_tool(tool)
            except (TypeError, ValueError) as error:
                raise ToolRegistrationError(
                    "TOOL_SPEC_MISMATCH",
                    str(error),
                ) from error
            registered[key] = tool
        self._tools = MappingProxyType(registered)
        self.maximum_risk = maximum_risk

    def resolve(self, name: str, version: str) -> RegisteredTool:
        try:
            return self._tools[(name, version)]
        except KeyError as error:
            raise ToolNotFoundError(name, version) from error

    def visible_tools(
        self,
        *,
        mode: SupervisionMode,
        permissions: tuple[Permission, ...],
        maximum_risk: RiskLevel,
    ) -> tuple[ToolCatalogEntry, ...]:
        granted = frozenset(permissions)
        entries: list[ToolCatalogEntry] = []
        for key in sorted(self._tools):
            tool = self._tools[key]
            contract = tool.spec.contract
            if contract.risk_level > maximum_risk:
                continue
            if mode not in contract.allowed_modes:
                continue
            if not frozenset(contract.required_permissions).issubset(granted):
                continue
            entries.append(
                ToolCatalogEntry(
                    name=contract.name,
                    version=contract.version,
                    description=contract.description,
                    input_schema=tool.spec.input_model.model_json_schema(),
                    risk_level=contract.risk_level,
                    impact_class=contract.impact_class,
                    required_permissions=contract.required_permissions,
                    allowed_decision_sources=contract.allowed_decision_sources,
                )
            )
        return tuple(entries)

    def __len__(self) -> int:
        return len(self._tools)


__all__ = ["ToolRegistry"]
