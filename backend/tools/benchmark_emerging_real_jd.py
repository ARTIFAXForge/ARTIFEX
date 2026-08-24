"""在真实生产库上对"新兴岗位发现"做只读效果评测。

连远程真实 PostgreSQL，读取**已发布/已批准**的真实 JD 技能画像（与生产
``EmergingRoleDiscoveryRepository.list_listings`` 相同的过滤口径），直接调用生产
``run_discovery`` 纯管线做一次评测：输出聚类统计与生成的候选（名称/领域/新颖度/
内聚度/成员/核心技能）。

**只读、零副作用**：全程仅 SELECT，不写入 emerging_role_* 四表，不改任何生产数据。
输出 JSON + Markdown 报告。

运行（backend/ 下，.env 已配置远程库连接）::

    uv run python tools/benchmark_emerging_real_jd.py
"""

from __future__ import annotations

import argparse
import json
import os
from collections import Counter, defaultdict
from datetime import datetime
from pathlib import Path

import psycopg

os.environ.setdefault("ARTIFEX_AUTH_MODE", "dev_auto_login")
os.environ["ARTIFEX_EMBEDDED_WORKERS_ENABLED"] = "false"

from artifex.core.settings import Settings  # noqa: E402
from artifex.discovery.cluster import cluster_listings  # noqa: E402
from artifex.discovery.novelty import (  # noqa: E402
    build_field_signature_map,
    build_field_signatures,
    build_pairwise_cooccurrence,
    cluster_novelty,
    cluster_pair_novelty,
    cluster_required_skills,
)
from artifex.discovery.pipeline import run_discovery  # noqa: E402
from artifex.discovery.schema import JobListing, ListingSkill  # noqa: E402
from artifex.discovery.skills_clean import clean_listings, is_soft_skill  # noqa: E402

BACKEND_ROOT = Path(__file__).resolve().parents[1]
REPOSITORY_ROOT = BACKEND_ROOT.parent
DEFAULT_OUTPUT = REPOSITORY_ROOT / "outputs" / "emerging-real-jd"
CURATED = ("published", "approved")


def fetch_listings(settings: Settings) -> tuple[JobListing, ...]:
    """只读拉取已发布/已批准的真实岗位画像（口径同生产仓储层）。"""
    with psycopg.connect(
        host=settings.postgres_host,
        port=settings.postgres_port,
        dbname=settings.postgres_db,
        user=settings.postgres_user,
        password=settings.postgres_password.get_secret_value(),
    ) as conn:
        with conn.cursor() as cur:
            cur.execute(
                """
                SELECT j.job_id, j.normalized_name, j.field,
                       jv.job_version_id, sk.skill_id, sk.name,
                       jvs.requirement_type, jvs.weight
                FROM job_versions jv
                JOIN jobs j ON j.job_id = jv.job_id
                LEFT JOIN job_version_skills jvs
                       ON jvs.job_version_id = jv.job_version_id
                LEFT JOIN skills sk ON sk.skill_id = jvs.skill_id
                WHERE j.status = ANY(%s)
                  AND jv.review_status = ANY(%s)
                ORDER BY j.job_id, jv.job_version_id, sk.skill_id
                """,
                (list(CURATED), list(CURATED)),
            )
            rows = cur.fetchall()
    grouped: dict[tuple[str, str], list[tuple[object, ...]]] = {}
    for row in rows:
        key = (row[0], row[3])
        grouped.setdefault(key, []).append(row)
    listings: list[JobListing] = []
    for (job_id, job_version_id), item_rows in grouped.items():
        skills: list[ListingSkill] = []
        for row in item_rows:
            if row[4] is None:
                continue
            skills.append(
                ListingSkill(
                    skill_id=row[4],
                    name=row[5],
                    weight=float(row[7] if row[7] is not None else 1.0),
                    requirement_type=row[6],
                )
            )
        listings.append(
            JobListing(
                job_id=job_id,
                job_version_id=job_version_id,
                name=str(item_rows[0][1]),
                field=str(item_rows[0][2]),
                skills=tuple(skills),
            )
        )
    return tuple(listings)


def field_distribution(listings: tuple[JobListing, ...]) -> dict[str, int]:
    return dict(Counter(item.field for item in listings).most_common())


def core_skills(listing: JobListing) -> frozenset[str]:
    return listing.required_skill_ids()


def build_report(listings: tuple[JobListing, ...]) -> dict[str, object]:
    signatures = build_field_signatures(listings, signature_share=0.15)

    clusters = cluster_listings(
        listings,
        min_pair_similarity=0.35,
        title_ratio=0.35,
    )
    cluster_sizes = sorted((len(c) for c in clusters), reverse=True)
    n_multi = sum(1 for c in clusters if len(c) >= 2)
    n_single = sum(1 for c in clusters if len(c) == 1)
    field_skill_sets = defaultdict(set)
    for _l in listings:
        field_skill_sets[_l.field].update(core_skills(_l))

    # 软技能污染面：语料中 required 软词条数、涉及岗位数
    soft_in_required = sum(
        1
        for _l in listings
        for _s in _l.skills
        if _s.requirement_type == "required" and is_soft_skill(_s.name)
    )
    soft_jobs = sum(
        1
        for _l in listings
        if any(
            _s.requirement_type == "required" and is_soft_skill(_s.name)
            for _s in _l.skills
        )
    )

    # 清洗前（关闭清洗）与清洗后（生产默认开启）对比
    raw_result = run_discovery(listings, clean_soft_skills=False)
    clean_result = run_discovery(listings, clean_soft_skills=True)

    cleaned = clean_listings(listings)
    clean_signatures = build_field_signatures(cleaned, signature_share=0.15)
    clean_cooccurrence = build_pairwise_cooccurrence(cleaned)
    clean_sig_map = build_field_signature_map(cleaned, signature_share=0.15)

    def _detail(cand):
        member_listings = tuple(
            m
            for m in cleaned
            if m.job_id in {member.job_id.split(":")[0] for member in cand.members}
        )
        cov = cluster_novelty(cluster_required_skills(member_listings), clean_signatures)
        pair = cluster_pair_novelty(
            member_listings, clean_cooccurrence, signature_map=clean_sig_map
        )
        return {
            "name": cand.name,
            "field_hint": cand.field_hint,
            "novelty": cand.novelty,
            "coverage_novelty": round(cov, 3),
            "pair_novelty": round(pair, 3),
            "coherence": cand.coherence,
            "member_count": len(cand.members),
            "members": [m.name for m in cand.members],
            "skills": [
                {"name": s.name, "type": s.requirement_type}
                for s in cand.skills
            ],
        }

    return {
        "analysis_version": clean_result.analysis_version,
        "params": {
            "novelty_threshold": clean_result.novelty_threshold,
            "min_cluster_members": clean_result.min_cluster_members,
        },
        "soft_skill_pollution": {
            "required_soft_terms": soft_in_required,
            "jobs_with_required_soft": soft_jobs,
            "listed_count": len(listings),
        },
        "before_cleaning": {
            "candidate_count": raw_result.candidate_count,
            "novel_count": raw_result.novel_count,
        },
        "after_cleaning": {
            "candidate_count": clean_result.candidate_count,
            "novel_count": clean_result.novel_count,
        },
        "listed_count": clean_result.listed_count,
        "cluster_count": len(clusters),
        "cluster_size_top10": cluster_sizes[:10],
        "multi_member_clusters": n_multi,
        "singleton_clusters": n_single,
        "field_distribution": field_distribution(listings),
        "n_fields": len(field_skill_sets),
        "n_signatures": len(signatures),
        "signatures": sorted(signatures),
        "candidate_count": clean_result.candidate_count,
        "novel_count": clean_result.novel_count,
        "candidates": [_detail(c) for c in clean_result.candidates],
    }


def render_markdown(report: dict[str, object]) -> str:
    lines: list[str] = []
    lines.append("# 新兴岗位发现 · 真实 JD 评测报告")
    lines.append("")
    lines.append("> 数据源：真实生产库已发布 JD（只读评测，无写入）。")
    lines.append(f"> 分析版本 `{report['analysis_version']}`；生成时间 `{report['generated_at']}`")
    lines.append("")
    lines.append("## 一、输入与聚类概览")
    lines.append("")
    lines.append(f"- 已发布/已批准岗位：**{report['listed_count']}** 条")
    lines.append(f"- 参与聚类主题数：**{report['cluster_count']}** 个（多成员簇 {report['multi_member_clusters']}，单例簇 {report['singleton_clusters']}）")
    lines.append(f"- 前 10 大簇规模：{report['cluster_size_top10']}")
    lines.append(f"- 覆盖领域数：{report['n_fields']}；领域画像技能数：{report['n_signatures']}")
    lines.append("")
    lines.append("### 领域内岗位分布")
    lines.append("")
    lines.append("| 领域 | 岗位数 |")
    lines.append("| --- | --- |")
    for field, n in (report["field_distribution"]).items():
        lines.append(f"| {field} | {n} |")
    lines.append("")
    lines.append("## 二、候选结果（新兴岗位候选）")
    lines.append("")
    lines.append(f"判定参数：新颖度阈值 `{report['params']['novelty_threshold']}`，最小成员数 `{report['params']['min_cluster_members']}`")
    lines.append("")
    lines.append(f"实际产出候选数：**{report['candidate_count']}**（新颖成员覆盖 {report['novel_count']} 条）")
    lines.append("")
    if not report["candidates"]:
        lines.append("> 本次未产生任何新兴岗位候选。")
    for c in report["candidates"]:
        lines.append(f"### {c['name']}")
        lines.append("")
        lines.append(f"- 领域提示：{c['field_hint']}；新颖度：{c['novelty']:.2f}；内聚度：{c['coherence']:.2f}；成员数：{c['member_count']}")
        skills = "、".join(
            f"{s['name']}({s['type']})" for s in c["skills"]
        ) or "（无必需技能画像）"
        lines.append(f"- 核心技能：{skills}")
        lines.append(f"- 聚合成员岗位：{'、'.join(c['members'])}")
        lines.append("")
    return "\n".join(lines)


def main() -> int:
    parser = argparse.ArgumentParser(description="真实 JD 新兴岗位发现只读评测")
    parser.add_argument(
        "--output-dir", type=Path, default=DEFAULT_OUTPUT,
        help="报告输出目录（默认 <repo>/outputs/emerging-real-jd）",
    )
    args = parser.parse_args()

    settings = Settings()
    print(f"目标数据库：{settings.postgres_host}/{settings.postgres_db} (env={settings.environment})")
    listings = fetch_listings(settings)
    print(f"读取到已发布真实 JD：{len(listings)} 条")
    report = build_report(listings)

    out_dir = args.output_dir
    out_dir.mkdir(parents=True, exist_ok=True)
    report["generated_at"] = datetime.now().astimezone().isoformat(timespec="seconds")
    (out_dir / "report.json").write_text(
        json.dumps(report, ensure_ascii=False, indent=2) + "\n",
        encoding="utf-8",
    )
    (out_dir / "report.md").write_text(
        render_markdown(report), encoding="utf-8"
    )
    print(f"\n候选数：{report['candidate_count']}，聚类簇：{report['cluster_count']}（多成员 {report['multi_member_clusters']}）")
    for c in report["candidates"]:
        print(f"  - [{c['novelty']:.2f} seg=覆盖{c['coverage_novelty']:.2f}/组合{c['pair_novelty']:.2f}"
              f"|内聚{c['coherence']:.2f}|{c['member_count']}人] {c['name']}"
              f" 技能={[s['name'] for s in c['skills']][:5]}")
    print(f"\n报告已写入：{out_dir / 'report.json'} 与 {out_dir / 'report.md'}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())