from dataclasses import dataclass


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


__all__ = ["FieldCatalogEntry"]
