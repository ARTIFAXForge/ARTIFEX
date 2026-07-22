from __future__ import annotations

import importlib.util
from pathlib import Path
from types import ModuleType

from artifex.ontology.bulk_review_status import ReviewResource


ROOT = Path(__file__).resolve().parents[2]


def load_tool() -> ModuleType:
    path = ROOT / "tools/set_review_status.py"
    spec = importlib.util.spec_from_file_location("set_review_status_tool", path)
    assert spec is not None
    assert spec.loader is not None
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


def test_cli_accepts_every_review_status_and_repeatable_entity_filters() -> None:
    tool = load_tool()

    args = tool.parse_args(
        [
            "approved",
            "--entity",
            "jobs",
            "--entity",
            "skills",
            "--actor-id",
            "maintainer",
            "--dry-run",
        ]
    )

    assert args.status == "approved"
    assert args.actor_id == "maintainer"
    assert args.dry_run is True
    assert tool.selected_resources(args.entity) == frozenset(
        {ReviewResource.JOBS, ReviewResource.SKILLS}
    )


def test_cli_defaults_to_all_review_resources_and_graph_rebuild() -> None:
    tool = load_tool()

    args = tool.parse_args(["published"])

    assert tool.selected_resources(args.entity) == frozenset(ReviewResource)
    assert args.skip_graph_rebuild is False
