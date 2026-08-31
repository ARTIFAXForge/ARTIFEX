"""运行完整的 ARTIFEX 导入至 Neo4j E2E，并执行基于论文的技能合并。

这是一个独立的 E2E 入口。它复用现有的流水线运行器来完成清理、导入、
审核、图同步和导出，但会禁用进程内规则解析器，改用
``evaluate_paper_skill_match.py`` 中基于 E5/ESCO 的候选检索和仅接受 EXACT
结果的分类器。

在 ``backend/`` 目录下运行：

    uv run python tools/run_paper_skill_merge_e2e.py pipeline -y \
        --input input_jobs.jsonl \
        --esco-csv ..\\参考项目\\ESCO\\skills_en.csv \
        --model-path D:\\888\\embeddingModel\\e5-large-v2 \
        --llm-rerank

该命令会写入常规的 ``outputs/pipeline-e2e`` 产物，并在 ``evaluation/`` 下
写入论文合并结果。与原始 E2E 一样，它会破坏性地修改已配置的开发环境
PostgreSQL 和 Neo4j 业务数据。

首次完整运行可在论文合并前保存 JD 技能画像，后续只测试论文候选和 LLM
判定时复用快照，不再清库、导入或解析 JD：

    uv run python tools/run_paper_skill_merge_e2e.py reuse \
        --skill-snapshot evaluation/paper_skill_profiles.json \
        --esco-csv ... --model-path ... --llm-rerank

``reuse`` 模式不会修改 PostgreSQL；它用于快速重复测试论文合并阶段。
"""

from __future__ import annotations

import argparse
import asyncio
from dataclasses import dataclass
from datetime import UTC, datetime
import importlib
import importlib.util
import json
import os
from pathlib import Path
import sys
from typing import AbstractSet, Any, Sequence

from sqlalchemy import select

from artifex.core.settings import Settings
from artifex.models.base import DEFAULT_WORKSPACE_ID
from artifex.models.outbox import OutboxEvent, OutboxEventType, OutboxStatus
from artifex.ontology.skill_resolver import SkillObservation
from artifex.storage.postgres import create_postgres_engine, create_postgres_session_factory
from artifex.storage.postgres.outbox import OutboxRepository
from artifex.storage.postgres.skill_resolution import SkillResolutionRepository
from artifex.storage.postgres.skills import SkillRepository


ROOT = Path(__file__).resolve().parents[1]
DEFAULT_ESCO_CACHE = ROOT / "evaluation" / "esco_e5_passages.npz"
DEFAULT_PAPER_OUTPUT = ROOT / "evaluation" / "paper_merge_e2e_results.json"
DEFAULT_PAPER_REPORT = ROOT / "evaluation" / "paper_merge_e2e_report.md"
SKILL_SNAPSHOT_FORMAT = "artifex-paper-skill-profile-snapshot-v1"
DEFAULT_GSM_TRAIN_INPUT = ROOT.parent / "测试集" / "dev_input.jsonl"
DEFAULT_GSM_TRAIN_GOLD = ROOT.parent / "测试集" / "dev_gold.jsonl"
DEFAULT_LLM_BATCH_SIZE = 16
LLM_BATCH_SIZE_ENV = "ARTIFEX_SKILL_RESOLUTION_LLM_BATCH_SIZE"
_SKILL_STATUS_PRIORITY = {
    "published": 4,
    "approved": 3,
    "needs_review": 2,
    "draft": 1,
}


@dataclass(frozen=True, slots=True)
class PaperOptions:
    esco_csv: Path
    esco_cache: Path
    model_path: Path
    batch_size: int
    device: str
    top_k: int
    llm_rerank: bool
    translate: bool
    llm_concurrency: int
    llm_batch_size: int
    llm_retries: int
    output: Path
    report: Path
    max_skills: int
    gsm_enabled: bool
    gsm_train_input: Path
    gsm_train_gold: Path
    gsm_top_n: int
    gsm_threshold: float
    gsm_pruning: str
    gsm_merge_gold: Path | None
    skill_snapshot: Path | None
    skill_snapshot_output: Path | None


@dataclass(frozen=True, slots=True)
class SkillSnapshotProfile:
    """Serializable skill profile used by the paper-only reuse mode."""

    skill_id: str
    name: str
    normalized_name: str
    category: str
    status: str
    aliases: tuple[str, ...] = ()
    observations: tuple[SkillObservation, ...] = ()


_OPTIONS: PaperOptions | None = None


def _progress(stage: str, detail: str = "") -> None:
    suffix = f" | {detail}" if detail else ""
    print(f"[paper-e2e] {stage}{suffix}", flush=True)


def _load_paper_module() -> Any:
    return _load_sibling_tool(
        "evaluate_paper_skill_match.py",
        "artifex_paper_skill_match_evaluation",
    )


def _load_gsm_module() -> Any:
    return _load_sibling_tool(
        "benchmark_gsm_skill_blocking.py",
        "artifex_gsm_skill_blocking",
    )


def _load_sibling_tool(filename: str, module_name: str) -> Any:
    path = Path(__file__).with_name(filename)
    spec = importlib.util.spec_from_file_location(module_name, path)
    if spec is None or spec.loader is None:
        raise RuntimeError(f"无法加载工具脚本: {path}")
    module = importlib.util.module_from_spec(spec)
    sys.modules[spec.name] = module
    spec.loader.exec_module(module)
    return module


def _read_env(path: Path) -> dict[str, str]:
    values: dict[str, str] = {}
    if not path.is_file():
        return values
    for raw in path.read_text(encoding="utf-8-sig").splitlines():
        line = raw.strip()
        if line and not line.startswith("#") and "=" in line:
            key, value = line.split("=", 1)
            values[key.strip()] = value.strip().strip('"').strip("'")
    return values


def _env_value(values: dict[str, str], key: str, default: str = "") -> str:
    return str(os.environ.get(key) or values.get(key) or default)


def _llm_batch_size_from_env(values: dict[str, str]) -> int:
    raw = _env_value(values, LLM_BATCH_SIZE_ENV, str(DEFAULT_LLM_BATCH_SIZE))
    try:
        value = int(raw)
    except ValueError as exc:
        raise SystemExit(f"{LLM_BATCH_SIZE_ENV} must be an integer") from exc
    if not 1 <= value <= 32:
        raise SystemExit(f"{LLM_BATCH_SIZE_ENV} must be between 1 and 32")
    return value


def _validate_paper_inputs(options: PaperOptions) -> None:
    if not options.esco_csv.is_file():
        raise SystemExit(f"ESCO CSV 不存在: {options.esco_csv}")
    if not options.model_path.is_dir():
        raise SystemExit(f"E5 模型目录不存在: {options.model_path}")
    if not (options.model_path / "config.json").is_file():
        raise SystemExit(f"E5 模型目录缺少 config.json: {options.model_path}")
    if options.gsm_enabled:
        if not options.gsm_train_input.is_file():
            raise SystemExit(f"GSM train input does not exist: {options.gsm_train_input}")
        if not options.gsm_train_gold.is_file():
            raise SystemExit(f"GSM train gold does not exist: {options.gsm_train_gold}")
        if options.gsm_merge_gold is not None and not options.gsm_merge_gold.is_file():
            raise SystemExit(f"GSM merge gold does not exist: {options.gsm_merge_gold}")
    if options.llm_rerank or options.translate:
        try:
            Settings().llm_profile("offline_skill_evaluation")
        except ValueError as error:
            raise SystemExit(f"论文技能判定需要有效 LLM catalogue: {error}") from error


def _serialize_skill_profile(profile: Any) -> dict[str, Any]:
    return {
        "skill_id": str(profile.skill_id),
        "name": str(profile.name),
        "normalized_name": str(profile.normalized_name),
        "category": str(profile.category),
        "status": str(profile.status),
        "aliases": [str(alias) for alias in profile.aliases],
        "observations": [
            {
                "job_version_id": str(observation.job_version_id),
                "field_name": str(observation.field_name),
                "title": str(observation.title),
                "evidence_ids": sorted(str(item) for item in observation.evidence_ids),
            }
            for observation in profile.observations
        ],
    }


def _write_skill_snapshot(
    path: Path,
    profiles: Sequence[Any],
    *,
    source: dict[str, Any],
    focus_skill_ids: AbstractSet[str] | None = None,
) -> None:
    payload = {
        "format": SKILL_SNAPSHOT_FORMAT,
        "created_at": datetime.now(UTC).isoformat(),
        "source": source,
        "skill_count": len(profiles),
        "focus_skill_ids": (
            None if focus_skill_ids is None else sorted(focus_skill_ids)
        ),
        "skills": [_serialize_skill_profile(profile) for profile in profiles],
    }
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(
        json.dumps(payload, ensure_ascii=False, indent=2) + "\n",
        encoding="utf-8",
    )
    _progress("JD 技能画像快照已保存", f"path={path} skill_count={len(profiles)}")


def _load_skill_snapshot(path: Path) -> tuple[SkillSnapshotProfile, ...]:
    if not path.is_file():
        raise FileNotFoundError(f"技能画像快照不存在: {path}")
    try:
        payload = json.loads(path.read_text(encoding="utf-8"))
    except json.JSONDecodeError as exc:
        raise ValueError(f"技能画像快照不是有效 JSON: {path}") from exc
    if not isinstance(payload, dict) or payload.get("format") != SKILL_SNAPSHOT_FORMAT:
        raise ValueError(
            f"技能画像快照格式不匹配: expected={SKILL_SNAPSHOT_FORMAT} path={path}"
        )
    raw_skills = payload.get("skills")
    if not isinstance(raw_skills, list) or not raw_skills:
        raise ValueError(f"技能画像快照没有 skills 列表: {path}")

    profiles: list[SkillSnapshotProfile] = []
    seen_ids: set[str] = set()
    seen_names: set[str] = set()
    for index, raw_skill in enumerate(raw_skills, 1):
        if not isinstance(raw_skill, dict):
            raise ValueError(f"技能画像快照第 {index} 项不是对象")
        skill_id = str(raw_skill.get("skill_id", "")).strip()
        name = str(raw_skill.get("name", "")).strip()
        normalized_name = str(raw_skill.get("normalized_name", "")).strip()
        if not skill_id or not name or not normalized_name:
            raise ValueError(f"技能画像快照第 {index} 项缺少 skill_id/name/normalized_name")
        if skill_id in seen_ids:
            raise ValueError(f"技能画像快照包含重复 skill_id: {skill_id}")
        if name in seen_names:
            raise ValueError(f"技能画像快照包含重复技能名: {name}")
        seen_ids.add(skill_id)
        seen_names.add(name)

        raw_aliases = raw_skill.get("aliases", [])
        if not isinstance(raw_aliases, list):
            raise ValueError(f"技能画像快照第 {index} 项 aliases 不是列表")
        raw_observations = raw_skill.get("observations", [])
        if not isinstance(raw_observations, list):
            raise ValueError(f"技能画像快照第 {index} 项 observations 不是列表")
        observations: list[SkillObservation] = []
        for observation_index, raw_observation in enumerate(raw_observations, 1):
            if not isinstance(raw_observation, dict):
                raise ValueError(
                    f"技能 {skill_id} 的第 {observation_index} 个 observation 不是对象"
                )
            evidence_ids = raw_observation.get("evidence_ids", [])
            if not isinstance(evidence_ids, list):
                raise ValueError(
                    f"技能 {skill_id} 的第 {observation_index} 个 evidence_ids 不是列表"
                )
            observations.append(
                SkillObservation(
                    job_version_id=str(raw_observation.get("job_version_id", "")),
                    field_name=str(raw_observation.get("field_name", "")),
                    title=str(raw_observation.get("title", "")),
                    evidence_ids=frozenset(str(item) for item in evidence_ids),
                )
            )
        profiles.append(
            SkillSnapshotProfile(
                skill_id=skill_id,
                name=name,
                normalized_name=normalized_name,
                category=str(raw_skill.get("category", "")),
                status=str(raw_skill.get("status", "")),
                aliases=tuple(str(alias) for alias in raw_aliases),
                observations=tuple(observations),
            )
        )
    return tuple(profiles)


def _load_snapshot_focus_skill_ids(
    path: Path,
    profiles: Sequence[Any],
) -> frozenset[str] | None:
    payload = json.loads(path.read_text(encoding="utf-8"))
    if "focus_skill_ids" not in payload or payload["focus_skill_ids"] is None:
        return None
    raw_focus_skill_ids = payload["focus_skill_ids"]
    if not isinstance(raw_focus_skill_ids, list) or any(
        not isinstance(skill_id, str) or not skill_id
        for skill_id in raw_focus_skill_ids
    ):
        raise ValueError(f"技能画像快照 focus_skill_ids 不是有效字符串列表: {path}")
    focus_skill_ids = frozenset(raw_focus_skill_ids)
    profile_ids = {str(profile.skill_id) for profile in profiles}
    unknown = focus_skill_ids - profile_ids
    if unknown:
        raise ValueError(
            "技能画像快照 focus_skill_ids 包含未知技能: "
            + ", ".join(sorted(unknown))
        )
    return focus_skill_ids


def _focused_index_pairs(
    profiles: Sequence[Any],
    focus_skill_ids: AbstractSet[str] | None,
) -> list[tuple[int, int]]:
    profile_ids = {str(profile.skill_id) for profile in profiles}
    if focus_skill_ids is not None:
        unknown = set(focus_skill_ids) - profile_ids
        if unknown:
            raise ValueError(
                "focus_skill_ids contain unknown active skills: "
                + ", ".join(sorted(unknown))
            )
    return [
        (left_index, right_index)
        for left_index, left in enumerate(profiles)
        for right_index, right in enumerate(
            profiles[left_index + 1 :],
            left_index + 1,
        )
        if focus_skill_ids is None
        or left.skill_id in focus_skill_ids
        or right.skill_id in focus_skill_ids
    ]


def _prune_gsm_pairs(
    gsm: Any,
    pairs: Sequence[Any],
    probabilities: Sequence[float],
    term_count: int,
    top_n: int,
    threshold: float,
    mode: str,
    *,
    focus_indexes: AbstractSet[int] | None,
) -> set[int]:
    if focus_indexes is None:
        return gsm.prune(
            pairs,
            probabilities,
            term_count,
            top_n,
            threshold,
            mode,
        )

    retained = {
        index
        for index, score in enumerate(probabilities)
        if mode in {"threshold", "both"} and score >= threshold
    }
    if mode not in {"topn", "both"}:
        return retained

    per_focus: dict[int, list[int]] = {
        index: [] for index in sorted(focus_indexes)
    }
    for pair_index, pair in enumerate(pairs):
        if pair.left in per_focus:
            per_focus[pair.left].append(pair_index)
        if pair.right in per_focus:
            per_focus[pair.right].append(pair_index)
    for indexes in per_focus.values():
        indexes.sort(key=lambda index: (-probabilities[index], index))
        retained.update(indexes[:top_n])
    return retained


async def _paper_candidates(
    module: Any,
    profiles: tuple[Any, ...],
    options: PaperOptions,
    *,
    focus_skill_ids: AbstractSet[str] | None = None,
) -> tuple[list[tuple[str, str]], dict[str, Any]]:
    focus_count = None if focus_skill_ids is None else len(focus_skill_ids)
    scope = "full" if focus_skill_ids is None else "task_incremental"
    guarded_skill_count = len(profiles) if focus_count is None else focus_count
    _progress(
        "技能快照读取完成",
        f"active_skills={len(profiles)} scope={scope} focus_skills={focus_count}",
    )
    if guarded_skill_count > options.max_skills:
        raise RuntimeError(
            f"{scope} skill count {guarded_skill_count} exceeds "
            f"--max-skills={options.max_skills}; "
            "refuse an accidental quadratic E5 run"
        )
    names = [profile.name for profile in profiles]
    if len(set(names)) != len(names):
        raise RuntimeError(
            "active skills contain duplicate display names; paper E2E refuses "
            "to map LLM rows back to ambiguous skill IDs"
        )
    index_pairs = _focused_index_pairs(profiles, focus_skill_ids)
    full_pair_count = len(profiles) * (len(profiles) - 1) // 2
    scope_metrics = {
        "skill_count": len(profiles),
        "focus_skill_count": focus_count,
        "resolution_scope": scope,
        "full_pair_count": full_pair_count,
        "evaluated_pair_count": len(index_pairs),
    }
    gsm_metrics: dict[str, Any] = {"enabled": False}
    if not index_pairs:
        _progress("候选技能对生成完成", "pair_count=0")
        return [], {
            **scope_metrics,
            "pair_count": 0,
            "candidate_pair_count": 0,
            "exact_pair_count": 0,
            "gsm": gsm_metrics,
        }

    retained_pair_indexes: set[int] | None = None
    if options.gsm_enabled:
        gsm = _load_gsm_module()
        evaluated_pairs = [gsm.Pair(left, right) for left, right in index_pairs]
        train_rows = gsm.load_jsonl(options.gsm_train_input)
        train_gold = gsm.load_gold(options.gsm_train_gold)
        train_terms = gsm.unique_terms(train_rows)
        train_pairs = gsm.full_pairs(len(train_terms))
        train_features = gsm.build_features(train_terms, train_pairs)
        train_index = {
            gsm.pair_key(train_terms[p.left], train_terms[p.right]): index
            for index, p in enumerate(train_pairs)
        }
        train_labels, matched_train = gsm.labels_for(
            train_terms, train_gold, train_index
        )
        train_indexes = [
            train_index[gsm.pair_key(row.left, row.right)]
            for row in train_gold
            if gsm.pair_key(row.left, row.right) in train_index
        ]
        model = gsm.train_logistic(train_features[train_indexes], train_labels)
        features = gsm.build_features(names, evaluated_pairs)
        probabilities = gsm.predict(features, model)
        focus_indexes = (
            None
            if focus_skill_ids is None
            else frozenset(
                index
                for index, profile in enumerate(profiles)
                if profile.skill_id in focus_skill_ids
            )
        )
        retained_pair_indexes = _prune_gsm_pairs(
            gsm,
            evaluated_pairs,
            probabilities,
            len(names),
            options.gsm_top_n,
            options.gsm_threshold,
            options.gsm_pruning,
            focus_indexes=focus_indexes,
        )
        gsm_metrics = {
            "enabled": True,
            "algorithm": "GSM-style supervised meta-blocking",
            "train_input": str(options.gsm_train_input),
            "train_gold": str(options.gsm_train_gold),
            "matched_train_gold": matched_train,
            "full_pair_count": len(evaluated_pairs),
            "global_full_pair_count": full_pair_count,
            "retained_pair_count": len(retained_pair_indexes),
            "reduction_ratio": 1
            - len(retained_pair_indexes) / len(evaluated_pairs)
            if evaluated_pairs
            else 0.0,
            "pruning": {
                "mode": options.gsm_pruning,
                "top_n": options.gsm_top_n,
                "threshold": options.gsm_threshold,
                "top_n_scope": (
                    "all_skills"
                    if focus_skill_ids is None
                    else "focus_skills"
                ),
            },
        }
        if options.gsm_merge_gold is not None:
            gsm_metrics["gold_evaluation"] = gsm.evaluate(
                evaluated_pairs,
                retained_pair_indexes,
                names,
                gsm.load_gold(options.gsm_merge_gold),
            )

    cases = [
        module.Case(
            f"{profiles[left].skill_id}:{profiles[right].skill_id}",
            profiles[left].name,
            profiles[right].name,
            False,
        )
        for left, right in index_pairs
    ]
    if retained_pair_indexes is not None:
        cases = [cases[index] for index in sorted(retained_pair_indexes)]
    if not cases:
        _progress("候选技能对生成完成", "pair_count=0")
        return [], {
            **scope_metrics,
            "pair_count": 0,
            "candidate_pair_count": 0,
            "exact_pair_count": 0,
            "gsm": gsm_metrics,
        }

    _progress("开始加载 E5 编码器", f"model={options.model_path}")
    encoder = await asyncio.to_thread(
        module.import_encoder,
        options.model_path,
        options.batch_size,
        device=options.device,
    )
    _progress("开始读取 ESCO 技能词表", f"path={options.esco_csv}")
    esco = await asyncio.to_thread(module.load_esco, options.esco_csv)
    _progress("ESCO 技能词表读取完成", f"esco_skill_count={len(esco)}")
    translations: dict[str, str] = {}
    llm_profile = Settings().llm_profile("offline_skill_evaluation")
    base_url = llm_profile.base_url
    api_key = llm_profile.api_key.get_secret_value()
    model_name = llm_profile.model
    if options.translate:
        _progress("开始翻译中文技能名", f"term_count={len(set(term for case in cases for term in (case.left, case.right)))}")
        if not api_key:
            raise RuntimeError("--translate requires offline_skill_evaluation profile")
        translations = await module.translate_terms(
            [term for case in cases for term in (case.left, case.right)],
            base_url=base_url,
            api_key=api_key,
            model_name=model_name,
            retries=options.llm_retries,
            profile=llm_profile,
        )
        _progress("中文技能名翻译完成", f"translated_count={len(translations)}")
    _progress("开始 E5 双向 ESCO 召回", f"pair_count={len(cases)} top_k={options.top_k}")
    result = await asyncio.to_thread(
        module.run_esco,
        cases,
        esco,
        encoder,
        options.top_k,
        module.Progress(len(cases)),
        translations=translations,
        cache_path=options.esco_cache,
    )
    rows = [
        row
        for row in result["rows"]
        if any(
            set(item.get("retrieved_for", ())) == {"A", "B"}
            for item in row.get("candidates", ())
        )
    ]
    _progress("ESCO 候选对筛选完成", f"candidate_pair_count={len(rows)}")
    if options.llm_rerank and rows:
        if not api_key:
            raise RuntimeError("--llm-rerank requires offline_skill_evaluation profile")
        _progress(
            "开始 LLM 技能对判定",
            f"pair_count={len(rows)} concurrency={options.llm_concurrency} "
            f"batch_size={options.llm_batch_size}",
        )
        stats = await module.classify_skill_pairs(
            rows,
            base_url=base_url,
            api_key=api_key,
            model_name=model_name,
            concurrency=options.llm_concurrency,
            retries=options.llm_retries,
            batch_size=options.llm_batch_size,
            profile=llm_profile,
        )
        _progress("LLM 技能对判定完成", f"success={stats['success']} failed={stats['failed']}")
    else:
        stats = {"eligible": len(rows), "success": 0, "failed": 0, "requests": 0}
    if not options.llm_rerank:
        raise RuntimeError(
            "refusing to merge from retrieval alone; pass --llm-rerank so only "
            "the paper classifier's EXACT decisions can be applied"
        )
    by_name = {profile.name: profile for profile in profiles}
    exact_pairs = [
        (by_name[row["left"]].skill_id, by_name[row["right"]].skill_id)
        for row in rows
        if row.get("llm_relation") == "EXACT"
    ]
    _progress("论文合并决策生成完成", f"exact_pair_count={len(exact_pairs)}")
    return exact_pairs, {
        **scope_metrics,
        "pair_count": len(cases),
        "candidate_pair_count": len(rows),
        "exact_pair_count": len(exact_pairs),
        "llm": stats,
        "esco_skill_count": len(esco),
        "embedding_cache": str(options.esco_cache),
        "gsm": gsm_metrics,
    }


def _pair_key(left_skill_id: str, right_skill_id: str) -> tuple[str, str]:
    return tuple(sorted((left_skill_id, right_skill_id)))


def _complete_link_groups(
    skill_ids: AbstractSet[str],
    exact_pairs: Sequence[tuple[str, str]],
) -> tuple[tuple[str, ...], ...]:
    """Build merge groups without inferring unchecked transitive edges."""
    pair_set: set[tuple[str, str]] = set()
    for left, right in exact_pairs:
        if left == right or left not in skill_ids or right not in skill_ids:
            raise ValueError(f"invalid EXACT skill pair: {left} / {right}")
        pair_set.add(_pair_key(left, right))

    parent = {skill_id: skill_id for skill_id in skill_ids}
    members = {skill_id: {skill_id} for skill_id in skill_ids}

    def find(skill_id: str) -> str:
        root = skill_id
        while parent[root] != root:
            root = parent[root]
        while parent[skill_id] != skill_id:
            previous = parent[skill_id]
            parent[skill_id] = root
            skill_id = previous
        return root

    for left, right in sorted(pair_set):
        left_root = find(left)
        right_root = find(right)
        if left_root == right_root:
            continue
        if not all(
            _pair_key(left_member, right_member) in pair_set
            for left_member in members[left_root]
            for right_member in members[right_root]
        ):
            continue
        preferred_root = min(left_root, right_root)
        other_root = right_root if preferred_root == left_root else left_root
        parent[other_root] = preferred_root
        members[preferred_root] |= members.pop(other_root)

    return tuple(
        sorted(
            (
                tuple(sorted(group))
                for group in members.values()
                if len(group) > 1
            ),
            key=lambda group: group,
        )
    )


def _paper_canonical_key(profile: Any) -> tuple[int, int, str, str]:
    return (
        -_SKILL_STATUS_PRIORITY.get(str(profile.status), 0),
        -len(profile.observations),
        str(profile.normalized_name),
        str(profile.skill_id),
    )


def _write_paper_report(path: Path, result: dict[str, Any]) -> None:
    gsm = result.get("gsm") or {"enabled": False}
    lines = [
        "# Paper skill merge E2E",
        "",
        f"- Execution mode: `{result.get('mode', 'pipeline')}`",
        f"- Skill snapshot: `{result.get('skill_snapshot', '')}`",
        f"- Active skills: `{result.get('skill_count', 0)}`",
        f"- Resolution scope: `{result.get('resolution_scope', 'full')}`",
        f"- Focus skills: `{result.get('focus_skill_count', '')}`",
        f"- Global full pairs: `{result.get('full_pair_count', 0)}`",
        f"- Scope pairs before GSM: `{result.get('evaluated_pair_count', 0)}`",
        f"- Pair count sent to paper retrieval: `{result.get('pair_count', 0)}`",
        f"- ESCO candidate pairs: `{result.get('candidate_pair_count', 0)}`",
        f"- EXACT pairs: `{result.get('exact_pair_count', 0)}`",
        f"- PostgreSQL merge groups: `{len(result.get('merges', []))}`",
        "",
        "## GSM pre-filter",
        "",
        f"- Enabled: `{gsm.get('enabled', False)}`",
    ]
    if gsm.get("enabled"):
        lines.extend(
            [
                f"- Full skill pairs: `{gsm.get('full_pair_count', 0)}`",
                f"- Retained pairs: `{gsm.get('retained_pair_count', 0)}`",
                f"- Reduction ratio: `{float(gsm.get('reduction_ratio', 0.0)):.4f}`",
                f"- Pruning: `{gsm.get('pruning', {})}`",
                f"- Train gold matched: `{gsm.get('matched_train_gold', 0)}`",
            ]
        )
        gold = gsm.get("gold_evaluation")
        if isinstance(gold, dict):
            lines.extend(
                [
                    "",
                    "### GSM gold evaluation",
                    "",
                    f"- Precision: `{float(gold.get('blocking_precision', 0.0)):.4f}`",
                    f"- Recall: `{float(gold.get('blocking_recall', 0.0)):.4f}`",
                    f"- F1: `{float(gold.get('blocking_f1', 0.0)):.4f}`",
                ]
            )
    lines.extend(
        [
            "",
            "## LLM and persistence",
            "",
            f"- LLM stats: `{result.get('llm', {})}`",
            f"- Embedding cache: `{result.get('embedding_cache', '')}`",
            "",
            "> GSM only reduces the pair set entering E5/ESCO retrieval. Final merge decisions still require the paper LLM classifier to return `EXACT`.",
            "",
        ]
    )
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text("\n".join(lines), encoding="utf-8")


async def _apply_paper_merges(settings: Any, task_id: str) -> dict[str, Any]:
    assert _OPTIONS is not None
    _progress("开始替代规则技能解析", f"task_id={task_id}")
    engine = create_postgres_engine(settings)
    factory = create_postgres_session_factory(engine, workspace_id=DEFAULT_WORKSPACE_ID)
    try:
        async with factory() as session:
            resolution_repository = SkillResolutionRepository(session)
            profiles = await resolution_repository.load_profiles()
            focus_skill_ids = (
                await resolution_repository.skill_ids_for_import_tasks((task_id,))
            )
        active_skill_ids = {profile.skill_id for profile in profiles}
        focus_skill_ids = frozenset(focus_skill_ids & active_skill_ids)
        _progress(
            "技能画像加载完成",
            f"active_skills={len(profiles)} focus_skills={len(focus_skill_ids)}",
        )
        if _OPTIONS.skill_snapshot_output is not None and profiles:
            _write_skill_snapshot(
                _OPTIONS.skill_snapshot_output,
                profiles,
                source={
                    "mode": "pipeline",
                    "task_id": task_id,
                    "workspace_id": DEFAULT_WORKSPACE_ID,
                },
                focus_skill_ids=focus_skill_ids,
            )
        pairs, metrics = await _paper_candidates(
            _load_paper_module(),
            profiles,
            _OPTIONS,
            focus_skill_ids=focus_skill_ids,
        )
        profile_by_id = {profile.skill_id: profile for profile in profiles}
        groups = _complete_link_groups(set(profile_by_id), pairs)
        _progress(
            "技能完整链接合并完成",
            f"exact_pairs={len(pairs)} groups={len(groups)}",
        )

        merges: list[dict[str, Any]] = []
        async with factory() as session:
            repository = SkillRepository(session)
            outbox = OutboxRepository(session)
            for members in groups:
                target = min(
                    members,
                    key=lambda skill_id: _paper_canonical_key(
                        profile_by_id[skill_id]
                    ),
                )
                sources = sorted(skill_id for skill_id in members if skill_id != target)
                stats = await repository.merge_skills(
                    target_skill_id=target,
                    merged_skill_ids=sources,
                )
                outbox.enqueue_skill_merged(
                    target_skill_id=target,
                    merged_skill_ids=sources,
                    reason="paper_bidirectional_e5_esco_exact",
                )
                _progress(
                    "技能合并已写入 PostgreSQL",
                    f"target={target} sources={len(sources)}",
                )
                merges.append({
                    "target_skill_id": target,
                    "merged_skill_ids": sources,
                    "migrated_alias_count": stats.migrated_alias_count,
                    "migrated_relation_count": stats.migrated_relation_count,
                    "migrated_evidence_count": stats.migrated_evidence_count,
                    "collapsed_relation_count": stats.collapsed_relation_count,
                })
            event = await session.scalar(
                select(OutboxEvent)
                .where(
                    OutboxEvent.event_type == OutboxEventType.SKILL_RESOLUTION_REQUESTED.value,
                    OutboxEvent.aggregate_type == "import_task",
                    OutboxEvent.aggregate_id == task_id,
                )
                .order_by(OutboxEvent.created_at.desc())
                .limit(1)
            )
            if event is not None:
                event.status = OutboxStatus.PROCESSED.value
                event.processed_at = datetime.now(UTC)
                event.locked_by = None
                event.locked_until = None
            else:
                raise RuntimeError(
                    f"skill resolution outbox event not found for task_id={task_id}"
                )
            await session.commit()
        _progress("技能合并事务提交完成", f"merge_count={len(merges)}")
        result = {
            "task_id": task_id,
            "status": "processed",
            "mode": "pipeline",
            "skill_snapshot": (
                str(_OPTIONS.skill_snapshot_output)
                if _OPTIONS.skill_snapshot_output is not None
                else ""
            ),
            **metrics,
            "merges": merges,
        }
        _OPTIONS.output.parent.mkdir(parents=True, exist_ok=True)
        _OPTIONS.output.write_text(json.dumps(result, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
        _write_paper_report(_OPTIONS.report, result)
        _progress("论文合并报告已写入", f"path={_OPTIONS.output}")
        print(f"[paper-skill-merge] exact_pairs={len(pairs)} merges={len(merges)}")
        return result
    finally:
        await engine.dispose()


async def _run_skill_snapshot_reuse() -> int:
    assert _OPTIONS is not None
    if _OPTIONS.skill_snapshot is None:
        raise SystemExit("reuse 模式必须通过 --skill-snapshot 提供技能画像快照")
    if _OPTIONS.skill_snapshot_output is not None:
        raise SystemExit("reuse 模式不能同时使用 --skill-snapshot-output")

    started = datetime.now(UTC)
    profiles = _load_skill_snapshot(_OPTIONS.skill_snapshot)
    focus_skill_ids = _load_snapshot_focus_skill_ids(
        _OPTIONS.skill_snapshot,
        profiles,
    )
    _progress(
        "复用 JD 技能画像快照",
        f"path={_OPTIONS.skill_snapshot} active_skills={len(profiles)} "
        f"focus_skills={None if focus_skill_ids is None else len(focus_skill_ids)}",
    )
    pairs, metrics = await _paper_candidates(
        _load_paper_module(),
        profiles,
        _OPTIONS,
        focus_skill_ids=focus_skill_ids,
    )
    result = {
        "format": "artifex-paper-skill-merge-reuse-v1",
        "mode": "skill_snapshot_reuse",
        "status": "succeeded",
        "started_at": started.isoformat(),
        "finished_at": datetime.now(UTC).isoformat(),
        "skill_snapshot": str(_OPTIONS.skill_snapshot),
        "persistence": {
            "applied": False,
            "reason": "reuse 模式只复用 JD 技能画像并测试论文候选/LLM 判定，不修改 PostgreSQL",
        },
        **metrics,
        "merges": [],
        "exact_pair_count": len(pairs),
    }
    _OPTIONS.output.parent.mkdir(parents=True, exist_ok=True)
    _OPTIONS.output.write_text(
        json.dumps(result, ensure_ascii=False, indent=2) + "\n",
        encoding="utf-8",
    )
    _write_paper_report(_OPTIONS.report, result)
    _progress(
        "技能快照复用测试完成",
        f"exact_pair_count={len(pairs)} output={_OPTIONS.output}",
    )
    return 0


async def _disabled_rule_worker(self: Any) -> None:
    """Keep the app lifecycle alive without consuming skill-resolution events."""
    await self._stop_event.wait()


def _parse_args(argv: Sequence[str]) -> tuple[PaperOptions, list[str]]:
    parser = argparse.ArgumentParser(add_help=False)
    parser.add_argument("-h", "--help", action="help")
    parser.add_argument("--esco-csv", type=Path, required=True)
    parser.add_argument("--esco-cache", type=Path, default=DEFAULT_ESCO_CACHE)
    parser.add_argument("--model-path", type=Path, required=True)
    parser.add_argument("--batch-size", type=int, default=8, help="E5 embedding batch size")
    parser.add_argument(
        "--device",
        choices=("cpu", "mps", "gpu"),
        default="cpu",
        help="E5 inference device; use mps on Apple Silicon or gpu with CUDA",
    )
    parser.add_argument("--top-k", type=int, default=40)
    parser.add_argument("--llm-rerank", action=argparse.BooleanOptionalAction, default=True)
    parser.add_argument("--translate", action="store_true")
    parser.add_argument("--llm-concurrency", type=int, default=2)
    parser.add_argument(
        "--llm-batch-size",
        type=int,
        default=_llm_batch_size_from_env(_read_env(ROOT / ".env")),
        help=f"LLM pair batch size; defaults to {LLM_BATCH_SIZE_ENV} or 16",
    )
    parser.add_argument("--llm-retries", type=int, default=2)
    parser.add_argument("--paper-output", type=Path, default=DEFAULT_PAPER_OUTPUT)
    parser.add_argument("--paper-report", type=Path, default=DEFAULT_PAPER_REPORT)
    parser.add_argument(
        "--skill-snapshot",
        type=Path,
        help="reuse 模式读取的 JD 技能画像快照；不会再次导入或解析 JD",
    )
    parser.add_argument(
        "--skill-snapshot-output",
        type=Path,
        help="pipeline 模式在论文合并前保存的 JD 技能画像快照",
    )
    parser.add_argument("--max-skills", type=int, default=200)
    parser.add_argument(
        "--gsm",
        action=argparse.BooleanOptionalAction,
        default=True,
        help="apply GSM supervised blocking before E5/ESCO candidate retrieval",
    )
    parser.add_argument("--gsm-train-input", type=Path, default=DEFAULT_GSM_TRAIN_INPUT)
    parser.add_argument("--gsm-train-gold", type=Path, default=DEFAULT_GSM_TRAIN_GOLD)
    parser.add_argument("--gsm-top-n", type=int, default=20)
    parser.add_argument("--gsm-threshold", type=float, default=0.50)
    parser.add_argument("--gsm-pruning", choices=("topn", "threshold", "both"), default="topn")
    parser.add_argument("--gsm-merge-gold", type=Path)
    options, pipeline_args = parser.parse_known_args(list(argv))
    if (
        options.batch_size < 1
        or options.top_k < 1
        or options.llm_concurrency < 1
        or not 1 <= options.llm_batch_size <= 32
        or options.llm_retries < 0
    ):
        parser.error("batch/top-k/concurrency/llm-batch-size must be positive and retries must be non-negative")
    if options.max_skills < 2:
        parser.error("--max-skills must be at least 2")
    if options.gsm_top_n < 1 or not 0 <= options.gsm_threshold <= 1:
        parser.error("--gsm-top-n must be positive and --gsm-threshold must be between 0 and 1")
    return PaperOptions(
        esco_csv=options.esco_csv.resolve(), esco_cache=options.esco_cache.resolve(),
        model_path=options.model_path.resolve(), batch_size=options.batch_size,
        device=options.device, top_k=options.top_k, llm_rerank=options.llm_rerank,
        translate=options.translate, llm_concurrency=options.llm_concurrency,
        llm_batch_size=options.llm_batch_size,
        llm_retries=options.llm_retries, output=options.paper_output.resolve(),
        report=options.paper_report.resolve(),
        max_skills=options.max_skills,
        gsm_enabled=options.gsm,
        gsm_train_input=options.gsm_train_input.resolve(),
        gsm_train_gold=options.gsm_train_gold.resolve(),
        gsm_top_n=options.gsm_top_n,
        gsm_threshold=options.gsm_threshold,
        gsm_pruning=options.gsm_pruning,
        gsm_merge_gold=options.gsm_merge_gold.resolve() if options.gsm_merge_gold else None,
        skill_snapshot=options.skill_snapshot.resolve() if options.skill_snapshot else None,
        skill_snapshot_output=(
            options.skill_snapshot_output.resolve()
            if options.skill_snapshot_output
            else None
        ),
    ), pipeline_args


def main(argv: Sequence[str] | None = None) -> int:
    global _OPTIONS
    _OPTIONS, pipeline_args = _parse_args(list(argv or os.sys.argv[1:]))
    _validate_paper_inputs(_OPTIONS)
    _progress("论文模型、ESCO 和 LLM 配置校验完成")
    _progress("参数解析完成")
    if pipeline_args and pipeline_args[0] == "reuse":
        if len(pipeline_args) != 1:
            raise SystemExit("reuse 模式不接受 pipeline 的输入参数")
        _progress("开始执行技能画像快照复用测试（跳过 JD 导入与解析）")
        return int(asyncio.run(_run_skill_snapshot_reuse()))
    if pipeline_args and pipeline_args[0] == "pipeline":
        pipeline_args = pipeline_args[1:]
    elif pipeline_args and pipeline_args[0] != "--input":
        raise SystemExit("only the pipeline mode is supported")
    os.environ["ARTIFEX_EMBEDDED_WORKERS_ENABLED"] = "true"
    _progress("已强制启用本次 E2E 所需的内嵌 Worker")
    from artifex.ontology.skill_resolution_worker import SkillResolutionWorker

    SkillResolutionWorker.run = _disabled_rule_worker
    _progress("已停用本进程内规则技能 Worker")
    pipeline = _load_sibling_tool(
        "run_extraction_e2e.py",
        "artifex_pipeline_e2e_runner",
    )

    async def paper_wait(settings: Any, task_id: str, **_: Any) -> dict[str, Any]:
        return await _apply_paper_merges(settings, task_id)

    pipeline.wait_for_skill_resolution_outbox = paper_wait
    _progress("开始执行 ARTIFEX 原有导入、发布和图谱 E2E")
    return int(pipeline.pipeline_main(pipeline_args))


if __name__ == "__main__":
    raise SystemExit(main())
