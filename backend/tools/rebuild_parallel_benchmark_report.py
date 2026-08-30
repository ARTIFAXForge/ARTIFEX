"""Rebuild one strict benchmark report from an exact persisted batch."""

from __future__ import annotations

import argparse
import json
from pathlib import Path

import psycopg

from artifex.agent_benchmark.live import (
    LiveRunEvidence,
    dataset_sha256,
    evaluate_live_case,
)
from artifex.agent_benchmark.drivers import (
    DriverOptions,
    potential_driver_capabilities,
)
from artifex.core.settings import Settings
from artifex.storage.postgres import create_postgres_conninfo
from tools.run_agent_benchmark_v2 import (
    DEFAULT_CASES,
    DEFAULT_SCHEMA,
    build_report,
    default_match_context,
    fixture_capabilities,
    load_cases,
    network_driver_enabled,
    read_evidence,
    write_report,
)


def driver_options_from_manifest(config: dict) -> DriverOptions:
    raw = config.get("specialized_drivers")
    if not isinstance(raw, dict):
        return DriverOptions()
    values = {
        "enable_specialized_drivers": raw.get("enabled"),
        "exclusive_agent_worker": raw.get("exclusive_agent_worker"),
        "isolated_database": raw.get("isolated_database"),
    }
    if not all(isinstance(value, bool) for value in values.values()):
        raise ValueError("manifest specialized_drivers flags must be booleans")
    if values["enable_specialized_drivers"] and raw.get("lane_concurrency") != 1:
        raise ValueError("specialized Driver manifest must use lane_concurrency=1")
    return DriverOptions(**values)


def network_enabled_from_manifest(config: dict, settings: Settings) -> bool:
    raw = config.get("network_driver_enabled")
    if raw is None:
        return network_driver_enabled(settings)
    if not isinstance(raw, bool):
        raise ValueError("manifest network_driver_enabled must be a boolean")
    return raw


def restore_dynamic_capabilities(
    case,
    evidence: LiveRunEvidence,
    *,
    configured_capabilities: frozenset[str],
    network_enabled: bool,
) -> LiveRunEvidence:
    capabilities = set(configured_capabilities)
    if "network.public_search" in case.driver.required_capabilities:
        capabilities.discard("network.public_search")
        if network_enabled and any(
            item.tool == "web.search@1" for item in evidence.invocations
        ):
            capabilities.add("network.public_search")
    if (
        "evidence.tool_outputs" in case.driver.required_capabilities
        and evidence.harness_error_code is not None
    ):
        capabilities.discard("evidence.tool_outputs")
    return evidence.model_copy(
        update={"executed_capabilities": tuple(sorted(capabilities))}
    )


def load_manifest(path: Path, cases_file: Path) -> dict:
    manifest = json.loads(path.read_text(encoding="utf-8"))
    if manifest.get("schema_version") != "artifex-agent-live-run-manifest/2.1":
        raise ValueError("unsupported or missing run manifest schema")
    config = manifest.get("config")
    if not isinstance(config, dict) or not config.get("batch_id"):
        raise ValueError("run manifest is missing config.batch_id")
    actual_hash = dataset_sha256(cases_file)
    if config.get("dataset_sha256") != actual_hash:
        raise ValueError(
            "dataset hash differs from the immutable run manifest; refusing to mix cases"
        )
    if config.get("case_schema") != "artifex-agent-live-case/2.1":
        raise ValueError("run manifest has an unsupported Case schema")
    if config.get("case_schema_sha256") != dataset_sha256(DEFAULT_SCHEMA):
        raise ValueError("Case JSON Schema hash differs from the run manifest")
    selected_ids = config.get("selected_case_ids")
    if not isinstance(selected_ids, list) or not selected_ids:
        raise ValueError("run manifest is missing a non-empty selected_case_ids list")
    if not all(isinstance(case_id, str) for case_id in selected_ids):
        raise ValueError("run manifest selected_case_ids must contain only strings")
    if len(selected_ids) != len(set(selected_ids)):
        raise ValueError("run manifest contains duplicate selected_case_ids")
    return config


def durable_runs_by_key(settings: Settings, keys: list[str]) -> dict[str, str]:
    with psycopg.connect(
        create_postgres_conninfo(settings), connect_timeout=10
    ) as connection:
        rows = connection.execute(
            "select request_idempotency_key,run_id from agent_runs "
            "where workflow_name='agent_benchmark_live_v2' "
            "and request_idempotency_key = any(%s) order by created_at",
            (keys,),
        ).fetchall()
    result: dict[str, str] = {}
    for key, run_id in rows:
        if key in result and result[key] != run_id:
            raise ValueError(f"batch contains duplicate durable Runs for key {key}")
        result[str(key)] = str(run_id)
    return result


def rebuild(
    *,
    settings: Settings,
    cases_file: Path,
    manifest_file: Path,
    output: Path,
) -> int:
    all_cases = load_cases(cases_file)
    config = load_manifest(manifest_file, cases_file)
    selected_ids = config.get("selected_case_ids")
    if not isinstance(selected_ids, list) or not all(
        isinstance(case_id, str) for case_id in selected_ids
    ):
        raise ValueError("run manifest is missing selected_case_ids")
    by_id = {case.case_id: case for case in all_cases}
    missing_ids = [case_id for case_id in selected_ids if case_id not in by_id]
    if missing_ids:
        raise ValueError(f"manifest references unknown Case IDs: {missing_ids}")
    cases = [by_id[case_id] for case_id in selected_ids]
    batch_id = str(config["batch_id"])
    keys = [f"benchmark-v2:{batch_id}:{case.idempotency_key}" for case in cases]
    runs = durable_runs_by_key(settings, keys)
    context = default_match_context()
    driver_options = driver_options_from_manifest(config)
    network_enabled = network_enabled_from_manifest(config, settings)
    results: list[dict] = []
    for case, key in zip(cases, keys, strict=True):
        configured_capabilities = potential_driver_capabilities(
            case,
            options=driver_options,
            network_enabled=(
                network_enabled
                if "network.public_search" in case.driver.required_capabilities
                else False
            ),
        ).union(fixture_capabilities(settings, case))
        missing_capabilities = set(case.driver.required_capabilities).difference(
            configured_capabilities
        )
        run_id = runs.get(key)
        if missing_capabilities:
            evidence = LiveRunEvidence(
                status="not_executed",
                executed_capabilities=tuple(sorted(configured_capabilities)),
            )
            evaluation = evaluate_live_case(case, evidence, context=context)
        elif run_id is None:
            evidence = LiveRunEvidence(
                status="not_executed",
                executed_capabilities=tuple(sorted(configured_capabilities)),
            )
            evaluation = evaluate_live_case(case, evidence, context=context).model_copy(
                update={
                    "classification": "fixture_unavailable",
                    "failures": ("exact batch has no durable Run for this Case",),
                }
            )
        else:
            evidence = restore_dynamic_capabilities(
                case,
                read_evidence(settings, run_id),
                configured_capabilities=configured_capabilities,
                network_enabled=network_enabled,
            )
            evaluation = evaluate_live_case(case, evidence, context=context)
        results.append(
            {
                "case_id": case.case_id,
                "category": case.category,
                "driver": case.driver.model_dump(mode="json"),
                "passed": evaluation.passed,
                "classification": evaluation.classification,
                "score": evaluation.score,
                "failures": list(evaluation.failures),
                "checks": evaluation.checks,
                "elapsed_seconds": 0,
                "evidence": evidence.model_dump(mode="json"),
            }
        )
    rebuilt_config = {
        **config,
        "rebuilt_from_manifest": str(manifest_file.resolve()),
    }
    report = build_report(config=rebuilt_config, case_results=results)
    write_report(report, output)
    print(json.dumps(report["summary"], ensure_ascii=False))
    return 0 if report["summary"]["passed"] == report["summary"]["total"] else 1


def parse_args() -> argparse.Namespace:
    parser = argparse.ArgumentParser()
    parser.add_argument("--env-file", type=Path, default=Path(".env"))
    parser.add_argument("--cases-file", type=Path, default=DEFAULT_CASES)
    parser.add_argument("--manifest", type=Path, required=True)
    parser.add_argument("--output", type=Path, required=True)
    return parser.parse_args()


if __name__ == "__main__":
    arguments = parse_args()
    raise SystemExit(
        rebuild(
            settings=Settings(_env_file=arguments.env_file),
            cases_file=arguments.cases_file,
            manifest_file=arguments.manifest,
            output=arguments.output,
        )
    )
