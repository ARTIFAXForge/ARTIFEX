"""新兴岗位发现 · 真实历史时间留出评测。

数据：OfferIO 真实招聘 JD（带平台真实发布日期 publishDate）。
协议：
  1. 历史窗 W1（发布日较早）与留出窗 W2（发布日较晚）各抽样 N 条；
  2. 用生产抽取链路（job-extraction profile，temperature=0）分别抽取技能画像；
  3. 仅用 W1 运行 emerging-role-discovery 分析管线，得到新兴候选；
  4. 用 W2（未来市场）检验候选的实体化：留出窗中是否有岗位覆盖候选核心技能；
  5. 对照：W1 全体多成员簇（不过新颖度门控）与随机同规模岗位组的实体化率。

只读评测：不写任何业务表。输出 JSON + Markdown 到 outputs/emerging-temporal-holdout/。

运行（backend/ 下）::

    uv run python tools/benchmark_emerging_temporal_holdout.py --phase prepare
    uv run python tools/benchmark_emerging_temporal_holdout.py --phase extract
    uv run python tools/benchmark_emerging_temporal_holdout.py --phase evaluate
"""

from __future__ import annotations

import argparse
import asyncio
import json
import os
import random
import statistics
import time
from collections import Counter
from datetime import datetime
from pathlib import Path

BACKEND_ROOT = Path(__file__).resolve().parents[1]
REPOSITORY_ROOT = BACKEND_ROOT.parent
OUTPUT_DIR = REPOSITORY_ROOT / "outputs" / "emerging-temporal-holdout"
OFFERIO_PATH = (
    REPOSITORY_ROOT.parent / "data" / "JD" / "offerio_work" / "raw_data" / "offerio_work.json"
)

TECH_CATEGORIES = {"技术", "研发技术类", "量产技术类", "研发>算法", "算法>技术类"}

os.environ.setdefault("ARTIFEX_AUTH_MODE", "dev_auto_login")
os.environ["ARTIFEX_EMBEDDED_WORKERS_ENABLED"] = "false"

from artifex.core.settings import Settings  # noqa: E402
from artifex.discovery.pipeline import run_discovery  # noqa: E402
from artifex.discovery.schema import JobListing, ListingSkill  # noqa: E402
from artifex.evaluation.dataset_builder import (  # noqa: E402
    DatasetBuilder,
    assert_production_extractor_compatible,
    model_provider_from_url,
)
from artifex.evaluation.dataset_io import (  # noqa: E402
    load_json_records,
    write_json,
    write_jsonl,
)
from artifex.extraction import JobPostingExtractor  # noqa: E402
from artifex.llm import create_llm_runtime  # noqa: E402
from artifex.models.base import DEFAULT_WORKSPACE_ID  # noqa: E402
from artifex.ontology import FieldCatalogEntry  # noqa: E402
from artifex.storage.postgres import (  # noqa: E402
    create_postgres_engine,
    create_postgres_session_factory,
)
from artifex.storage.postgres.fields import OccupationFieldRepository  # noqa: E402

W1_MONTHS = {"2025-07", "2026-02", "2026-03", "2026-04"}
W2_MONTHS = {"2026-06"}
W2_CORE_CATEGORIES = {"算法>技术类", "研发>算法", "技术"}
MIN_RAW_CHARS = 240


def _publish_date(job: dict) -> str:
    return str(job.get("publishDate") or job.get("updateDate") or "")


def _jd_text(job: dict) -> str:
    parts: list[str] = []
    for key in ("responsibilitiesText", "requirementsText", "detail", "departmentIntroText"):
        value = job.get(key)
        if isinstance(value, str) and value.strip():
            parts.append(value.strip())
    return "\n".join(parts)


def phase_prepare(args: argparse.Namespace) -> None:
    data = json.loads(OFFERIO_PATH.read_text(encoding="utf-8"))
    w1_pool: list[dict] = []
    w2_pool: list[dict] = []
    w2_secondary: list[dict] = []
    seen_texts: set[str] = set()
    for job in data["jobs"]:
        if job.get("category") not in TECH_CATEGORIES:
            continue
        date = _publish_date(job)
        month = date[:7]
        text = _jd_text(job)
        if len(text) < MIN_RAW_CHARS:
            continue
        key = text[:400]
        if key in seen_texts:
            continue
        seen_texts.add(key)
        item = {
            "title": str(job.get("title") or "").strip(),
            "raw_text": text,
            "meta": {
                "offerio_id": job.get("id"),
                "publish_date": date,
                "company": job.get("company"),
                "category": job.get("category"),
            },
        }
        if not item["title"]:
            continue
        if month in W1_MONTHS:
            w1_pool.append(item)
        elif month in W2_MONTHS:
            if month == "2026-06" and job.get("category") in W2_CORE_CATEGORIES:
                w2_pool.append(item)
            elif job.get("category") == "研发技术类":
                w2_secondary.append(item)

    rng = random.Random(202621)
    rng.shuffle(w2_secondary)
    w2_pool = w2_pool + w2_secondary[: args.secondary_sample]
    sampled: dict[str, list[dict]] = {}
    for name, pool in (("w1", w1_pool), ("w2", w2_pool)):
        take = pool[: args.sample_per_window] if name == "w1" else pool
        sampled[name] = take
        out = OUTPUT_DIR / f"input_{name}.jsonl"
        out.write_text(
            "".join(json.dumps(item, ensure_ascii=False) + "\n" for item in take),
            encoding="utf-8",
        )
        months = Counter(item["meta"]["publish_date"][:7] for item in take)
        print(f"[{name}] pool={len(pool)} sampled={len(take)} months={dict(sorted(months.items()))}")
    write_json(
        OUTPUT_DIR / "prepare_summary.json",
        {
            "w1_pool": len(w1_pool),
            "w2_pool": len(w2_pool),
            "w1_sampled": len(sampled["w1"]),
            "w2_sampled": len(sampled["w2"]),
            "w1_months": sorted(W1_MONTHS),
            "w2_months": sorted(W2_MONTHS),
            "min_raw_chars": MIN_RAW_CHARS,
            "seed": 202621,
            "offerio_sha_note": "offerio_work.json（用户提供，5,523 条真实招聘记录）",
        },
    )


async def _extract_window(name: str, args: argparse.Namespace) -> None:
    records = load_json_records(OUTPUT_DIR / f"input_{name}.jsonl")
    print(f"[{name}] 输入记录：{len(records)}")
    settings = Settings()
    engine = create_postgres_engine(settings)
    session_factory = create_postgres_session_factory(engine, workspace_id=DEFAULT_WORKSPACE_ID)
    try:
        runtime = create_llm_runtime(settings, scenario="job_extraction")
        async with session_factory() as session:
            fields = await OccupationFieldRepository(session).list_published()
        field_catalog = tuple(
            FieldCatalogEntry(code=f.code, display_name=f.display_name, description=f.description)
            for f in fields
        )
        if not field_catalog:
            raise RuntimeError("数据库中没有已发布岗位领域，无法执行生产抽取器")
        extractor = JobPostingExtractor(runtime, settings)
        assert_production_extractor_compatible(extractor)

        async def no_history(_fingerprint: str) -> None:
            return None

        builder = DatasetBuilder(
            extractor,
            fields=field_catalog,
            historical_lookup=no_history,
            model_provider=model_provider_from_url(
                settings.llm_profile("job_extraction").base_url
            ),
            concurrency=args.concurrency,
            max_attempts=args.max_attempts,
            consistency_runs=1,
            repeat_high_risk_only=False,
        )
        started = time.perf_counter()
        results = await builder.build(records, OUTPUT_DIR, resume=True)
        elapsed = time.perf_counter() - started
        write_jsonl(OUTPUT_DIR / f"records_{name}.jsonl", results)
        ok = sum(r.extraction_status == "succeeded" for r in results)
        print(f"[{name}] 抽取完成 succeeded={ok}/{len(results)} elapsed={elapsed:.0f}s model={extractor.model_name}")
        await runtime.close()
    finally:
        await engine.dispose()


def phase_extract(args: argparse.Namespace) -> None:
    asyncio.run(_extract_window("w1", args))
    asyncio.run(_extract_window("w2", args))


def _load_profiles(name: str) -> tuple[JobListing, ...]:
    rows = []
    path = OUTPUT_DIR / f"records_{name}.jsonl"
    for line in path.read_text(encoding="utf-8").splitlines():
        if line.strip():
            rows.append(json.loads(line))
    listings: list[JobListing] = []
    for idx, row in enumerate(rows):
        if row.get("extraction_status") != "succeeded":
            continue
        ann = row.get("annotation") or {}
        skills = []
        for item in ann.get("skills") or []:
            skill_name = str(item.get("name") or "").strip()
            if not skill_name:
                continue
            skills.append(
                ListingSkill(
                    skill_id=skill_name,
                    name=skill_name,
                    weight=float(item.get("weight") or 1.0),
                    requirement_type=str(item.get("requirement_type") or "required"),
                )
            )
        if not skills:
            continue
        meta = row.get("meta") or {}
        field = str(ann.get("field") or meta.get("category") or "未分类")
        listings.append(
            JobListing(
                job_id=f"{name}-{idx}",
                job_version_id=f"{name}-{idx}",
                name=str(row.get("title") or "").strip() or "未命名岗位",
                field=field,
                skills=tuple(skills),
            )
        )
    return tuple(listings)


def _jaccard(a: frozenset, b: frozenset) -> float:
    if not a or not b:
        return 0.0
    return len(a & b) / len(a | b)


def _cluster_pseudo_candidates(listings: tuple[JobListing, ...], clusters) -> list[dict]:
    """把任意一个簇当作伪候选：核心技能 = 过半成员 required 的技能。"""
    by_id = {listing.job_id: listing for listing in listings}
    out: list[dict] = []
    for cluster in clusters:
        members = [by_id[m.job_id.split(":")[0]] for m in cluster] if cluster and hasattr(cluster[0], "job_id") and ":" in cluster[0].job_id else list(cluster)
        n = len(members)
        if n < 2 or n > 5:
            continue
        counter = Counter()
        for m in members:
            for s in m.required_skill_ids():
                counter[s] += 1
        threshold = (n + 1) // 2
        core = frozenset(s for s, c in counter.items() if c >= threshold)
        if len(core) < 2:
            continue
        out.append(
            {
                "name": members[0].name,
                "member_count": n,
                "core": core,
                "members": [m.name for m in members],
            }
        )
    return out


def _materialize(core: frozenset, same_field_required: list[frozenset]) -> dict:
    """同领域实体化：留出窗同领域岗位对候选核心技能的覆盖。"""
    hits13 = 0
    hits12 = 0
    best = 0.0
    for req in same_field_required:
        if not req:
            continue
        contain = len(core & req) / len(core)
        best = max(best, contain)
        if contain >= 1 / 3:
            hits13 += 1
        if contain >= 0.5:
            hits12 += 1
    n = len(same_field_required)
    return {
        "same_field_jobs": n,
        "support_1_3": hits13,
        "support_1_2": hits12,
        "rate_1_3": hits13 / n if n else None,
        "rate_1_2": hits12 / n if n else None,
        "best_containment": best,
    }


def _group_field(members: list[JobListing]) -> str:
    return Counter(m.field for m in members).most_common(1)[0][0]


def phase_evaluate(args: argparse.Namespace) -> None:
    w1 = _load_profiles("w1")
    w2 = _load_profiles("w2")
    print(f"profiles: w1={len(w1)} w2={len(w2)}")
    result = run_discovery(w1, clean_soft_skills=True)
    novel_candidates = []
    for c in result.candidates:
        core = frozenset(s.skill_id for s in c.skills if s.requirement_type == "required")
        if len(core) < 2:
            continue
        novel_candidates.append(
            {
                "name": c.name,
                "field": c.field_hint,
                "novelty": round(c.novelty, 3),
                "coherence": round(c.coherence, 3),
                "member_count": len(c.members),
                "members": [m.name for m in c.members],
                "core": core,
            }
        )

    from artifex.discovery.cluster import cluster_listings

    clusters = cluster_listings(w1, min_pair_similarity=0.35, title_ratio=0.35)
    by_id = {listing.job_id: listing for listing in w1}
    baseline_clusters = []
    seen_keys = {(c["name"], tuple(sorted(c["core"]))) for c in novel_candidates}
    for cluster in clusters:
        members = [by_id[m.job_id.split(":")[0]] if ":" in m.job_id else m for m in cluster]
        n = len(members)
        if n < 2 or n > 5:
            continue
        counter: Counter = Counter()
        for m in members:
            for s in m.required_skill_ids():
                counter[s] += 1
        threshold = (n + 1) // 2
        core = frozenset(s for s, c in counter.items() if c >= threshold)
        if len(core) < 2:
            continue
        key = (members[0].name, tuple(sorted(core)))
        if key in seen_keys:
            continue
        seen_keys.add(key)
        baseline_clusters.append(
            {
                "name": members[0].name,
                "field": _group_field(members),
                "member_count": n,
                "members": [m.name for m in members],
                "core": core,
            }
        )

    w2_by_field: dict[str, list[frozenset]] = {}
    for listing in w2:
        w2_by_field.setdefault(listing.field, []).append(listing.required_skill_ids())
    w1_by_field: dict[str, list[JobListing]] = {}
    for listing in w1:
        w1_by_field.setdefault(listing.field, []).append(listing)

    for cand in novel_candidates + baseline_clusters:
        cand.update(_materialize(cand["core"], w2_by_field.get(cand["field"], [])))

    rng = random.Random(202621)
    null_rates: dict[str, list[float]] = {"1_3": [], "1_2": []}
    for cand in novel_candidates:
        pool = w1_by_field.get(cand["field"], [])
        if not pool:
            continue
        for _ in range(args.null_rounds):
            members = rng.sample(pool, min(cand["member_count"], len(pool)))
            counter: Counter = Counter()
            for m in members:
                for s in m.required_skill_ids():
                    counter[s] += 1
            threshold = (len(members) + 1) // 2
            core = frozenset(s for s, c in counter.items() if c >= threshold)
            if len(core) < 2:
                continue
            m = _materialize(core, w2_by_field.get(cand["field"], []))
            if m["same_field_jobs"]:
                if m["support_1_3"] >= 1:
                    null_rates["1_3"].append(1.0)
                else:
                    null_rates["1_3"].append(0.0)
                if m["support_1_2"] >= 1:
                    null_rates["1_2"].append(1.0)
                else:
                    null_rates["1_2"].append(0.0)

    def _agg(items: list[dict]) -> dict:
        if not items:
            return {"count": 0}
        r13 = [c["rate_1_3"] for c in items if c["rate_1_3"] is not None]
        r12 = [c["rate_1_2"] for c in items if c["rate_1_2"] is not None]
        return {
            "count": len(items),
            "materialization_rate_1_3": round(statistics.mean(r13), 4) if r13 else None,
            "materialization_rate_1_2": round(statistics.mean(r12), 4) if r12 else None,
            "mean_best_containment": round(
                statistics.mean([c["best_containment"] for c in items]), 3
            ),
        }

    def _cand_pub(c: dict) -> dict:
        return {
            "name": c["name"],
            "field": c["field"],
            "novelty": c.get("novelty"),
            "coherence": c.get("coherence"),
            "member_count": c["member_count"],
            "members": c["members"],
            "core_skills": sorted(c["core"])[:10],
            "same_field_jobs": c["same_field_jobs"],
            "support_1_3": c["support_1_3"],
            "support_1_2": c["support_1_2"],
            "best_containment": round(c["best_containment"], 3),
        }

    report = {
        "generated_at": datetime.now().astimezone().isoformat(timespec="seconds"),
        "protocol": {
            "w1_months": sorted(W1_MONTHS),
            "w2_months": sorted(W2_MONTHS),
            "w1_profiles": len(w1),
            "w2_profiles": len(w2),
            "w2_sampling": "算法>技术类/研发>算法/技术 全量 + 研发技术类分层抽样",
            "extraction": "生产 job-extraction profile（temperature=0），分析版本 "
            + str(result.analysis_version),
            "materialization_rule": "留出窗同领域岗位 required 技能覆盖候选核心技能 ≥1/3 与 ≥1/2 两档",
        },
        "novel_candidates": {**_agg(novel_candidates), "items": [_cand_pub(c) for c in novel_candidates]},
        "non_novel_clusters_baseline": {
            **_agg(baseline_clusters),
            "items": [_cand_pub(c) for c in baseline_clusters],
        },
        "random_null": {
            "rounds_per_candidate": args.null_rounds,
            "materialization_rate_1_3_mean": round(statistics.mean(null_rates["1_3"]), 4)
            if null_rates["1_3"]
            else None,
            "materialization_rate_1_2_mean": round(statistics.mean(null_rates["1_2"]), 4)
            if null_rates["1_2"]
            else None,
        },
    }
    write_json(OUTPUT_DIR / "temporal_report.json", report)
    _render_md(report)
    print(json.dumps({k: v for k, v in report.items() if not k.endswith("_candidates")}, ensure_ascii=False, indent=1))


def _render_md(report: dict) -> None:
    nc = report["novel_candidates"]
    bl = report["non_novel_clusters_baseline"]
    null = report["random_null"]
    lines = [
        "# 新兴岗位发现 · 真实历史时间留出评测",
        "",
        f"> 生成时间：{report['generated_at']}",
        f"> 历史窗 W1（{'/'.join(report['protocol']['w1_months'])}，{report['protocol']['w1_profiles']} 条画像）"
        f" → 留出窗 W2（{'/'.join(report['protocol']['w2_months'])}，{report['protocol']['w2_profiles']} 条画像）",
        f"> 抽取：{report['protocol']['extraction']}",
        f"> 实体化口径：{report['protocol']['materialization_rule']}",
        "",
        "## 同领域实体化对照",
        "",
        "| 组 | 簇数 | 实体化率(≥1/3) | 实体化率(≥1/2) | 平均最大覆盖率 |",
        "| --- | ---: | ---: | ---: | ---: |",
        f"| 新颖候选 | {nc['count']} | {nc['materialization_rate_1_3']} | {nc['materialization_rate_1_2']} | {nc['mean_best_containment']} |",
        f"| 非新颖多成员簇 | {bl['count']} | {bl['materialization_rate_1_3']} | {bl['materialization_rate_1_2']} | {bl['mean_best_containment']} |",
        f"| 同领域随机岗位组 | - | {null['materialization_rate_1_3_mean']} | {null['materialization_rate_1_2_mean']} | - |",
        "",
        "## 候选明细",
        "",
    ]
    for c in nc["items"]:
        lines.append(
            f"- **{c['name']}**（{c['field']}，新颖度 {c['novelty']}，内聚度 {c['coherence']}，"
            f"{c['member_count']} 成员）→ 同领域岗位 {c['same_field_jobs']}，"
            f"覆盖≥1/3 的岗位 {c['support_1_3']}，≥1/2 的岗位 {c['support_1_2']}，最大覆盖率 {c['best_containment']}"
        )
        lines.append(f"  - 成员：{'、'.join(c['members'])}")
        lines.append(f"  - 核心技能：{'、'.join(c['core_skills'][:8])}")
    (OUTPUT_DIR / "temporal_report.md").write_text("\n".join(lines), encoding="utf-8")


def main() -> int:
    parser = argparse.ArgumentParser(description="新兴岗位发现真实历史时间留出评测")
    parser.add_argument("--phase", choices=("prepare", "extract", "evaluate"), required=True)
    parser.add_argument("--sample-per-window", type=int, default=120)
    parser.add_argument("--secondary-sample", type=int, default=60)
    parser.add_argument("--concurrency", type=int, default=6)
    parser.add_argument("--max-attempts", type=int, default=2)
    parser.add_argument("--null-rounds", type=int, default=200)
    args = parser.parse_args()
    OUTPUT_DIR.mkdir(parents=True, exist_ok=True)
    if args.phase == "prepare":
        phase_prepare(args)
    elif args.phase == "extract":
        phase_extract(args)
    else:
        phase_evaluate(args)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
