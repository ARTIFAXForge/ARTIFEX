from dataclasses import dataclass
from pathlib import Path
from typing import Any

import yaml


@dataclass(frozen=True, slots=True)
class FieldCatalogEntry:
    code: str
    display_name: str
    description: str | None

    def to_prompt_data(self) -> dict[str, str | None]:
        return {
            "code": self.code,
            "display_name": self.display_name,
            "description": self.description,
        }


def load_field_catalog(path: Path) -> tuple[FieldCatalogEntry, ...]:
    """Load a deterministic occupation-function catalog from YAML."""
    value: Any = yaml.safe_load(path.read_text(encoding="utf-8"))
    if not isinstance(value, dict) or value.get("semantics") != "occupation_function":
        raise ValueError(f"{path} 必须声明 semantics: occupation_function")
    raw_fields = value.get("fields")
    if not isinstance(raw_fields, list) or not raw_fields:
        raise ValueError(f"{path} 必须包含非空 fields 数组")

    fields: list[FieldCatalogEntry] = []
    seen: set[str] = set()
    for index, raw in enumerate(raw_fields, start=1):
        if not isinstance(raw, dict):
            raise ValueError(f"{path} 的第 {index} 个 field 必须是对象")
        code = raw.get("code")
        display_name = raw.get("display_name")
        description = raw.get("description")
        if not isinstance(code, str) or not code:
            raise ValueError(f"{path} 的第 {index} 个 field 缺少 code")
        if code in seen:
            raise ValueError(f"{path} 包含重复 field code: {code}")
        if not isinstance(display_name, str) or not display_name:
            raise ValueError(f"{path} 的 field {code!r} 缺少 display_name")
        if description is not None and not isinstance(description, str):
            raise ValueError(f"{path} 的 field {code!r} description 必须是字符串")
        fields.append(FieldCatalogEntry(code, display_name, description))
        seen.add(code)
    return tuple(fields)


__all__ = ["FieldCatalogEntry", "load_field_catalog"]
