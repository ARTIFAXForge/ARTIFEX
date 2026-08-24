#!/usr/bin/env python3
"""Replay ten identical real JDs through two published extraction results.

This evaluator is intentionally read-only.  It queries the development
PostgreSQL database for ten fixed content hashes where the exact same JD was
parsed by two model profiles under the same prompt/schema/normalizer, compares
the resulting canonical skill sets, and writes an anonymized JSON/Markdown
report.

Run from ``backend``:

    uv run python tools/evaluate_real_jd_replay.py
"""

from __future__ import annotations

import argparse
import json
from collections import defaultdict
from hashlib import sha256
from pathlib import Path
from statistics import mean, median
from typing import Any

from psycopg import Connection, connect
from psycopg.rows import dict_row

from artifex.core.settings import Settings
from artifex.evolution.pipeline import (
    ANALYSIS_VERSION,
    DEFAULT_MIN_WINDOW_POSTINGS,
    diff_skill_profile,
)
from artifex.evolution.schema import JobSkillTimeline, SkillShare
from artifex.evolution.windowing import enrich_skill_aliases
from artifex.ontology import (
    canonicalize_skill_concept_name,
    normalize_ontology_name,
)
from artifex.storage.postgres.database import create_postgres_conninfo


BACKEND_ROOT = Path(__file__).resolve().parents[1]
DEFAULT_JSON_OUTPUT = BACKEND_ROOT / "evaluation/job_evolution_real_jd_replay.json"
DEFAULT_MARKDOWN_OUTPUT = BACKEND_ROOT / "evaluation/job_evolution_real_jd_replay.md"

# Field-stratified, fixed sample: one exact-content pair from each of ten job
# domains.  Twelve hex characters are sufficient to identify these rows in the
# audited database snapshot; the evaluator asserts uniqueness before reporting.
DEFAULT_HASH_PREFIXES = (
    "d1ae0425a8e0",  # AI coding agent 技术研究与应用
    "5706e59239e6",  # PCB Layout 主任工程师
    "35bb08676da8",  # 供应商质量开发工程师
    "2e57d9d7f24e",  # 内容运营实习生
    "e93da8db4799",  # 商业产品经理
    "a456ddf27b78",  # 厂务机械经理
    "6d39a2aa6fa1",  # 后道原材料采购经理
    "85c22c02ed65",  # 商业分析
    "0700f72aae85",  # 技术美术
    "6c42987a6dbc",  # 项目管理专员（工厂建设）
)

_PAIR_QUERY = """
WITH latest_extraction AS (
    SELECT DISTINCT ON (raw_posting_id)
           extraction_id,
           raw_posting_id,
           job_version_id,
           model_name,
           prompt_version,
           schema_version,
           normalizer_version,
           created_at,
           finished_at
      FROM extraction_runs
     WHERE status = 'succeeded'
       AND job_version_id IS NOT NULL
     ORDER BY raw_posting_id,
              finished_at DESC NULLS LAST,
              created_at DESC,
              extraction_id DESC
), resolved AS (
    SELECT r.content_hash,
           r.title,
           r.published_at,
           r.collected_at,
           r.raw_posting_id,
           r.workspace_id,
           ds.name AS source_name,
           ds.source_type,
           ds.license AS source_license,
           ds.trust_level,
           e.model_name,
           e.prompt_version,
           e.schema_version,
           e.normalizer_version,
           j.normalized_name,
           j.field,
           j.level,
           jv.job_version_id,
           jv.review_status,
           row_number() OVER (
               PARTITION BY r.content_hash
               ORDER BY r.collected_at, r.raw_posting_id
           ) AS sequence_no,
           count(*) OVER (PARTITION BY r.content_hash) AS copy_count
      FROM raw_job_postings r
      JOIN data_sources ds ON ds.source_id = r.source_id
      JOIN latest_extraction e ON e.raw_posting_id = r.raw_posting_id
      JOIN job_versions jv ON jv.job_version_id = e.job_version_id
      JOIN jobs j ON j.job_id = jv.job_id
     WHERE (%s::text[] IS NULL OR left(r.content_hash, 12) = ANY(%s))
)
SELECT a.content_hash,
       a.workspace_id,
       a.title,
       a.copy_count,
       a.published_at AS before_published_at,
       b.published_at AS after_published_at,
       a.collected_at AS before_collected_at,
       b.collected_at AS after_collected_at,
       a.source_name AS before_source_name,
       b.source_name AS after_source_name,
       a.source_type,
       a.source_license,
       a.trust_level,
       a.model_name AS before_model,
       b.model_name AS after_model,
       a.prompt_version AS before_prompt,
       b.prompt_version AS after_prompt,
       a.schema_version AS before_schema,
       b.schema_version AS after_schema,
       a.normalizer_version AS before_normalizer,
       b.normalizer_version AS after_normalizer,
       a.normalized_name AS before_name,
       b.normalized_name AS after_name,
       a.field AS before_field,
       b.field AS after_field,
       a.level AS before_level,
       b.level AS after_level,
       a.job_version_id AS before_version_id,
       b.job_version_id AS after_version_id,
       a.review_status AS before_review_status,
       b.review_status AS after_review_status
  FROM resolved a
  JOIN resolved b
    ON b.content_hash = a.content_hash
   AND b.sequence_no = 2
 WHERE a.sequence_no = 1
   AND a.copy_count = 2
   AND a.review_status IN ('published', 'approved')
   AND b.review_status IN ('published', 'approved')
   AND a.model_name <> b.model_name
   AND a.prompt_version IS NOT DISTINCT FROM b.prompt_version
   AND a.schema_version IS NOT DISTINCT FROM b.schema_version
   AND a.normalizer_version IS NOT DISTINCT FROM b.normalizer_version
 ORDER BY CASE WHEN %s::text[] IS NULL THEN 1 ELSE 0 END,
          array_position(%s, left(a.content_hash, 12)),
          a.content_hash
"""

_SKILL_QUERY = """
SELECT jvs.job_version_id,
       jvs.skill_id,
       jvs.requirement_type,
       jvs.weight,
       jvs.confidence,
       count(jse.evidence_id) AS evidence_count
  FROM job_version_skills jvs
  LEFT JOIN job_skill_evidences jse
    ON jse.job_version_skill_id = jvs.job_version_skill_id
 WHERE jvs.job_version_id = ANY(%s)
 GROUP BY jvs.job_version_id,
          jvs.skill_id,
          jvs.requirement_type,
          jvs.weight,
          jvs.confidence
"""

_SNAPSHOT_QUERY = """
SELECT (SELECT count(*) FROM raw_job_postings) AS raw_postings,
       (SELECT count(DISTINCT content_hash) FROM raw_job_postings)
           AS unique_content_hashes,
       (SELECT count(*) FROM raw_job_postings WHERE published_at IS NULL)
           AS missing_published_at,
       (SELECT count(*) FROM extraction_runs WHERE status = 'succeeded')
           AS succeeded_extractions,
       (SELECT count(*) FROM job_versions) AS job_versions,
       (SELECT count(*) FROM job_version_sources) AS job_version_sources,
       (SELECT min(source_count)
          FROM (
              SELECT count(*) AS source_count
                FROM job_version_sources
               GROUP BY job_version_id
          ) counts) AS minimum_sources_per_version,
       (SELECT max(source_count)
          FROM (
              SELECT count(*) AS source_count
                FROM job_version_sources
               GROUP BY job_version_id
          ) counts) AS maximum_sources_per_version
"""


def _parse_args() -> argparse.Namespace:
    parser = argparse.ArgumentParser(
        description="用数据库中同文双解析的真实 JD 评测岗位能力更新稳定性",
    )
    parser.add_argument("--json-output", type=Path, default=DEFAULT_JSON_OUTPUT)
    parser.add_argument(
        "--markdown-output",
        type=Path,
        default=DEFAULT_MARKDOWN_OUTPUT,
    )
    parser.add_argument(
        "--skill-resolution-report",
        type=Path,
        help=(
            "可选的 resolve_skills JSON 计划；只在内存中回放拟合并簇，"
            "不会应用数据库变更"
        ),
    )
    return parser.parse_args()


def _iso(value: Any) -> str | None:
    return value.isoformat() if value is not None else None


def _canonical_skill_id(
    skill_id: str,
    skills: dict[str, dict[str, Any]],
    aliases: dict[str, str],
) -> str:
    seen: set[str] = set()
    current = skill_id
    while current in skills:
        target = skills[current]["merged_into_skill_id"] or aliases.get(
            skills[current]["normalized_name"]
        )
        if target is None:
            return current
        if current in seen:
            raise RuntimeError(f"skill merge cycle detected at {current}")
        seen.add(current)
        current = target
    return current


def _load_skills(
    conn: Connection[dict[str, Any]],
    workspace_id: str,
) -> dict[str, dict[str, Any]]:
    with conn.cursor() as cursor:
        cursor.execute(
            "SELECT skill_id, name, normalized_name, status, "
            "merged_into_skill_id FROM skills WHERE workspace_id = %s",
            (workspace_id,),
        )
        return {row["skill_id"]: dict(row) for row in cursor.fetchall()}


def _load_aliases(
    conn: Connection[dict[str, Any]],
    workspace_id: str,
    skills: dict[str, dict[str, Any]],
) -> dict[str, str]:
    with conn.cursor() as cursor:
        cursor.execute(
            "SELECT normalized_alias, skill_id FROM skill_aliases "
            "WHERE workspace_id = %s",
            (workspace_id,),
        )
        explicit = {
            str(row["normalized_alias"]): str(row["skill_id"])
            for row in cursor.fetchall()
        }
    catalog = {
        skill_id: (
            str(skill["name"]),
            str(skill["normalized_name"]),
            (
                str(skill["merged_into_skill_id"])
                if skill["merged_into_skill_id"] is not None
                else None
            ),
        )
        for skill_id, skill in skills.items()
    }
    return enrich_skill_aliases(catalog, explicit)


def _load_skill_resolution_plan(
    path: Path,
    skills: dict[str, dict[str, Any]],
) -> dict[str, Any]:
    raw = path.read_bytes()
    payload = json.loads(raw)
    if payload.get("format") != "artifex-skill-resolution-v1":
        raise RuntimeError("unsupported skill-resolution report format")
    metrics = payload.get("metrics")
    clusters = payload.get("clusters")
    if not isinstance(metrics, dict) or not isinstance(clusters, list):
        raise RuntimeError("skill-resolution report is missing metrics or clusters")

    aliases: dict[str, str] = {}
    cluster_summaries: list[dict[str, Any]] = []
    seen_sources: set[str] = set()
    for cluster in clusters:
        if not isinstance(cluster, dict):
            raise RuntimeError("skill-resolution cluster must be an object")
        target_id = str(cluster.get("target_skill_id", ""))
        source_ids = tuple(str(value) for value in cluster.get("source_skill_ids", ()))
        if target_id not in skills or not source_ids:
            raise RuntimeError("skill-resolution cluster references missing skills")
        for source_id in source_ids:
            if source_id not in skills or source_id in seen_sources:
                raise RuntimeError(
                    "skill-resolution plan has a missing or repeated source skill"
                )
            seen_sources.add(source_id)
            aliases[str(skills[source_id]["normalized_name"])] = target_id
        cluster_summaries.append(
            {
                "target_skill_id": target_id,
                "target_name": str(skills[target_id]["name"]),
                "source_skill_ids": list(source_ids),
                "source_names": [str(skills[value]["name"]) for value in source_ids],
                "confidence": float(cluster.get("confidence", 0.0)),
                "reasons": list(cluster.get("reasons", ())),
            }
        )
    return {
        "path": str(path.resolve()),
        "sha256": sha256(raw).hexdigest(),
        "mode": payload.get("mode"),
        "metrics": metrics,
        "clusters": cluster_summaries,
        "aliases": aliases,
    }


def _load_database_snapshot(conn: Connection[dict[str, Any]]) -> dict[str, int]:
    with conn.cursor() as cursor:
        cursor.execute(_SNAPSHOT_QUERY)
        row = cursor.fetchone()
    if row is None:
        raise RuntimeError("database snapshot query returned no row")
    return {key: int(value) for key, value in row.items()}


def _normalization_catalog_audit(
    skills: dict[str, dict[str, Any]],
) -> dict[str, Any]:
    groups: dict[str, list[str]] = defaultdict(list)
    active_count = 0
    for skill in skills.values():
        if skill["status"] == "archived":
            continue
        active_count += 1
        key = normalize_ontology_name(
            canonicalize_skill_concept_name(str(skill["name"]))
        )
        groups[key].append(str(skill["name"]))
    collisions = [
        {
            "canonical_key": key,
            "names": sorted(set(names), key=lambda value: value.casefold()),
        }
        for key, names in sorted(groups.items())
        if len({normalize_ontology_name(name) for name in names}) > 1
    ]
    return {
        "active_skill_count": active_count,
        "collision_group_count": len(collisions),
        "affected_skill_count": sum(len(item["names"]) for item in collisions),
        "groups": collisions,
    }


def _load_pairs(
    conn: Connection[dict[str, Any]],
    hash_prefixes: tuple[str, ...] | None,
) -> list[dict[str, Any]]:
    with conn.cursor() as cursor:
        prefixes = list(hash_prefixes) if hash_prefixes is not None else None
        cursor.execute(_PAIR_QUERY, (prefixes, prefixes, prefixes, prefixes))
        pairs = [dict(row) for row in cursor.fetchall()]
    if hash_prefixes is not None:
        actual = [pair["content_hash"][:12] for pair in pairs]
        if actual != list(hash_prefixes):
            raise RuntimeError(
                "fixed real-JD sample is incomplete or non-unique: "
                f"expected={list(hash_prefixes)!r}, actual={actual!r}"
            )
    for pair in pairs:
        if pair["copy_count"] != 2:
            raise RuntimeError(
                f"content hash {pair['content_hash'][:12]} has "
                f"{pair['copy_count']} copies, expected exactly 2"
            )
        if (
            pair["before_review_status"] != "published"
            or pair["after_review_status"] != "published"
        ):
            raise RuntimeError("both replay results must be published")
        for field in ("prompt", "schema", "normalizer"):
            if pair[f"before_{field}"] != pair[f"after_{field}"]:
                raise RuntimeError(f"{field} differs for {pair['content_hash'][:12]}")
    return pairs


def _load_version_skills(
    conn: Connection[dict[str, Any]],
    version_ids: list[str],
    skills: dict[str, dict[str, Any]],
    aliases: dict[str, str],
) -> dict[str, dict[str, dict[str, Any]]]:
    with conn.cursor() as cursor:
        cursor.execute(_SKILL_QUERY, (version_ids,))
        rows = cursor.fetchall()

    by_version: dict[str, dict[str, dict[str, Any]]] = defaultdict(dict)
    for row in rows:
        canonical_id = _canonical_skill_id(row["skill_id"], skills, aliases)
        current = by_version[row["job_version_id"]].get(canonical_id)
        requirement_type = row["requirement_type"]
        evidence_count = int(row["evidence_count"])
        if current is None:
            by_version[row["job_version_id"]][canonical_id] = {
                "skill_id": canonical_id,
                "name": skills.get(canonical_id, {}).get("name", canonical_id),
                "requirement_type": requirement_type,
                "weight": float(row["weight"]),
                "confidence": float(row["confidence"]),
                "evidence_count": evidence_count,
            }
            continue
        if requirement_type == "required":
            current["requirement_type"] = "required"
        current["weight"] = max(current["weight"], float(row["weight"]))
        current["confidence"] = max(current["confidence"], float(row["confidence"]))
        current["evidence_count"] += evidence_count
    return by_version


def _skill_names(
    skill_ids: set[str],
    profile: dict[str, dict[str, Any]],
) -> list[str]:
    return sorted(profile[skill_id]["name"] for skill_id in skill_ids)


def _guarded_change_count(
    pair: dict[str, Any],
    before: dict[str, dict[str, Any]],
    after: dict[str, dict[str, Any]],
) -> int:
    timeline = JobSkillTimeline(
        job_id=pair["content_hash"][:12],
        job_version_id=pair["content_hash"][:12],
        name=pair["after_name"],
        field=pair["after_field"],
        early_skills=tuple(
            SkillShare(
                skill_id=skill_id,
                name=skill["name"],
                posting_count=1,
                window_total=1,
            )
            for skill_id, skill in sorted(before.items())
        ),
        recent_skills=tuple(
            SkillShare(
                skill_id=skill_id,
                name=skill["name"],
                posting_count=1,
                window_total=1,
            )
            for skill_id, skill in sorted(after.items())
        ),
    )
    return diff_skill_profile(timeline).change_count


def _evaluate_pair(
    pair: dict[str, Any],
    by_version: dict[str, dict[str, dict[str, Any]]],
) -> dict[str, Any]:
    before = by_version[pair["before_version_id"]]
    after = by_version[pair["after_version_id"]]
    before_ids = set(before)
    after_ids = set(after)
    shared_ids = before_ids & after_ids
    added_ids = after_ids - before_ids
    removed_ids = before_ids - after_ids
    union_ids = before_ids | after_ids
    requirement_changes = [
        {
            "skill": before[skill_id]["name"],
            "before": before[skill_id]["requirement_type"],
            "after": after[skill_id]["requirement_type"],
        }
        for skill_id in sorted(shared_ids)
        if before[skill_id]["requirement_type"] != after[skill_id]["requirement_type"]
    ]
    return {
        "content_hash": pair["content_hash"],
        "title": pair["title"].removeprefix("岗位名称:"),
        "source": {
            "before": pair["before_source_name"],
            "after": pair["after_source_name"],
            "source_type": pair["source_type"],
            "license": pair["source_license"],
            "trust_level": pair["trust_level"],
        },
        "same_content": True,
        "published_at": {
            "before": _iso(pair["before_published_at"]),
            "after": _iso(pair["after_published_at"]),
        },
        "collected_at": {
            "before": _iso(pair["before_collected_at"]),
            "after": _iso(pair["after_collected_at"]),
        },
        "extraction": {
            "before_model": pair["before_model"],
            "after_model": pair["after_model"],
            "prompt_version": pair["before_prompt"],
            "schema_version": pair["before_schema"],
            "normalizer_version": pair["before_normalizer"],
        },
        "job_name": {
            "before": pair["before_name"],
            "after": pair["after_name"],
        },
        "field": {
            "before": pair["before_field"],
            "after": pair["after_field"],
        },
        "level": {
            "before": pair["before_level"],
            "after": pair["after_level"],
        },
        "skills": {
            "before_count": len(before_ids),
            "after_count": len(after_ids),
            "shared_count": len(shared_ids),
            "added_count": len(added_ids),
            "removed_count": len(removed_ids),
            "jaccard": round(
                len(shared_ids) / len(union_ids) if union_ids else 1.0,
                4,
            ),
            "added": _skill_names(added_ids, after),
            "removed": _skill_names(removed_ids, before),
            "requirement_changes": requirement_changes,
            "before_evidence_coverage": {
                "with_evidence": sum(
                    skill["evidence_count"] > 0 for skill in before.values()
                ),
                "total": len(before_ids),
            },
            "after_evidence_coverage": {
                "with_evidence": sum(
                    skill["evidence_count"] > 0 for skill in after.values()
                ),
                "total": len(after_ids),
            },
        },
        "guarded_detector_change_count": _guarded_change_count(
            pair,
            before,
            after,
        ),
    }


def _evaluate_resolution_effect(
    pair: dict[str, Any],
    current_by_version: dict[str, dict[str, dict[str, Any]]],
    planned_by_version: dict[str, dict[str, dict[str, Any]]],
    *,
    skills: dict[str, dict[str, Any]],
    planned_aliases: dict[str, str],
) -> dict[str, Any]:
    current = _evaluate_pair(pair, current_by_version)
    planned = _evaluate_pair(pair, planned_by_version)
    current_before = current_by_version[pair["before_version_id"]]
    current_after = current_by_version[pair["after_version_id"]]
    aligned_aliases: list[dict[str, str]] = []
    for before_id, before_skill in sorted(current_before.items()):
        before_target = _canonical_skill_id(before_id, skills, planned_aliases)
        for after_id, after_skill in sorted(current_after.items()):
            if before_id == after_id:
                continue
            after_target = _canonical_skill_id(after_id, skills, planned_aliases)
            if before_target != after_target:
                continue
            aligned_aliases.append(
                {
                    "before": str(before_skill["name"]),
                    "after": str(after_skill["name"]),
                    "canonical": str(
                        skills.get(before_target, {}).get("name", before_target)
                    ),
                }
            )
    return {
        "content_hash": pair["content_hash"],
        "title": current["title"],
        "before": current["skills"],
        "after": planned["skills"],
        "aligned_aliases": aligned_aliases,
    }


def _aggregate_examples(examples: list[dict[str, Any]]) -> dict[str, Any]:
    before_total = sum(item["skills"]["before_count"] for item in examples)
    after_total = sum(item["skills"]["after_count"] for item in examples)
    before_evidence = sum(
        item["skills"]["before_evidence_coverage"]["with_evidence"] for item in examples
    )
    after_evidence = sum(
        item["skills"]["after_evidence_coverage"]["with_evidence"] for item in examples
    )
    jaccards = [item["skills"]["jaccard"] for item in examples]
    return {
        "example_count": len(examples),
        "before_skill_occurrences": before_total,
        "after_skill_occurrences": after_total,
        "shared_skill_occurrences": sum(
            item["skills"]["shared_count"] for item in examples
        ),
        "added_skill_occurrences": sum(
            item["skills"]["added_count"] for item in examples
        ),
        "removed_skill_occurrences": sum(
            item["skills"]["removed_count"] for item in examples
        ),
        "mean_skill_jaccard": round(mean(jaccards), 4),
        "median_skill_jaccard": round(median(jaccards), 4),
        "exact_skill_set_agreement_count": sum(
            item["skills"]["jaccard"] == 1.0 for item in examples
        ),
        "job_name_drift_count": sum(
            item["job_name"]["before"] != item["job_name"]["after"] for item in examples
        ),
        "field_drift_count": sum(
            item["field"]["before"] != item["field"]["after"] for item in examples
        ),
        "level_drift_count": sum(
            item["level"]["before"] != item["level"]["after"] for item in examples
        ),
        "before_evidence_coverage": round(
            before_evidence / before_total if before_total else 1.0,
            4,
        ),
        "after_evidence_coverage": round(
            after_evidence / after_total if after_total else 1.0,
            4,
        ),
        "guarded_detector_change_count": sum(
            item["guarded_detector_change_count"] for item in examples
        ),
    }


def evaluate(
    conn: Connection[dict[str, Any]],
    skill_resolution_report: Path | None = None,
) -> dict[str, Any]:
    database_snapshot = _load_database_snapshot(conn)
    pairs = _load_pairs(conn, DEFAULT_HASH_PREFIXES)
    corpus_pairs = _load_pairs(conn, None)
    if len(corpus_pairs) < len(pairs):
        raise RuntimeError("curated replay corpus is smaller than fixed report sample")
    workspace_ids = {str(pair["workspace_id"]) for pair in corpus_pairs}
    if len(workspace_ids) != 1:
        raise RuntimeError("real-JD replay corpus must belong to exactly one workspace")
    workspace_id = next(iter(workspace_ids))
    skills = _load_skills(conn, workspace_id)
    aliases = _load_aliases(conn, workspace_id, skills)
    version_ids = [
        pair[key]
        for pair in corpus_pairs
        for key in ("before_version_id", "after_version_id")
    ]
    baseline_by_version = _load_version_skills(conn, version_ids, skills, {})
    by_version = _load_version_skills(conn, version_ids, skills, aliases)
    baseline_corpus_examples = [
        _evaluate_pair(pair, baseline_by_version) for pair in corpus_pairs
    ]
    examples = [_evaluate_pair(pair, by_version) for pair in pairs]
    corpus_examples = [_evaluate_pair(pair, by_version) for pair in corpus_pairs]
    skill_resolution_ablation: dict[str, Any] | None = None
    if skill_resolution_report is not None:
        resolution_plan = _load_skill_resolution_plan(
            skill_resolution_report,
            skills,
        )
        planned_aliases = dict(aliases)
        planned_aliases.update(resolution_plan.pop("aliases"))
        planned_by_version = _load_version_skills(
            conn,
            version_ids,
            skills,
            planned_aliases,
        )
        planned_examples = [
            _evaluate_pair(pair, planned_by_version) for pair in pairs
        ]
        planned_corpus_examples = [
            _evaluate_pair(pair, planned_by_version) for pair in corpus_pairs
        ]
        skill_resolution_ablation = {
            "plan": resolution_plan,
            "fixed_sample": {
                "before": _aggregate_examples(examples),
                "after": _aggregate_examples(planned_examples),
            },
            "corpus": {
                "before": _aggregate_examples(corpus_examples),
                "after": _aggregate_examples(planned_corpus_examples),
            },
            "examples": [
                _evaluate_resolution_effect(
                    pair,
                    by_version,
                    planned_by_version,
                    skills=skills,
                    planned_aliases=planned_aliases,
                )
                for pair in pairs
            ],
        }
    return {
        "report_version": "real-jd-replay/1.3",
        "evaluation_kind": "identical-content extraction stability replay",
        "market_evolution_claim": False,
        "database_snapshot": database_snapshot,
        "selection": {
            "method": "fixed field-stratified sample",
            "example_count": len(examples),
            "hash_prefixes": list(DEFAULT_HASH_PREFIXES),
            "random_seed": None,
        },
        "corpus_selection": {
            "method": "all exact-content cross-model pairs with curated outputs and matching prompt/schema/normalizer",
            "example_count": len(corpus_examples),
            "content_hash_digest": sha256(
                "\n".join(
                    sorted(item["content_hash"] for item in corpus_examples)
                ).encode("utf-8")
            ).hexdigest(),
        },
        "detector": {
            "analysis_version": ANALYSIS_VERSION,
            "minimum_window_postings": DEFAULT_MIN_WINDOW_POSTINGS,
        },
        "aggregate": _aggregate_examples(examples),
        "corpus_aggregate": _aggregate_examples(corpus_examples),
        "normalization_ablation": {
            "before": _aggregate_examples(baseline_corpus_examples),
            "after": _aggregate_examples(corpus_examples),
            "robustness_split": {
                "even_rank": {
                    "before": _aggregate_examples(baseline_corpus_examples[::2]),
                    "after": _aggregate_examples(corpus_examples[::2]),
                },
                "odd_rank": {
                    "before": _aggregate_examples(baseline_corpus_examples[1::2]),
                    "after": _aggregate_examples(corpus_examples[1::2]),
                },
                "note": (
                    "deterministic alternating-rank robustness split; not a "
                    "blinded semantic gold set"
                ),
            },
            "policy": (
                "reviewed merge/alias plus deterministic concept wrappers when "
                "the unwrapped catalog concept already exists"
            ),
        },
        "normalization_catalog_audit": _normalization_catalog_audit(skills),
        "skill_resolution_ablation": skill_resolution_ablation,
        "examples": examples,
        "limitations": [
            "All selected raw postings have null published_at, so this replay does not measure labor-market change over time.",
            "Each side contains one identical JD; skill-set differences measure extraction and normalization instability, not genuine requirement changes.",
            "Exact canonical skill IDs remain sensitive to unresolved near-synonyms that have not been merged or aliased.",
            "The database source is marked public_dataset with medium trust, while its license field is unset.",
        ],
    }


def _value_change(before: str, after: str) -> str:
    return before if before == after else f"{before} → {after}"


def render_markdown(report: dict[str, Any]) -> str:
    aggregate = report["aggregate"]
    corpus = report["corpus_aggregate"]
    normalization = report["normalization_ablation"]
    catalog_audit = report["normalization_catalog_audit"]
    snapshot = report["database_snapshot"]
    resolution = report["skill_resolution_ablation"]
    lines = [
        "# 10 个真实 JD 同文回放：岗位能力更新前后差异",
        "",
        "## 结论",
        "",
        (
            "这不是市场时间趋势评测，而是抽取稳定性压力测试：同一份真实 JD 在 "
            "`Qwen/Qwen3.5-35B-A3B` 与 `stealth/ox-alpha` 下各解析一次；"
            "两边使用相同 prompt、schema、normalizer，且结果均已发布。"
        ),
        "",
        (
            f"10 个岗位的技能集合平均 Jaccard 仅 "
            f"**{aggregate['mean_skill_jaccard']:.2%}**，中位数 "
            f"**{aggregate['median_skill_jaccard']:.2%}**；"
            f"同文却出现 {aggregate['added_skill_occurrences']} 个后侧独有技能和 "
            f"{aggregate['removed_skill_occurrences']} 个前侧独有技能。"
            "主要问题是模型输出粒度漂移与技能同义词未归一，不能把这些差异解释为岗位真的更新。"
        ),
        (
            f"在全部 {corpus['example_count']} 组满足同文、跨模型、同版本条件的库内样本上，"
            f"平均 / 中位 Jaccard 为 {corpus['mean_skill_jaccard']:.2%} / "
            f"{corpus['median_skill_jaccard']:.2%}；固定 10 条只用于逐例展示。"
        ),
        (
            "经审核 merge/alias 与保守概念包装词归一后，全量平均 Jaccard 从 "
            f"{normalization['before']['mean_skill_jaccard']:.2%} 提升到 "
            f"{normalization['after']['mean_skill_jaccard']:.2%}；仍然偏低，因此版本/模型 "
            "cohort 门禁不能取消。"
        ),
        "",
        "## 汇总",
        "",
        "| 指标 | 结果 |",
        "| --- | ---: |",
        f"| 样本数 | {report['selection']['example_count']} |",
        f"| 前/后技能出现数 | {aggregate['before_skill_occurrences']} / {aggregate['after_skill_occurrences']} |",
        f"| 前后共有技能 | {aggregate['shared_skill_occurrences']} |",
        f"| 后侧独有 / 前侧独有 | {aggregate['added_skill_occurrences']} / {aggregate['removed_skill_occurrences']} |",
        f"| 平均 / 中位 Jaccard | {aggregate['mean_skill_jaccard']:.2%} / {aggregate['median_skill_jaccard']:.2%} |",
        f"| 技能集合完全一致 | {aggregate['exact_skill_set_agreement_count']} / 10 |",
        f"| 岗位名 / 领域 / 层级漂移 | {aggregate['job_name_drift_count']} / {aggregate['field_drift_count']} / {aggregate['level_drift_count']} |",
        f"| 技能证据覆盖率（前 / 后） | {aggregate['before_evidence_coverage']:.2%} / {aggregate['after_evidence_coverage']:.2%} |",
        f"| guarded-1.1 实际更新建议 | {aggregate['guarded_detector_change_count']} |",
        f"| 库内原始 / 唯一内容 JD | {snapshot['raw_postings']} / {snapshot['unique_content_hashes']} |",
        f"| 缺失 published_at | {snapshot['missing_published_at']} / {snapshot['raw_postings']} |",
        f"| 每岗位版本来源数（最小 / 最大） | {snapshot['minimum_sources_per_version']} / {snapshot['maximum_sources_per_version']} |",
        f"| 全量同文双解析语料 | {corpus['example_count']} 组 |",
        f"| 全量平均 / 中位 Jaccard | {corpus['mean_skill_jaccard']:.2%} / {corpus['median_skill_jaccard']:.2%} |",
        f"| 全量技能集合完全一致 | {corpus['exact_skill_set_agreement_count']} / {corpus['example_count']} |",
        f"| 归一前 → 归一后全量平均 Jaccard | {normalization['before']['mean_skill_jaccard']:.2%} → {normalization['after']['mean_skill_jaccard']:.2%} |",
        f"| 未归档技能 / 包装词碰撞组 | {catalog_audit['active_skill_count']} / {catalog_audit['collision_group_count']} |",
        f"| 偶数序位子集归一前 → 后 | {normalization['robustness_split']['even_rank']['before']['mean_skill_jaccard']:.2%} → {normalization['robustness_split']['even_rank']['after']['mean_skill_jaccard']:.2%} |",
        f"| 奇数序位子集归一前 → 后 | {normalization['robustness_split']['odd_rank']['before']['mean_skill_jaccard']:.2%} → {normalization['robustness_split']['odd_rank']['after']['mean_skill_jaccard']:.2%} |",
    ]
    if resolution is not None:
        resolution_fixed = resolution["fixed_sample"]
        resolution_corpus = resolution["corpus"]
        summary_index = lines.index("## 汇总")
        lines[summary_index - 1 : summary_index - 1] = [
            (
                "优化后的 OpenFuse 只读计划把固定 10 条平均 / 中位 Jaccard 提升到 "
                f"{resolution_fixed['after']['mean_skill_jaccard']:.2%} / "
                f"{resolution_fixed['after']['median_skill_jaccard']:.2%}，但只改善 "
                f"{sum(bool(item['aligned_aliases']) for item in resolution['examples'])}/10 "
                "个岗位，因此当前效果仍不足以取消门禁或直接用于市场更新。"
            ),
        ]
        lines.extend(
            [
                f"| Resolver 拟合并簇 | {resolution['plan']['metrics']['merged_cluster_count']} |",
                (
                    "| Resolver 回放后固定 10 条平均 / 中位 Jaccard | "
                    f"{resolution_fixed['before']['mean_skill_jaccard']:.2%} → "
                    f"{resolution_fixed['after']['mean_skill_jaccard']:.2%} / "
                    f"{resolution_fixed['before']['median_skill_jaccard']:.2%} → "
                    f"{resolution_fixed['after']['median_skill_jaccard']:.2%} |"
                ),
                (
                    "| Resolver 回放后全量平均 / 中位 Jaccard | "
                    f"{resolution_corpus['before']['mean_skill_jaccard']:.2%} → "
                    f"{resolution_corpus['after']['mean_skill_jaccard']:.2%} / "
                    f"{resolution_corpus['before']['median_skill_jaccard']:.2%} → "
                    f"{resolution_corpus['after']['median_skill_jaccard']:.2%} |"
                ),
            ]
        )
    lines.extend(
        [
            "",
            (
                f"`guarded-1.1` 对每侧仅 1 条 JD 的样本全部拦截（最低要求 "
                f"{report['detector']['minimum_window_postings']} 条/窗口），因此没有把这些抽取漂移写成真实岗位更新。"
            ),
            "",
            "## 10 个岗位的前后区别",
            "",
        ]
    )
    for index, item in enumerate(report["examples"], start=1):
        skills = item["skills"]
        job_name = _value_change(item["job_name"]["before"], item["job_name"]["after"])
        field = _value_change(item["field"]["before"], item["field"]["after"])
        level = _value_change(item["level"]["before"], item["level"]["after"])
        added = "、".join(skills["added"]) or "无"
        removed = "、".join(skills["removed"]) or "无"
        requirement = (
            "；".join(
                f"{change['skill']}：{change['before']}→{change['after']}"
                for change in skills["requirement_changes"]
            )
            or "无"
        )
        lines.extend(
            [
                f"### {index}. {item['title']}",
                "",
                f"- 岗位名：{job_name}",
                f"- 领域 / 层级：{field} / {level}",
                (
                    f"- 技能数：{skills['before_count']} → {skills['after_count']}；"
                    f"共有 {skills['shared_count']}，后侧独有 {skills['added_count']}，"
                    f"前侧独有 {skills['removed_count']}，Jaccard {skills['jaccard']:.2%}"
                ),
                f"- 后侧独有：{added}",
                f"- 前侧独有：{removed}",
                f"- required/preferred 变化：{requirement}",
                "",
            ]
        )
    if resolution is not None:
        before_aggregate = resolution["fixed_sample"]["before"]
        after_aggregate = resolution["fixed_sample"]["after"]
        lines.extend(
            [
                "## 技能合并算法只读回放：10 个岗位优化前后",
                "",
                (
                    f"现有 OpenFuse 计划在内存中生成 "
                    f"{resolution['plan']['metrics']['merged_cluster_count']} 个拟合并簇；"
                    "本节只把这些簇用于同文双解析对齐，没有提交数据库。"
                ),
                (
                    f"固定 10 条共有技能由 {before_aggregate['shared_skill_occurrences']} "
                    f"增至 {after_aggregate['shared_skill_occurrences']}，后侧独有 / 前侧独有由 "
                    f"{before_aggregate['added_skill_occurrences']} / "
                    f"{before_aggregate['removed_skill_occurrences']} 降至 "
                    f"{after_aggregate['added_skill_occurrences']} / "
                    f"{after_aggregate['removed_skill_occurrences']}。"
                ),
                "",
                "| # | 真实 JD | Jaccard | 后侧独有 | 前侧独有 | 被对齐的名称 |",
                "| ---: | --- | ---: | ---: | ---: | --- |",
            ]
        )
        for index, item in enumerate(resolution["examples"], start=1):
            before = item["before"]
            after = item["after"]
            aligned = "；".join(
                f"{value['before']} / {value['after']} → {value['canonical']}"
                for value in item["aligned_aliases"]
            ) or "无"
            lines.append(
                f"| {index} | {item['title']} | "
                f"{before['jaccard']:.2%} → {after['jaccard']:.2%} | "
                f"{before['added_count']} → {after['added_count']} | "
                f"{before['removed_count']} → {after['removed_count']} | {aligned} |"
            )
        lines.extend(["", "### 本轮拟合并簇", ""])
        for cluster in resolution["plan"]["clusters"]:
            lines.append(
                f"- {cluster['target_name']} ← "
                f"{', '.join(cluster['source_names'])}"
            )
        lines.append("")
    lines.extend(
        [
            "## 已落地防护与剩余工作",
            "",
            "1. 剩余：补齐可信 `published_at`，并确保同一岗位概念关联足够多、跨时间的 JD；当前数据不能做市场时序结论。",
            "2. 已落地：演化统计按 `content_hash` 去重，不再让重复导入扩大样本和显著性。",
            "3. 已落地：比较窗口锁定 extraction model / prompt / schema / normalizer，并对 cohort 覆盖不足显式拒绝。",
            "4. 已落地：审核 merge/alias 加保守包装词归一；`PMP`/`PMP认证`、`5Why`/`5Why分析` 已对齐。OpenFuse 新增高语境包装词候选，但只读计划未写库；复合技能和一对多候选仍不做模糊强并。",
            "5. 已落地：30 条/窗口、10 个百分点最小效应、BH-FDR、证据覆盖、发布日期覆盖和来源构成门禁。",
            "6. 剩余：构建人工标注的真实跨期 Gold，校准地区、企业、来源、季节性和岗位分类偏差。",
            "",
            "## 边界",
            "",
            "- 本报告只读查询 PostgreSQL，没有写库，也没有重新调用 LLM。",
            "- 两侧原文 `content_hash` 完全一致；差异是解析/归一差异，不是 JD 文本变化。",
            "- 逐例展示的 10 个样本为固定领域分层样本；汇总同时报告全部满足条件的同文双解析语料，但仍不等价于市场随机样本。",
            "- 数据源登记为 `public_dataset`、可信度 `medium`，但 license 字段为空，外发原文前需补授权信息。",
            "",
        ]
    )
    return "\n".join(lines)


def main() -> int:
    args = _parse_args()
    settings = Settings()
    with connect(
        create_postgres_conninfo(settings),
        row_factory=dict_row,
        connect_timeout=15,
    ) as conn:
        conn.read_only = True
        with conn.transaction():
            report = evaluate(conn, args.skill_resolution_report)

    args.json_output.parent.mkdir(parents=True, exist_ok=True)
    args.markdown_output.parent.mkdir(parents=True, exist_ok=True)
    args.json_output.write_text(
        json.dumps(report, ensure_ascii=False, indent=2, sort_keys=True) + "\n",
        encoding="utf-8",
    )
    args.markdown_output.write_text(render_markdown(report), encoding="utf-8")

    aggregate = report["aggregate"]
    print(
        f"examples={report['selection']['example_count']} "
        f"mean_jaccard={aggregate['mean_skill_jaccard']:.4f} "
        f"median_jaccard={aggregate['median_skill_jaccard']:.4f} "
        f"guarded_changes={aggregate['guarded_detector_change_count']}"
    )
    print(f"json={args.json_output}")
    print(f"markdown={args.markdown_output}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
