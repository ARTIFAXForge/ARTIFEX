"""Run the two-pass LLM judge against production-like matching outputs.

The command reads only ``inputs/*.jsonl`` and a subject prediction file.  It
does not read ``expected/`` and writes a complete result even when the gate
fails.  Use ``--allow-fail`` only for diagnostics; the default exit code is a
93%+ acceptance gate.

Example (from ``backend/``)::

    uv run python tools/run_matching_judge.py \
      --dataset-dir ../data/gold/competition_acceptance_v1 \
      --predictions ../data/gold/competition_acceptance_v1/examples/semantic_equivalent_predictions/matching_predictions.jsonl \
      --output-dir ../artifacts/evaluation/matching-judge/run-001
"""

from __future__ import annotations

import argparse
import asyncio
from datetime import UTC, datetime
import json
from pathlib import Path
import sys
from typing import Any

from pydantic import SecretStr

from artifex.core.reasoning import ReasoningEffort
from artifex.core.files import atomic_text_writer
from artifex.core.settings import LLMProfileSettings, Settings
from artifex.evaluation.dataset_io import fingerprint_file, write_json
from artifex.evaluation.matching_judge import (
    MATCHING_JUDGE_PROMPT_VERSION,
    MATCHING_JUDGE_SCHEMA_VERSION,
    MATCHING_JUDGE_STRATEGY_VERSION,
    MatchingJudge,
    MatchingJudgeCaseResult,
    MatchingJudgeRunner,
)
from artifex.evaluation.matching_judge_dataset import (
    build_matching_judge_cases,
    load_matching_predictions,
)
from artifex.llm import create_llm_runtime


def parse_args(argv: list[str] | None = None) -> argparse.Namespace:
    parser = argparse.ArgumentParser(
        description="使用独立两阶段 LLM Judge 审计人岗匹配结果"
    )
    parser.add_argument(
        "--dataset-dir",
        type=Path,
        required=True,
        help="包含 inputs/jd_cases.jsonl、resume_cases.jsonl、matching_cases.jsonl 的目录",
    )
    parser.add_argument(
        "--predictions",
        type=Path,
        required=True,
        help="系统匹配输出 JSONL（case_id + prediction 或直接输出字段）",
    )
    parser.add_argument("--output-dir", type=Path, required=True)
    parser.add_argument("--limit", type=int, help="只跑前 N 个 case（仅用于开发/诊断）")
    parser.add_argument(
        "--concurrency",
        type=int,
        default=4,
        help="Judge 并发数，默认 4",
    )
    parser.add_argument(
        "--judge-retries",
        type=int,
        default=None,
        help="结构化输出修复重试次数；省略时使用 runtime 默认值",
    )
    parser.add_argument(
        "--timeout-seconds",
        type=float,
        default=None,
        help="单 case 两次 Judge 调用的总超时",
    )
    parser.add_argument(
        "--allow-fail",
        action="store_true",
        help="即使 93%%+ 门禁失败也返回 0；只建议用于诊断",
    )
    parser.add_argument(
        "--endpoint",
        help="一次性 direct route 的 OpenAI-compatible endpoint；需配合 --api-key-stdin 和 --model",
    )
    parser.add_argument(
        "--model",
        help="一次性 direct route 的模型名，例如 mimo-v2.5",
    )
    parser.add_argument(
        "--api-key-stdin",
        action="store_true",
        help="从 stdin 读取一次性 API key；不写入文件或日志",
    )
    parser.add_argument(
        "--reasoning-effort",
        choices=tuple(item.value for item in ReasoningEffort),
        help="direct route 的 reasoning 档位；MiMo 建议 low，默认 off",
    )
    parser.add_argument(
        "--max-output-tokens",
        type=int,
        default=8192,
        help="direct route 的单次输出上限，默认 8192",
    )
    return parser.parse_args(argv)


async def _run(args: argparse.Namespace) -> int:
    if args.limit is not None and args.limit < 1:
        print("--limit 必须大于等于 1", file=sys.stderr)
        return 2
    if args.concurrency < 1:
        print("--concurrency 必须大于等于 1", file=sys.stderr)
        return 2
    direct_flags = args.endpoint or args.model or args.api_key_stdin
    if direct_flags and not (args.endpoint and args.model and args.api_key_stdin):
        print("direct route 必须同时提供 --endpoint、--model、--api-key-stdin", file=sys.stderr)
        return 2
    if args.max_output_tokens < 1:
        print("--max-output-tokens 必须大于等于 1", file=sys.stderr)
        return 2

    predictions = load_matching_predictions(args.predictions)
    cases = build_matching_judge_cases(
        args.dataset_dir,
        args.predictions,
        limit=args.limit,
    )
    runtime = _create_runtime(args)
    try:
        judge = MatchingJudge(
            runtime,
            retries=args.judge_retries,
            timeout_seconds=args.timeout_seconds,
        )
        runner = MatchingJudgeRunner(judge, concurrency=args.concurrency)
        summary, results = await runner.run(cases)
        args.output_dir.mkdir(parents=True, exist_ok=True)
        _write_results(args.output_dir / "judge_results.jsonl", results)
        write_json(args.output_dir / "summary.json", summary.to_dict())
        write_json(
            args.output_dir / "run_context.json",
            _run_context(
                args,
                predictions=predictions,
                runtime=runtime,
                case_count=len(cases),
            ),
        )
        print(
            json.dumps(
                {
                    "total_cases": summary.total_cases,
                    "judge_level_accuracy": summary.judge_level_accuracy,
                    "macro_f1": summary.macro_f1,
                    "evidence_grounded_rate": summary.evidence_grounded_rate,
                    "quality_pass_rate": summary.quality_pass_rate,
                    "failed_cases": summary.failed_cases,
                    "passed": summary.passed,
                    "output_dir": str(args.output_dir),
                },
                ensure_ascii=False,
            )
        )
        return 0 if summary.passed or args.allow_fail else 1
    finally:
        await runtime.close()


def _create_runtime(args: argparse.Namespace) -> Any:
    if args.api_key_stdin:
        api_key = sys.stdin.readline().strip()
        if not api_key:
            raise ValueError("--api-key-stdin 未读取到非空 API key")
        endpoint = str(args.endpoint).rstrip("/")
        model = str(args.model).strip()
        profile = LLMProfileSettings(
            profile_id="matching-judge-direct",
            provider_id="mimo" if "xiaomimimo.com" in endpoint else "direct",
            catalog_model_id=model,
            name="matching judge direct route",
            api="openai-completions",
            base_url=endpoint,
            api_key=SecretStr(api_key),
            model=model,
            timeout_seconds=180,
            max_retries=0,
            temperature=0,
            request_max_output_tokens=args.max_output_tokens,
            route_config_version="matching-judge-direct/1.0",
            reasoning_effort=ReasoningEffort(
                args.reasoning_effort or ReasoningEffort.OFF.value
            ),
        )
        return create_llm_runtime(profile)
    settings = Settings()
    return create_llm_runtime(settings, scenario="agent_eval_judge")


def _write_results(
    path: Path,
    results: tuple[MatchingJudgeCaseResult, ...],
) -> None:
    with atomic_text_writer(path) as stream:
        for result in results:
            stream.write(result.model_dump_json(exclude_none=False))
            stream.write("\n")


def _run_context(
    args: argparse.Namespace,
    *,
    predictions: dict[str, dict[str, Any]],
    runtime: Any,
    case_count: int,
) -> dict[str, Any]:
    input_paths = {
        name: args.dataset_dir / "inputs" / name
        for name in (
            "jd_cases.jsonl",
            "resume_cases.jsonl",
            "matching_cases.jsonl",
        )
    }
    algorithm_versions = sorted(
        {
            str(value.get("algorithm_version"))
            for value in predictions.values()
            if isinstance(value.get("algorithm_version"), str)
        }
    )
    return {
        "created_at": datetime.now(UTC).isoformat(),
        "dataset_dir": str(args.dataset_dir.resolve()),
        "dataset_inputs": {
            name: {
                "path": str(path.resolve()),
                "sha256": fingerprint_file(path),
            }
            for name, path in input_paths.items()
        },
        "subject_predictions": {
            "path": str(args.predictions.resolve()),
            "sha256": fingerprint_file(args.predictions),
            "case_count": len(predictions),
            "evaluated_case_count": case_count,
            "algorithm_versions": algorithm_versions,
        },
        "judge": {
            "schema_version": MATCHING_JUDGE_SCHEMA_VERSION,
            "strategy_version": MATCHING_JUDGE_STRATEGY_VERSION,
            "prompt_version": MATCHING_JUDGE_PROMPT_VERSION,
            "model": getattr(runtime, "model_name", None),
            "provider": getattr(runtime, "provider", None),
            "endpoint_hostname": getattr(runtime, "endpoint_hostname", None),
            "route_config_version": getattr(runtime, "route_config_version", None),
            "concurrency": args.concurrency,
            "timeout_seconds": args.timeout_seconds,
            "reasoning_effort": args.reasoning_effort or "configured_default",
            "max_output_tokens": args.max_output_tokens,
        },
        "human_review_used": False,
        "expected_gold_loaded": False,
        "holdout_policy": "inputs_and_subject_output_only; expected_not_loaded",
    }


def main(argv: list[str] | None = None) -> int:
    return asyncio.run(_run(parse_args(argv)))


if __name__ == "__main__":
    raise SystemExit(main())
