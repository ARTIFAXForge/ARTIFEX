"""新兴岗位发现·评测契约（emerging_contract）纯逻辑单测。"""

from __future__ import annotations

import pytest

from artifex.evaluation.emerging_contract import (
    EmergingEvalGate,
    EmergingMetricReport,
    GoldenFormatError,
    check_gate,
    golden_fingerprint,
    parse_golden,
    render_markdown,
)


def _valid_raw() -> dict:
    return {
        "golden_version": "g1",
        "source_analysis_version": "emerging-role-discovery/1.4",
        "note": "评审标注",
        "labels": {
            # 真实 golden 形态：{"emerging": bool, "reason": ...}
            "模仿学习算法工程师": {"emerging": True, "reason": "新兴"},
            "算法工程师": {"emerging": False, "reason": "成熟"},
        },
    }


def test_parse_golden_reads_version_and_labels() -> None:
    golden = parse_golden(_valid_raw())
    assert golden.golden_version == "g1"
    assert golden.labels == {"模仿学习算法工程师": True, "算法工程师": False}
    assert golden.true_count == 1
    assert golden.note == "评审标注"
    assert golden.source_analysis_version == "emerging-role-discovery/1.4"
    assert len(golden.fingerprint) == 16


def test_parse_golden_accepts_bare_bool_labels() -> None:
    golden = parse_golden({"labels": {"岗位A": True, "岗位B": False}})
    assert golden.labels == {"岗位A": True, "岗位B": False}
    assert golden.true_count == 1


def test_parse_golden_rejects_missing_labels() -> None:
    with pytest.raises(GoldenFormatError):
        parse_golden({"note": "无 labels"})


def test_parse_golden_rejects_non_bool_label() -> None:
    with pytest.raises(GoldenFormatError):
        parse_golden({"labels": {"岗位A": "yes"}})


def test_parse_golden_prefers_contract_version() -> None:
    raw = _valid_raw()
    raw["contract"] = {"golden_version": "g2"}
    golden = parse_golden(raw)
    assert golden.golden_version == "g2"


def test_golden_fingerprint_is_order_independent_and_version_sensitive() -> None:
    a = {"x": True, "y": False, "z": True}
    b = {"z": True, "x": True, "y": False}
    assert golden_fingerprint(a) == golden_fingerprint(b)
    assert golden_fingerprint(a, "v1") != golden_fingerprint(a, "v2")
    assert golden_fingerprint(a) != golden_fingerprint({"x": True, "y": True, "z": False})


def test_check_gate_pass_and_margins() -> None:
    metrics = EmergingMetricReport(
        rule_precision=0.20,
        rule_recall=1.00,
        rule_f1=0.33,
        stability_jaccard=0.29,
    )
    outcome = check_gate(metrics)
    assert outcome.passed is True
    # rule_f1 缺口 = 0.33 - 0.22 = 0.11
    assert outcome.margins["rule_f1"] == pytest.approx(0.11)
    assert all(outcome.decisions.values())
    assert "llm_f1" not in outcome.checked_keys  # 未跑 LLM 线时不参与判定


def test_check_gate_fails_on_regression() -> None:
    # 模拟明显回归：规则线 F1 断崖、稳定性劣化
    metrics = EmergingMetricReport(
        rule_precision=0.05,
        rule_recall=0.30,
        rule_f1=0.05,
        stability_jaccard=0.10,
    )
    outcome = check_gate(metrics)
    assert outcome.passed is False
    assert outcome.decisions["rule_f1"] is False
    assert outcome.decisions["stability_jaccard"] is False
    assert outcome.margins["rule_f1"] < 0


def test_check_gate_llm_only_when_present() -> None:
    metrics = EmergingMetricReport(
        rule_precision=0.2,
        rule_recall=1.0,
        rule_f1=0.33,
        stability_jaccard=0.29,
        llm_f1=0.95,
    )
    outcome = check_gate(metrics, EmergingEvalGate())
    assert outcome.passed is True
    assert "llm_f1" in outcome.checked_keys
    # llm_f1 缺口 = 0.95 - 0.45 = 0.50
    assert outcome.margins["llm_f1"] == pytest.approx(0.50)


def test_check_gate_llm_disabled_when_gate_none() -> None:
    metrics = EmergingMetricReport(
        rule_precision=0.2,
        rule_recall=1.0,
        rule_f1=0.33,
        stability_jaccard=0.29,
        llm_f1=0.4,
    )
    gate = EmergingEvalGate(llm_f1=None)  # 关闭 LLM 门槛
    outcome = check_gate(metrics, gate)
    assert outcome.passed is True
    assert "llm_f1" not in outcome.checked_keys


def test_render_markdown_contains_version_and_verdict() -> None:
    metrics = EmergingMetricReport(
        rule_precision=0.2,
        rule_recall=1.0,
        rule_f1=0.33,
        stability_jaccard=0.29,
    )
    outcome = check_gate(metrics)
    md = render_markdown(
        contract_version="emerging-eval/1",
        golden=parse_golden(_valid_raw()),
        metrics=metrics,
        outcome=outcome,
        params={"seed": 7, "draws": 30},
    )
    assert "emerging-eval/1" in md
    assert "golden 版本" in md and "g1" in md
    assert "通过" in md
    assert "rule_f1" in md