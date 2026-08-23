"""将全量技能对阻断与 GSM 风格的有监督元阻断器进行基准比较。

这是一个离线实验，不会调用数据库、LLM，也不会合并技能。基线是完整的
技能对全集。实验根据金标准标签训练小型概率技能对分类器，为每个基线技能
对评分，并通过按节点保留 Top-N（类似 RCNP）或概率阈值（类似 BLAST）
裁剪得分最低的技能对。

示例（在 backend/ 目录下运行）：

    uv run python tools/benchmark_gsm_skill_blocking.py \
      --input ..\\测试集\\test_input.jsonl \
      --gold ..\\测试集\\test_gold.jsonl \
      --train-input ..\\测试集\\dev_input.jsonl \
      --train-gold ..\\测试集\\dev_gold.jsonl \
      --top-n 20 --threshold 0.50 --pruning topn \
      --output evaluation\\gsm_blocking_test.json \
      --report evaluation\\gsm_blocking_test.md
"""

from __future__ import annotations

import argparse
import json
import math
import time
import tracemalloc
import unicodedata
from dataclasses import dataclass
from pathlib import Path
from typing import Iterable

import numpy as np


ROOT = Path(__file__).resolve().parents[1]
DEFAULT_INPUT = ROOT.parent / "测试集" / "test_input.jsonl"
DEFAULT_GOLD = ROOT.parent / "测试集" / "test_gold.jsonl"


@dataclass(frozen=True, slots=True)
class Pair:
    left: int
    right: int


@dataclass(frozen=True, slots=True)
class GoldPair:
    left: str
    right: str
    label: int


class Progress:
    def __init__(self, total: int, label: str) -> None:
        self.total = max(total, 1)
        self.label = label
        self.last = -1
        self.step = max(self.total // 100, 1)

    def update(self, current: int) -> None:
        if current != self.total and current - self.last < self.step:
            return
        self.last = current
        width = 28
        ratio = min(max(current / self.total, 0.0), 1.0)
        filled = int(width * ratio)
        print(
            f"\r[{('#' * filled) + ('.' * (width - filled))}] "
            f"{current}/{self.total}  {self.label}",
            end="",
            flush=True,
        )
        if current >= self.total:
            print(flush=True)


def load_jsonl(path: Path) -> list[dict[str, object]]:
    rows: list[dict[str, object]] = []
    with path.open(encoding="utf-8") as stream:
        for line_number, line in enumerate(stream, 1):
            if not line.strip():
                continue
            value = json.loads(line)
            if not isinstance(value, dict):
                raise ValueError(f"{path}:{line_number} must be a JSON object")
            rows.append(value)
    return rows


def load_gold(path: Path) -> list[GoldPair]:
    result: list[GoldPair] = []
    for row in load_jsonl(path):
        left = row.get("term_a")
        right = row.get("term_b")
        label = row.get("label")
        if not isinstance(left, str) or not isinstance(right, str):
            raise ValueError(f"gold row is missing term_a/term_b: {row}")
        if label not in (0, 1):
            raise ValueError(f"gold label must be 0 or 1: {row}")
        result.append(GoldPair(left, right, int(label)))
    return result


def normalize(value: str) -> str:
    value = unicodedata.normalize("NFKC", value).casefold().strip()
    return "".join(value.split())


def blocks_for(value: str) -> frozenset[str]:
    normalized = normalize(value)
    if not normalized:
        return frozenset()
    blocks = {f"exact:{normalized}"}
    blocks.update(f"char3:{normalized[i:i + 3]}" for i in range(max(len(normalized) - 2, 1)))
    tokens = [token for token in value.casefold().replace("_", " ").split() if token]
    blocks.update(f"token:{token}" for token in tokens)
    return frozenset(blocks)


def pair_key(left: str, right: str) -> tuple[str, str]:
    return tuple(sorted((normalize(left), normalize(right))))


def unique_terms(rows: Iterable[dict[str, object]]) -> list[str]:
    values: dict[str, str] = {}
    for row in rows:
        for field in ("term_a", "term_b"):
            value = row.get(field)
            if isinstance(value, str) and value.strip():
                values.setdefault(normalize(value), value)
    return [values[key] for key in sorted(values)]


def full_pairs(term_count: int) -> list[Pair]:
    return [
        Pair(left, right)
        for left in range(term_count)
        for right in range(left + 1, term_count)
    ]


def build_features(terms: list[str], pairs: list[Pair]) -> np.ndarray:
    term_blocks = [blocks_for(term) for term in terms]
    block_frequency: dict[str, int] = {}
    for blocks in term_blocks:
        for block in blocks:
            block_frequency[block] = block_frequency.get(block, 0) + 1

    features = np.zeros((len(pairs), 6), dtype=np.float64)
    progress = Progress(len(pairs), "GSM 特征计算")
    for index, pair in enumerate(pairs, 1):
        left = term_blocks[pair.left]
        right = term_blocks[pair.right]
        shared = left & right
        union = left | right
        weighted_common = sum(
            1.0 / math.log2(2.0 + block_frequency[block]) for block in shared
        )
        left_norm = math.sqrt(len(left)) or 1.0
        right_norm = math.sqrt(len(right)) or 1.0
        compact_left = normalize(terms[pair.left])
        compact_right = normalize(terms[pair.right])
        common_chars = set(compact_left) & set(compact_right)
        char_union = set(compact_left) | set(compact_right)
        features[index - 1] = (
            float(len(shared)),
            weighted_common,
            len(shared) / len(union) if union else 0.0,
            len(shared) / (left_norm * right_norm),
            len(common_chars) / len(char_union) if char_union else 0.0,
            min(len(compact_left), len(compact_right))
            / max(len(compact_left), len(compact_right), 1),
        )
        progress.update(index)
    return features


def labels_for(
    terms: list[str], gold: list[GoldPair], pair_index: dict[tuple[str, str], int]
) -> tuple[np.ndarray, int]:
    labels: list[int] = []
    matched = 0
    for row in gold:
        index = pair_index.get(pair_key(row.left, row.right))
        if index is None:
            continue
        labels.append(row.label)
        matched += 1
    if not labels or not any(label == 1 for label in labels) or not any(label == 0 for label in labels):
        raise ValueError("training gold must contain at least one positive and one negative pair")
    return np.asarray(labels, dtype=np.float64), matched


def train_logistic(features: np.ndarray, labels: np.ndarray) -> tuple[np.ndarray, np.ndarray]:
    """Small dependency-free probabilistic classifier for GSM meta-blocking."""
    mean = features.mean(axis=0)
    scale = features.std(axis=0)
    scale[scale < 1e-9] = 1.0
    x = (features - mean) / scale
    weights = np.zeros(x.shape[1] + 1, dtype=np.float64)
    for _ in range(800):
        logits = weights[0] + x @ weights[1:]
        logits = np.clip(logits, -30.0, 30.0)
        probabilities = 1.0 / (1.0 + np.exp(-logits))
        error = probabilities - labels
        gradient = np.concatenate(([error.mean()], (x.T @ error) / len(labels)))
        weights -= 0.15 * gradient
    return weights, np.vstack((mean, scale))


def predict(features: np.ndarray, model: tuple[np.ndarray, np.ndarray]) -> np.ndarray:
    weights, normalization = model
    mean, scale = normalization
    x = (features - mean) / scale
    logits = np.clip(weights[0] + x @ weights[1:], -30.0, 30.0)
    return 1.0 / (1.0 + np.exp(-logits))


def prune(
    pairs: list[Pair], probabilities: np.ndarray, term_count: int, top_n: int, threshold: float, mode: str
) -> set[int]:
    retained: set[int] = set()
    if mode in {"threshold", "both"}:
        retained.update(index for index, score in enumerate(probabilities) if score >= threshold)
    if mode in {"topn", "both"}:
        per_node: list[list[int]] = [[] for _ in range(term_count)]
        for index, pair in enumerate(pairs):
            per_node[pair.left].append(index)
            per_node[pair.right].append(index)
        progress = Progress(term_count, "GSM Top-N 剪枝")
        for node, indexes in enumerate(per_node, 1):
            indexes.sort(key=lambda index: probabilities[index], reverse=True)
            retained.update(indexes[:top_n])
            progress.update(node)
    return retained


def evaluate(
    pairs: list[Pair], retained: set[int], terms: list[str], gold: list[GoldPair]
) -> dict[str, float | int]:
    pair_index = {pair_key(terms[p.left], terms[p.right]): index for index, p in enumerate(pairs)}
    positive = [pair_index[pair_key(row.left, row.right)] for row in gold if row.label == 1 and pair_key(row.left, row.right) in pair_index]
    negative = [pair_index[pair_key(row.left, row.right)] for row in gold if row.label == 0 and pair_key(row.left, row.right) in pair_index]
    true_positive = sum(index in retained for index in positive)
    false_positive = sum(index in retained for index in negative)
    labeled_retained = true_positive + false_positive
    precision = true_positive / labeled_retained if labeled_retained else 0.0
    recall = true_positive / len(positive) if positive else 0.0
    return {
        "full_pair_count": len(pairs),
        "retained_pair_count": len(retained),
        "reduction_ratio": 1.0 - len(retained) / len(pairs) if pairs else 0.0,
        "gold_positive_count": len(positive),
        "gold_negative_count": len(negative),
        "gold_positive_retained": true_positive,
        "gold_negative_retained": false_positive,
        "gold_labeled_retained": labeled_retained,
        "blocking_precision": precision,
        "blocking_recall": recall,
        "blocking_f1": 2 * precision * recall / (precision + recall) if precision + recall else 0.0,
    }


def main() -> int:
    parser = argparse.ArgumentParser(description="Benchmark full pairs versus GSM-style supervised meta-blocking")
    parser.add_argument("--input", type=Path, default=DEFAULT_INPUT)
    parser.add_argument("--gold", type=Path, default=DEFAULT_GOLD)
    parser.add_argument("--train-input", type=Path)
    parser.add_argument("--train-gold", type=Path)
    parser.add_argument("--top-n", type=int, default=20)
    parser.add_argument("--threshold", type=float, default=0.50)
    parser.add_argument("--pruning", choices=("topn", "threshold", "both"), default="topn")
    parser.add_argument("--output", type=Path, default=ROOT / "evaluation" / "gsm_blocking.json")
    parser.add_argument("--report", type=Path, default=ROOT / "evaluation" / "gsm_blocking.md")
    args = parser.parse_args()
    if args.top_n < 1 or not 0 <= args.threshold <= 1:
        parser.error("--top-n must be positive and --threshold must be between 0 and 1")

    started = time.perf_counter()
    tracemalloc.start()
    rows = load_jsonl(args.input)
    gold = load_gold(args.gold)
    train_rows = load_jsonl(args.train_input or args.input)
    train_gold = load_gold(args.train_gold or args.gold)
    print(f"[gsm] 输入读取完成: rows={len(rows)}, gold={len(gold)}", flush=True)
    terms = unique_terms(rows)
    pairs = full_pairs(len(terms))
    print(f"[gsm] 全量 pair 生成完成: skills={len(terms)}, pairs={len(pairs)}", flush=True)
    features = build_features(terms, pairs)
    pair_index = {pair_key(terms[p.left], terms[p.right]): i for i, p in enumerate(pairs)}

    train_terms = unique_terms(train_rows)
    train_pairs = full_pairs(len(train_terms))
    train_features = build_features(train_terms, train_pairs)
    train_index = {pair_key(train_terms[p.left], train_terms[p.right]): i for i, p in enumerate(train_pairs)}
    train_labels, matched_train = labels_for(train_terms, train_gold, train_index)
    train_indexes = [train_index[pair_key(row.left, row.right)] for row in train_gold if pair_key(row.left, row.right) in train_index]
    model = train_logistic(train_features[np.asarray(train_indexes)], train_labels)
    print(f"[gsm] GSM 概率模型训练完成: labeled_pairs={matched_train}", flush=True)
    probabilities = predict(features, model)
    retained = prune(pairs, probabilities, len(terms), args.top_n, args.threshold, args.pruning)
    gsm_metrics = evaluate(pairs, retained, terms, gold)
    baseline_metrics = evaluate(pairs, set(range(len(pairs))), terms, gold)
    current, peak = tracemalloc.get_traced_memory()
    tracemalloc.stop()
    elapsed = time.perf_counter() - started
    result = {
        "format": "artifex-gsm-blocking-benchmark-v1",
        "algorithm": "GSM-style supervised meta-blocking",
        "input": str(args.input), "gold": str(args.gold),
        "train_input": str(args.train_input or args.input),
        "train_gold": str(args.train_gold or args.gold),
        "pruning": {"mode": args.pruning, "top_n": args.top_n, "threshold": args.threshold},
        "baseline_full_pairs": baseline_metrics,
        "gsm_blocking": gsm_metrics,
        "timing_seconds": {"total": elapsed},
        "memory_bytes": {"tracemalloc_current": current, "tracemalloc_peak": peak},
        "warning": None if args.train_gold else "训练集与评估集相同，指标仅用于 smoke test，不代表泛化效果",
    }
    args.output.parent.mkdir(parents=True, exist_ok=True)
    args.output.write_text(json.dumps(result, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
    report = [
        "# GSM Blocking 实验报告", "",
        f"- 输入技能数：`{len(terms)}`", f"- 全量 pair：`{len(pairs)}`",
        f"- 剪枝模式：`{args.pruning}`，Top-N=`{args.top_n}`，threshold=`{args.threshold}`", "",
        "| 指标 | 全量 pair 基线 | GSM 过滤后 |", "|---|---:|---:|",
        f"| 候选 pair 数 | {baseline_metrics['retained_pair_count']} | {gsm_metrics['retained_pair_count']} |",
        f"| 候选减少率 | 0.0000 | {gsm_metrics['reduction_ratio']:.4f} |",
        f"| Blocking precision | {baseline_metrics['blocking_precision']:.4f} | {gsm_metrics['blocking_precision']:.4f} |",
        f"| Blocking recall | {baseline_metrics['blocking_recall']:.4f} | {gsm_metrics['blocking_recall']:.4f} |",
        f"| Blocking F1 | {baseline_metrics['blocking_f1']:.4f} | {gsm_metrics['blocking_f1']:.4f} |", "",
        f"- 总耗时：`{elapsed:.4f}s`", f"- 峰值 Python 分配：`{peak} bytes`",
    ]
    if result["warning"]:
        report.extend(["", f"> ⚠️ {result['warning']}"])
    args.report.parent.mkdir(parents=True, exist_ok=True)
    args.report.write_text("\n".join(report) + "\n", encoding="utf-8")
    print(f"[gsm] 报告已写入: {args.report}", flush=True)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
