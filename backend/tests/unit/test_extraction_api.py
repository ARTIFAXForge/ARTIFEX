from __future__ import annotations

import re
from pathlib import Path

import pytest
import yaml

from artifex.api.routers.extractions import _parse_if_match


@pytest.mark.parametrize(
    ("value", "expected"),
    [
        ("1", 1),
        ('"7"', 7),
        ('W/"9"', 9),
        ('  "12"  ', 12),
    ],
)
def test_parse_if_match_accepts_complete_revision_tags(
    value: str,
    expected: int,
) -> None:
    assert _parse_if_match(value) == expected


@pytest.mark.parametrize(
    "value",
    [
        None,
        "",
        "0",
        "01",
        '"1',
        '1"',
        'W/"1',
        'W/1"',
        "W/1",
        "*",
        '"1", "2"',
    ],
)
def test_parse_if_match_rejects_malformed_or_ambiguous_tags(
    value: str | None,
) -> None:
    assert _parse_if_match(value) is None


def test_static_if_match_pattern_rejects_unbalanced_tags() -> None:
    contract_path = Path(__file__).resolve().parents[3] / "contracts/api/openapi.yaml"
    contract = yaml.safe_load(contract_path.read_text(encoding="utf-8"))
    pattern = contract["components"]["parameters"]["IfMatchRevision"]["schema"][
        "pattern"
    ]
    matcher = re.compile(pattern)

    assert matcher.fullmatch('"7"') is not None
    assert matcher.fullmatch('W/"7"') is not None
    assert matcher.fullmatch('"7') is None
    assert matcher.fullmatch('7"') is None
    assert matcher.fullmatch("W/7") is None
