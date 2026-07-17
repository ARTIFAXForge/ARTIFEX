from copy import deepcopy
import json
from collections.abc import Sequence
from pathlib import Path
from typing import Any

import pytest
import yaml
from jsonschema import Draft202012Validator, FormatChecker


ROOT = Path(__file__).resolve().parents[3]
CONTRACTS = ROOT / "contracts"
DATA_CONTRACTS = CONTRACTS / "data"
API_EXAMPLES = CONTRACTS / "api" / "examples"


def load_json(path: Path) -> Any:
    return json.loads(path.read_text(encoding="utf-8"))


def load_openapi_schemas() -> dict[str, Any]:
    openapi = yaml.safe_load(
        (CONTRACTS / "api" / "openapi.yaml").read_text(encoding="utf-8")
    )
    return openapi["components"]["schemas"]


def nested_value(value: Any, path: Sequence[str]) -> Any:
    for key in path:
        value = value[key]
    return value


EXAMPLE_CASES = [
    ("job", "job.schema.json", "job-detail.json", ("data",), False),
    ("skill", "skill.schema.json", "skill-list.json", ("data", "items"), True),
    ("resume", "resume.schema.json", "resume-parse.json", ("data",), False),
    ("job_graph", "graph.schema.json", "job-graph.json", ("data",), False),
    ("field_graph", "graph.schema.json", "field-graph.json", ("data",), False),
]


@pytest.mark.parametrize(
    ("case_name", "schema_name", "example_name", "value_path", "is_collection"),
    EXAMPLE_CASES,
)
def test_api_example_data_matches_data_schema(
    case_name: str,
    schema_name: str,
    example_name: str,
    value_path: tuple[str, ...],
    is_collection: bool,
) -> None:
    schema = load_json(DATA_CONTRACTS / schema_name)
    Draft202012Validator.check_schema(schema)
    validator = Draft202012Validator(schema, format_checker=FormatChecker())

    example = load_json(API_EXAMPLES / example_name)
    selected = nested_value(example, value_path)
    values = selected if is_collection else [selected]

    failures = []
    for index, value in enumerate(values):
        for error in validator.iter_errors(value):
            location = "/".join(str(part) for part in error.absolute_path) or "<root>"
            failures.append(f"{case_name}[{index}] {location}: {error.message}")

    assert not failures, "\n".join(failures)


ENUM_CASES = [
    ("job_field", "job.schema.json", ("properties", "field", "enum"), "Field", ("enum",)),
    ("job_level", "job.schema.json", ("properties", "level", "enum"), "JobLevel", ("enum",)),
    ("job_status", "job.schema.json", ("properties", "status", "enum"), "ReviewStatus", ("enum",)),
    ("skill_category", "skill.schema.json", ("properties", "category", "enum"), "SkillCategory", ("enum",)),
    ("skill_status", "skill.schema.json", ("properties", "status", "enum"), "ReviewStatus", ("enum",)),
    ("resume_parse_status", "resume.schema.json", ("properties", "parse_status", "enum"), "TaskStatus", ("enum",)),
    (
        "graph_node_type",
        "graph.schema.json",
        ("properties", "nodes", "items", "properties", "node_type", "enum"),
        "GraphNode",
        ("properties", "node_type", "enum"),
    ),
    (
        "graph_edge_type",
        "graph.schema.json",
        ("properties", "edges", "items", "properties", "edge_type", "enum"),
        "GraphEdge",
        ("properties", "edge_type", "enum"),
    ),
]


@pytest.mark.parametrize(
    ("case_name", "schema_name", "data_path", "openapi_schema_name", "openapi_path"),
    ENUM_CASES,
)
def test_shared_enums_match_openapi(
    case_name: str,
    schema_name: str,
    data_path: tuple[str, ...],
    openapi_schema_name: str,
    openapi_path: tuple[str, ...],
) -> None:
    data_schema = load_json(DATA_CONTRACTS / schema_name)
    openapi_schema = load_openapi_schemas()[openapi_schema_name]

    assert nested_value(data_schema, data_path) == nested_value(openapi_schema, openapi_path), case_name


def test_job_extraction_fixture_matches_intermediate_schema() -> None:
    schema = load_json(DATA_CONTRACTS / "job-extraction.schema.json")
    result = load_json(ROOT / "backend/tests/fixtures/job_extraction_result.json")

    Draft202012Validator.check_schema(schema)
    validator = Draft202012Validator(schema)

    assert not list(validator.iter_errors(result))


def test_job_cleaning_result_matches_intermediate_schema() -> None:
    schema = load_json(DATA_CONTRACTS / "job-cleaning.schema.json")
    result = load_json(ROOT / "backend/tests/fixtures/job_cleaning_result.json")

    Draft202012Validator.check_schema(schema)
    validator = Draft202012Validator(schema)

    assert not list(validator.iter_errors(result))


@pytest.mark.parametrize(
    ("property_name", "openapi_schema_name"),
    [
        ("field", "Field"),
        ("level", "JobLevel"),
    ],
)
def test_job_extraction_enums_match_openapi(
    property_name: str,
    openapi_schema_name: str,
) -> None:
    extraction_schema = load_json(DATA_CONTRACTS / "job-extraction.schema.json")
    openapi_schema = load_openapi_schemas()[openapi_schema_name]

    assert extraction_schema["properties"][property_name]["enum"] == openapi_schema[
        "enum"
    ]


def test_job_extraction_rejects_downstream_generated_ids() -> None:
    schema = load_json(DATA_CONTRACTS / "job-extraction.schema.json")
    result = load_json(ROOT / "backend/tests/fixtures/job_extraction_result.json")
    validator = Draft202012Validator(schema)

    result_with_job_id = deepcopy(result)
    result_with_job_id["job_id"] = "job_generated_downstream"
    result_with_skill_id = deepcopy(result)
    result_with_skill_id["skills"][0]["skill_id"] = "skill_generated_downstream"

    assert list(validator.iter_errors(result_with_job_id))
    assert list(validator.iter_errors(result_with_skill_id))


def test_job_extraction_requires_evidence_for_model_conclusions() -> None:
    schema = load_json(DATA_CONTRACTS / "job-extraction.schema.json")
    result = load_json(ROOT / "backend/tests/fixtures/job_extraction_result.json")
    validator = Draft202012Validator(schema)

    result["skills"][0]["evidence_segment_ids"] = []

    assert list(validator.iter_errors(result))
