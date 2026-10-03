# -*- coding: utf-8 -*-
"""S7 · 标注工时实测：给 T5 / T6 的人工工作量一个有数据支撑的估计

任务清单里 T5 / T6 的工时原来是拍的。服务器归档里 2,065 条标注都带 Label Studio 的
`lead_time`（标注界面打开到提交的秒数），可以实测。

但当时是**看着模型预测改**（复核模式），T5 / T6-B 是**盲标**（从零写）。
盲标耗时没法直接测，只能外推：
  复核耗时 ≈ a + b × 改动项数        （改动项 = origin 为 prediction-changed 或 manual 的结果项）
  盲标时每一项都要人写 → 盲标耗时 ≈ a + b × 全部结果项数
这是线性外推，**是假设不是测量**，报告里明确标出，并建议先试标 10 条校准。

只读：服务器归档。输出：artifacts/annotation_time.{md,json}
"""
from __future__ import annotations

import collections
import io
import json
import os
import statistics
import sys

import paths  # 同目录的 paths.py：论文脚本共用路径

sys.stdout.reconfigure(encoding="utf-8")
DB = paths.external("label_studio_db")
OUT = paths.ARTIFACTS
IDLE_CAP = 1800.0   # 超过 30 分钟视为挂机，不进拟合（中位数不受影响）


def q(vals, p):
    s = sorted(vals)
    if not s:
        return None
    k = (len(s) - 1) * p
    lo, hi = int(k), min(int(k) + 1, len(s) - 1)
    return s[lo] + (s[hi] - s[lo]) * (k - lo)


def desc(vals):
    vals = [v for v in vals if v is not None]
    if not vals:
        return {"n": 0}
    return {"n": len(vals), "p10": round(q(vals, .10), 1), "p25": round(q(vals, .25), 1),
            "median": round(q(vals, .50), 1), "p75": round(q(vals, .75), 1),
            "p90": round(q(vals, .90), 1),
            "share_over_30min": round(sum(v > IDLE_CAP for v in vals) / len(vals), 4)}


def theil_sen(xs, ys):
    """稳健斜率：所有点对斜率的中位数。对挂机造成的长尾不敏感。"""
    slopes = []
    n = len(xs)
    for i in range(n):
        for j in range(i + 1, n):
            if xs[j] != xs[i]:
                slopes.append((ys[j] - ys[i]) / (xs[j] - xs[i]))
    b = statistics.median(slopes)
    a = statistics.median([y - b * x for x, y in zip(xs, ys)])
    return a, b


def main() -> int:
    projects = {}
    for line in io.open(os.path.join(DB, "project.jsonl"), encoding="utf-8"):
        if line.strip():
            r = json.loads(line)
            projects[r["id"]] = r.get("title")

    rows = []
    for line in io.open(os.path.join(DB, "task_completion.jsonl"), encoding="utf-8"):
        if not line.strip():
            continue
        r = json.loads(line)
        if r.get("was_cancelled"):
            continue
        res = r.get("result") or []
        status = None
        for x in res:
            if x.get("from_name") == "review_status":
                c = (x.get("value") or {}).get("choices") or []
                if c:
                    status = c[0]
        origins = [x.get("origin") for x in res]
        # API 批量提交的 lead_time 是程序写入的固定值（≈80 秒），不是实测耗时，排除（见 S8）
        if not (any(o is not None for o in origins) or r.get("draft_created_at")
                or r.get("parent_prediction_id") is not None):
            continue
        rows.append({
            "lead_time": r.get("lead_time"),
            "project": projects.get(r.get("project_id"), str(r.get("project_id"))),
            "user": r.get("completed_by_id"),
            "status": status,
            "n_items": len(res),
            "n_skills": sum(1 for x in res if x.get("from_name") == "skill_name"),
            "n_touched": sum(1 for o in origins if o in ("prediction-changed", "manual")),
            "origin_tagged": any(o is not None for o in origins),
            "created_at": r.get("created_at"),
        })

    lt = [x["lead_time"] for x in rows if x["lead_time"] is not None]
    out = {"n_annotations": len(rows), "overall": desc(lt)}
    out["by_project"] = {p: desc([x["lead_time"] for x in rows if x["project"] == p])
                         for p in sorted({x["project"] for x in rows})}
    out["by_status"] = {s: desc([x["lead_time"] for x in rows if x["status"] == s])
                        for s in sorted({str(x["status"]) for x in rows})}
    out["by_user"] = {str(u): desc([x["lead_time"] for x in rows if x["user"] == u])
                      for u in sorted({x["user"] for x in rows})}
    out["skills_per_record"] = desc([x["n_skills"] for x in rows])
    out["items_per_record"] = desc([x["n_items"] for x in rows])

    # —— 外推模型：只用带 origin 标记、未挂机的记录 ——
    fit = [x for x in rows if x["origin_tagged"] and x["lead_time"] is not None
           and 0 < x["lead_time"] <= IDLE_CAP]
    xs = [x["n_touched"] for x in fit]
    ys = [x["lead_time"] for x in fit]
    a, b = theil_sen(xs, ys)
    out["fit"] = {"n": len(fit), "model": "lead_time ≈ a + b × n_touched (Theil–Sen)",
                  "a_seconds": round(a, 1), "b_seconds_per_item": round(b, 2),
                  "touched_desc": desc(xs)}

    # 按改动量分档的实测中位耗时（供核对线性假设）
    bins = [(0, 0), (1, 5), (6, 15), (16, 30), (31, 60), (61, 10 ** 6)]
    out["by_touched_bin"] = []
    for lo, hi in bins:
        v = [x["lead_time"] for x in fit if lo <= x["n_touched"] <= hi]
        out["by_touched_bin"].append({"bin": f"{lo}-{hi if hi < 10**6 else '∞'}", **desc(v)})

    # —— 盲标外推：所有结果项都要人写 ——
    # 盲标时不存在 review_status / review_notes 等复核专用项，按带标记记录的中位结果项数近似
    med_items = statistics.median([x["n_items"] for x in fit])
    blind_sec = a + b * med_items
    review_med = q([x["lead_time"] for x in fit], .5)
    out["blind_extrapolation"] = {
        "median_items_per_record": med_items,
        "blind_seconds_per_record": round(blind_sec, 1),
        "review_seconds_per_record_median": round(review_med, 1),
        "ratio_blind_over_review": round(blind_sec / review_med, 2),
        "caveat": "线性外推，是假设不是测量；先试标 10 条校准",
    }

    # —— 精简盲标（T5 / T6-B 实际要用的配置：领域、等级、技能清单、把握程度）——
    # 组成法估计，参数来源逐项写明；阅读速度是**假设**，试标后校准
    jd_chars_median = 391                     # T5 抽样池 JD 长度中位（annotation_samples.md）
    skills_median = statistics.median([x["n_skills"] for x in rows])
    read_lo, read_hi = jd_chars_median / 8.0, jd_chars_median / 5.0   # 假设：每秒 5–8 个汉字的细读速度
    per_skill_lo, per_skill_hi = b, 2 * b     # 实测每项改动 b 秒；从零写技能名按 1–2 倍计
    slim_lo = a + read_lo + 3 * b + skills_median * per_skill_lo
    slim_hi = a + read_hi + 3 * b + skills_median * per_skill_hi
    out["slim_blind_estimate"] = {
        "components": {"base_a_s": round(a, 1), "reading_s": [round(read_lo, 1), round(read_hi, 1)],
                       "three_choice_items_s": round(3 * b, 1), "skills_median": skills_median,
                       "per_skill_s": [round(per_skill_lo, 1), round(per_skill_hi, 1)]},
        "seconds_per_record": [round(slim_lo, 1), round(slim_hi, 1)],
        "assumptions": ["细读速度每秒 5–8 个汉字", "从零写一个技能名耗时为实测每项改动的 1–2 倍",
                        "线性外推，先试标 10 条校准"],
    }

    # —— 换算成各任务的人工小时 ——
    h = lambda n, s: round(n * s / 3600, 1)
    review_p75 = q([x["lead_time"] for x in fit], .75)
    out["plan_hours"] = {
        "T5_300_slim_blind": [h(300, slim_lo), h(300, slim_hi)],
        "T5_overlap_60_double": [h(60, slim_lo), h(60, slim_hi)],
        "T5_300_full_schema_blind": h(300, blind_sec),
        "T6_armA_99_review": [h(99, review_med), h(99, review_p75)],
        "T6_armB_101_slim_blind": [h(101, slim_lo), h(101, slim_hi)],
    }

    with io.open(os.path.join(OUT, "annotation_time.json"), "w", encoding="utf-8") as f:
        json.dump(out, f, ensure_ascii=False, indent=2)
    write_md(out)
    print(json.dumps(out, ensure_ascii=False, indent=2))
    return 0


def write_md(o: dict) -> None:
    L = []
    w = L.append
    ov, fit, be, sb, ph = o["overall"], o["fit"], o["blind_extrapolation"], o["slim_blind_estimate"], o["plan_hours"]
    w("# S7 · 标注工时实测与 T5 / T6 工作量\n")
    w("> 由 `scripts/s7_annotation_time.py` 生成。数据：服务器归档里每条标注的 Label Studio `lead_time`。")
    w("> **只用界面提交的标注**——API 批量提交的那批 `lead_time` 是程序写入的固定值（≈80 秒），不是实测（见 `annotation_provenance.md`）。\n")
    w("## 一、复核模式（看着模型预测改）的实测耗时\n")
    w(f"界面提交 {ov['n']} 条：中位 **{ov['median']} 秒**/条，四分位 {ov['p25']}–{ov['p75']} 秒，"
      f"P90 {ov['p90']} 秒；{100*ov['share_over_30min']:.1f}% 超过 30 分钟（挂机）。\n")
    w("| 标注员 | 条数 | 中位（秒） | 四分位（秒） |"); w("|---|---:|---:|---|")
    for u, s in o["by_user"].items():
        w(f"| {u} | {s['n']} | {s['median']} | {s['p25']}–{s['p75']} |")
    w("\n## 二、耗时随改动量增长\n")
    w(f"稳健回归（Theil–Sen，n = {fit['n']}）：**耗时 ≈ {fit['a_seconds']} 秒 + {fit['b_seconds_per_item']} 秒 × 改动项数**。\n")
    w("| 改动项数 | 条数 | 实测中位（秒） | 回归预测（秒） |"); w("|---|---:|---:|---:|")
    for bn in o["by_touched_bin"]:
        if not bn.get("n"):
            continue
        lo = int(bn["bin"].split("-")[0])
        hi_s = bn["bin"].split("-")[1]
        mid = (lo + (int(hi_s) if hi_s != "∞" else lo)) / 2
        w(f"| {bn['bin']} | {bn['n']} | {bn['median']} | {fit['a_seconds'] + fit['b_seconds_per_item'] * mid:.0f} |")
    w("\n## 三、盲标要多久：两种配置\n")
    w(f"**完整配置盲标**（证据片段、技能分类、要求类型、权重、置信度全部从零填）：每条约 {be['median_items_per_record']} 个结果项，"
      f"外推 **约 {be['blind_seconds_per_record']/60:.0f} 分钟/条**，是复核模式的 {be['ratio_blind_over_review']} 倍。")
    w(f"T5 300 条需要约 **{ph['T5_300_full_schema_blind']} 小时**。**不建议**。\n")
    c = sb["components"]
    w("**精简配置盲标**（`T5_blind_label_config.xml` / `T6B_blind_label_config.xml`：领域、等级、技能清单、把握程度）：\n")
    w("| 组成 | 秒 | 来源 |"); w("|---|---:|---|")
    w(f"| 基础开销 | {c['base_a_s']} | 回归截距（实测） |")
    w(f"| 细读 JD（中位 391 字） | {c['reading_s'][0]}–{c['reading_s'][1]} | **假设**每秒 5–8 字 |")
    w(f"| 领域、等级、把握程度 3 个选择 | {c['three_choice_items_s']} | 回归斜率 × 3（实测） |")
    w(f"| 写技能名 × {c['skills_median']:.0f} 个 | 每个 {c['per_skill_s'][0]}–{c['per_skill_s'][1]} | 斜率的 1–2 倍（**假设**） |")
    w(f"| **合计** | **{sb['seconds_per_record'][0]/60:.1f}–{sb['seconds_per_record'][1]/60:.1f} 分钟/条** | |")
    w("\n## 四、各任务工作量\n")
    w("| 任务 | 方式 | 总工时 | 四人分摊 |"); w("|---|---|---:|---:|")
    t5 = ph["T5_300_slim_blind"]; ov = ph["T5_overlap_60_double"]
    w(f"| T5 300 条 | 精简盲标 | **{t5[0]}–{t5[1]} 小时** | {t5[0]/4:.1f}–{t5[1]/4:.1f} 小时/人 |")
    w(f"| T5 其中 20%（60 条）再标一遍 | 精简盲标，换人 | {ov[0]}–{ov[1]} 小时 | 用来算盲标之间的 κ（测试集本身的可靠性） |")
    a6 = ph["T6_armA_99_review"]; b6 = ph["T6_armB_101_slim_blind"]
    w(f"| T6 A 臂 99 条 | 复核模式（看预测） | {a6[0]}–{a6[1]} 小时 | 由第二位标注员做 |")
    w(f"| T6 B 臂 101 条 | 精简盲标 | {b6[0]}–{b6[1]} 小时 | 由第二位标注员做 |")
    w("| T29 残差分类 400 项 | 每项 20 秒（A2 估计） | 2.2 小时 | 0.6 小时/人 |")
    w("| 分歧 1 方案 C：同语言技能对 200 对（若选） | 每对约 15–20 秒 | 约 1 小时 | |")
    lo = t5[0] + ov[0] + a6[0] + b6[0] + 2.2 + 1.0
    hi = t5[1] + ov[1] + a6[1] + b6[1] + 2.2 + 1.0
    w(f"| **合计** | | **{lo:.0f}–{hi:.0f} 小时** | **{lo/4:.1f}–{hi/4:.1f} 小时/人** |")
    w("\n> ⚠️ **更正**：任务清单 10-02 初版写的「T5 每人约 1 小时、标注类每人约 2.5 小时」是按复核模式的速度估的，")
    w("> 盲标要从零读、从零写，慢得多。以本表为准。\n")
    w("## 五、建议：先试标 10 条\n")
    w("每人先在 T5 项目里盲标 10 条，导出后看 `lead_time` 中位：\n")
    w("- **≤ 3 分钟/条**：按 300 条做")
    w("- **3–5 分钟/条**：降到 200 条（等级准确率的 95% 区间半宽从约 ±4.8% 变为 ±5.9%，仍可用）")
    w("- **> 5 分钟/条**：先检查规程是否过细，再决定\n")
    w("## 局限\n")
    w("- 复核模式的耗时来自「看着预测改」，盲标耗时是**外推**，不是测量")
    w("- `lead_time` 只计界面打开的时间，不含切换任务、休息；实际墙钟时间更长，排期时留余量")
    io.open(os.path.join(OUT, "annotation_time.md"), "w", encoding="utf-8").write("\n".join(L))


if __name__ == "__main__":
    raise SystemExit(main())
