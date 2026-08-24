"""Offline benchmark support for job-skill evolution detection.

The benchmark is deliberately separate from the production detector.  A compact
JSON specification defines latent skill-share changes, operational gold labels,
fixed random seeds, and scenario groups.  This module materializes deterministic
binomial observations, runs one or more detector profiles on exactly the same
observations, and reports classification and false-positive metrics.

The gold label means "ARTIFEX should report this change with the available
evidence".  It is not a claim that synthetic observations establish an external
labour-market truth.
"""

from __future__ import annotations

from collections import Counter
from collections.abc import Mapping, Sequence
from dataclasses import dataclass
from hashlib import sha256
import json
from pathlib import Path
import random
from typing import Literal, cast

from artifex.evolution.pipeline import diff_skill_profile
from artifex.evolution.schema import JobSkillTimeline, SkillShare


ChangeLabel = Literal[
    "added",
    "removed",
    "strengthened",
    "weakened",
    "stable",
]
CHANGE_LABELS: tuple[ChangeLabel, ...] = (
    "added",
    "removed",
    "strengthened",
    "weakened",
    "stable",
)
_CHANGE_LABEL_SET = frozenset(CHANGE_LABELS)


@dataclass(frozen=True, slots=True)
class SkillTemplate:
    key: str
    label: ChangeLabel
    early_probability: float
    recent_probability: float
    copies: int


@dataclass(frozen=True, slots=True)
class EvaluationScenario:
    scenario_id: str
    category: str
    description: str
    early_total: int
    recent_total: int
    replicates: int
    skills: tuple[SkillTemplate, ...]


@dataclass(frozen=True, slots=True)
class EvaluationDataset:
    schema_version: str
    base_seed: int
    gold_policy: Mapping[str, object]
    scenarios: tuple[EvaluationScenario, ...]
    digest: str


@dataclass(frozen=True, slots=True)
class EvaluationBatch:
    scenario_id: str
    timeline: JobSkillTimeline
    labels: Mapping[str, ChangeLabel]


@dataclass(frozen=True, slots=True)
class DetectorProfile:
    name: str
    description: str
    options: Mapping[str, object]


LEGACY_PROFILE = DetectorProfile(
    name="legacy-1.0",
    description=(
        "原实现：单技能 z>=1.96；无最低样本、无最小效应、无多重检验校正，"
        "新增/删除只需越过 emergence 阈值。"
    ),
    options={
        "min_window_postings": 0,
        "min_share_change": 0.0,
        "false_discovery_rate": None,
        "require_material_presence": False,
    },
)
GUARDED_PROFILE = DetectorProfile(
    name="guarded-1.1",
    description=(
        "优化实现：最低窗口样本、最小业务效应、material presence 边界与 "
        "Benjamini-Hochberg FDR。"
    ),
    options={},
)
QUALITY_THRESHOLDS: Mapping[str, tuple[str, float]] = {
    "change_precision": ("minimum", 0.98),
    "change_recall": ("minimum", 0.95),
    "change_f1": ("minimum", 0.97),
    "macro_f1": ("minimum", 0.97),
    "stable_false_positive_rate": ("maximum", 0.01),
}


def load_evaluation_dataset(path: Path) -> EvaluationDataset:
    """Load and strictly validate a job-evolution benchmark specification."""
    raw_bytes = path.read_bytes()
    raw = json.loads(raw_bytes)
    if not isinstance(raw, dict):
        raise ValueError("岗位演化评测集根节点必须是对象")
    if raw.get("schema_version") != "job-evolution-eval/1.0":
        raise ValueError("不支持的岗位演化评测集 schema_version")

    scenarios_raw = raw.get("scenarios")
    if not isinstance(scenarios_raw, list) or not scenarios_raw:
        raise ValueError("岗位演化评测集 scenarios 必须是非空数组")

    scenarios: list[EvaluationScenario] = []
    scenario_ids: set[str] = set()
    for scenario_raw in scenarios_raw:
        if not isinstance(scenario_raw, dict):
            raise ValueError("scenario 必须是对象")
        scenario_id = _required_text(scenario_raw, "scenario_id")
        if scenario_id in scenario_ids:
            raise ValueError(f"scenario_id 重复: {scenario_id}")
        scenario_ids.add(scenario_id)
        skills_raw = scenario_raw.get("skills")
        if not isinstance(skills_raw, list) or not skills_raw:
            raise ValueError(f"{scenario_id}.skills 必须是非空数组")
        skills: list[SkillTemplate] = []
        keys: set[str] = set()
        for skill_raw in skills_raw:
            if not isinstance(skill_raw, dict):
                raise ValueError(f"{scenario_id}.skills 项必须是对象")
            key = _required_text(skill_raw, "key")
            if key in keys:
                raise ValueError(f"{scenario_id} 技能 key 重复: {key}")
            keys.add(key)
            raw_label = _required_text(skill_raw, "label")
            if raw_label not in _CHANGE_LABEL_SET:
                raise ValueError(f"{scenario_id}.{key} 标签无效: {raw_label}")
            early_probability = _probability(
                skill_raw.get("early_probability"),
                f"{scenario_id}.{key}.early_probability",
            )
            recent_probability = _probability(
                skill_raw.get("recent_probability"),
                f"{scenario_id}.{key}.recent_probability",
            )
            copies = _positive_int(
                skill_raw.get("copies", 1),
                f"{scenario_id}.{key}.copies",
            )
            skills.append(
                SkillTemplate(
                    key=key,
                    label=cast(ChangeLabel, raw_label),
                    early_probability=early_probability,
                    recent_probability=recent_probability,
                    copies=copies,
                )
            )
        scenarios.append(
            EvaluationScenario(
                scenario_id=scenario_id,
                category=_required_text(scenario_raw, "category"),
                description=_required_text(scenario_raw, "description"),
                early_total=_positive_int(
                    scenario_raw.get("early_total"),
                    f"{scenario_id}.early_total",
                ),
                recent_total=_positive_int(
                    scenario_raw.get("recent_total"),
                    f"{scenario_id}.recent_total",
                ),
                replicates=_positive_int(
                    scenario_raw.get("replicates"),
                    f"{scenario_id}.replicates",
                ),
                skills=tuple(skills),
            )
        )

    base_seed = raw.get("base_seed")
    if not isinstance(base_seed, int) or isinstance(base_seed, bool):
        raise ValueError("base_seed 必须是整数")
    gold_policy = raw.get("gold_policy")
    if not isinstance(gold_policy, dict):
        raise ValueError("gold_policy 必须是对象")
    return EvaluationDataset(
        schema_version=str(raw["schema_version"]),
        base_seed=base_seed,
        gold_policy=gold_policy,
        scenarios=tuple(scenarios),
        digest=sha256(raw_bytes).hexdigest(),
    )


def build_evaluation_batches(dataset: EvaluationDataset) -> tuple[EvaluationBatch, ...]:
    """Materialize deterministic observed counts for every benchmark batch."""
    batches: list[EvaluationBatch] = []
    for scenario in dataset.scenarios:
        for replicate in range(scenario.replicates):
            seed_material = (
                f"{dataset.base_seed}\x1f{scenario.scenario_id}\x1f{replicate}"
            ).encode()
            seed = int.from_bytes(sha256(seed_material).digest()[:8], "big")
            rng = random.Random(seed)
            early: list[SkillShare] = []
            recent: list[SkillShare] = []
            labels: dict[str, ChangeLabel] = {}
            for template in scenario.skills:
                for copy_index in range(template.copies):
                    skill_id = f"{template.key}_{copy_index:03d}"
                    labels[skill_id] = template.label
                    early.append(
                        SkillShare(
                            skill_id=skill_id,
                            name=skill_id,
                            posting_count=_binomial(
                                rng,
                                scenario.early_total,
                                template.early_probability,
                            ),
                            window_total=scenario.early_total,
                        )
                    )
                    recent.append(
                        SkillShare(
                            skill_id=skill_id,
                            name=skill_id,
                            posting_count=_binomial(
                                rng,
                                scenario.recent_total,
                                template.recent_probability,
                            ),
                            window_total=scenario.recent_total,
                        )
                    )
            timeline = JobSkillTimeline(
                job_id=f"eval_{scenario.scenario_id}_{replicate:03d}",
                job_version_id=f"evalv_{scenario.scenario_id}_{replicate:03d}",
                name=scenario.scenario_id,
                field="evaluation",
                early_skills=tuple(early),
                recent_skills=tuple(recent),
            )
            batches.append(
                EvaluationBatch(
                    scenario_id=scenario.scenario_id,
                    timeline=timeline,
                    labels=labels,
                )
            )
    return tuple(batches)


def evaluate_profiles(
    dataset: EvaluationDataset,
    profiles: Sequence[DetectorProfile] = (LEGACY_PROFILE, GUARDED_PROFILE),
) -> dict[str, object]:
    """Evaluate detector profiles on identical observations and return a report."""
    batches = build_evaluation_batches(dataset)
    profile_results: dict[str, object] = {}
    for profile in profiles:
        all_pairs: list[tuple[ChangeLabel, ChangeLabel]] = []
        by_scenario: dict[str, list[tuple[ChangeLabel, ChangeLabel]]] = {}
        for batch in batches:
            result = diff_skill_profile(batch.timeline, **profile.options)
            predicted = {
                change.skill_id: cast(
                    ChangeLabel,
                    change.change_type if change.change_type is not None else "stable",
                )
                for change in result.changes
            }
            pairs = [
                (truth, predicted.get(skill_id, "stable"))
                for skill_id, truth in batch.labels.items()
            ]
            all_pairs.extend(pairs)
            by_scenario.setdefault(batch.scenario_id, []).extend(pairs)
        profile_results[profile.name] = {
            "description": profile.description,
            "options": dict(profile.options),
            "overall": classification_metrics(all_pairs),
            "by_scenario": {
                scenario_id: classification_metrics(pairs)
                for scenario_id, pairs in by_scenario.items()
            },
        }

    example_count = sum(
        scenario.replicates * sum(skill.copies for skill in scenario.skills)
        for scenario in dataset.scenarios
    )
    guarded = cast(
        Mapping[str, object],
        cast(Mapping[str, object], profile_results[GUARDED_PROFILE.name])["overall"],
    )
    quality_gates = {
        metric: {
            "direction": direction,
            "threshold": threshold,
            "actual": guarded[metric],
            "passed": (
                cast(float, guarded[metric]) >= threshold
                if direction == "minimum"
                else cast(float, guarded[metric]) <= threshold
            ),
        }
        for metric, (direction, threshold) in QUALITY_THRESHOLDS.items()
    }
    return {
        "schema_version": "job-evolution-evaluation-report/1.1",
        "dataset": {
            "schema_version": dataset.schema_version,
            "sha256": dataset.digest,
            "base_seed": dataset.base_seed,
            "scenario_count": len(dataset.scenarios),
            "batch_count": len(batches),
            "example_count": example_count,
            "gold_policy": dict(dataset.gold_policy),
        },
        "profiles": profile_results,
        "quality_gates": {
            "profile": GUARDED_PROFILE.name,
            "passed": all(item["passed"] for item in quality_gates.values()),
            "metrics": quality_gates,
        },
        "limitations": [
            "该 Gold 为固定种子的合成运营评测，不等价于人工标注真实招聘市场数据。",
            "评测只覆盖给定技能计数后的变化检测，不覆盖 JD 抽取、技能归一或来源偏差。",
            "双窗口输入不能识别窗口内部的短暂尖峰、季节性或持续趋势形状。",
        ],
    }


def classification_metrics(
    pairs: Sequence[tuple[ChangeLabel, ChangeLabel]],
) -> dict[str, object]:
    """Compute exact-class and binary change-detection metrics."""
    confusion: Counter[tuple[ChangeLabel, ChangeLabel]] = Counter(pairs)
    total = len(pairs)
    exact = sum(1 for truth, predicted in pairs if truth == predicted)
    per_label: dict[str, dict[str, float | int]] = {}
    f1_values: list[float] = []
    for label in CHANGE_LABELS:
        tp = confusion[(label, label)]
        fp = sum(
            count
            for (truth, predicted), count in confusion.items()
            if predicted == label and truth != label
        )
        fn = sum(
            count
            for (truth, predicted), count in confusion.items()
            if truth == label and predicted != label
        )
        support = sum(
            count for (truth, _predicted), count in confusion.items() if truth == label
        )
        precision = _safe_div(tp, tp + fp)
        recall = _safe_div(tp, tp + fn)
        f1 = _f1(precision, recall)
        f1_values.append(f1)
        per_label[label] = {
            "support": support,
            "precision": _round(precision),
            "recall": _round(recall),
            "f1": _round(f1),
        }

    true_change = sum(1 for truth, _predicted in pairs if truth != "stable")
    predicted_change = sum(1 for _truth, predicted in pairs if predicted != "stable")
    binary_tp = sum(
        1 for truth, predicted in pairs if truth != "stable" and predicted != "stable"
    )
    binary_precision = _safe_div(binary_tp, predicted_change)
    binary_recall = _safe_div(binary_tp, true_change)
    stable_count = sum(1 for truth, _predicted in pairs if truth == "stable")
    stable_false_positive = sum(
        1 for truth, predicted in pairs if truth == "stable" and predicted != "stable"
    )
    return {
        "examples": total,
        "gold_changes": true_change,
        "reported_changes": predicted_change,
        "exact_accuracy": _round(_safe_div(exact, total)),
        "macro_f1": _round(sum(f1_values) / len(f1_values)),
        "change_precision": _round(binary_precision),
        "change_recall": _round(binary_recall),
        "change_f1": _round(_f1(binary_precision, binary_recall)),
        "stable_false_positive_rate": _round(
            _safe_div(stable_false_positive, stable_count)
        ),
        "per_label": per_label,
        "confusion": {
            truth: {
                predicted: confusion[(truth, predicted)] for predicted in CHANGE_LABELS
            }
            for truth in CHANGE_LABELS
        },
    }


def render_markdown(report: Mapping[str, object]) -> str:
    """Render the machine-readable report as a concise Chinese benchmark note."""
    dataset = cast(Mapping[str, object], report["dataset"])
    profiles = cast(Mapping[str, object], report["profiles"])
    quality_gates = cast(Mapping[str, object], report["quality_gates"])
    lines = [
        "# 既有岗位能力动态更新离线评测",
        "",
        "## 评测范围",
        "",
        (
            f"固定种子 `{dataset['base_seed']}`，{dataset['scenario_count']} 类场景、"
            f"{dataset['batch_count']} 个批次、{dataset['example_count']} 个技能判断。"
        ),
        "Gold 表示在当前证据量下产品是否应报告变化；不是外部劳动力市场真实性证明。",
        "",
        "## 总体结果",
        "",
        "| Profile | Precision | Recall | F1 | Macro-F1 | 稳定技能误报率 | 报告数/Gold |",
        "| --- | ---: | ---: | ---: | ---: | ---: | ---: |",
    ]
    for name, raw_profile in profiles.items():
        profile = cast(Mapping[str, object], raw_profile)
        overall = cast(Mapping[str, object], profile["overall"])
        lines.append(
            f"| {name} | {overall['change_precision']:.4f} | "
            f"{overall['change_recall']:.4f} | {overall['change_f1']:.4f} | "
            f"{overall['macro_f1']:.4f} | "
            f"{overall['stable_false_positive_rate']:.4f} | "
            f"{overall['reported_changes']}/{overall['gold_changes']} |"
        )

    lines.extend(
        [
            "",
            "## 质量门槛",
            "",
            f"评测对象：`{quality_gates['profile']}`。",
            "",
            "| 指标 | 方向 | 门槛 | 实测 | 结果 |",
            "| --- | --- | ---: | ---: | --- |",
        ]
    )
    metrics = cast(Mapping[str, object], quality_gates["metrics"])
    for metric, raw_gate in metrics.items():
        gate = cast(Mapping[str, object], raw_gate)
        lines.append(
            f"| `{metric}` | {gate['direction']} | {gate['threshold']:.4f} | "
            f"{gate['actual']:.4f} | {'通过' if gate['passed'] else '失败'} |"
        )

    lines.extend(
        [
            "",
            "## 分场景结果",
            "",
            "| Profile | 场景 | Precision | Recall | F1 | 稳定技能误报率 | Exact Accuracy |",
            "| --- | --- | ---: | ---: | ---: | ---: | ---: |",
        ]
    )
    for name, raw_profile in profiles.items():
        profile = cast(Mapping[str, object], raw_profile)
        by_scenario = cast(Mapping[str, object], profile["by_scenario"])
        for scenario_id, raw_metrics in by_scenario.items():
            metrics = cast(Mapping[str, object], raw_metrics)
            if cast(int, metrics["gold_changes"]) > 0:
                detection_cells = (
                    f"{metrics['change_precision']:.4f} | "
                    f"{metrics['change_recall']:.4f} | "
                    f"{metrics['change_f1']:.4f}"
                )
            else:
                detection_cells = "— | — | —"
            lines.append(
                f"| {name} | {scenario_id} | {detection_cells} | "
                f"{metrics['stable_false_positive_rate']:.4f} | "
                f"{metrics['exact_accuracy']:.4f} |"
            )

    lines.extend(["", "## 局限", ""])
    limitations = cast(Sequence[str], report["limitations"])
    lines.extend(f"- {limitation}" for limitation in limitations)
    return "\n".join(lines) + "\n"


def _binomial(rng: random.Random, total: int, probability: float) -> int:
    return sum(rng.random() < probability for _ in range(total))


def _required_text(value: Mapping[str, object], key: str) -> str:
    raw = value.get(key)
    if not isinstance(raw, str) or not raw.strip():
        raise ValueError(f"{key} 必须是非空字符串")
    return raw.strip()


def _positive_int(value: object, path: str) -> int:
    if not isinstance(value, int) or isinstance(value, bool) or value <= 0:
        raise ValueError(f"{path} 必须是正整数")
    return value


def _probability(value: object, path: str) -> float:
    if not isinstance(value, (int, float)) or isinstance(value, bool):
        raise ValueError(f"{path} 必须是数字")
    result = float(value)
    if not 0.0 <= result <= 1.0:
        raise ValueError(f"{path} 必须在 [0,1]")
    return result


def _safe_div(numerator: int, denominator: int) -> float:
    return numerator / denominator if denominator else 0.0


def _f1(precision: float, recall: float) -> float:
    return 2 * precision * recall / (precision + recall) if precision + recall else 0.0


def _round(value: float) -> float:
    return round(value, 6)


__all__ = [
    "CHANGE_LABELS",
    "GUARDED_PROFILE",
    "LEGACY_PROFILE",
    "QUALITY_THRESHOLDS",
    "ChangeLabel",
    "DetectorProfile",
    "EvaluationDataset",
    "build_evaluation_batches",
    "classification_metrics",
    "evaluate_profiles",
    "load_evaluation_dataset",
    "render_markdown",
]
