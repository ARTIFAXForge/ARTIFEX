"""新兴岗位发现·评测契约（emerging_contract）纯逻辑单测。"""

from __future__ import annotations

import asyncio

import pytest

from artifex.evaluation.emerging_contract import (
    EmergingEvalGate,
    EmergingMetricReport,
    GoldenFormatError,
    ReviewRow,
    WebEvidenceUnavailable,
    WebHit,
    build_review_rows,
    check_gate,
    collect_web_evidence,
    golden_fingerprint,
    parse_golden,
    render_markdown,
    render_review_datasheet,
    render_web_evidence,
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


# ---------- Web 证据层（可选、非门槛） ----------


def _hit(rank: int, title: str = "外部证据", url: str = "https://example.com/a") -> WebHit:
    return WebHit(rank=rank, title=title, url=url, domain="example.com")


def test_collect_web_evidence_collects_hits() -> None:
    async def seek(query: str, max_results: int):
        return [_hit(1), _hit(2), _hit(3)]

    report = asyncio.run(
        collect_web_evidence(
            ["模仿学习算法工程师", "算法工程师"],
            seek,
            provider="duckduckgo",
            max_candidates=5,
            max_results=3,
        )
    )
    assert report.available is True
    assert report.provider == "duckduckgo"
    assert report.candidates_evaluated == 2
    assert report.total_hits == 6
    assert report.by_candidate[0].query == "模仿学习算法工程师"
    assert report.by_candidate[0].hits[0].domain == "example.com"


def test_collect_web_evidence_honors_max_candidates_and_results() -> None:
    async def seek(query: str, max_results: int):
        return [_hit(r) for r in range(1, 6)]

    report = asyncio.run(
        collect_web_evidence(
            ["a", "b", "c", "d"],
            seek,
            provider="p",
            max_candidates=2,
            max_results=2,
        )
    )
    assert report.candidates_evaluated == 2
    # 每个候选只保留 max_results 2 条
    assert all(len(item.hits) == 2 for item in report.by_candidate)
    assert report.total_hits == 4


def test_collect_web_evidence_offline_is_neutral() -> None:
    async def seek(query: str, max_results: int):
        raise WebEvidenceUnavailable("offline provider")

    report = asyncio.run(collect_web_evidence(["任意候选"], seek, provider="offline"))
    assert report.available is False
    assert report.total_hits == 0
    assert report.candidates_evaluated == 0  # 首个查询即中性，未继续评估
    assert "offline" in (report.note or "")


def test_collect_web_evidence_exception_is_neutral() -> None:
    async def seek(query: str, max_results: int):
        raise OSError("network down")

    report = asyncio.run(collect_web_evidence(["x"], seek, provider="p"))
    assert report.available is False
    assert report.note == "web 检索异常中断"
    assert report.total_hits == 0


def test_render_web_evidence_available_shows_hits() -> None:
    async def seek(query: str, max_results: int):
        return [_hit(1, title="机器人招聘", url="https://hr.example.com/jobs/1")]

    report = asyncio.run(collect_web_evidence(["模仿学习算法工程师"], seek, provider="duckduckgo"))
    md = render_web_evidence(report)
    assert "duckduckgo" in md and "available=`True`" in md
    assert "模仿学习算法工程师" in md
    assert "hr.example.com" in md


def test_render_web_evidence_offline_is_neutral() -> None:
    async def seek(query: str, max_results: int):
        raise WebEvidenceUnavailable("offline")

    report = asyncio.run(collect_web_evidence(["x"], seek, provider="offline"))
    md = render_web_evidence(report)
    assert "**neutral**" in md
    assert "available=`False`" in md


# ---------- 人工评判数据单（独立于 golden 指标） ----------


def test_build_review_rows_normalizes_fields() -> None:
    rows = build_review_rows(
        [
            {
                "name": "模仿学习算法工程师",
                "field_hint": "artificial_intelligence",
                "novelty": 0.83,
                "coherence": 0.41,
                "member_names": ["规控算法工程师", "模仿学习算法工程师", "强化学习工程师"],
                "core_skills": ["强化学习", "模仿学习"],
            },
            {"name": "算法工程师", "novelty": 0.2, "coherence": 0.1},  # 缺省字段兜底
        ]
    )
    assert len(rows) == 2
    first: ReviewRow = rows[0]
    assert first.seq == 1
    assert first.candidate_name == "模仿学习算法工程师"
    assert first.member_count == 3
    assert "规控算法工程师" in first.member_names
    assert first.core_skills == "强化学习、模仿学习"
    assert first.usable == "" and first.note == ""  # 待人工填写
    # 缺省兜底
    assert rows[1].member_count == 0
    assert rows[1].core_skills == ""


def test_render_review_datasheet_has_empty_usable_columns() -> None:
    rows = build_review_rows(
        [
            {
                "name": "模仿学习算法工程师",
                "field_hint": "artificial_intelligence",
                "novelty": 0.83,
                "coherence": 0.41,
                "member_names": ["规控", "模仿学习", "强化学习"],
                "core_skills": ["强化学习", "模仿学习"],
            }
        ]
    )
    md = render_review_datasheet(
        rows,
        contract_version="emerging-eval/1",
        corpus_fingerprint="abc123",
    )
    assert "人工评判数据单" in md
    assert "独立于 golden 指标" in md
    assert "模仿学习算法工程师" in md
    assert "___" in md  # 可用性留空待填
    assert "| 可用 | 理由 |" in md  # 表头含人工列