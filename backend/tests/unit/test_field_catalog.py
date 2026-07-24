from pathlib import Path

import pytest

from artifex.ontology import load_field_catalog


def test_repository_field_catalog_is_an_occupation_function_taxonomy() -> None:
    path = Path(__file__).parents[3] / "configs" / "occupation_fields.yaml"

    fields = load_field_catalog(path)

    assert len(fields) == 31
    assert len({field.code for field in fields}) == len(fields)
    assert fields[-1].code == "other_uncertain"
    assert all(field.description for field in fields)


def test_field_catalog_rejects_duplicate_codes(tmp_path: Path) -> None:
    path = tmp_path / "fields.yaml"
    path.write_text(
        """
semantics: occupation_function
fields:
  - code: sales
    display_name: 销售
  - code: sales
    display_name: 销售重复项
""".strip(),
        encoding="utf-8",
    )

    with pytest.raises(ValueError, match="重复 field code"):
        load_field_catalog(path)
