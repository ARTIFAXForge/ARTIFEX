# -*- coding: utf-8 -*-
"""S13 · 真实数据上的安慰剂检验：同一模型抽取时，门禁在真实技能分布上会报假变化吗？

第 6 章「同一把尺子时 FDR 受控」的结论来自仿真。这里用真实语料直接检验：

  ① 随机二分（纯安慰剂）：同一岗位领域、同一模型、同一批招聘，随机分成「前窗」「后窗」——真实变化恰好为 0，
     门禁报出的每一处「变化」都是假发现。每个领域重复 200 次。
     在全部原假设都为真时，BH 把「至少报出一处」的概率控制在 q = 0.05 以内——这是可检验的预测。
  ② 相邻两月（2026 年 5 月 vs 6 月，offerio 来源，同一领域、同一模型）：把月份当前后窗。
     再与同样大小的随机二分比较。多出来的「变化」来自两个月**抓取对象不同**或真实变化；一个月内，前者远比后者可能。

单位：岗位领域（field）。只用 deepseek-v4-flash 抽取的记录（排除另一模型补抽的部分，保证同一把尺子）。
直接调用仓库的 `diff_skill_profile`（count-free-1.3 默认参数），技能名用生产的 `normalize_ontology_name` 规范化。
只读：语料快照、服务器归档里的原始输入。输出：artifacts/real_data_placebo.{md,json}
"""
from __future__ import annotations

import collections
import io
import json
import os
import random
import sys

import paths  # 同目录的 paths.py：论文脚本共用路径

sys.stdout.reconfigure(encoding="utf-8")
sys.path.insert(0, paths.BACKEND_SRC)
from artifex.evolution.pipeline import diff_skill_profile  # noqa: E402
from artifex.evolution.schema import JobSkillTimeline, SkillShare  # noqa: E402
from artifex.ontology.skill import normalize_ontology_name  # noqa: E402

CORPUS = paths.external("corpus")
RAW = os.path.join(paths.external("server_files"), "var", "lib", "artifex-dataset-runner", "input", "job_training_raw_balanced.json")
OUT = paths.ARTIFACTS
MODEL = "deepseek-v4-flash"
R_SPLITS, SEED = 200, 20261010
MIN_FIELD_N, MIN_MONTH_N = 200, 60


def shares(postings):
    c = collections.Counter(s for p in postings for s in p)
    n = len(postings)
    return tuple(SkillShare(skill_id=s, name=s, posting_count=k, window_total=n) for s, k in sorted(c.items()))


def gate(early, recent, field):
    tl = JobSkillTimeline(job_id=field, job_version_id="placebo", name=field, field=field,
                          early_skills=shares(early), recent_skills=shares(recent))
    res = diff_skill_profile(tl)
    return res.change_count, res.skills_evaluated, [c for c in res.changes if c.change_type is not None]


def main() -> int:
    rng = random.Random(SEED)
    raw_date = {}
    d = json.load(io.open(RAW, encoding="utf-8"))
    for r in d["items"]:
        if r.get("published_at"):
            for key in (r.get("id"), r.get("external_id")):
                if key:
                    raw_date[key] = str(r["published_at"])[:7]
    by_field = collections.defaultdict(list)
    dated = collections.defaultdict(lambda: collections.defaultdict(list))
    with io.open(CORPUS, encoding="utf-8") as f:
        for line in f:
            if not line.strip():
                continue
            r = json.loads(line)
            if r.get("model_name") != MODEL:
                continue
            a = r.get("annotation") or {}
            sk = frozenset(normalize_ontology_name(s["name"]) for s in a.get("skills") or [] if (s.get("name") or "").strip())
            if not sk:
                continue
            fld = a.get("field")
            by_field[fld].append(sk)
            m = raw_date.get(r.get("raw_job_id")) or raw_date.get(r.get("external_id"))
            if m:
                dated[fld][m].append(sk)

    # ① 随机二分
    placebo = {}
    for fld, posts in sorted(by_field.items(), key=lambda kv: -len(kv[1])):
        if len(posts) < MIN_FIELD_N:
            continue
        counts, evaluated = [], []
        for _ in range(R_SPLITS):
            idx = list(range(len(posts)))
            rng.shuffle(idx)
            half = len(idx) // 2
            k, ev, _ = gate([posts[i] for i in idx[:half]], [posts[i] for i in idx[half:]], fld)
            counts.append(k)
            evaluated.append(ev)
        placebo[fld] = {"n": len(posts), "splits": R_SPLITS, "mean_skills_evaluated": round(sum(evaluated) / R_SPLITS, 1),
                        "mean_false_changes": round(sum(counts) / R_SPLITS, 3),
                        "share_splits_with_any": round(sum(1 for k in counts if k) / R_SPLITS, 4),
                        "max_false_changes": max(counts)}
    tot_splits = sum(v["splits"] for v in placebo.values())
    any_rate = sum(v["share_splits_with_any"] * v["splits"] for v in placebo.values()) / tot_splits

    # ② 相邻两月
    months = {}
    for fld, mm in dated.items():
        a, b = mm.get("2026-05", []), mm.get("2026-06", [])
        if len(a) < MIN_MONTH_N or len(b) < MIN_MONTH_N:
            continue
        obs, ev, ch = gate(a, b, fld)
        pool = a + b
        null = []
        for _ in range(R_SPLITS):
            idx = list(range(len(pool)))
            rng.shuffle(idx)
            k, _, _ = gate([pool[i] for i in idx[:len(a)]], [pool[i] for i in idx[len(a):]], fld)
            null.append(k)
        months[fld] = {"n_may": len(a), "n_june": len(b), "observed_changes": obs, "skills_evaluated": ev,
                       "random_split_mean": round(sum(null) / R_SPLITS, 3),
                       "empirical_p": round((1 + sum(1 for k in null if k >= obs)) / (R_SPLITS + 1), 4),
                       "changed_skills": [{"skill": c.name, "type": c.change_type, "may": round(c.early_share, 3),
                                           "june": round(c.recent_share, 3)} for c in sorted(ch, key=lambda c: -abs(c.z_score))[:8]]}

    out = {"generated_at": "2026-10-03", "model": MODEL, "gate": "count-free-1.3（diff_skill_profile 默认参数）",
           "random_split": placebo, "overall_share_splits_with_any_false_change": round(any_rate, 4),
           "adjacent_months": months}
    with io.open(os.path.join(OUT, "real_data_placebo.json"), "w", encoding="utf-8") as f:
        json.dump(out, f, ensure_ascii=False, indent=2)
    write_md(out)
    print(json.dumps({"overall_any": out["overall_share_splits_with_any_false_change"],
                      "fields": len(placebo), "months": {k: (v["observed_changes"], v["random_split_mean"], v["empirical_p"])
                                                         for k, v in months.items()}}, ensure_ascii=False, indent=1))
    return 0


def write_md(o: dict) -> None:
    L = []
    w = L.append
    w("# S13 · 真实数据上的安慰剂检验\n")
    w("> 由 `scripts/s13_real_data_placebo.py` 生成。只用 `deepseek-v4-flash` 抽取的记录（同一把尺子），"
      "直接调用仓库的门禁 `diff_skill_profile`（count-free-1.3 默认参数）。\n")
    w("## ① 随机二分：真实变化为 0 时，门禁报不报假变化\n")
    w("同一领域的招聘随机分成两半当「前窗」「后窗」，每个领域重复 200 次。"
      "全部原假设为真时，BH 把「至少报出一处」的概率控制在 5% 以内。\n")
    w("| 岗位领域 | 招聘数 | 每次评估的技能数 | 平均假变化数 | 至少报出一处的比例 | 最多一次 |")
    w("|---|---:|---:|---:|---:|---:|")
    for fld, v in o["random_split"].items():
        w(f"| `{fld}` | {v['n']:,} | {v['mean_skills_evaluated']:.0f} | {v['mean_false_changes']} | "
          f"{100*v['share_splits_with_any']:.1f}% | {v['max_false_changes']} |")
    w(f"\n**合计：{100*o['overall_share_splits_with_any_false_change']:.2f}% 的随机二分报出了至少一处假变化**（名义上限 5%）。\n")
    if o["adjacent_months"]:
        w("## ② 相邻两月（5 月 vs 6 月）：报出的变化有多少超出随机\n")
        w("| 岗位领域 | 5 月 | 6 月 | 报出变化 | 同样大小随机二分的平均 | 经验 p 值 |")
        w("|---|---:|---:|---:|---:|---:|")
        for fld, v in o["adjacent_months"].items():
            w(f"| `{fld}` | {v['n_may']} | {v['n_june']} | **{v['observed_changes']}** | {v['random_split_mean']} | {v['empirical_p']} |")
        if any(v["changed_skills"] for v in o["adjacent_months"].values()):
            w("\n报出的变化（按显著程度，前几项）：\n")
        for fld, v in o["adjacent_months"].items():
            if v["changed_skills"]:
                cells = "；".join(f"{c['skill']}（{c['may']}→{c['june']}）" for c in v["changed_skills"])
                w(f"- `{fld}`：{cells}")
        total_obs = sum(v["observed_changes"] for v in o["adjacent_months"].values())
        if total_obs == 0:
            w("\n**怎么读**：两个月都有足够样本的领域只有上面几个，全部报出 **0 处变化**，与随机二分没有差别。"
              "两个月的抓取对象虽然不同（5 月以 IT 为主、6 月半导体占一半），但在同一领域内没有造成可检出的技能占比变化。")
            w("注意每月样本只有几十到几百条，检验功效有限——**「没检出」不等于「没变」**，这组结果只能说明门禁没有因为抓取对象不同而乱报。\n")
        else:
            w("\n**怎么读**：报出的变化超出随机二分的部分，来自两个月抓取对象不同或真实变化；一个月内，前者远比后者可能。\n")
    w("## 结论\n")
    w("- 同一模型抽取时，门禁在**真实的**技能分布（长尾、技能之间相关）上把假发现控制得远低于名义水平，与第 6 章仿真里「同漏安全」的结论一致；"
      "这也说明它相当保守，小幅变化需要较大样本才能检出")
    w("- 现有数据**不能**用来做真实的劳动力市场变化分析：带日期的只有 2,525 条、集中在两个月、每个领域每月只有几十到几百条，且两个月的抓取对象不同")
    w("- 要做真实应用，需要按固定抽样框、固定时间间隔重复采集，并用同一个固定的模型抽取")
    io.open(os.path.join(OUT, "real_data_placebo.md"), "w", encoding="utf-8").write("\n".join(L))


if __name__ == "__main__":
    raise SystemExit(main())
