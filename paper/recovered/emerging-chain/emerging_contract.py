"""新兴岗位发现的「评测契约」：golden 版本化 + 指标门限 + 回归判定（纯逻辑、无 I/O）。

背景（路线图"建立各项能力的评测集"）：此前新兴岗位发现的评测散落在多个一次性
``tools/benchmark_emerging_*.py`` 脚本里，golden 参考无版本、指标无统一口径、
无"不得回归"的硬门槛。本模块把评测契约收敛为**可复现、可加 CI 门槛**的确定性层：

- golden 参考**版本化**（``golden_version``，见 :class:`GoldenLabelSet`）；
- 同一参考的**指纹**（:func:`golden_fingerprint`）用于跨运行校验"是否同参考"；
- 一组**指标门限**（:class:`EmergingEvalGate`）及其**判定**（:func:`check_gate`，
  输出每项是否达标与超出/缺口），供 runner 以非零退出码在低指标时拦截回归。

本模块刻意不 import argparse/数据库/LLM，全部为纯函数，便于离线单测与复现。
"""

from __future__ import annotations

import hashlib
import json
from collections.abc import Mapping, Sequence
from dataclasses import dataclass, fields
from pathlib import Path
from typing import Any

# 评测契约版本号：指标口径或门限发生不兼容变更时递增，避免过往报告被误比较。
EVAL_CONTRACT_VERSION = "emerging-eval/1"
# 契约读取的 golden 顶层字段名（保留 labels 的既有结构）。
_GOLDEN_VERSION_FIELD = "golden_version"
_CONTRACT_KEY = "contract"


class GoldenFormatError(ValueError):
    """golden.json 结构不合法（labels 缺失或类型错误）。"""


@dataclass(frozen=True, slots=True)
class GoldenLabelSet:
    """一份版本化的新兴岗位 golden 参考。

    - ``labels``：``job_id -> bool``（True=新兴）。
    - ``golden_version``：人工标注的版本标识；缺省为空串，仍可据结构指纹复现。
    - ``note``：评审备注（可选）。
    - ``fingerprint``：对 ``(version, labels)`` 的确定性哈希，用于跨运行比对是否同参考。
    """

    labels: dict[str, bool]
    golden_version: str = ""
    note: str | None = None
    source_analysis_version: str = ""

    @property
    def fingerprint(self) -> str:
        return golden_fingerprint(self.labels, self.golden_version)

    @property
    def true_count(self) -> int:
        return sum(1 for v in self.labels.values() if v)


def golden_fingerprint(
    labels: dict[str, bool],
    golden_version: str = "",
) -> str:
    """对 golden 参考做确定性哈希（对 labels 排序，顺序无关）。

    仅用于"同一参考"的跨运行一致性校验，不是安全哈希。
    """
    payload = [
        golden_version,
        *sorted(f"{job_id}:{1 if emerging else 0}" for job_id, emerging in labels.items()),
    ]
    joined = "\x1f".join(payload)
    return hashlib.sha256(joined.encode("utf-8")).hexdigest()[:16]


def read_golden(path: Path | str) -> GoldenLabelSet:
    """从 JSON 文件读取并校验 golden 参考。

    labels 缺失、非对象或标签值非 bool 时抛 :class:`GoldenFormatError`。
    rest of的文件顶层字段（note / contract.golden_version / source_analysis_version）
    被平坦读入；未知字段忽略（向后兼容）。
    """
    raw = json.loads(Path(path).read_text(encoding="utf-8"))
    return parse_golden(raw)


def parse_golden(raw: dict[str, Any]) -> GoldenLabelSet:
    """从已解析的 dict 构造 :class:`GoldenLabelSet`（校验结构）。"""
    labels: Any = raw.get("labels")
    if not isinstance(labels, dict):
        raise GoldenFormatError("golden 缺少 labels 对象")
    parsed: dict[str, bool] = {}
    for job_id, emerging in labels.items():
        if not isinstance(job_id, str):
            raise GoldenFormatError("golden 标签键（job_id）必须为字符串")
        # 兼容两种标注形态：裸布尔 True/False，或 {"emerging": bool, "reason": ...}。
        if isinstance(emerging, bool):
            flag: Any = emerging
        elif isinstance(emerging, dict) and isinstance(emerging.get("emerging"), bool):
            flag = emerging["emerging"]
        else:
            raise GoldenFormatError(f"golden 标签 {job_id!r} 必须为布尔值或含 emerging 布尔字段")
        parsed[job_id] = flag
    contract = raw.get(_CONTRACT_KEY) or {}
    version: Any = contract.get(_GOLDEN_VERSION_FIELD) or raw.get(_GOLDEN_VERSION_FIELD) or ""
    if not isinstance(version, str):
        raise GoldenFormatError("golden_version 必须为字符串")
    note = raw.get("note")
    source_version = raw.get("source_analysis_version")
    return GoldenLabelSet(
        labels=parsed,
        golden_version=version,
        note=str(note) if note is not None else None,
        source_analysis_version=str(source_version) if source_version is not None else "",
    )


@dataclass(frozen=True, slots=True)
class EmergingMetricReport:
    """一次评测的数值指标（与门限一一对应）。"""

    rule_precision: float
    rule_recall: float
    rule_f1: float
    stability_jaccard: float
    llm_precision: float | None = None
    llm_recall: float | None = None
    llm_f1: float | None = None
    listed_count: int = 0
    candidate_count: int = 0
    diagnostic: str | None = None  # 诊断说明（如样本/口径边界），不参与门槛判定


@dataclass(frozen=True, slots=True)
class EmergingEvalGate:
    """评测门限：各项数值均为"须不低于"的下限（回归检测语义）。

    取值 = 当前真实语料基线向下留安全边际，使正常迭代不误报、明显回归
    （F1 断崖 / 稳定性劣化 / LLM 线失效）能被拦截。基线（2026-08-24，
    81 条真实 JD，golden g1）：规则线 P=0.158 / R=1.000 / F1=0.273；
    LLM 线 F1=0.545；bootstrap 划分 Jaccard=0.242。注意随机种子的
    bootstrap 会引入小幅波动，故统一向下留约 20% 裕度。
    """

    rule_precision: float = 0.12
    rule_recall: float = 0.90
    rule_f1: float = 0.22
    stability_jaccard: float = 0.18
    llm_f1: float | None = 0.45  # LLM 线仅在开启时启用该门槛


@dataclass(frozen=True, slots=True)
class GateOutcome:
    """门槛判定结果（是否通过、逐项明细）。"""

    passed: bool
    decisions: dict[str, bool]
    margins: dict[str, float]  # 达标为正（超出/缺口），负为缺口
    checked_keys: tuple[str, ...]

    def render(self) -> str:
        lines = ["指标门限判定："]
        for name in self.checked_keys:
            margin = self.margins.get(name)
            mark = "PASS" if self.decisions[name] else "FAIL"
            lines.append(f"  [{mark}] {name}: 缺口={margin:+.3f}")
        lines.append(f"结论：{'通过' if self.passed else '未通过（可能回归）'}")
        return "\n".join(lines)


def check_gate(
    metrics: EmergingMetricReport,
    gate: EmergingEvalGate | None = None,
) -> GateOutcome:
    """对照门限逐项判定指标，返回是否达标与每项缺口。

    - 缺口 = 实现值 - 门限（≥0 达标）；
    - ``llm_*`` 指标仅在非 None 且门限启用时参与判定（LLM 线默认需显式跑）。
    """
    gate = gate or EmergingEvalGate()
    decisions: dict[str, bool] = {}
    margins: dict[str, float] = {}
    checked: list[str] = []

    def _judge(name: str, value: float, floor: float | None) -> None:
        if floor is None or value is None:
            return
        checked.append(name)
        margin = value - floor
        margins[name] = round(margin, 4)
        decisions[name] = margin >= 0

    _judge("rule_precision", metrics.rule_precision, gate.rule_precision)
    _judge("rule_recall", metrics.rule_recall, gate.rule_recall)
    _judge("rule_f1", metrics.rule_f1, gate.rule_f1)
    _judge("stability_jaccard", metrics.stability_jaccard, gate.stability_jaccard)
    if gate.llm_f1 is not None and metrics.llm_f1 is not None:
        _judge("llm_f1", metrics.llm_f1, gate.llm_f1)

    passed = all(decisions.values()) if decisions else False
    return GateOutcome(
        passed=passed,
        decisions=decisions,
        margins=margins,
        checked_keys=tuple(checked),
    )


class WebEvidenceUnavailable(RuntimeError):
    """web 检索在当前环境下不可用（如离线 provider / 网络异常）。

    ``collect_web_evidence`` 的 ``seek`` 回调在不可用时应抛出该异常；它会被
    当作"证据中性"处理，**不改变任何门槛指标**（web 属补充性外部证据）。
    """


@dataclass(frozen=True, slots=True)
class WebHit:
    """一条 web 检索命中的最小投影（用于证据展示，不带页面正文）。"""

    rank: int
    title: str
    url: str
    domain: str


@dataclass(frozen=True, slots=True)
class CandidateWebEvidence:
    """单个新兴候选的 web 外部证据。

    ``query`` 为实际发出的检索词；``hits`` 为按序返回的外部证据。
    """

    candidate_index: int
    candidate_name: str
    query: str
    hits: tuple[WebHit, ...] = ()


@dataclass(frozen=True, slots=True)
class WebEvidenceReport:
    """一次 web 证据采集的汇总（可选、非门槛）。

    ``available`` 表示 web 检索是否真实可用（离线/异常时为 False，证据中性）。
    """

    provider: str = "unknown"
    available: bool = False
    candidates_evaluated: int = 0
    total_hits: int = 0
    by_candidate: tuple[CandidateWebEvidence, ...] = ()
    note: str | None = None


async def collect_web_evidence(
    candidate_names: Sequence[str],
    seek: Any,
    *,
    provider: str = "unknown",
    max_candidates: int = 5,
    max_results: int = 3,
    query_suffix: str = "",
) -> WebEvidenceReport:
    """对候选名称逐个发起 web 检索，收集外部证据（确定性编排 + 外部回调注入）。

    ``seek(query, max_results)`` 为任意异步回调，返回一个 ``WebHit`` 序列；不可用
    时应抛 :class:`WebEvidenceUnavailable`。注入式设计让本函数可离线单测（传假的
    ``seek``），真实实现由 runner 用组员的 ``WebSearchService`` 提供。

    **中性保证**：任何异常都只影响本证据层（``available=False``），绝不触碰门槛指标。
    """
    names = tuple(candidate_names)[: max_candidates if max_candidates > 0 else 5]
    by_candidate: list[CandidateWebEvidence] = []
    total_hits = 0
    available = True
    note: str | None = None
    exception_count = 0
    for idx, name in enumerate(names):
        query = f"{name}{query_suffix}".strip()
        try:
            hits = await seek(query, max_results)
        except WebEvidenceUnavailable as exc:
            # 全局离线信号（provider 是 offline）：直接中性化整个证据层
            available = False
            note = str(exc) if str(exc) else "web 检索不可用（离线 provider）"
            break
        except Exception:  # noqa: BLE001 - 单个候选异常：只跳过，不影响其他候选
            exception_count += 1
            continue
        selected = tuple(hits)[: max_results if max_results > 0 else 3]
        total_hits += len(selected)
        by_candidate.append(
            CandidateWebEvidence(
                candidate_index=idx,
                candidate_name=name,
                query=query,
                hits=selected,
            )
        )
    # 所有候选均异常：视为全局中断
    if exception_count > 0 and not by_candidate:
        available = False
        note = "web 检索异常中断"
    # 部分候选异常：给出提示，但保留已有证据
    elif exception_count > 0 and by_candidate:
        note = note or "部分候选 web 检索异常（非全局故障）"
    # 兜底：在线 provider 但没有任何候选产出结果时，也算不可用避免误报
    if available and not by_candidate:
        available = False
        note = note or "web 在线检索无有效结果"
    return WebEvidenceReport(
        provider=provider,
        available=available,
        candidates_evaluated=len(by_candidate),
        total_hits=total_hits,
        by_candidate=tuple(by_candidate),
        note=note,
    )


def render_web_evidence(evidence: WebEvidenceReport) -> str:
    """把 web 证据渲染为 md 段（供 runner 报告；缺省或不可用时给出中性说明）。"""
    lines = ["## 三、Web 证据（可选）", ""]
    lines.append(
        f"> provider=`{evidence.provider}`；available=`{evidence.available}`；"
        f"已评估候选 {evidence.candidates_evaluated}；命中 {evidence.total_hits} 条"
    )
    if not evidence.available:
        lines.append("")
        lines.append(
            f"> **neutral**：web 检索不可用（{evidence.note or '未说明'}）。本证据层不参与门槛判定。"
        )
        lines.append("")
        return "\n".join(lines)
    if not evidence.by_candidate:
        lines.append("")
        lines.append("> 未对任何候选发起检索。")
        lines.append("")
        return "\n".join(lines)
    for item in evidence.by_candidate:
        lines.append("")
        lines.append(f"### {item.candidate_name}")
        lines.append("")
        lines.append(f"- 检索词：`{item.query}`")
        if not item.hits:
            lines.append("- 无外部证据")
            continue
        for hit in item.hits:
            lines.append(
                f"- (**{hit.rank}**) `{hit.domain}` [{(hit.title[:80])}]"
                f" <{hit.url}>"
            )
    lines.append("")
    return "\n".join(lines)


@dataclass(frozen=True, slots=True)
class ReviewRow:
    """一行「人工评判」记录：算法生成的候选 + 待人工填写的可用性。

    `usable`/`note` 默认留空，由人据实评判（true/false）+ 理由——这是独立于
    golden 指标的**真实可用性抽检**，用于对抗"对着测试集调参"带来的指标过拟合。
    """

    seq: int
    candidate_name: str
    field_hint: str | None
    novelty: float
    coherence: float
    member_count: int
    member_names: str
    core_skills: str
    usable: str = ""  # 人工评判：true / false
    note: str = ""  # 人工理由


def build_review_rows(
    candidates: Sequence[Mapping[str, Any]],
) -> tuple[ReviewRow, ...]:
    """把算法候选摘要（纯 dict 投影）规整为评审行，便于人工逐条打标。

    不依赖 discovery 领域对象，仅消费少量字段，越界/缺省值一律兜底，便于离线单测。
    """
    rows: list[ReviewRow] = []
    for index, cand in enumerate(candidates, start=1):
        names = cand.get("member_names") or []
        skills = cand.get("core_skills") or []
        rows.append(
            ReviewRow(
                seq=index,
                candidate_name=str(cand.get("name") or ""),
                field_hint=cand.get("field_hint"),
                novelty=float(cand.get("novelty", 0.0)),
                coherence=float(cand.get("coherence", 0.0)),
                member_count=int(cand.get("member_count", len(names))),
                member_names="、".join(str(item) for item in names),
                core_skills="、".join(str(item) for item in skills),
            )
        )
    return tuple(rows)


def render_review_datasheet(
    rows: Sequence[ReviewRow],
    *,
    contract_version: str,
    corpus_fingerprint: str,
    note: str | None = None,
) -> str:
    """渲染「人工评判数据单」md 模板：列出候选，附留空的 可用/备注 列供人填写。"""
    lines = ["# 新兴岗位发现 · 人工评判数据单", ""]
    lines.append(
        f"> 契约版本 `{contract_version}`；语料指纹 `{corpus_fingerprint}`；条数 {len(rows)}"
    )
    if note:
        lines.append(f"> 说明：{note}")
    lines.append("")
    lines.append("> 请对每条候选评判其是否为**真实可用的新兴岗位**：可用填 `true`，不可用填 `false`，并写理由。")
    lines.append("> 本数据单**独立于 golden 指标**，用于周期性人工抽检验证算法产出是否名副其实。")
    lines.append("")
    lines.append("| # | 候选 | 领域 | 新颖度 | 内聚度 | 成员数 | 核心技能 | 可用 | 理由 |")
    lines.append("| --- | --- | --- | --- | --- | --- | --- | --- | --- |")
    for row in rows:
        skills = (row.core_skills[:60] + "…") if len(row.core_skills) > 60 else row.core_skills
        lines.append(
            f"| {row.seq} | {row.candidate_name} | {row.field_hint or '-'} | "
            f"{row.novelty:.2f} | {row.coherence:.2f} | {row.member_count} | "
            f"{skills or '-'} | {row.usable or '___'} | {row.note or ''} |"
        )
    lines.append("")
    return "\n".join(lines)


def render_markdown(
    *,
    contract_version: str,
    golden: GoldenLabelSet,
    metrics: EmergingMetricReport,
    outcome: GateOutcome,
    params: dict[str, Any],
    gate: EmergingEvalGate | None = None,
) -> str:
    """把评测契约结果渲染为可读 md（供 runner 输出报告）。

    ``gate`` 用于渲染"门限"列，须与 ``outcome`` 判定使用同一种门限，保证一致；
    缺省时取默认门限。
    """
    gate = gate or EmergingEvalGate()
    lines = ["# 新兴岗位发现 · 评测契约报告", ""]
    lines.append(f"> 契约版本：`{contract_version}`；golden 版本：`{golden.golden_version or '（未标注）'}`")
    lines.append(f"> golden 指纹：`{golden.fingerprint}`；新兴标注数：{golden.true_count}")
    lines.append(f"> 参数：`{json.dumps(params, ensure_ascii=False, sort_keys=True)}`")
    lines.append("")
    lines.append("## 一、指标")
    lines.append("")
    lines.append("| 指标 | 实现值 | 门限 | 缺口 | 判定 |")
    lines.append("| --- | --- | --- | --- | --- |")
    for fld in fields(gate):
        if not hasattr(metrics, fld.name):
            continue
        actual = getattr(metrics, fld.name)
        floor = getattr(gate, fld.name)
        if actual is None or floor is None:
            continue
        margin = actual - floor
        verdict = "PASS" if margin >= 0 else "FAIL"
        lines.append(
            f"| {fld.name} | {actual:.3f} | {floor:.3f} | {margin:+.3f} | {verdict} |"
        )
    lines.append("")
    lines.append("## 二、门槛结论")
    lines.append("")
    lines.append(f"**{'通过' if outcome.passed else '未通过'}**")
    lines.append("")
    lines.append("```")
    lines.append(outcome.render())
    lines.append("```")
    if metrics.diagnostic:
        lines.append("")
        lines.append(f"> 诊断说明：{metrics.diagnostic}")
        lines.append("")
    return "\n".join(lines)


__all__ = [
    "CandidateWebEvidence",
    "EVAL_CONTRACT_VERSION",
    "EmergingEvalGate",
    "EmergingMetricReport",
    "GateOutcome",
    "GoldenFormatError",
    "GoldenLabelSet",
    "ReviewRow",
    "WebEvidenceReport",
    "WebEvidenceUnavailable",
    "WebHit",
    "build_review_rows",
    "check_gate",
    "collect_web_evidence",
    "golden_fingerprint",
    "parse_golden",
    "read_golden",
    "render_markdown",
    "render_review_datasheet",
    "render_web_evidence",
]