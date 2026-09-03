from __future__ import annotations

from hashlib import sha256
import json
from pathlib import Path

from jsonschema import Draft202012Validator
import pytest

from artifex.evaluation.semantic_acceptance import (
    DEFAULT_THRESHOLDS,
    FrozenTaxonomy,
    collect_unmapped_diagnostics,
    evaluate_acceptance_package,
    score_jd_predictions,
    score_role_graph_cases,
)
from tools.prepare_xh202621_real_acceptance_data import (
    OBSOLETE_WORKBENCH_PATHS,
    _remove_obsolete_workbench_artifacts,
)


REPOSITORY_ROOT = Path(__file__).resolve().parents[3]
DATASET_DIR = REPOSITORY_ROOT / "data" / "gold" / "competition_acceptance_v1"


def _jsonl(path: Path) -> list[dict[str, object]]:
    return [
        json.loads(line)
        for line in path.read_text(encoding="utf-8").splitlines()
        if line.strip()
    ]


def test_frozen_taxonomy_accepts_frozen_alias_but_not_substring_guessing() -> None:
    taxonomy = FrozenTaxonomy.from_path(DATASET_DIR / "taxonomy.json")

    assert taxonomy.canonicalize("skill", "Ｋ８ｓ") == "skill_kubernetes"
    assert taxonomy.canonicalize("skill", "Postgres") == "skill_postgresql"
    assert taxonomy.canonicalize("role", "Java Backend Engineer") == (
        "role_java_backend"
    )
    assert taxonomy.canonicalize("skill", "K8s平台管理员") == ("unmapped:k8s平台管理员")


def test_semantic_equivalent_predictions_pass_all_three_frozen_gates() -> None:
    report = evaluate_acceptance_package(
        DATASET_DIR,
        DATASET_DIR / "examples" / "semantic_equivalent_predictions",
    )

    assert report["passed"] is True
    assert report["primary_metrics"] == {
        "jd_semantic_accuracy": 1.0,
        "resume_semantic_accuracy": 1.0,
        "matching_accuracy": 1.0,
    }
    assert report["jd"]["failure_count"] == 0
    assert report["resume"]["failure_count"] == 0
    assert report["matching"]["failure_count"] == 0
    assert report["unmapped_count"] == 0
    assert report["human_review_used"] is False


def test_unmapped_surface_is_automatically_counted_as_miss() -> None:
    taxonomy_path = DATASET_DIR / "taxonomy.json"
    taxonomy = FrozenTaxonomy.from_path(taxonomy_path)
    prediction = {"jd_external": {"required_skills": ["容器调度平台"]}}

    diagnostics = collect_unmapped_diagnostics(prediction, {}, {}, taxonomy)

    assert diagnostics == [
        {
            "case_id": "jd_external",
            "metric": "jd",
            "field": "required_skills",
            "kind": "skill",
            "surface_form": "容器调度平台",
            "normalized_form": "容器调度平台",
            "status": "automatic_unmapped_miss",
        }
    ]


def test_canonical_ids_are_scored_without_surface_text() -> None:
    record = _jsonl(DATASET_DIR / "expected" / "jd_expected.jsonl")[0]
    expected = record["expected"]
    evidence = expected["evidence"]
    prediction = {
        "normalized_title": {"concept_id": expected["normalized_title_id"]},
        "normalized_title_evidence_segment_ids": evidence["normalized_title"],
        "field": {"concept_id": expected["field"]},
        "field_evidence_segment_ids": evidence["field"],
        "level": {"concept_id": expected["level"]},
        "level_evidence_segment_ids": evidence["level"],
        "responsibilities": [
            {
                "concept_id": concept_id,
                "evidence_segment_ids": evidence[concept_id],
            }
            for concept_id in expected["responsibility_ids"]
        ],
        "required_skills": [
            {
                "concept_id": concept_id,
                "evidence_segment_ids": evidence[concept_id],
            }
            for concept_id in expected["required_skill_ids"]
        ],
        "preferred_skills": [
            {
                "concept_id": concept_id,
                "evidence_segment_ids": evidence[concept_id],
            }
            for concept_id in expected["preferred_skill_ids"]
        ],
        "application_scenarios": [
            {
                "concept_id": concept_id,
                "evidence_segment_ids": evidence[concept_id],
            }
            for concept_id in expected["application_scenario_ids"]
        ],
    }
    taxonomy = FrozenTaxonomy.from_path(DATASET_DIR / "taxonomy.json")

    report = score_jd_predictions(
        [record], {str(record["case_id"]): prediction}, taxonomy
    )

    assert report["semantic_accuracy"] == 1.0


def test_automatic_oracle_refuses_scores_when_reference_is_not_ready(
    tmp_path: Path,
) -> None:
    dataset_dir = tmp_path / "pending-workbench"
    dataset_dir.mkdir()
    (dataset_dir / "manifest.json").write_text(
        json.dumps(
            {
                "evaluation_mode": "automatic_oracle",
                "metric_readiness": {
                    "jd_semantic_accuracy": {"ready": False},
                    "resume_semantic_accuracy": {"ready": True},
                    "matching_accuracy": {"ready": False},
                },
            }
        ),
        encoding="utf-8",
    )

    with pytest.raises(
        ValueError,
        match="jd_semantic_accuracy, matching_accuracy",
    ):
        evaluate_acceptance_package(dataset_dir, tmp_path / "predictions")


def test_obsolete_human_review_artifacts_are_removed(tmp_path: Path) -> None:
    for relative_path in OBSOLETE_WORKBENCH_PATHS:
        path = tmp_path / relative_path
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text("obsolete\n", encoding="utf-8")
    retained = tmp_path / "expected" / "jd_expected.jsonl"
    retained.parent.mkdir(parents=True)
    retained.write_text("{}\n", encoding="utf-8")

    _remove_obsolete_workbench_artifacts(tmp_path)

    assert all(not (tmp_path / path).exists() for path in OBSOLETE_WORKBENCH_PATHS)
    assert not (tmp_path / "annotations").exists()
    assert not (tmp_path / "silver").exists()
    assert retained.exists()


def test_missing_and_hallucinated_jd_concepts_are_not_accepted() -> None:
    expected = _jsonl(DATASET_DIR / "expected" / "jd_expected.jsonl")[:1]
    taxonomy = FrozenTaxonomy.from_path(DATASET_DIR / "taxonomy.json")
    prediction = {
        "jd_001": {
            "normalized_title": "Java Backend Engineer",
            "field": "software_development",
            "level": "intern",
            "responsibilities": [],
            "skills": [
                {
                    "name": "PHP",
                    "requirement_type": "required",
                    "evidence_segment_ids": ["seg_cb469dc496153a20"],
                }
            ],
            "application_scenarios": [],
        }
    }

    report = score_jd_predictions(expected, prediction, taxonomy)

    assert report["semantic_accuracy"] < 0.50
    assert report["required_skill_micro_precision"] == 0.0
    assert report["required_skill_micro_recall"] == 0.0
    assert report["failure_count"] == 1


def test_acceptance_dataset_counts_hashes_balance_and_graph_schema() -> None:
    manifest = json.loads((DATASET_DIR / "manifest.json").read_text(encoding="utf-8"))
    jd_inputs = _jsonl(DATASET_DIR / "inputs" / "jd_cases.jsonl")
    resume_inputs = _jsonl(DATASET_DIR / "inputs" / "resume_cases.jsonl")
    matching_expected = _jsonl(DATASET_DIR / "expected" / "matching_expected.jsonl")

    assert manifest["counts"] == {
        "jd_cases": 120,
        "matching_cases": 100,
        "resume_cases": 100,
        "role_graph_cases": 2,
        "unique_jd_raw_texts": 120,
    }
    assert len(jd_inputs) == 120
    assert len({item["raw_text"] for item in jd_inputs}) == 120
    assert len(resume_inputs) == 100
    assert all(item["privacy"] == "synthetic_no_pii" for item in resume_inputs)
    distribution: dict[str, int] = {}
    for item in matching_expected:
        level = item["expected"]["match_level"]
        distribution[level] = distribution.get(level, 0) + 1
    assert distribution == {"excellent": 25, "good": 25, "fair": 25, "poor": 25}

    for file_record in manifest["files"]:
        path = DATASET_DIR / file_record["path"]
        assert sha256(path.read_bytes()).hexdigest() == file_record["sha256"]

    graph_schema = json.loads(
        (REPOSITORY_ROOT / "contracts" / "data" / "graph.schema.json").read_text(
            encoding="utf-8"
        )
    )
    validator = Draft202012Validator(graph_schema)
    role_cases = json.loads(
        (DATASET_DIR / "role_graph_cases.json").read_text(encoding="utf-8")
    )["cases"]
    assert {item["case_type"] for item in role_cases} == {
        "new_role_discovery",
        "existing_role_update",
    }
    for item in role_cases:
        graph = item["expected_output"]["graph"]
        validator.validate(graph)
        node_ids = {node["node_id"] for node in graph["nodes"]}
        assert len(node_ids) == len(graph["nodes"])
        assert all(
            edge["source"] in node_ids and edge["target"] in node_ids
            for edge in graph["edges"]
        )


def _ready_manifest(**extra: object) -> dict[str, object]:
    return {
        "metric_readiness": {name: {"ready": True} for name in DEFAULT_THRESHOLDS},
        **extra,
    }


def test_missing_metric_readiness_is_refused(tmp_path: Path) -> None:
    dataset_dir = tmp_path / "pkg"
    dataset_dir.mkdir()
    (dataset_dir / "manifest.json").write_text(json.dumps({"files": []}), encoding="utf-8")

    with pytest.raises(ValueError, match="metric_readiness"):
        evaluate_acceptance_package(dataset_dir, tmp_path / "predictions")


def test_manifest_hash_drift_is_refused(tmp_path: Path) -> None:
    dataset_dir = tmp_path / "pkg"
    dataset_dir.mkdir()
    (dataset_dir / "taxonomy.json").write_text("{}", encoding="utf-8")
    manifest = _ready_manifest(files=[{"path": "taxonomy.json", "sha256": "0" * 64}])
    (dataset_dir / "manifest.json").write_text(json.dumps(manifest), encoding="utf-8")

    with pytest.raises(ValueError, match="哈希不一致"):
        evaluate_acceptance_package(dataset_dir, tmp_path / "predictions")


def test_thresholds_cannot_be_lowered_through_the_manifest(tmp_path: Path) -> None:
    dataset_dir = tmp_path / "pkg"
    dataset_dir.mkdir()
    taxonomy = dataset_dir / "taxonomy.json"
    taxonomy.write_text("{}", encoding="utf-8")
    manifest = _ready_manifest(
        files=[{"path": "taxonomy.json", "sha256": sha256(taxonomy.read_bytes()).hexdigest()}],
        thresholds={"jd_semantic_accuracy": 0.5},
    )
    (dataset_dir / "manifest.json").write_text(json.dumps(manifest), encoding="utf-8")

    with pytest.raises(ValueError, match="下调"):
        evaluate_acceptance_package(dataset_dir, tmp_path / "predictions")


def test_role_graph_gate_reports_the_known_missing_edge_sources() -> None:
    report = score_role_graph_cases(DATASET_DIR)
    by_id = {case["case_id"]: case for case in report["cases"]}

    assert by_id["role_graph_new_001"]["passed"] is True
    assert by_id["role_graph_new_001"]["edges_without_sources"] == 0
    # 既有岗位示例的 8 条边一条来源编号都没有（审计 F010），门禁如实报出
    assert by_id["role_graph_existing_001"]["edges_without_sources"] == 8
    assert by_id["role_graph_existing_001"]["passed"] is False
    assert report["passed"] is False

    package = evaluate_acceptance_package(
        DATASET_DIR,
        DATASET_DIR / "examples" / "semantic_equivalent_predictions",
    )
    # 合成回归包显式声明 report_only：结果里能看到失败，但不改变三项指标的通过结论
    assert package["role_graph"]["gate"] == "report_only"
    assert "role_graph_cases" not in package["gates"]
    assert package["role_graph"]["passed"] is False


def test_role_graph_gate_requires_no_publish_when_the_evidence_gate_fails(
    tmp_path: Path,
) -> None:
    cases = json.loads((DATASET_DIR / "role_graph_cases.json").read_text(encoding="utf-8"))
    template = next(
        case for case in cases["cases"] if case["case_type"] == "new_role_discovery"
    )
    case = json.loads(json.dumps(template))
    case["case_id"] = "role_graph_existing_sre"
    case["case_type"] = "existing_role_update"
    case["expected_output"]["changes"] = {
        "automatic_gate_status": "insufficient_evidence",
        "source_ids": ["src_new_1"],
    }

    def score(payload: dict[str, object]) -> dict[str, object]:
        (tmp_path / "role_graph_cases.json").write_text(
            json.dumps({"schema_version": cases["schema_version"], "cases": [payload]}),
            encoding="utf-8",
        )
        return score_role_graph_cases(tmp_path)["cases"][0]

    blocked = score(case)
    assert blocked["passed"] is False
    assert any("no_publish" in failure for failure in blocked["failures"])

    case["expected_output"]["publication_decision"] = "no_publish"
    assert score(case)["passed"] is True

    # 门禁通过的场景反过来不能标 no_publish
    case["expected_output"]["changes"]["automatic_gate_status"] = "accepted"
    assert score(case)["passed"] is False
