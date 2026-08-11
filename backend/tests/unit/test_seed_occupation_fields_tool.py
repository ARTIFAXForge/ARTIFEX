from __future__ import annotations

import importlib.util
import inspect
from pathlib import Path
import sys
from types import ModuleType, SimpleNamespace

from sqlalchemy.dialects import postgresql


ROOT = Path(__file__).resolve().parents[3]
TOOL_PATH = ROOT / "backend" / "tools" / "seed_occupation_fields.py"
EXPECTED_CODES = (
    "software_development",
    "software_testing",
    "data_analytics",
    "artificial_intelligence",
    "it_operations_support",
    "hardware_electronics",
    "product_management",
    "project_management",
    "ecommerce_operations",
    "content_operations",
    "marketing",
    "sales_business_development",
    "customer_service",
    "finance_accounting",
    "financial_services",
    "human_resources",
    "administration",
    "procurement_supply_chain",
    "logistics_warehousing",
    "manufacturing_production",
    "quality_management",
    "mechanical_electrical_engineering",
    "healthcare_pharma",
    "education_training",
    "design_creative",
    "construction_real_estate",
    "retail_hospitality",
    "legal_compliance",
    "research_consulting",
    "general_management",
    "other_uncertain",
)


def load_tool() -> ModuleType:
    spec = importlib.util.spec_from_file_location(
        "seed_occupation_fields_tool",
        TOOL_PATH,
    )
    assert spec is not None and spec.loader is not None
    module = importlib.util.module_from_spec(spec)
    sys.modules[spec.name] = module
    spec.loader.exec_module(module)
    return module


def test_catalog_is_hardcoded_and_matches_all_31_label_studio_codes() -> None:
    tool = load_tool()

    tool.validate_hardcoded_catalog()

    fields = tool.LABEL_STUDIO_OCCUPATION_FIELDS
    assert len(fields) == 31
    assert tuple(field.code for field in fields) == EXPECTED_CODES
    assert all(field.display_name for field in fields)
    assert all(field.description for field in fields)

    source = inspect.getsource(tool)
    assert "import yaml" not in source
    assert "load_field_catalog" not in source


def test_upsert_publishes_and_only_updates_changed_rows() -> None:
    tool = load_tool()

    statement = tool.build_upsert_statement()
    compiled = statement.compile(
        dialect=postgresql.dialect(),
        compile_kwargs={"literal_binds": False},
    )
    sql = str(compiled)

    assert "ON CONFLICT (workspace_id, code) DO UPDATE" in sql
    assert "status = excluded.status" in sql
    assert "IS DISTINCT FROM excluded.display_name" in sql
    statuses = [
        value
        for key, value in compiled.params.items()
        if key.startswith("status_m")
    ]
    assert len(statuses) == 31
    assert set(statuses) == {"published"}
    workspace_ids = [
        value
        for key, value in compiled.params.items()
        if key.startswith("workspace_id_m")
    ]
    assert len(workspace_ids) == 31
    assert set(workspace_ids) == {"ws_default"}


def test_seed_summary_distinguishes_create_update_and_unchanged() -> None:
    tool = load_tool()
    first, second, *_ = tool.LABEL_STUDIO_OCCUPATION_FIELDS
    existing = [
        SimpleNamespace(
            code=first.code,
            display_name=first.display_name,
            description=first.description,
            status="published",
        ),
        SimpleNamespace(
            code=second.code,
            display_name="旧名称",
            description=second.description,
            status="draft",
        ),
    ]

    summary = tool.summarize_seed(existing, outside_catalog=2)

    assert summary.total == 31
    assert summary.created == 29
    assert summary.updated == 1
    assert summary.unchanged == 1
    assert summary.outside_catalog == 2


def test_dry_run_argument_does_not_imply_confirmation_bypass() -> None:
    tool = load_tool()

    args = tool.parse_args(["--dry-run"])

    assert args.dry_run is True
    assert args.yes is False
    assert args.workspace_id == "ws_default"
