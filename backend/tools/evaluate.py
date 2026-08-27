"""运行 XH-202621 三项核心指标的离线语义验收评估。"""

from __future__ import annotations

import argparse
import json
from pathlib import Path
from typing import Sequence

from artifex.evaluation.semantic_acceptance import evaluate_acceptance_package


def _parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(
        description=(
            "根据冻结同义词表、结构化概念和证据编号评估 JD 解析、简历提取与人岗匹配；"
            "不会按 LLM 原始字符串完全一致判分。"
        )
    )
    parser.add_argument(
        "--dataset-dir",
        type=Path,
        required=True,
        help="验收数据集目录（包含 manifest.json、taxonomy.json 和 expected/）",
    )
    parser.add_argument(
        "--predictions-dir",
        type=Path,
        required=True,
        help="预测目录（包含 jd/resume/matching_predictions.jsonl）",
    )
    parser.add_argument(
        "--output",
        type=Path,
        help="可选 JSON 报告输出路径",
    )
    parser.add_argument(
        "--unmapped-diagnostics-output",
        type=Path,
        help="可选 JSONL 输出路径，写出被自动计为错误的未映射非空表述",
    )
    parser.add_argument(
        "--allow-fail",
        action="store_true",
        help="指标未达门槛时仍返回退出码 0，仅用于诊断",
    )
    return parser


def main(argv: Sequence[str] | None = None) -> int:
    args = _parser().parse_args(argv)
    report = evaluate_acceptance_package(
        args.dataset_dir.resolve(),
        args.predictions_dir.resolve(),
    )
    encoded = json.dumps(report, ensure_ascii=False, indent=2, sort_keys=True)
    if args.output is not None:
        output = args.output.resolve()
        output.parent.mkdir(parents=True, exist_ok=True)
        output.write_text(encoded + "\n", encoding="utf-8")
    if args.unmapped_diagnostics_output is not None:
        diagnostics_output = args.unmapped_diagnostics_output.resolve()
        diagnostics_output.parent.mkdir(parents=True, exist_ok=True)
        diagnostics_output.write_text(
            "".join(
                json.dumps(item, ensure_ascii=False, sort_keys=True) + "\n"
                for item in report["unmapped_diagnostics"]
            ),
            encoding="utf-8",
        )
    print(encoded)
    return 0 if report["passed"] or args.allow_fail else 1


if __name__ == "__main__":
    raise SystemExit(main())
