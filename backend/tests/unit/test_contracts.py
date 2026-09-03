import ast
import json
from copy import deepcopy
from collections.abc import Sequence
from datetime import datetime
from pathlib import Path
from typing import Any

import pytest
import yaml
from jsonschema import Draft202012Validator, FormatChecker

from artifex.models.enums import SkillCategory


ROOT = Path(__file__).resolve().parents[3]
CONTRACTS = ROOT / "contracts"
DATA_CONTRACTS = CONTRACTS / "data"
API_EXAMPLES = CONTRACTS / "api" / "examples"

EXPECTED_SKILL_CATEGORIES = (
    "software_development",
    "data_ai",
    "digital_tools",
    "infrastructure_network",
    "cybersecurity_privacy",
    "hardware_automation",
    "science_engineering",
    "quantitative_methods",
    "business_finance",
    "sales_marketing",
    "operations_supply_chain",
    "service_customer",
    "law_policy_compliance",
    "quality_safety",
    "domain_knowledge",
    "design_creative",
    "education_training",
    "language_communication",
    "interpersonal",
    "management_leadership",
    "physical_practical",
)


def load_json(path: Path) -> Any:
    return json.loads(path.read_text(encoding="utf-8"))


def load_openapi_document() -> dict[str, Any]:
    return yaml.safe_load(
        (CONTRACTS / "api" / "openapi.yaml").read_text(encoding="utf-8")
    )


def load_openapi_schemas() -> dict[str, Any]:
    return load_openapi_document()["components"]["schemas"]


def openapi_component_shape(
    document: dict[str, Any],
    schema_name: str,
) -> tuple[set[str], set[str]]:
    schemas = document["components"]["schemas"]

    def collect(
        node: dict[str, Any],
        seen: frozenset[str],
    ) -> tuple[set[str], set[str]]:
        reference = node.get("$ref")
        if isinstance(reference, str):
            referenced_name = reference.rsplit("/", maxsplit=1)[-1]
            if referenced_name in seen:
                return set(), set()
            return collect(
                schemas[referenced_name],
                seen | {referenced_name},
            )
        properties = set((node.get("properties") or {}).keys())
        required = set(node.get("required") or [])
        for part in node.get("allOf") or []:
            part_properties, part_required = collect(part, seen)
            properties.update(part_properties)
            required.update(part_required)
        return properties, required

    return collect(schemas[schema_name], frozenset({schema_name}))


def test_openapi_internal_references_exist() -> None:
    document = load_openapi_document()
    references: list[str] = []
    pending: list[Any] = [document]
    while pending:
        value = pending.pop()
        if isinstance(value, dict):
            reference = value.get("$ref")
            if isinstance(reference, str) and reference.startswith("#/"):
                references.append(reference)
            pending.extend(value.values())
        elif isinstance(value, list):
            pending.extend(value)

    missing: list[str] = []
    for reference in references:
        value: Any = document
        for key in reference.removeprefix("#/").split("/"):
            if not isinstance(value, dict) or key not in value:
                missing.append(reference)
                break
            value = value[key]

    assert not missing, sorted(set(missing))


def test_job_quality_reason_relation_contract_matches_runtime() -> None:
    from artifex.main import create_app

    static = load_openapi_document()
    runtime = create_app().openapi()

    for schema_name in (
        "JobQualityContentRelationPosting",
        "JobQualityContentRelation",
        "JobQualityReasonDimensionDetail",
    ):
        assert openapi_component_shape(static, schema_name) == (
            openapi_component_shape(runtime, schema_name)
        )

    static_operation = static["paths"]["/jobs/{job_id}/quality-reasons"]["get"]
    runtime_operation = runtime["paths"][
        "/api/v1/jobs/{job_id}/quality-reasons"
    ]["get"]
    assert static_operation["operationId"] == runtime_operation["operationId"]
    assert (
        static_operation["responses"]["200"]["content"]["application/json"][
            "schema"
        ]["$ref"]
        == runtime_operation["responses"]["200"]["content"]["application/json"][
            "schema"
        ]["$ref"]
    )


def test_auth_providers_contract_is_removed() -> None:
    document = load_openapi_document()

    assert "/auth/providers" not in document["paths"]
    assert "IdentityProviderResponse" not in document["components"]["schemas"]


def test_current_user_workspace_access_exposes_reviewer_agent_flag() -> None:
    workspace_access = load_openapi_schemas()["WorkspaceAccessItem"]

    assert "reviewer_can_run_agent" in workspace_access["required"]
    assert workspace_access["properties"]["reviewer_can_run_agent"]["type"] == (
        "boolean"
    )


def test_static_openapi_covers_runtime_matching_operations_and_responses() -> None:
    from artifex.main import create_app

    static = load_openapi_document()
    runtime = create_app().openapi()
    http_methods = {"delete", "get", "head", "options", "patch", "post", "put"}
    static_operations = {
        (path, method)
        for path, path_item in static["paths"].items()
        for method in path_item
        if method in http_methods
    }
    runtime_operations = {
        (path.removeprefix("/api/v1"), method)
        for path, path_item in runtime["paths"].items()
        for method in path_item
        if method in http_methods
    }

    assert runtime_operations <= static_operations

    operations = (
        ("/matches", "get", "200", "MatchListResponse"),
        ("/matches", "post", "201", "MatchResponse"),
        ("/matches/{match_id}", "get", "200", "MatchResponse"),
        (
            "/matches/{match_id}/archive",
            "post",
            "200",
            "ArchiveResponse",
        ),
        (
            "/matches/{match_id}/unarchive",
            "post",
            "200",
            "UnarchiveResponse",
        ),
        (
            "/recommendations",
            "post",
            "201",
            "RecommendationResponse",
        ),
        (
            "/recommendations/{recommendation_id}",
            "get",
            "200",
            "RecommendationResponse",
        ),
        (
            "/matches/{match_id}/recommendation",
            "get",
            "200",
            "RecommendationResponse",
        ),
        ("/learning-paths", "post", "201", "LearningPathResponse"),
        (
            "/learning-paths/{learning_path_id}",
            "get",
            "200",
            "LearningPathResponse",
        ),
        (
            "/matches/{match_id}/learning-path",
            "get",
            "200",
            "LearningPathResponse",
        ),
    )
    for path, method, success_status, response_schema in operations:
        static_operation = static["paths"][path][method]
        runtime_operation = runtime["paths"][f"/api/v1{path}"][method]
        expected_schema = {"$ref": f"#/components/schemas/{response_schema}"}

        assert static_operation["operationId"] == runtime_operation["operationId"]
        assert set(static_operation["responses"]) == set(runtime_operation["responses"])
        assert (
            static_operation["responses"][success_status]["content"][
                "application/json"
            ]["schema"]
            == expected_schema
        )
        assert (
            runtime_operation["responses"][success_status]["content"][
                "application/json"
            ]["schema"]
            == expected_schema
        )


def test_matching_component_schemas_match_runtime_contract() -> None:
    from artifex.main import create_app

    static = load_openapi_document()
    static_schemas = static["components"]["schemas"]
    runtime = create_app().openapi()
    runtime_schemas = runtime["components"]["schemas"]
    schema_pairs = {
        "MatchedSkill": "MatchedSkill",
        "MissingSkill": "MissingSkill",
        "AdvantageSkill": "AdvantageSkill",
        "DimensionScores": "DimensionScores",
        "MatchDetail": "MatchResult",
        "MatchListItem": "MatchListItem",
        "RecommendationItem": "RecommendationItem",
        "Recommendation": "Recommendation",
        "LearningPathStep": "LearningPathStep",
        "LearningPath": "LearningPath",
    }
    for runtime_name, static_name in schema_pairs.items():
        runtime_schema = runtime_schemas[runtime_name]
        static_schema = static_schemas[static_name]
        assert set(runtime_schema["properties"]) == set(static_schema["properties"])
        assert set(runtime_schema["required"]) == set(static_schema["required"])
        assert runtime_schema["additionalProperties"] is False
        assert static_schema["additionalProperties"] is False

    enum_properties = (
        ("MatchedSkill", "MatchedSkill", "match_type"),
        ("MatchDetail", "MatchResult", "match_level"),
        ("MatchDetail", "MatchResult", "status"),
        ("MatchListItem", "MatchListItem", "match_level"),
        ("MatchListItem", "MatchListItem", "status"),
        ("RecommendationItem", "RecommendationItem", "priority"),
    )
    for runtime_name, static_name, property_name in enum_properties:
        assert (
            runtime_schemas[runtime_name]["properties"][property_name]["$ref"]
            == (static_schemas[static_name]["properties"][property_name]["$ref"])
        )

    runtime_status = next(
        parameter
        for parameter in runtime["paths"]["/api/v1/matches"]["get"]["parameters"]
        if parameter["name"] == "status"
    )
    static_status = next(
        parameter
        for parameter in static["paths"]["/matches"]["get"]["parameters"]
        if parameter.get("name") == "status"
    )
    assert (
        runtime_status["schema"]["anyOf"][0]["$ref"]
        == (static_status["schema"]["$ref"])
    )


def test_job_detail_component_matches_runtime_contract() -> None:
    from artifex.api.schemas.job import JobDetail
    from artifex.main import create_app

    static = load_openapi_document()
    static_schemas = static["components"]["schemas"]
    static_summary = static_schemas["JobSummary"]
    static_detail_extension = static_schemas["JobDetail"]["allOf"][1]
    static_properties = {
        **static_summary["properties"],
        **static_detail_extension["properties"],
    }
    static_required = {
        *static_summary["required"],
        *static_detail_extension["required"],
    }
    runtime_schema = create_app().openapi()["components"]["schemas"]["JobDetail"]
    model_properties = set(JobDetail.model_fields)
    model_required = {
        name for name, field in JobDetail.model_fields.items() if field.is_required()
    }
    data_schema = load_json(DATA_CONTRACTS / "job.schema.json")

    assert (
        set(static_properties)
        == set(runtime_schema["properties"])
        == (model_properties)
    )
    assert static_required == set(runtime_schema["required"]) == model_required
    assert set(data_schema["properties"]) == model_properties
    assert set(data_schema["required"]) == model_required
    assert "evidence" not in static_properties
    assert "evidence" not in data_schema["properties"]


def test_shared_openapi_component_shapes_match_runtime() -> None:
    from artifex.main import create_app

    static = load_openapi_document()
    runtime = create_app().openapi()
    shared_names = sorted(
        set(static["components"]["schemas"]) & set(runtime["components"]["schemas"])
    )
    mismatches: dict[str, dict[str, list[str]]] = {}
    for schema_name in shared_names:
        static_properties, static_required = openapi_component_shape(
            static,
            schema_name,
        )
        runtime_properties, runtime_required = openapi_component_shape(
            runtime,
            schema_name,
        )
        if (
            static_properties != runtime_properties
            or static_required != runtime_required
        ):
            mismatches[schema_name] = {
                "properties_only_static": sorted(
                    static_properties - runtime_properties
                ),
                "properties_only_runtime": sorted(
                    runtime_properties - static_properties
                ),
                "required_only_static": sorted(static_required - runtime_required),
                "required_only_runtime": sorted(runtime_required - static_required),
            }

    assert not mismatches, json.dumps(mismatches, ensure_ascii=False, indent=2)


def test_static_match_request_rejects_ignored_or_ambiguous_inputs() -> None:
    document = load_openapi_document()
    validator = Draft202012Validator(
        {
            "$ref": "#/components/schemas/CreateMatchRequest",
            "components": document["components"],
        }
    )
    invalid_payloads = (
        {"target_job_id": "job_1"},
        {
            "target_job_id": "job_1",
            "resume_id": "resume_1",
            "candidate_skills": [{"skill_id": "skill_python"}],
        },
        {
            "target_job_id": "job_1",
            "candidate_skills": [{"years_experience": 3}],
        },
        {
            "target_job_id": "job_1",
            "resume_id": "resume_1",
            "options": {"include_recommendations": True},
        },
    )
    for payload in invalid_payloads:
        assert list(validator.iter_errors(payload)), payload

    valid_payload = {
        "target_job_id": "job_1",
        "candidate_skills": [
            {
                "skill_name": "Python",
                "source": "project_experience",
                "years_experience": 3,
            }
        ],
        "options": {
            "include_recommendations": False,
            "include_learning_path": False,
        },
    }
    assert not list(validator.iter_errors(valid_payload))


def test_static_openapi_matches_runtime_graph_operations() -> None:
    from artifex.main import create_app

    static = load_openapi_document()
    runtime = create_app().openapi()
    operations = (
        ("/graphs/jobs/{job_id}", "get", "200", "JobGraphResponse"),
        ("/graphs/fields/{field}", "get", "200", "FieldGraphResponse"),
        ("/graphs/snapshots", "post", "201", "SnapshotBuildResponse"),
        (
            "/graphs/snapshots/{snapshot_id}/export",
            "get",
            "200",
            "SnapshotExportResponse",
        ),
    )

    for path, method, success_status, response_schema in operations:
        static_operation = static["paths"][path][method]
        runtime_operation = runtime["paths"][f"/api/v1{path}"][method]
        expected_schema = {"$ref": f"#/components/schemas/{response_schema}"}

        assert static_operation["operationId"] == runtime_operation["operationId"]
        assert set(static_operation["responses"]) == set(runtime_operation["responses"])
        assert (
            static_operation["responses"][success_status]["content"][
                "application/json"
            ]["schema"]
            == expected_schema
        )
        assert (
            runtime_operation["responses"][success_status]["content"][
                "application/json"
            ]["schema"]
            == expected_schema
        )

        static_parameters = set()
        for parameter in static_operation.get("parameters", []):
            if "$ref" in parameter:
                parameter_name = parameter["$ref"].rsplit("/", maxsplit=1)[-1]
                parameter = static["components"]["parameters"][parameter_name]
            static_parameters.add(parameter["name"])
        runtime_parameters = {
            parameter["name"] for parameter in runtime_operation.get("parameters", [])
        }
        assert static_parameters == runtime_parameters

    static_request = static["paths"]["/graphs/snapshots"]["post"]["requestBody"]
    runtime_request = runtime["paths"]["/api/v1/graphs/snapshots"]["post"][
        "requestBody"
    ]
    expected_request = {"$ref": "#/components/schemas/SnapshotCreateRequest"}
    assert static_request["content"]["application/json"]["schema"] == expected_request
    assert runtime_request["content"]["application/json"]["schema"] == expected_request


def test_dashboard_support_operations_match_runtime_contract() -> None:
    from artifex.main import create_app

    static = load_openapi_document()
    runtime = create_app().openapi()
    operations = (
        ("/graphs/dashboard", "get", "200", "DashboardGraphResponse"),
        (
            "/dashboard/evaluation-summary",
            "get",
            "200",
            "DashboardEvaluationSummaryResponse",
        ),
        (
            "/dashboard/role-growth",
            "get",
            "200",
            "DashboardRoleGrowthResponse",
        ),
        (
            "/dashboard/cleaning-validation",
            "get",
            "200",
            "DashboardCleaningValidationResponse",
        ),
        (
            "/learning-paths/{learning_path_id}/progress",
            "get",
            "200",
            "LearningPathProgressResponse",
        ),
        (
            "/learning-paths/{learning_path_id}/progress-events",
            "post",
            "201",
            "LearningPathProgressEventResponse",
        ),
        (
            "/evaluation/datasets",
            "post",
            "201",
            "EvaluationDatasetResponse",
        ),
        (
            "/evaluation/datasets",
            "get",
            "200",
            "EvaluationDatasetListResponse",
        ),
        (
            "/evaluation/runs",
            "post",
            "202",
            "TaskAcceptedResponse",
        ),
        (
            "/evaluation/runs/{run_id}",
            "get",
            "200",
            "EvaluationRunResponse",
        ),
        (
            "/evaluation/runs/{run_id}/failures",
            "get",
            "200",
            "EvaluationFailureListResponse",
        ),
    )

    for path, method, success_status, response_schema in operations:
        static_operation = static["paths"][path][method]
        runtime_operation = runtime["paths"][f"/api/v1{path}"][method]
        expected_schema = {"$ref": f"#/components/schemas/{response_schema}"}

        assert static_operation["operationId"] == runtime_operation["operationId"]
        assert set(static_operation["responses"]) == set(runtime_operation["responses"])
        assert (
            static_operation["responses"][success_status]["content"][
                "application/json"
            ]["schema"]
            == expected_schema
        )
        assert (
            runtime_operation["responses"][success_status]["content"][
                "application/json"
            ]["schema"]
            == expected_schema
        )


def test_runtime_operation_ids_match_static_contract() -> None:
    from artifex.main import create_app

    static = load_openapi_document()
    runtime = create_app().openapi()
    http_methods = {"delete", "get", "patch", "post", "put"}
    mismatches = []

    for static_path, static_path_item in static["paths"].items():
        runtime_path_item = runtime["paths"].get(f"/api/v1{static_path}")
        if runtime_path_item is None:
            continue
        for method in http_methods & static_path_item.keys() & runtime_path_item.keys():
            static_operation_id = static_path_item[method].get("operationId")
            runtime_operation_id = runtime_path_item[method].get("operationId")
            if static_operation_id != runtime_operation_id:
                mismatches.append(
                    (
                        static_path,
                        method,
                        static_operation_id,
                        runtime_operation_id,
                    )
                )

    assert mismatches == []


def test_runtime_and_static_domain_response_statuses_match() -> None:
    from artifex.main import create_app

    static = load_openapi_document()
    runtime = create_app().openapi()
    ignored_statuses = {"401", "403", "422"}

    def operations(
        document: dict[str, Any],
    ) -> dict[str, tuple[str, str, set[str]]]:
        result: dict[str, tuple[str, str, set[str]]] = {}
        for path, path_item in document["paths"].items():
            for method, operation in path_item.items():
                if not isinstance(operation, dict):
                    continue
                operation_id = operation.get("operationId")
                if not isinstance(operation_id, str):
                    continue
                result[operation_id] = (
                    path,
                    method,
                    set(operation.get("responses", {})) - ignored_statuses,
                )
        return result

    static_operations = operations(static)
    runtime_operations = operations(runtime)
    mismatches = {
        operation_id: {
            "runtime": sorted(runtime_operations[operation_id][2]),
            "static": sorted(static_operations[operation_id][2]),
        }
        for operation_id in sorted(runtime_operations.keys() & static_operations.keys())
        if runtime_operations[operation_id][2] != static_operations[operation_id][2]
    }

    assert not mismatches, json.dumps(mismatches, ensure_ascii=False, indent=2)


def test_handled_domain_errors_are_declared_in_both_openapi_documents() -> None:
    from artifex.main import create_app

    static = load_openapi_document()
    runtime = create_app().openapi()

    def declared_statuses(document: dict[str, Any]) -> dict[str, set[str]]:
        return {
            operation["operationId"]: set(operation.get("responses", {}))
            for path_item in document["paths"].values()
            for operation in path_item.values()
            if isinstance(operation, dict)
            and isinstance(operation.get("operationId"), str)
        }

    static_statuses = declared_statuses(static)
    runtime_statuses = declared_statuses(runtime)

    def status_code(node: ast.expr | None) -> str | None:
        if isinstance(node, ast.Constant) and isinstance(node.value, int):
            return str(node.value)
        if (
            isinstance(node, ast.Attribute)
            and isinstance(node.value, ast.Name)
            and node.value.id == "status"
            and node.attr.startswith("HTTP_")
        ):
            return node.attr.split("_", maxsplit=2)[1]
        return None

    missing: dict[str, dict[str, list[str]]] = {}
    router_root = ROOT / "backend" / "src" / "artifex" / "api" / "routers"
    for path in sorted(router_root.glob("*.py")):
        tree = ast.parse(path.read_text(encoding="utf-8"))
        for function in tree.body:
            if not isinstance(function, (ast.FunctionDef, ast.AsyncFunctionDef)):
                continue
            operation_id: str | None = None
            for decorator in function.decorator_list:
                if not (
                    isinstance(decorator, ast.Call)
                    and isinstance(decorator.func, ast.Attribute)
                    and isinstance(decorator.func.value, ast.Name)
                    and decorator.func.value.id == "router"
                ):
                    continue
                for keyword in decorator.keywords:
                    if (
                        keyword.arg == "operation_id"
                        and isinstance(keyword.value, ast.Constant)
                        and isinstance(keyword.value.value, str)
                    ):
                        operation_id = keyword.value.value
            if operation_id is None or operation_id not in runtime_statuses:
                continue

            handled: set[str] = set()
            for call in ast.walk(function):
                if not isinstance(call, ast.Call):
                    continue
                call_name = (
                    call.func.id
                    if isinstance(call.func, ast.Name)
                    else call.func.attr
                    if isinstance(call.func, ast.Attribute)
                    else None
                )
                if call_name not in {"HTTPException", "JSONResponse", "_error"}:
                    continue
                code_node = (
                    call.args[0]
                    if call_name == "_error" and call.args
                    else next(
                        (
                            keyword.value
                            for keyword in call.keywords
                            if keyword.arg == "status_code"
                        ),
                        None,
                    )
                )
                if (code := status_code(code_node)) is not None:
                    handled.add(code)

            missing_runtime = handled - runtime_statuses[operation_id]
            missing_static = handled - static_statuses.get(operation_id, set())
            if missing_runtime or missing_static:
                missing[operation_id] = {
                    "runtime": sorted(missing_runtime),
                    "static": sorted(missing_static),
                }

    assert not missing, json.dumps(missing, ensure_ascii=False, indent=2)


def test_ingestion_request_schemas_forbid_unknown_fields() -> None:
    from artifex.main import create_app

    static = load_openapi_document()["components"]["schemas"]
    runtime = create_app().openapi()["components"]["schemas"]
    for schema_name in (
        "CreateDataSourceRequest",
        "RawJobPostingInput",
        "ImportJobPostingsRequest",
    ):
        assert static[schema_name]["additionalProperties"] is False
        assert runtime[schema_name]["additionalProperties"] is False


def test_workspace_update_contract_requires_non_null_change() -> None:
    from artifex.main import create_app

    documents = (load_openapi_document(), create_app().openapi())
    invalid_payloads = (
        {},
        {"name": None},
        {"reviewer_can_run_agent": None},
        {"name": None, "reviewer_can_run_agent": None},
    )
    valid_payloads = (
        {"name": "Production"},
        {"reviewer_can_run_agent": False},
    )
    for document in documents:
        validator = Draft202012Validator(
            {
                "$ref": "#/components/schemas/UpdateWorkspaceRequest",
                "components": document["components"],
            }
        )
        for payload in invalid_payloads:
            assert list(validator.iter_errors(payload)), payload
        for payload in valid_payloads:
            assert not list(validator.iter_errors(payload)), payload


def test_strict_request_model_has_one_backend_definition() -> None:
    source_root = ROOT / "backend" / "src" / "artifex"
    definitions = []
    for path in source_root.rglob("*.py"):
        tree = ast.parse(path.read_text(encoding="utf-8"))
        definitions.extend(
            path.relative_to(source_root).as_posix()
            for node in tree.body
            if isinstance(node, ast.ClassDef) and node.name == "StrictRequestModel"
        )

    assert definitions == ["api/schemas/common.py"]


def test_shared_api_string_constraints_have_one_definition() -> None:
    schema_root = ROOT / "backend" / "src" / "artifex" / "api" / "schemas"
    definitions: dict[str, list[str]] = {
        "NonEmptyString": [],
        "RequiredName": [],
    }
    for path in schema_root.glob("*.py"):
        tree = ast.parse(path.read_text(encoding="utf-8"))
        for node in tree.body:
            if not isinstance(node, (ast.Assign, ast.AnnAssign)):
                continue
            targets = node.targets if isinstance(node, ast.Assign) else [node.target]
            for target in targets:
                if isinstance(target, ast.Name) and target.id in definitions:
                    definitions[target.id].append(path.name)

    assert definitions == {
        "NonEmptyString": ["common.py"],
        "RequiredName": ["common.py"],
    }


def test_api_request_models_share_strict_base() -> None:
    schema_root = ROOT / "backend" / "src" / "artifex" / "api" / "schemas"
    direct_base_by_model: dict[str, list[str]] = {}
    for path in schema_root.glob("*.py"):
        tree = ast.parse(path.read_text(encoding="utf-8"))
        for node in tree.body:
            if not isinstance(node, ast.ClassDef):
                continue
            if not (
                node.name.endswith(("Request", "Input"))
                or node.name in {"MatchOptions", "StrictAgentRequest"}
            ):
                continue
            direct_base_by_model[node.name] = [ast.unparse(base) for base in node.bases]

    assert direct_base_by_model
    invalid = {
        model_name: bases
        for model_name, bases in direct_base_by_model.items()
        if not set(bases).intersection({"StrictRequestModel", "StrictAgentRequest"})
    }
    assert not invalid, invalid


def test_resume_delete_operation_is_attached_to_resume_resource() -> None:
    paths = load_openapi_document()["paths"]

    assert paths["/resumes"]["get"]["operationId"] == "listResumes"
    assert paths["/resumes/{resume_id}"]["delete"]["operationId"] == "deleteResume"
    # AccessControlledRoute 在运行时给每个受控路由都加上 401/403，静态契约
    # 必须一起声明，否则前端按契约生成的错误处理会漏掉鉴权失败。
    assert set(paths["/resumes/{resume_id}"]["delete"]["responses"]) == {
        "204",
        "401",
        "403",
        "404",
        "409",
    }
    assert (
        paths["/resumes/{resume_id}/archive"]["post"]["operationId"] == "archiveResume"
    )
    assert (
        paths["/fields/{code}/unarchive"]["post"]["operationId"]
        == "unarchiveOccupationField"
    )
    assert paths["/jobs/{job_id}/unarchive"]["post"]["operationId"] == "unarchiveJob"
    assert (
        paths["/skills/{skill_id}/unarchive"]["post"]["operationId"] == "unarchiveSkill"
    )
    assert (
        paths["/resumes/{resume_id}/unarchive"]["post"]["operationId"]
        == "unarchiveResume"
    )
    assert (
        paths["/resume-skills/{resume_skill_id}/unarchive"]["post"]["operationId"]
        == "unarchiveResumeSkill"
    )
    assert "/resume-skill-candidates" not in paths


def test_resume_review_skill_contract_rejects_blank_names() -> None:
    path = "/resumes/{resume_id}/skills"
    operation = load_openapi_document()["paths"][path]["post"]
    request_schema = operation["requestBody"]["content"]["application/json"][
        "schema"
    ]
    name_schema = request_schema["properties"]["name"]

    assert {"201", "400", "404", "409"} <= set(operation["responses"])
    assert request_schema["required"] == ["name"]
    assert name_schema["minLength"] == 1
    assert "规范化后必须非空" in name_schema["description"]


# 简历解析工作台端点曾经只登记 path+operationId，没有任何 schema。下面的映射把
# “成功响应必须引用一个具名 envelope” 钉死，避免再退化成裸 description。
RESUME_WORKBENCH_SUCCESS_SCHEMAS = {
    ("/resume-workbench/queue", "get", "200"): "ResumeWorkbenchQueueResponse",
    (
        "/resume-workbench/stats/today",
        "get",
        "200",
    ): "ResumeWorkbenchTodayStatsResponse",
    ("/resume-workbench/jobs", "get", "200"): "ResumeWorkbenchJobListResponse",
    (
        "/resume-workbench/talents",
        "get",
        "200",
    ): "ResumeWorkbenchTalentListResponse",
    (
        "/resume-workbench/talents/{talent_id}",
        "get",
        "200",
    ): "ResumeWorkbenchTalentResponse",
    (
        "/resume-workbench/match",
        "post",
        "201",
    ): "ResumeWorkbenchMatchCreatedResponse",
    (
        "/resume-workbench/match/reports/{report_id}",
        "get",
        "200",
    ): "ResumeWorkbenchMatchReportResponse",
    (
        "/resume-workbench/learning-paths",
        "post",
        "201",
    ): "ResumeWorkbenchLearningPathResponse",
    ("/resumes/{resume_id}/progress", "get", "200"): "ResumeProgressResponse",
    ("/resumes/{resume_id}/versions", "get", "200"): "ResumeVersionsResponse",
    (
        "/resumes/{resume_id}/fields",
        "patch",
        "200",
    ): "ResumeReviewMutationResponse",
    (
        "/resumes/{resume_id}/skills",
        "post",
        "201",
    ): "ResumeReviewMutationResponse",
    (
        "/resumes/{resume_id}/profile-items",
        "post",
        "201",
    ): "ResumeReviewMutationResponse",
    ("/resumes/{resume_id}/confirm", "post", "200"): "ResumeConfirmResponse",
    ("/resumes/{resume_id}/retry", "post", "202"): "ResumeWorkflowResponse",
    ("/resumes/{resume_id}/reparse", "post", "202"): "ResumeWorkflowResponse",
    ("/resumes/{resume_id}/cancel", "post", "200"): "ResumeWorkflowResponse",
    ("/resumes/{resume_id}/ignore", "post", "200"): "ResumeWorkflowResponse",
    (
        "/resumes/{resume_id}/manual-entry",
        "post",
        "200",
    ): "ResumeWorkflowResponse",
}

REMOVED_RESUME_WORKBENCH_PATHS = (
    "/resume-workbench/uploads",
    "/resume-workbench/mobile",
    "/resume-workbench/resumes/{resume_id}",
    "/resume-workbench/resumes/{resume_id}/fields",
    "/resume-workbench/resumes/{resume_id}/skills",
    "/resume-workbench/resumes/{resume_id}/profile-items",
    "/resume-workbench/resumes/{resume_id}/confirm",
    "/resume-workbench/resumes/{resume_id}/retry",
    "/resume-workbench/resumes/{resume_id}/reparse",
    "/resume-workbench/resumes/{resume_id}/cancel",
    "/resume-workbench/resumes/{resume_id}/ignore",
    "/resume-workbench/resumes/{resume_id}/manual-entry",
)


@pytest.mark.parametrize(
    ("path", "method", "status", "schema_name"),
    [
        (path, method, status, schema_name)
        for (path, method, status), schema_name in (
            RESUME_WORKBENCH_SUCCESS_SCHEMAS.items()
        )
    ],
)
def test_resume_workbench_success_responses_reference_a_schema(
    path: str,
    method: str,
    status: str,
    schema_name: str,
) -> None:
    document = load_openapi_document()
    operation = document["paths"][path][method]
    response = operation["responses"][status]

    assert response["content"]["application/json"]["schema"] == {
        "$ref": f"#/components/schemas/{schema_name}"
    }
    assert schema_name in document["components"]["schemas"]
    assert response.get("description")


def test_resume_workbench_operations_declare_auth_failures() -> None:
    document = load_openapi_document()
    missing = [
        (path, method)
        for path, method, _ in RESUME_WORKBENCH_SUCCESS_SCHEMAS
        if {"401", "403"} - set(document["paths"][path][method]["responses"])
    ]

    assert missing == []


def test_resume_workbench_request_bodies_are_declared() -> None:
    paths = load_openapi_document()["paths"]
    bodies = {
        ("/resume-workbench/match", "post"): "WorkbenchMatchRequest",
        ("/resume-workbench/learning-paths", "post"): "WorkbenchLearningPathRequest",
        ("/resumes/{resume_id}/fields", "patch"): "ResumeReviewPatchRequest",
    }
    for (path, method), schema_name in bodies.items():
        request_body = paths[path][method]["requestBody"]
        assert request_body["required"] is True
        assert request_body["content"]["application/json"]["schema"] == {
            "$ref": f"#/components/schemas/{schema_name}"
        }


def test_resume_workbench_read_operations_declare_their_parameters() -> None:
    paths = load_openapi_document()["paths"]

    def parameter_names(path: str, method: str) -> set[str]:
        names: set[str] = set()
        for parameter in paths[path][method].get("parameters", []):
            reference = parameter.get("$ref")
            if isinstance(reference, str):
                names.add(reference.rsplit("/", maxsplit=1)[-1])
            else:
                names.add(parameter["name"])
        return names

    assert parameter_names("/resume-workbench/queue", "get") == {
        "Page",
        "PageSize",
        "status",
        "keyword",
    }
    assert parameter_names("/resume-workbench/talents", "get") == {
        "Page",
        "PageSize",
        "keyword",
        "skill",
        "job",
    }
    assert parameter_names("/resume-workbench/stats/today", "get") == {"timezone"}
    # /resume-workbench/jobs 一直是分页查询；契约必须把 page/page_size 说出来，
    # 否则前端会把默认的前 50 条当成完整搜索结果。
    assert parameter_names("/resume-workbench/jobs", "get") == {
        "Page",
        "PageSize",
        "query",
    }
    assert parameter_names("/resume-workbench/talents/{talent_id}", "get") == {
        "TalentId"
    }
    assert parameter_names("/resume-workbench/match/reports/{report_id}", "get") == {
        "ReportId"
    }
    assert parameter_names("/resumes/{resume_id}/confirm", "post") == {
        "ResumeId",
        "expected_revision",
    }


def test_resume_workbench_dead_endpoints_are_removed() -> None:
    paths = load_openapi_document()["paths"]

    assert [path for path in REMOVED_RESUME_WORKBENCH_PATHS if path in paths] == []
    # RESUME_WORKBENCH_SUCCESS_SCHEMAS also pins the canonical /resumes/* review
    # contract, so both sides have to be narrowed to the aggregate prefix —
    # otherwise the canonical paths read as "unexpected workbench endpoints".
    assert {path for path in paths if path.startswith("/resume-workbench")} == {
        path
        for path, _, _ in RESUME_WORKBENCH_SUCCESS_SCHEMAS
        if path.startswith("/resume-workbench")
    }


def test_resume_contract_success_responses_all_carry_content() -> None:
    """/resumes 与 /resume-workbench 下不允许再出现没有 schema 的 2xx 响应。"""

    paths = load_openapi_document()["paths"]
    holes = [
        (path, method, status)
        for path, path_item in paths.items()
        if path.startswith("/resumes") or path.startswith("/resume-workbench")
        for method, operation in path_item.items()
        if isinstance(operation, dict)
        for status, response in operation.get("responses", {}).items()
        # 204 按规范不带响应体。
        if status.startswith("2") and status != "204" and "content" not in response
    ]

    assert holes == []


def test_created_api_key_schema_allows_its_one_time_token() -> None:
    schemas = load_openapi_schemas()
    created = schemas["ApiKeyCreatedData"]

    assert created["additionalProperties"] is False
    assert "allOf" not in created
    assert set(created["required"]) == set(schemas["ApiKeyData"]["required"]) | {
        "token"
    }
    assert "token" in created["properties"]


def test_dependency_health_example_matches_nested_contract() -> None:
    example = load_json(API_EXAMPLES / "dependency-health.json")
    data = example["data"]
    schema = load_openapi_schemas()["DependencyHealthResponse"]["allOf"][1][
        "properties"
    ]["data"]

    assert data["status"] in schema["properties"]["status"]["enum"]
    assert set(data) == {"status", "dependencies"}
    assert set(data["dependencies"]) == {
        "postgres",
        "neo4j",
        "vector_store",
        "llm",
    }
    assert set(data["dependencies"]["llm"]["profiles"]) == {
        "agent",
        "job",
        "resume",
    }
    assert all(
        {"status", "latency_ms"} <= set(dependency)
        for dependency in data["dependencies"].values()
    )


def nested_value(value: Any, path: Sequence[str]) -> Any:
    for key in path:
        value = value[key]
    return value


EXAMPLE_CASES = [
    ("job", "job.schema.json", "job-detail.json", ("data",), False),
    ("skill", "skill.schema.json", "skill-list.json", ("data", "items"), True),
    ("resume", "resume.schema.json", "resume-parse.json", ("data",), False),
    (
        "extraction_revision",
        "extraction-revision.schema.json",
        "extraction-current.json",
        ("data",),
        False,
    ),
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
    (
        "job_level",
        "job.schema.json",
        ("properties", "level", "enum"),
        "JobLevel",
        ("enum",),
    ),
    (
        "job_status",
        "job.schema.json",
        ("properties", "status", "enum"),
        "ReviewStatus",
        ("enum",),
    ),
    (
        "skill_category",
        "skill.schema.json",
        ("properties", "category", "enum"),
        "SkillCategory",
        ("enum",),
    ),
    (
        "skill_status",
        "skill.schema.json",
        ("properties", "status", "enum"),
        "ReviewStatus",
        ("enum",),
    ),
    (
        "resume_parse_status",
        "resume.schema.json",
        ("properties", "parse_status", "enum"),
        "TaskStatus",
        ("enum",),
    ),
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

    assert nested_value(data_schema, data_path) == nested_value(
        openapi_schema, openapi_path
    ), case_name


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
    "fixture_name",
    [
        "jd_comprehensive_quality_scored.json",
        "jd_comprehensive_quality_partial.json",
        "jd_comprehensive_quality_expired.json",
        "jd_comprehensive_quality_lexical_only.json",
        "jd_comprehensive_quality_inconclusive.json",
    ],
)
def test_jd_quality_fixtures_match_v3_post_extraction_schema(
    fixture_name: str,
) -> None:
    from artifex.evaluation import JobComprehensiveEvaluationResult

    schema = load_json(DATA_CONTRACTS / "jd-quality-evaluation.schema.json")
    result = load_json(ROOT / f"backend/tests/fixtures/{fixture_name}")

    Draft202012Validator.check_schema(schema)
    validator = Draft202012Validator(schema, format_checker=FormatChecker())

    assert not list(validator.iter_errors(result))
    JobComprehensiveEvaluationResult.model_validate(result)
    assert set(schema["properties"]) == set(
        JobComprehensiveEvaluationResult.model_fields
    )
    assert set(schema["required"]) == {
        name
        for name, field in JobComprehensiveEvaluationResult.model_fields.items()
        if field.is_required()
    }


def test_jd_quality_v2_fixture_keeps_static_weighted_score_semantics() -> None:
    from artifex.evaluation import JobQualityEvaluationResult

    result = load_json(ROOT / "backend/tests/fixtures/jd_quality_evaluation.json")
    JobQualityEvaluationResult.model_validate(result)
    scores = result["scores"]
    expected = round(
        0.30 * scores["data_record_score"]
        + 0.45 * scores["content_quality_score"]
        + 0.25 * scores["extraction_evidence_score"],
        1,
    )
    assert scores["jd_quality_score"] == expected


def test_jd_quality_v3_contract_keeps_plagiarism_outside_overall_score() -> None:
    schema = load_json(DATA_CONTRACTS / "jd-quality-evaluation.schema.json")
    result = load_json(
        ROOT / "backend/tests/fixtures/jd_comprehensive_quality_scored.json"
    )
    scores = result["scores"]

    expected_snapshot = round(
        0.30 * scores["data_record_score"]
        + 0.45 * scores["content_quality_score"]
        + 0.25 * scores["extraction_evidence_score"],
        1,
    )
    expected_overall = round(
        (
            0.20 * scores["data_record_score"]
            + 0.30 * scores["content_quality_score"]
            + 0.20 * scores["extraction_evidence_score"]
            + 0.15 * scores["temporal_score"]
        )
        / 0.85,
        1,
    )

    assert scores["jd_snapshot_quality_score"] == expected_snapshot
    assert scores["jd_overall_score"] == expected_overall
    assert result["versions"]["score_policy_version"] == "jd-overall-policy-v4"
    assert schema["properties"]["score_scope"]["const"] == "as_of_comprehensive"
    assert set(schema["properties"]["score_status"]["enum"]) == {
        "scored",
        "partial",
        "not_assessed",
        "expired",
    }
    assert schema["additionalProperties"] is False


def test_jd_quality_v3_api_summary_is_strict_and_has_one_evaluation_id() -> None:
    from artifex.main import create_app

    static = load_openapi_schemas()["ImportTaskItemQualityScores"]
    runtime = create_app().openapi()["components"]["schemas"][
        "ImportTaskItemQualityScores"
    ]
    job_schema = load_json(DATA_CONTRACTS / "job.schema.json")["$defs"][
        "job_quality_scores"
    ]

    assert (
        set(static["properties"])
        == set(runtime["properties"])
        == set(job_schema["properties"])
    )
    assert (
        set(static["required"])
        == set(runtime["required"])
        == set(job_schema["required"])
    )
    assert static["additionalProperties"] is False
    assert runtime["additionalProperties"] is False
    assert job_schema["additionalProperties"] is False
    for schema in (static, runtime, job_schema):
        assert schema["properties"]["rubric_version"]["const"] == (
            "jd_comprehensive_rubric_v3.0"
        )
        assert "static_evaluation_id" not in schema["properties"]
        assert "jd_quality_score" not in schema["properties"]


def test_generated_job_quality_evaluator_version_keeps_snapshot_compatibility() -> None:
    from artifex.main import create_app

    static = load_openapi_schemas()["GeneratedJobQualityScores"]
    runtime = create_app().openapi()["components"]["schemas"][
        "GeneratedJobQualityScores"
    ]
    data_schema = load_json(DATA_CONTRACTS / "job.schema.json")["$defs"][
        "generated_job_quality"
    ]
    expected = {
        "generated-role-quality/1.0.0",
        "generated-role-quality/1.0.1",
    }

    for schema in (static, runtime, data_schema):
        evaluator_version = schema["properties"]["evaluator_version"]
        assert set(evaluator_version["enum"]) == expected
        assert evaluator_version["default"] == "generated-role-quality/1.0.1"
        assert "generation_basis" in schema["properties"]

    static_schemas = load_openapi_schemas()
    runtime_schemas = create_app().openapi()["components"]["schemas"]
    for schemas in (static_schemas, runtime_schemas):
        basis = schemas["GeneratedJobGenerationBasis"]
        rationale = schemas["GeneratedJobSkillRationale"]
        assert {"direction", "summary"}.issubset(basis["required"])
        assert set(rationale["required"]) == {
            "name",
            "requirement_type",
            "reason",
        }


def test_graph_fixture_matches_shared_data_schema() -> None:
    schema = load_json(DATA_CONTRACTS / "graph.schema.json")
    result = load_json(ROOT / "backend/tests/fixtures/graph.json")

    Draft202012Validator.check_schema(schema)
    validator = Draft202012Validator(schema)

    assert not list(validator.iter_errors(result))


@pytest.mark.parametrize(
    ("property_name", "openapi_schema_name"),
    [
        ("level", "JobLevel"),
    ],
)
def test_job_extraction_enums_match_openapi(
    property_name: str,
    openapi_schema_name: str,
) -> None:
    extraction_schema = load_json(DATA_CONTRACTS / "job-extraction.schema.json")
    openapi_schema = load_openapi_schemas()[openapi_schema_name]

    assert (
        extraction_schema["properties"][property_name]["enum"] == openapi_schema["enum"]
    )


def test_dynamic_field_code_shape_matches_all_contracts() -> None:
    openapi_field = load_openapi_schemas()["Field"]
    expected = {
        key: openapi_field[key] for key in ("type", "pattern", "minLength", "maxLength")
    }
    for schema_name in (
        "job.schema.json",
        "job-extraction.schema.json",
        "graph.schema.json",
    ):
        field_schema = load_json(DATA_CONTRACTS / schema_name)["properties"]["field"]
        assert {
            key: field_schema[key]
            for key in ("type", "pattern", "minLength", "maxLength")
        } == expected


def test_job_extraction_skill_category_matches_openapi() -> None:
    extraction_schema = load_json(DATA_CONTRACTS / "job-extraction.schema.json")
    openapi_schema = load_openapi_schemas()["SkillCategory"]

    assert (
        extraction_schema["$defs"]["extracted_skill"]["properties"]["category"]["enum"]
        == openapi_schema["enum"]
    )


def test_skill_category_is_the_flat_universal_taxonomy() -> None:
    assert tuple(item.value for item in SkillCategory) == EXPECTED_SKILL_CATEGORIES


def test_job_extraction_rejects_downstream_generated_ids() -> None:
    schema = load_json(DATA_CONTRACTS / "job-extraction.schema.json")
    result = load_json(ROOT / "backend/tests/fixtures/job_extraction_result.json")
    validator = Draft202012Validator(schema)

    assert "job_number" not in schema["properties"]

    result_with_job_id = deepcopy(result)
    result_with_job_id["job_id"] = "job_generated_downstream"
    result_with_skill_id = deepcopy(result)
    result_with_skill_id["skills"][0]["skill_id"] = "skill_generated_downstream"

    assert list(validator.iter_errors(result_with_job_id))
    assert list(validator.iter_errors(result_with_skill_id))


def test_job_create_import_update_contracts_keep_job_number_read_only() -> None:
    schemas = load_openapi_schemas()
    raw_import = schemas["RawJobPostingInput"]
    create_request = schemas["CreateJobRequest"]
    update_request = schemas["UpdateJobRequest"]
    summary = schemas["JobSummary"]
    mutation = schemas["JobMutationResponse"]["allOf"][1]["properties"]["data"]
    note_mutation = schemas["JobNoteMutationResponse"]["allOf"][1]["properties"]["data"]

    assert raw_import["required"] == ["external_id", "raw_jd"]
    assert set(raw_import["properties"]) == {
        "external_id",
        "raw_jd",
        "company",
        "url",
        "published_at",
    }
    assert "job_number" not in create_request["properties"]
    assert "job_number" not in create_request.get("required", [])
    assert set(update_request["properties"]) == {"note"}
    assert update_request["required"] == ["note"]
    assert "job_number" not in update_request["properties"]
    assert note_mutation["required"] == ["job_id", "job_number", "note"]
    assert note_mutation["properties"]["job_number"]["readOnly"] is True

    assert summary["properties"]["job_number"]["readOnly"] is True
    assert summary["properties"]["note"]["type"] == ["string", "null"]
    assert mutation["properties"]["job_number"]["readOnly"] is True
    assert mutation["properties"]["note"]["type"] == ["string", "null"]


def test_job_extraction_requires_evidence_for_model_conclusions() -> None:
    schema = load_json(DATA_CONTRACTS / "job-extraction.schema.json")
    result = load_json(ROOT / "backend/tests/fixtures/job_extraction_result.json")
    validator = Draft202012Validator(schema)

    result["skills"][0]["evidence_segment_ids"] = []

    assert list(validator.iter_errors(result))


def test_create_skill_does_not_accept_job_relation_evidence() -> None:
    schemas = load_openapi_schemas()
    request = schemas["CreateSkillRequest"]
    skill_schema = load_json(DATA_CONTRACTS / "skill.schema.json")

    assert request["required"] == ["skill_name", "category"]
    assert "evidence_ids" not in request["properties"]
    assert request["properties"]["aliases"]["uniqueItems"] is True
    assert schemas["Skill"]["properties"]["merged_into_skill_id"]["type"] == [
        "string",
        "null",
    ]
    assert skill_schema["properties"]["merged_into_skill_id"]["type"] == [
        "string",
        "null",
    ]


def test_job_skill_inputs_own_their_evidence() -> None:
    schemas = load_openapi_schemas()
    job_skill = schemas["JobSkillInput"]
    job_skill_output = schemas["JobSkill"]

    assert job_skill["required"] == [
        "skill_id",
        "weight",
        "confidence",
    ]
    assert job_skill["properties"]["evidence_ids"]["uniqueItems"] is True
    assert job_skill["properties"]["evidence_ids"]["default"] == []
    assert job_skill["properties"]["evidence_texts"]["default"] == []
    assert job_skill_output["required"] == [
        "skill_id",
        "skill_name",
        "category",
        "category_name",
        "weight",
        "confidence",
        "evidence_ids",
    ]
    assert "minItems" not in job_skill_output["properties"]["evidence_ids"]
    assert job_skill_output["properties"]["evidence_ids"]["uniqueItems"] is True
    assert job_skill_output["properties"]["ecosystem_evidence_ids"]["uniqueItems"] is True
    assert job_skill_output["properties"]["ecosystem_skill_candidate_ids"]["uniqueItems"] is True

    request = schemas["CreateJobRequest"]
    assert "evidence_ids" not in request["properties"]
    assert "required_skill_ids" not in request["properties"]
    assert "preferred_skill_ids" not in request["properties"]
    assert request["properties"]["required_skills"]["items"]["$ref"].endswith(
        "/JobSkillInput"
    )
    assert request["properties"]["preferred_skills"]["items"]["$ref"].endswith(
        "/JobSkillInput"
    )


def test_skill_merge_contract_is_deterministic() -> None:
    schemas = load_openapi_schemas()
    request = schemas["MergeSkillsRequest"]
    merged_skill_ids = request["properties"]["merged_skill_ids"]

    assert merged_skill_ids["minItems"] == 1
    assert merged_skill_ids["uniqueItems"] is True
    assert request["properties"]["reason"]["minLength"] == 1

    response = schemas["MergeSkillsResponse"]["allOf"][1]["properties"]["data"]
    assert response["properties"]["status"]["const"] == "succeeded"
    assert response["required"] == [
        "target_skill_id",
        "merged_skill_ids",
        "status",
        "migrated_alias_count",
        "migrated_relation_count",
        "migrated_evidence_count",
        "collapsed_relation_count",
    ]


def test_skill_and_job_reference_errors_are_explicit() -> None:
    paths = load_openapi_document()["paths"]
    skill_parameters = paths["/skills"]["get"]["parameters"]
    status_parameter = next(
        parameter for parameter in skill_parameters if parameter.get("name") == "status"
    )

    assert status_parameter["schema"]["$ref"].endswith("/ReviewStatus")
    assert set(paths["/jobs"]["post"]["responses"]) == {
        "201",
        "400",
        "404",
        "409",
    }
    assert set(paths["/jobs/{job_id}"]["patch"]["responses"]) == {
        "200",
        "400",
        "404",
        "409",
    }
    patch = paths["/jobs/{job_id}"]["patch"]
    assert patch["requestBody"]["content"]["application/json"]["schema"][
        "$ref"
    ].endswith("/UpdateJobRequest")
    assert patch["responses"]["200"]["content"]["application/json"]["schema"][
        "$ref"
    ].endswith("/JobNoteMutationResponse")


def test_dashboard_read_contract_paths_filters_and_errors_are_explicit() -> None:
    document = load_openapi_document()
    paths = document["paths"]
    components = document["components"]

    expected_operations = {
        "/discovery-runs": (
            "listSourceDiscoveryRuns",
            "DiscoveryRunRecordListResponse",
            "data.read",
        ),
        "/dashboard/dynamics": (
            "getDashboardDynamics",
            "DashboardDynamicsResponse",
            "data.read",
        ),
        "/dashboard/quality-summary": (
            "getDashboardQualitySummary",
            "DashboardQualitySummaryResponse",
            "catalog.read",
        ),
        "/dashboard/attention-items": (
            "listDashboardAttentionItems",
            "DashboardAttentionItemListResponse",
            "data.read",
        ),
    }
    for path, (operation_id, response_name, permission) in expected_operations.items():
        operation = paths[path]["get"]
        assert operation["operationId"] == operation_id
        assert permission in operation["description"]
        assert operation["responses"]["200"]["content"]["application/json"][
            "schema"
        ] == {"$ref": f"#/components/schemas/{response_name}"}
        assert operation["responses"]["400"] == {
            "$ref": "#/components/responses/QueryValidationError"
        }
        assert operation["responses"]["401"] == {
            "$ref": "#/components/responses/Unauthorized"
        }
        assert operation["responses"]["403"] == {
            "$ref": "#/components/responses/Forbidden"
        }

    assert "catalog.read" in paths["/dashboard/attention-items"]["get"]["description"]
    source_scoped_paths = (
        "/discovery-runs",
        "/discovery-records",
        "/dashboard/dynamics",
        "/dashboard/attention-items",
    )
    for path in source_scoped_paths:
        assert paths[path]["get"]["responses"]["404"] == {
            "$ref": "#/components/responses/DataSourceNotFound"
        }
    data_source_error = components["schemas"]["DataSourceNotFoundErrorResponse"]
    assert (
        data_source_error["allOf"][1]["properties"]["error"]["allOf"][1]["properties"][
            "code"
        ]["const"]
        == "DATA_SOURCE_NOT_FOUND"
    )
    query_validation_error = components["schemas"]["QueryValidationErrorResponse"]
    assert (
        query_validation_error["allOf"][1]["properties"]["error"]["allOf"][1][
            "properties"
        ]["code"]["const"]
        == "VALIDATION_ERROR"
    )

    def parameters(path: str) -> dict[str, dict[str, Any]]:
        result: dict[str, dict[str, Any]] = {}
        for parameter in paths[path]["get"]["parameters"]:
            if "$ref" in parameter:
                parameter = components["parameters"][
                    parameter["$ref"].rsplit("/", maxsplit=1)[-1]
                ]
            result[parameter["name"]] = parameter
        return result

    run_parameters = parameters("/discovery-runs")
    assert set(run_parameters) == {
        "page",
        "page_size",
        "source_id",
        "status",
        "keyword",
        "run_type",
        "trigger_type",
        "created_from",
        "created_to",
    }
    assert run_parameters["page_size"]["schema"]["maximum"] == 100
    assert (
        "[created_from, created_to)" in paths["/discovery-runs"]["get"]["description"]
    )
    assert (
        "created_at DESC、run_id DESC" in paths["/discovery-runs"]["get"]["description"]
    )

    discovery_parameters = parameters("/discovery-records")
    assert {
        "discovery_run_id",
        "first_discovered_from",
        "first_discovered_to",
    } <= set(discovery_parameters)
    assert (
        "first_discovered_at DESC、candidate_id DESC"
        in paths["/discovery-records"]["get"]["description"]
    )

    dynamics_parameters = parameters("/dashboard/dynamics")
    assert set(dynamics_parameters) == {
        "from",
        "to",
        "bucket",
        "timezone",
        "source_id",
        "include_maintenance",
    }
    assert dynamics_parameters["from"]["required"] is True
    assert dynamics_parameters["to"]["required"] is True
    assert dynamics_parameters["bucket"].get("required") is not True
    assert dynamics_parameters["bucket"]["schema"]["default"] == "day"
    assert dynamics_parameters["timezone"]["schema"]["default"] == "UTC"
    assert "start/end 均转换为 UTC" in dynamics_parameters["timezone"]["description"]
    assert dynamics_parameters["include_maintenance"]["schema"]["default"] is False
    assert "366" in paths["/dashboard/dynamics"]["get"]["description"]
    assert "[from, to)" in paths["/dashboard/dynamics"]["get"]["description"]

    quality_parameters = parameters("/dashboard/quality-summary")
    assert set(quality_parameters) == {
        "field",
        "level",
        "job_status",
        "rubric_version",
    }
    attention_parameters = parameters("/dashboard/attention-items")
    assert set(attention_parameters) == {
        "kind",
        "min_severity",
        "source_id",
        "field",
        "level",
        "page",
        "page_size",
    }
    assert attention_parameters["min_severity"]["schema"]["default"] == "info"
    assert (
        "severity DESC、observed_at DESC、item_id ASC"
        in paths["/dashboard/attention-items"]["get"]["description"]
    )


def test_dashboard_component_shapes_are_strict_and_zero_fill_enums() -> None:
    schemas = load_openapi_schemas()

    strict_components = (
        "DiscoveryRunRecordRead",
        "DiscoveryRunRecordPage",
        "CrawlRunStatusCounts",
        "CandidateStatusCounts",
        "QualitySeverityCounts",
        "DashboardRateMetric",
        "DashboardMeanMetric",
        "DashboardDynamicsScope",
        "DashboardSourceSnapshot",
        "DashboardRunMetrics",
        "DashboardRecordMetrics",
        "DashboardBacklogSnapshot",
        "DashboardDynamicsBucketItem",
        "DashboardDynamicsData",
        "DashboardQualityPopulation",
        "DashboardQualityDimension",
        "DashboardQualitySummaryData",
        "DashboardAttentionKindCounts",
        "DashboardAttentionSummary",
        "DashboardAttentionItem",
        "DashboardAttentionPage",
    )
    for component_name in strict_components:
        assert schemas[component_name]["additionalProperties"] is False

    discovery_run = schemas["DiscoveryRunRecordRead"]
    assert {
        "source_name",
        "run_type",
        "trigger_type",
        "status",
        "new_jobs",
        "imported_jobs",
        "token_usage_available",
        "new_job_previews",
    } <= set(discovery_run["required"])
    assert {"run_id", "source_id", "candidate_id"}.isdisjoint(
        discovery_run["properties"]
    )
    discovery_record = schemas["DiscoveryRecord"]
    assert {"source_id", "discovery_run_id", "import_task_id"} <= set(
        discovery_record["required"]
    )
    assert discovery_record["properties"]["import_task_id"]["type"] == [
        "string",
        "null",
    ]

    assert set(schemas["CrawlRunStatusCounts"]["required"]) == set(
        schemas["CrawlRunStatus"]["enum"]
    )
    assert set(schemas["CandidateStatusCounts"]["required"]) == set(
        schemas["CandidateStatus"]["enum"]
    )
    assert set(schemas["QualitySeverityCounts"]["required"]) == set(
        schemas["QualityFindingSeverity"]["enum"]
    )
    assert set(schemas["DashboardAttentionKindCounts"]["required"]) == set(
        schemas["DashboardAttentionKind"]["enum"]
    )
    assert set(schemas["DashboardAttentionKind"]["enum"]) == {
        "source_health",
        "discovery_run_failure",
        "import_review",
        "candidate_failure",
        "extraction_failure",
        "quality_evaluation",
        "quality_finding",
    }
    assert set(schemas["DashboardAttentionResourceType"]["enum"]) == {
        "data_source",
        "discovery_run",
        "import_task",
        "job_candidate",
        "extraction_run",
        "job",
        "job_quality_evaluation",
    }
    assert schemas["DashboardDynamicsData"]["properties"]["buckets"]["maxItems"] == 366
    population_definition = schemas["DashboardQualitySummaryData"]["properties"][
        "population_definition"
    ]
    assert population_definition["const"] == ("current_published_panorama_job_versions")
    assert "score_as_of DESC" in population_definition["description"]
    assert schemas["DashboardDynamicsBucketItem"]["required"] == [
        "start",
        "end",
        "complete",
        "run_count",
        "succeeded",
        "failed",
        "items_discovered",
        "new_candidates",
        "new_jobs_created",
        "failed_items",
        "first_discovered_count",
    ]
    complete_description = schemas["DashboardDynamicsBucketItem"]["properties"][
        "complete"
    ]["description"]
    assert "boundary_end" in complete_description
    assert "裁剪后的返回 end" in complete_description
    assert (
        "UTC"
        in schemas["DashboardDynamicsBucketItem"]["properties"]["start"]["description"]
    )
    collection_ready_description = schemas["DashboardSourceSnapshot"]["properties"][
        "collection_ready_definition_version"
    ]["description"]
    assert "crawl_enabled=true" in collection_ready_description
    assert "active_profile_id" in collection_ready_description
    assert "enabled 且 active endpoint" in collection_ready_description
    assert (
        schemas["DashboardAttentionItem"]["properties"]["dimension"]["maxLength"] == 100
    )


def test_dashboard_read_contract_matches_runtime_router_and_schema() -> None:
    from artifex.main import create_app

    static = load_openapi_document()
    runtime = create_app().openapi()

    operations = {
        "/discovery-runs": "DiscoveryRunRecordListResponse",
        "/discovery-records": "DiscoveryRecordListResponse",
        "/dashboard/dynamics": "DashboardDynamicsResponse",
        "/dashboard/quality-summary": "DashboardQualitySummaryResponse",
        "/dashboard/attention-items": "DashboardAttentionItemListResponse",
    }

    def dereference_parameter(
        document: dict[str, Any], parameter: dict[str, Any]
    ) -> dict[str, Any]:
        reference = parameter.get("$ref")
        if reference is None:
            return parameter
        return document["components"]["parameters"][reference.rsplit("/", 1)[-1]]

    def operation_parameters(
        document: dict[str, Any], operation: dict[str, Any]
    ) -> dict[str, dict[str, Any]]:
        return {
            parameter["name"]: parameter
            for unresolved in operation["parameters"]
            for parameter in [dereference_parameter(document, unresolved)]
        }

    def response_schema_reference(
        document: dict[str, Any], response: dict[str, Any]
    ) -> str:
        reference = response.get("$ref")
        if reference is not None:
            response = document["components"]["responses"][reference.rsplit("/", 1)[-1]]
        return response["content"]["application/json"]["schema"]["$ref"]

    def enum_values(
        document: dict[str, Any],
        schema: dict[str, Any],
        seen: frozenset[str] = frozenset(),
    ) -> set[str]:
        reference = schema.get("$ref")
        if reference is not None:
            schema_name = reference.rsplit("/", 1)[-1]
            if schema_name in seen:
                return set()
            return enum_values(
                document,
                document["components"]["schemas"][schema_name],
                seen | {schema_name},
            )
        values = set(schema.get("enum") or [])
        for keyword in ("allOf", "anyOf", "oneOf"):
            for part in schema.get(keyword) or []:
                values.update(enum_values(document, part, seen))
        return values

    def parameter_constraints(
        document: dict[str, Any],
        schema: dict[str, Any],
        seen: frozenset[str] = frozenset(),
    ) -> dict[str, set[str]]:
        keywords = (
            "minimum",
            "maximum",
            "minLength",
            "maxLength",
            "pattern",
            "format",
        )
        reference = schema.get("$ref")
        if reference is not None:
            schema_name = reference.rsplit("/", 1)[-1]
            if schema_name in seen:
                return {keyword: set() for keyword in keywords}
            return parameter_constraints(
                document,
                document["components"]["schemas"][schema_name],
                seen | {schema_name},
            )
        result = {
            keyword: ({str(schema[keyword])} if keyword in schema else set())
            for keyword in keywords
        }
        for combinator in ("allOf", "anyOf", "oneOf"):
            for part in schema.get(combinator) or []:
                nested = parameter_constraints(document, part, seen)
                for keyword in keywords:
                    result[keyword].update(nested[keyword])
        return result

    for path, response_schema in operations.items():
        static_operation = static["paths"][path]["get"]
        runtime_operation = runtime["paths"][f"/api/v1{path}"]["get"]
        expected_response = {"$ref": f"#/components/schemas/{response_schema}"}

        assert static_operation["operationId"] == runtime_operation["operationId"]
        assert set(static_operation["responses"]) == set(runtime_operation["responses"])
        assert (
            static_operation["responses"]["200"]["content"]["application/json"][
                "schema"
            ]
            == expected_response
        )
        assert (
            runtime_operation["responses"]["200"]["content"]["application/json"][
                "schema"
            ]
            == expected_response
        )
        for response_status in static_operation["responses"]:
            assert response_schema_reference(
                static,
                static_operation["responses"][response_status],
            ) == response_schema_reference(
                runtime,
                runtime_operation["responses"][response_status],
            )

        static_parameters = operation_parameters(static, static_operation)
        runtime_parameters = operation_parameters(runtime, runtime_operation)
        assert set(static_parameters) == set(runtime_parameters)
        for name in static_parameters:
            static_parameter = static_parameters[name]
            runtime_parameter = runtime_parameters[name]
            assert bool(static_parameter.get("required")) is bool(
                runtime_parameter.get("required")
            )
            assert static_parameter["schema"].get("default") == runtime_parameter[
                "schema"
            ].get("default")
            assert enum_values(static, static_parameter["schema"]) == enum_values(
                runtime, runtime_parameter["schema"]
            )
            assert parameter_constraints(
                static, static_parameter["schema"]
            ) == parameter_constraints(runtime, runtime_parameter["schema"])
            if name in {
                "created_from",
                "created_to",
                "first_discovered_from",
                "first_discovered_to",
            }:
                assert (
                    static_parameter["description"] == runtime_parameter["description"]
                )

    component_pairs = {
        "DiscoveryRunRecordRead": "DiscoveryRunRecordRead",
        "DiscoveryRunRecordPage": "DiscoveryRunRecordPage",
        "DiscoveryRunRecordListResponse": "DiscoveryRunRecordListResponse",
        "DiscoveryRecord": "DiscoveryRecordRead",
        "DiscoveryRecordPage": "DiscoveryRecordPage",
        "DiscoveryRecordListResponse": "DiscoveryRecordListResponse",
        "DashboardRateMetric": "DashboardRateMetric",
        "DashboardMeanMetric": "DashboardMeanMetric",
        "CrawlRunStatusCounts": "CrawlRunStatusCounts",
        "CandidateStatusCounts": "CandidateStatusCounts",
        "QualitySeverityCounts": "QualitySeverityCounts",
        "DashboardDynamicsScope": "DashboardDynamicsScope",
        "DashboardSourceSnapshot": "DashboardSourceSnapshot",
        "DashboardRunMetrics": "DashboardRunMetrics",
        "DashboardRecordMetrics": "DashboardRecordMetrics",
        "DashboardBacklogSnapshot": "DashboardBacklogSnapshot",
        "DashboardDynamicsBucketItem": "DashboardDynamicsBucketItem",
        "DashboardDynamicsData": "DashboardDynamicsData",
        "DashboardDynamicsResponse": "DashboardDynamicsResponse",
        "DashboardQualityPopulation": "DashboardQualityPopulation",
        "DashboardQualityDimension": "DashboardQualityDimension",
        "DashboardQualitySummaryData": "DashboardQualitySummaryData",
        "DashboardQualitySummaryResponse": "DashboardQualitySummaryResponse",
        "DashboardAttentionKindCounts": "DashboardAttentionKindCounts",
        "DashboardAttentionSummary": "DashboardAttentionSummary",
        "DashboardAttentionItem": "DashboardAttentionItem",
        "DashboardAttentionPage": "DashboardAttentionPage",
        "DashboardAttentionItemListResponse": "DashboardAttentionItemListResponse",
    }
    for static_name, runtime_name in component_pairs.items():
        assert openapi_component_shape(static, static_name) == openapi_component_shape(
            runtime, runtime_name
        )

    public_enums = (
        "CrawlTriggerType",
        "DashboardTimeBucket",
        "QualityFindingSeverity",
        "DashboardAttentionKind",
        "DashboardAttentionResourceType",
        "JobQualityDimensionKey",
    )
    for schema_name in public_enums:
        assert (
            static["components"]["schemas"][schema_name]["enum"]
            == runtime["components"]["schemas"][schema_name]["enum"]
        )

    assert (
        runtime["components"]["schemas"]["QueryValidationApiError"]["properties"][
            "code"
        ]["const"]
        == "VALIDATION_ERROR"
    )
    assert (
        runtime["components"]["schemas"]["DataSourceNotFoundApiError"]["properties"][
            "code"
        ]["const"]
        == "DATA_SOURCE_NOT_FOUND"
    )


def test_dashboard_examples_preserve_denominators_and_complete_counts() -> None:
    from artifex.dashboard.schema import (
        ATTENTION_POLICY_VERSION,
        DYNAMICS_DEFINITION_VERSION,
    )

    dynamics = load_json(API_EXAMPLES / "dashboard-dynamics.json")["data"]
    assert dynamics["source_snapshot"]["collection_ready_definition_version"] == (
        DYNAMICS_DEFINITION_VERSION
    )
    run_statuses = dynamics["runs"]["by_status"]
    assert dynamics["runs"]["total"] == sum(run_statuses.values())
    assert dynamics["runs"]["success_rate"] == {
        "value": pytest.approx(
            run_statuses["succeeded"]
            / (run_statuses["succeeded"] + run_statuses["failed"])
        ),
        "numerator": run_statuses["succeeded"],
        "denominator": run_statuses["succeeded"] + run_statuses["failed"],
    }
    records = dynamics["records"]
    assert records["first_discovered_count"] == sum(records["status_counts"].values())
    assert records["link_rate"]["numerator"] == records["linked_job_count"]
    assert records["link_rate"]["denominator"] == records["first_discovered_count"]
    assert records["link_rate"]["value"] == pytest.approx(
        records["linked_job_count"] / records["first_discovered_count"]
    )
    assert dynamics["backlog"]["total"] == sum(
        dynamics["backlog"]["status_counts"].values()
    )

    buckets = dynamics["buckets"]

    def parse_timestamp(value: str) -> datetime:
        return datetime.fromisoformat(value.replace("Z", "+00:00"))

    assert parse_timestamp(buckets[0]["start"]) == parse_timestamp(
        dynamics["scope"]["from"]
    )
    assert parse_timestamp(buckets[-1]["end"]) == parse_timestamp(
        dynamics["scope"]["to"]
    )
    assert all(
        bucket[boundary].endswith(("Z", "+00:00"))
        for bucket in buckets
        for boundary in ("start", "end")
    )
    assert all(
        left["end"] == right["start"] for left, right in zip(buckets, buckets[1:])
    )
    bucket_to_total = {
        "run_count": "total",
        "items_discovered": "items_discovered",
        "new_candidates": "new_candidates",
        "new_jobs_created": "new_jobs_created",
        "failed_items": "failed_items",
    }
    for bucket_key, total_key in bucket_to_total.items():
        assert (
            sum(bucket[bucket_key] for bucket in buckets) == dynamics["runs"][total_key]
        )
    assert sum(bucket["succeeded"] for bucket in buckets) == run_statuses["succeeded"]
    assert sum(bucket["failed"] for bucket in buckets) == run_statuses["failed"]
    assert (
        sum(bucket["first_discovered_count"] for bucket in buckets)
        == records["first_discovered_count"]
    )

    quality = load_json(API_EXAMPLES / "dashboard-quality-summary.json")["data"]
    population = quality["population"]
    assert population["current_job_versions"] == sum(
        population[key]
        for key in (
            "missing_evaluation",
            "scored",
            "partial",
            "not_assessed",
            "expired",
        )
    )
    coverage = quality["evaluation_coverage"]
    assert coverage["numerator"] == (
        population["current_job_versions"] - population["missing_evaluation"]
    )
    assert coverage["denominator"] == population["current_job_versions"]
    assert coverage["value"] == pytest.approx(
        coverage["numerator"] / coverage["denominator"]
    )
    overall = quality["overall_score"]
    assert overall["denominator"] == population["scored"]
    assert overall["mean"] == pytest.approx(overall["sum"] / overall["denominator"])
    assert {dimension["key"] for dimension in quality["dimensions"]} == {
        "data_record",
        "content_quality",
        "extraction_evidence",
        "temporal",
        "content_independence",
    }
    for dimension in quality["dimensions"]:
        assert dimension["population_denominator"] == population["current_job_versions"]
        assert dimension["finding_count"] == sum(dimension["by_severity"].values())
        assert dimension["mean"] == pytest.approx(
            dimension["sum"] / dimension["denominator"]
        )

    attention = load_json(API_EXAMPLES / "dashboard-attention-items.json")["data"]
    assert attention["summary"]["total"] == attention["total"]
    assert attention["summary"]["total"] == sum(
        attention["summary"]["by_kind"].values()
    )
    assert attention["summary"]["total"] == sum(
        attention["summary"]["by_severity"].values()
    )
    severity_rank = {"info": 0, "minor": 1, "major": 2, "critical": 3}
    items = attention["items"]
    assert all(item["policy_version"] == ATTENTION_POLICY_VERSION for item in items)
    expected = sorted(
        items,
        key=lambda item: (
            -severity_rank[item["severity"]],
            -(int(item["observed_at"][11:13]) if item["observed_at"] else -1),
            item["item_id"],
        ),
    )
    assert items == expected

    not_found = load_json(API_EXAMPLES / "error-data-source-not-found.json")
    assert not_found["success"] is False
    assert not_found["data"] is None
    assert not_found["error"]["code"] == "DATA_SOURCE_NOT_FOUND"


def test_dashboard_examples_match_runtime_response_models() -> None:
    from artifex.api.schemas.dashboard import (
        DashboardAttentionItemListResponse,
        DashboardCleaningValidationResponse,
        DashboardDynamicsResponse,
        DashboardEvaluationSummaryResponse,
        DashboardPostingTrendResponse,
        DashboardQualitySummaryResponse,
        DashboardRoleGrowthBySourceResponse,
        DashboardRoleGrowthResponse,
    )
    from artifex.api.schemas.source_discovery import (
        DiscoveryRecordListResponse,
        DiscoveryRunRecordListResponse,
    )

    # 四个 dashboard 示例过去完全没有测试覆盖：dashboard-role-growth.json、
    # evaluation-summary、cleaning-validation、graph。前端的
    # DashboardRoleGrowthItem 类型曾经按猜测的键名声明了半年，正是因为没有任何
    # 用例把示例和运行时模型对起来。补齐后再漂移就会在 CI 里炸。
    cases = (
        (DiscoveryRunRecordListResponse, "discovery-run-list.json"),
        (DiscoveryRecordListResponse, "discovery-record-list.json"),
        (DashboardDynamicsResponse, "dashboard-dynamics.json"),
        (DashboardQualitySummaryResponse, "dashboard-quality-summary.json"),
        (DashboardAttentionItemListResponse, "dashboard-attention-items.json"),
        (DashboardRoleGrowthResponse, "dashboard-role-growth.json"),
        (
            DashboardRoleGrowthBySourceResponse,
            "dashboard-role-growth-by-source.json",
        ),
        (DashboardPostingTrendResponse, "dashboard-posting-trend.json"),
        (
            DashboardEvaluationSummaryResponse,
            "dashboard-evaluation-summary.json",
        ),
        (
            DashboardCleaningValidationResponse,
            "dashboard-cleaning-validation.json",
        ),
    )
    for response_model, example_name in cases:
        response_model.model_validate(load_json(API_EXAMPLES / example_name))


OPENAPI_EXAMPLE_CASES = [
    ("CreateAgentSessionRequest", "agent-session-create-request.json"),
    ("AgentSessionResponse", "agent-session-created.json"),
    ("CreateAgentRunRequest", "agent-run-create-request.json"),
    ("AgentRunResponse", "agent-run-accepted.json"),
    ("SubmitAgentMessageRequest", "agent-message-submit-request.json"),
    ("AgentRunResponse", "agent-message-accepted.json"),
    ("HumanActionDecisionRequest", "agent-action-decision-request.json"),
    ("AgentActionResponse", "agent-action-waiting.json"),
    ("AgentActionResponse", "agent-action-approved.json"),
    ("AgentSessionPageResponse", "agent-session-page.json"),
    ("AgentRunArtifactListResponse", "agent-run-artifacts.json"),
    ("AgentMessagePageResponse", "agent-session-messages.json"),
    ("AgentRunEventPageResponse", "agent-run-events.json"),
    ("AgentWorkspaceEventPageResponse", "agent-workspace-events.json"),
    ("AgentConnectionReadyFrame", "agent-stream-ready.json"),
    ("AgentEventFrame", "agent-stream-event.json"),
    ("AgentResyncRequiredFrame", "agent-stream-resync-required.json"),
    ("CreateJobRequest", "job-create-request.json"),
    ("UpdateJobRequest", "job-note-update-request.json"),
    ("JobMutationResponse", "job-create-response.json"),
    ("JobNoteMutationResponse", "job-note-update-response.json"),
    ("JobDetailResponse", "job-detail.json"),
    ("ExtractionCurrentResponse", "extraction-current.json"),
    ("ExtractionMutationRequest", "extraction-update-request.json"),
    ("EmergingRoleDetailResponse", "emerging-role-candidate-detail.json"),
    ("SkillListResponse", "skill-list.json"),
    ("CreateSkillRequest", "skill-create-request.json"),
    ("SkillMutationResponse", "skill-create-response.json"),
    ("MergeSkillsRequest", "skill-merge-request.json"),
    ("MergeSkillsResponse", "skill-merge-response.json"),
    ("AuditLogListResponse", "audit-logs.json"),
    ("DiscoveryRunRecordListResponse", "discovery-run-list.json"),
    ("DiscoveryRecordListResponse", "discovery-record-list.json"),
    ("DashboardDynamicsResponse", "dashboard-dynamics.json"),
    ("DashboardQualitySummaryResponse", "dashboard-quality-summary.json"),
    ("DashboardAttentionItemListResponse", "dashboard-attention-items.json"),
    ("DashboardRoleGrowthResponse", "dashboard-role-growth.json"),
    (
        "DashboardRoleGrowthBySourceResponse",
        "dashboard-role-growth-by-source.json",
    ),
    ("DashboardPostingTrendResponse", "dashboard-posting-trend.json"),
    ("DashboardEvaluationSummaryResponse", "dashboard-evaluation-summary.json"),
    (
        "DashboardCleaningValidationResponse",
        "dashboard-cleaning-validation.json",
    ),
    ("DashboardGraphResponse", "dashboard-graph.json"),
    ("QueryValidationErrorResponse", "error-validation.json"),
    ("DataSourceNotFoundErrorResponse", "error-data-source-not-found.json"),
    ("ImportTaskItemListResponse", "import-task-items.json"),
    ("DiscoveryRunRecordListResponse", "discovery-run-record-page.json"),
    ("ResumeListResponse", "resume-list.json"),
    ("MatchListResponse", "match-list.json"),
    ("MatchResponse", "match-detail.json"),
    ("JobGraphResponse", "job-graph.json"),
    ("FieldGraphResponse", "field-graph.json"),
    ("SnapshotCreateRequest", "graph-snapshot-create-request.json"),
    ("SnapshotBuildResponse", "graph-snapshot-created.json"),
    ("SnapshotExportResponse", "graph-snapshot-export.json"),
    ("RecommendationResponse", "recommendation.json"),
    ("LearningPathResponse", "learning-path.json"),
]


@pytest.mark.parametrize(("schema_name", "example_name"), OPENAPI_EXAMPLE_CASES)
def test_new_examples_match_openapi_schema(
    schema_name: str,
    example_name: str,
) -> None:
    schema = deepcopy(load_openapi_document())
    schema["$ref"] = f"#/components/schemas/{schema_name}"
    validator = Draft202012Validator(schema, format_checker=FormatChecker())

    errors = list(validator.iter_errors(load_json(API_EXAMPLES / example_name)))

    assert not errors, "\n".join(error.message for error in errors)


def test_matching_examples_match_runtime_response_models() -> None:
    from artifex.api.schemas.matching import (
        LearningPathResponse,
        MatchListResponse,
        MatchResponse,
        RecommendationResponse,
    )

    cases = (
        (MatchListResponse, "match-list.json"),
        (MatchResponse, "match-detail.json"),
        (RecommendationResponse, "recommendation.json"),
        (LearningPathResponse, "learning-path.json"),
    )
    for response_model, example_name in cases:
        response_model.model_validate(load_json(API_EXAMPLES / example_name))


def test_job_detail_example_matches_runtime_response_model() -> None:
    from artifex.api.schemas.job import JobDetailResponse

    JobDetailResponse.model_validate(load_json(API_EXAMPLES / "job-detail.json"))


def test_emerging_role_candidate_example_matches_runtime_response_model() -> None:
    from artifex.api.schemas.emerging_job import EmergingRoleDetailResponse

    response = EmergingRoleDetailResponse.model_validate(
        load_json(API_EXAMPLES / "emerging-role-candidate-detail.json")
    )
    # 岗位五要素齐全：名称、摘要、核心职责、技能画像、典型行业应用场景。
    assert response.data.core_responsibilities
    assert response.data.application_scenarios
    assert response.data.skills


def test_emerging_candidate_contract_has_exactly_one_live_schema_family() -> None:
    """候选契约只能有一份：此前 EmergingJobCandidate* 是一组无任何路径引用的
    孤儿 schema，唯一的用途是让一个示例文件"验绿"，把它们删掉后，真正被
    /emerging-jobs/candidates 引用的 EmergingRoleCandidateDetail 必须与运行时
    响应模型同形，且携带赛题要求的核心职责 / 应用场景。"""

    from artifex.main import create_app

    static = load_openapi_document()
    schemas = static["components"]["schemas"]
    orphans = sorted(name for name in schemas if name.startswith("EmergingJobCandidate"))
    assert orphans == []

    runtime = create_app().openapi()
    static_shape = openapi_component_shape(static, "EmergingRoleCandidateDetail")
    assert static_shape == openapi_component_shape(runtime, "EmergingRoleCandidateDetail")
    properties, required = static_shape
    assert {"core_responsibilities", "application_scenarios"} <= properties
    assert {"core_responsibilities", "application_scenarios"} <= required
    detail_ref = static["paths"]["/emerging-jobs/candidates/{candidate_id}"]["get"][
        "responses"
    ]["200"]["content"]["application/json"]["schema"]["$ref"]
    assert detail_ref == "#/components/schemas/EmergingRoleDetailResponse"

    # 候选详情只剩这一份 schema，且它确实被路径引用到（孤儿 schema 会让示例
    # 校验"验绿"却与真实响应无关，正是这次审计发现的问题）。
    reachable = _schemas_reachable_from_paths(static)
    candidate_details = sorted(
        name
        for name in schemas
        if name.startswith("Emerging") and name.endswith("CandidateDetail")
    )
    assert candidate_details == ["EmergingRoleCandidateDetail"]
    unreachable = sorted(
        name for name in schemas if name.startswith("Emerging") and name not in reachable
    )
    assert unreachable == []


def _schemas_reachable_from_paths(document: dict[str, Any]) -> set[str]:
    """从 paths 出发传递闭包地收集所有被引用到的 components.schemas 名字。"""

    schemas = document["components"]["schemas"]

    def references(node: Any) -> list[str]:
        found: list[str] = []
        if isinstance(node, dict):
            reference = node.get("$ref")
            if isinstance(reference, str) and "/components/schemas/" in reference:
                found.append(reference.rsplit("/", maxsplit=1)[-1])
            for value in node.values():
                found.extend(references(value))
        elif isinstance(node, list):
            for value in node:
                found.extend(references(value))
        return found

    reachable: set[str] = set()
    pending = list(references(document.get("paths") or {}))
    while pending:
        name = pending.pop()
        if name in reachable or name not in schemas:
            continue
        reachable.add(name)
        pending.extend(references(schemas[name]))
    return reachable


def test_discovery_run_record_example_matches_runtime_response_model() -> None:
    from artifex.api.schemas.source_discovery import DiscoveryRunRecordListResponse

    DiscoveryRunRecordListResponse.model_validate(
        load_json(API_EXAMPLES / "discovery-run-record-page.json")
    )


def test_required_field_examples_match_runtime_models() -> None:
    from artifex.api.schemas.agent import (
        AgentConnectionReadyFrame,
        AgentEventFrame,
        AgentResyncRequiredFrame,
        AgentSessionResponse,
    )
    from artifex.api.schemas.data_source import TaskResponse
    from artifex.api.schemas.extraction import (
        ExtractionCurrentResponse,
        ExtractionMutationRequest,
    )
    from artifex.api.schemas.resume import ResumeListResponse, ResumeParseResponse

    cases = (
        (AgentSessionResponse, "agent-session-created.json"),
        (AgentConnectionReadyFrame, "agent-stream-ready.json"),
        (AgentEventFrame, "agent-stream-event.json"),
        (AgentResyncRequiredFrame, "agent-stream-resync-required.json"),
        (ExtractionCurrentResponse, "extraction-current.json"),
        (ExtractionMutationRequest, "extraction-update-request.json"),
        (ResumeParseResponse, "resume-parse.json"),
        (ResumeListResponse, "resume-list.json"),
        (TaskResponse, "task-status.json"),
    )
    for model, example_name in cases:
        model.model_validate(load_json(API_EXAMPLES / example_name))


@pytest.mark.parametrize(
    "field_name",
    (
        "responsibilities",
        "application_scenarios",
        "skills",
        "overall_confidence",
        "warnings",
    ),
)
def test_extraction_mutation_rejects_missing_contract_fields(
    field_name: str,
) -> None:
    from pydantic import ValidationError

    from artifex.api.schemas.extraction import ExtractionMutationRequest

    payload = load_json(API_EXAMPLES / "extraction-update-request.json")
    payload["payload"].pop(field_name)

    with pytest.raises(ValidationError):
        ExtractionMutationRequest.model_validate(payload)


def test_extraction_contract_limits_match_relational_projection_columns() -> None:
    from artifex.main import create_app

    documents = (load_openapi_document(), create_app().openapi())
    for document in documents:
        schemas = document["components"]["schemas"]
        assert schemas["ExtractionPayload"]["properties"]["title"]["maxLength"] == 300
        assert schemas["ExtractionSkill"]["properties"]["name"]["maxLength"] == 200


def test_graph_examples_match_runtime_models() -> None:
    from artifex.api.schemas.graph import (
        FieldGraphResponse,
        JobGraphResponse,
        SnapshotBuildResponse,
        SnapshotCreateRequest,
        SnapshotExportResponse,
    )

    cases = (
        (JobGraphResponse, "job-graph.json"),
        (FieldGraphResponse, "field-graph.json"),
        (SnapshotCreateRequest, "graph-snapshot-create-request.json"),
        (SnapshotBuildResponse, "graph-snapshot-created.json"),
        (SnapshotExportResponse, "graph-snapshot-export.json"),
    )
    for response_model, example_name in cases:
        response_model.model_validate(load_json(API_EXAMPLES / example_name))
