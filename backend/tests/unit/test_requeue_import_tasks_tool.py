from __future__ import annotations

import importlib.util
from pathlib import Path
import sys
from types import ModuleType


ROOT = Path(__file__).resolve().parents[2]


def load_tool() -> ModuleType:
    path = ROOT / "tools/requeue_import_tasks.py"
    spec = importlib.util.spec_from_file_location(
        "requeue_import_tasks_tool",
        path,
    )
    assert spec is not None
    assert spec.loader is not None
    module = importlib.util.module_from_spec(spec)
    sys.modules[spec.name] = module
    spec.loader.exec_module(module)
    return module


def queue_snapshot(tool: ModuleType):
    return tool.QueueSnapshot(
        task_statuses={"running": 1, "succeeded": 2},
        item_statuses={"processing": 1, "rejected": 1, "succeeded": 2},
        task_leases=1,
        item_leases=1,
        raw_postings=3,
        non_pending_raw_postings=3,
        task_attempt_sum=7,
        item_attempt_sum=11,
    )


def valid_verification() -> dict[str, int]:
    return {
        "task_total": 3,
        "item_total": 4,
        "rejected_items": 1,
        "raw_postings": 3,
        "task_attempt_sum": 7,
        "item_attempt_sum": 11,
        "invalid_tasks": 0,
        "invalid_items": 0,
        "invalid_raw_postings": 0,
    }


def test_cli_defaults_to_confirmed_apply_and_supports_dry_run() -> None:
    tool = load_tool()

    defaults = tool.parse_args([])
    dry_run = tool.parse_args(["--dry-run"])
    automatic = tool.parse_args(["-y"])

    assert defaults.dry_run is False
    assert defaults.yes is False
    assert dry_run.dry_run is True
    assert dry_run.yes is False
    assert automatic.yes is True


def test_reset_sql_coordinates_parent_items_and_raw_postings() -> None:
    tool = load_tool()
    raw_sql = tool.RESET_RAW_POSTINGS_SQL.text.lower()
    item_sql = tool.RESET_ITEMS_SQL.text.lower()
    task_sql = tool.RESET_TASKS_SQL.text.lower()

    assert "update raw_job_postings" in raw_sql
    assert "processing_status = 'pending'" in raw_sql
    assert "update import_task_items" in item_sql
    assert "status = 'rejected' then 'rejected' else 'accepted'" in item_sql
    assert "locked_by = null" in item_sql
    assert "attempt_count" not in item_sql
    assert "update import_tasks" in task_sql
    assert "status = 'pending'" in task_sql
    assert "processed_count = 0" in task_sql
    assert "locked_until = null" in task_sql
    assert "attempt_count" not in task_sql
    assert "in exclusive mode" in tool.LOCK_QUEUE_TABLES_SQL.text.lower()


def test_validation_accepts_complete_reset_with_preserved_fencing() -> None:
    tool = load_tool()

    assert tool.validate_requeue(
        queue_snapshot(tool),
        valid_verification(),
    ) == []


def test_validation_rejects_remaining_lease_state_and_changed_attempts() -> None:
    tool = load_tool()
    verification = valid_verification()
    verification["invalid_items"] = 1
    verification["task_attempt_sum"] = 8

    errors = tool.validate_requeue(queue_snapshot(tool), verification)

    assert "仍有任务明细不符合待领取状态" in errors
    assert "父任务 attempt_count意外变化" in errors


def test_confirmation_requires_exact_database_name(monkeypatch) -> None:
    tool = load_tool()
    monkeypatch.setattr("builtins.input", lambda _prompt: "wrong")
    assert tool.confirm_requeue("artifex") is False

    monkeypatch.setattr("builtins.input", lambda _prompt: "artifex")
    assert tool.confirm_requeue("artifex") is True
