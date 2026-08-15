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
"""

from __future__ import annotations

import argparse
import asyncio
from collections import defaultdict
from dataclasses import dataclass
from datetime import UTC, datetime
import importlib
import importlib.util
import json
import os
from pathlib import Path
import sys
from typing import Any, Sequence

from sqlalchemy import select

from artifex.models.base import DEFAULT_WORKSPACE_ID
from artifex.models.outbox import OutboxEvent, OutboxEventType, OutboxStatus
from artifex.storage.postgres import create_postgres_engine, create_postgres_session_factory
from artifex.storage.postgres.outbox import OutboxRepository
from artifex.storage.postgres.skill_resolution import SkillResolutionRepository
from artifex.storage.postgres.skills import SkillRepository


ROOT = Path(__file__).resolve().parents[1]
DEFAULT_ESCO_CACHE = ROOT / "evaluation" / "esco_e5_passages.npz"
DEFAULT_PAPER_OUTPUT = ROOT / "evaluation" / "paper_merge_e2e_results.json"
DEFAULT_PAPER_REPORT = ROOT / "evaluation" / "paper_merge_e2e_report.md"
DEFAULT_GSM_TRAIN_INPUT = ROOT.parent / "测试集" / "dev_input.jsonl"
DEFAULT_GSM_TRAIN_GOLD = ROOT.parent / "测试集" / "dev_gold.jsonl"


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
    env = _read_env(ROOT / ".env")
    if options.llm_rerank or options.translate:
        if not _env_value(env, "ARTIFEX_LLM_API_KEY"):
            raise SystemExit(
                "论文技能判定需要 ARTIFEX_LLM_API_KEY；请配置 backend/.env"
            )


async def _paper_candidates(
    module: Any,
    profiles: tuple[Any, ...],
    options: PaperOptions,
) -> tuple[list[tuple[str, str]], dict[str, Any]]:
    _progress("技能快照读取完成", f"active_skills={len(profiles)}")
    if len(profiles) > options.max_skills:
        raise RuntimeError(
            f"active skill count {len(profiles)} exceeds --max-skills={options.max_skills}; "
            "refuse an accidental quadratic E5 run"
        )
    names = [profile.name for profile in profiles]
    if len(set(names)) != len(names):
        raise RuntimeError(
            "active skills contain duplicate display names; paper E2E refuses "
            "to map LLM rows back to ambiguous skill IDs"
        )
    gsm_metrics: dict[str, Any] = {"enabled": False}
    retained_pair_indexes: set[int] | None = None
    if options.gsm_enabled:
        gsm = _load_gsm_module()
        all_pairs = gsm.full_pairs(len(names))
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
        features = gsm.build_features(names, all_pairs)
        probabilities = gsm.predict(features, model)
        retained_pair_indexes = gsm.prune(
            all_pairs,
            probabilities,
            len(names),
            options.gsm_top_n,
            options.gsm_threshold,
            options.gsm_pruning,
        )
        gsm_metrics = {
            "enabled": True,
            "algorithm": "GSM-style supervised meta-blocking",
            "train_input": str(options.gsm_train_input),
            "train_gold": str(options.gsm_train_gold),
            "matched_train_gold": matched_train,
            "full_pair_count": len(all_pairs),
            "retained_pair_count": len(retained_pair_indexes),
            "reduction_ratio": 1 - len(retained_pair_indexes) / len(all_pairs)
            if all_pairs
            else 0.0,
            "pruning": {
                "mode": options.gsm_pruning,
                "top_n": options.gsm_top_n,
                "threshold": options.gsm_threshold,
            },
        }
        if options.gsm_merge_gold is not None:
            gsm_metrics["gold_evaluation"] = gsm.evaluate(
                all_pairs,
                retained_pair_indexes,
                names,
                gsm.load_gold(options.gsm_merge_gold),
            )

    cases = [
        module.Case(f"{left.skill_id}:{right.skill_id}", left.name, right.name, False)
        for index, left in enumerate(profiles)
        for right in profiles[index + 1 :]
    ]
    if retained_pair_indexes is not None:
        cases = [cases[index] for index in sorted(retained_pair_indexes)]
    if not cases:
        _progress("候选技能对生成完成", "pair_count=0")
        return [], {
            "skill_count": len(profiles),
            "pair_count": len(profiles) * (len(profiles) - 1) // 2,
            "candidate_pair_count": 0,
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
    env = _read_env(ROOT / ".env")
    base_url = _env_value(env, "ARTIFEX_LLM_BASE_URL", "https://api.deepseek.com")
    api_key = _env_value(env, "ARTIFEX_LLM_API_KEY")
    model_name = _env_value(env, "ARTIFEX_LLM_MODEL", "deepseek-chat")
    if options.translate:
        _progress("开始翻译中文技能名", f"term_count={len(set(term for case in cases for term in (case.left, case.right)))}")
        if not api_key:
            raise RuntimeError("--translate requires ARTIFEX_LLM_API_KEY")
        translations = await module.translate_terms(
            [term for case in cases for term in (case.left, case.right)],
            base_url=base_url,
            api_key=api_key,
            model_name=model_name,
            retries=options.llm_retries,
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
            raise RuntimeError("--llm-rerank requires ARTIFEX_LLM_API_KEY")
        _progress("开始 LLM 技能对判定", f"pair_count={len(rows)} concurrency={options.llm_concurrency}")
        stats = await module.classify_skill_pairs(
            rows,
            base_url=base_url,
            api_key=api_key,
            model_name=model_name,
            concurrency=options.llm_concurrency,
            retries=options.llm_retries,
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
        "skill_count": len(profiles),
        "pair_count": len(cases),
        "candidate_pair_count": len(rows),
        "exact_pair_count": len(exact_pairs),
        "llm": stats,
        "esco_skill_count": len(esco),
        "embedding_cache": str(options.esco_cache),
        "gsm": gsm_metrics,
    }


def _write_paper_report(path: Path, result: dict[str, Any]) -> None:
    gsm = result.get("gsm") or {"enabled": False}
    lines = [
        "# Paper skill merge E2E",
        "",
        f"- Active skills: `{result.get('skill_count', 0)}`",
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
            profiles = await SkillResolutionRepository(session).load_profiles()
        _progress("技能画像加载完成", f"active_skills={len(profiles)}")
        pairs, metrics = await _paper_candidates(
            _load_paper_module(), profiles, _OPTIONS
        )
        profile_by_id = {profile.skill_id: profile for profile in profiles}
        parent: dict[str, str] = {profile.skill_id: profile.skill_id for profile in profiles}

        def find(value: str) -> str:
            while parent[value] != value:
                parent[value] = parent[parent[value]]
                value = parent[value]
            return value

        for left, right in pairs:
            left_root, right_root = find(left), find(right)
            if left_root != right_root:
                parent[right_root] = left_root
        _progress("技能并查集合并完成", f"exact_pairs={len(pairs)}")
        groups: dict[str, list[str]] = defaultdict(list)
        for skill_id in parent:
            groups[find(skill_id)].append(skill_id)

        merges: list[dict[str, Any]] = []
        async with factory() as session:
            repository = SkillRepository(session)
            outbox = OutboxRepository(session)
            for members in groups.values():
                if len(members) < 2:
                    continue
                target = min(
                    members,
                    key=lambda skill_id: (
                        -len(profile_by_id[skill_id].observations),
                        profile_by_id[skill_id].normalized_name,
                        skill_id,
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
        result = {"task_id": task_id, "status": "processed", **metrics, "merges": merges}
        _OPTIONS.output.parent.mkdir(parents=True, exist_ok=True)
        _OPTIONS.output.write_text(json.dumps(result, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
        _write_paper_report(_OPTIONS.report, result)
        _progress("论文合并报告已写入", f"path={_OPTIONS.output}")
        print(f"[paper-skill-merge] exact_pairs={len(pairs)} merges={len(merges)}")
        return result
    finally:
        await engine.dispose()


async def _disabled_rule_worker(self: Any) -> None:
    """Keep the app lifecycle alive without consuming skill-resolution events."""
    await self._stop_event.wait()


def _parse_args(argv: Sequence[str]) -> tuple[PaperOptions, list[str]]:
    parser = argparse.ArgumentParser(add_help=False)
    parser.add_argument("-h", "--help", action="help")
    parser.add_argument("--esco-csv", type=Path, required=True)
    parser.add_argument("--esco-cache", type=Path, default=DEFAULT_ESCO_CACHE)
    parser.add_argument("--model-path", type=Path, required=True)
    parser.add_argument("--batch-size", type=int, default=8)
    parser.add_argument("--device", choices=("cpu", "gpu"), default="cpu")
    parser.add_argument("--top-k", type=int, default=40)
    parser.add_argument("--llm-rerank", action=argparse.BooleanOptionalAction, default=True)
    parser.add_argument("--translate", action="store_true")
    parser.add_argument("--llm-concurrency", type=int, default=2)
    parser.add_argument("--llm-retries", type=int, default=2)
    parser.add_argument("--paper-output", type=Path, default=DEFAULT_PAPER_OUTPUT)
    parser.add_argument("--paper-report", type=Path, default=DEFAULT_PAPER_REPORT)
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
    if options.batch_size < 1 or options.top_k < 1 or options.llm_concurrency < 1 or options.llm_retries < 0:
        parser.error("batch/top-k/concurrency must be positive and retries must be non-negative")
    if options.max_skills < 2:
        parser.error("--max-skills must be at least 2")
    if options.gsm_top_n < 1 or not 0 <= options.gsm_threshold <= 1:
        parser.error("--gsm-top-n must be positive and --gsm-threshold must be between 0 and 1")
    return PaperOptions(
        esco_csv=options.esco_csv.resolve(), esco_cache=options.esco_cache.resolve(),
        model_path=options.model_path.resolve(), batch_size=options.batch_size,
        device=options.device, top_k=options.top_k, llm_rerank=options.llm_rerank,
        translate=options.translate, llm_concurrency=options.llm_concurrency,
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
    ), pipeline_args


def main(argv: Sequence[str] | None = None) -> int:
    global _OPTIONS
    _OPTIONS, pipeline_args = _parse_args(list(argv or os.sys.argv[1:]))
    _validate_paper_inputs(_OPTIONS)
    _progress("论文模型、ESCO 和 LLM 配置校验完成")
    _progress("参数解析完成")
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
