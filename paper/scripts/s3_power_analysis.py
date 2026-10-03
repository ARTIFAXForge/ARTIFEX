# -*- coding: utf-8 -*-
"""S3 · T8 要扩到多少组才够？样本量规划

T8 打算把同文双解析从 29 组扩到 500 组。500 是拍脑袋的数。本脚本给出依据：
  1. 从现有 10 条逐例估计 Jaccard 的离散度
  2. 给定目标精度（均值 95% CI 半宽），算需要多少组
  3. 给定 token 成本，算每个方案的花费
  4. A2 机制分解的人工抽样量（各类占比的精度）

纯计算，不调用任何服务。
"""
from __future__ import annotations
import io, json, math, os, statistics, sys
import paths  # 同目录的 paths.py：论文脚本共用路径
sys.stdout.reconfigure(encoding="utf-8")
REPLAY = os.path.join(paths.BACKEND, "evaluation", "job_evolution_real_jd_replay.json")
OUT = paths.ARTIFACTS
TOK_PER_DOC = 2328 + 5295            # 语料实测中位 input + output
SPENT = 59_543_863 + 70_717_294      # 已花费

d = json.load(io.open(REPLAY, encoding="utf-8"))
js = [ex["skills"]["jaccard"] for ex in d["examples"] if ex.get("skills", {}).get("jaccard") is not None]
mean, sd = statistics.mean(js), statistics.stdev(js)
agg = d["normalization_ablation"]["after"]
# 全量 29 组只有汇总；用 10 条逐例的 SD 作为估计，并给一个保守上调（×1.25）
sd_cons = sd * 1.25

rows = []
for n in (29, 50, 100, 200, 300, 500, 800, 1000):
    hw = 1.96 * sd_cons / math.sqrt(n)
    rows.append({"n_pairs": n, "ci_half_width": round(hw, 4),
                 "ci": [round(agg["mean_skill_jaccard"] - hw, 4), round(agg["mean_skill_jaccard"] + hw, 4)],
                 "tokens": n * TOK_PER_DOC, "share_of_spent": round(n * TOK_PER_DOC / SPENT, 4)})

def n_for(hw): return math.ceil((1.96 * sd_cons / hw) ** 2)
targets = {t: n_for(t) for t in (0.05, 0.03, 0.02, 0.015, 0.01)}

# 能不能把 0.2493 与文献下界 0.53 区分开？需要的 n 极小 —— 关键是"和 0.53 不重叠"
gap = 0.53 - agg["mean_skill_jaccard"]
n_sep = math.ceil((1.96 * sd_cons / gap) ** 2)

# 分层：若要按 17 个行业各自报告（每层半宽 0.08）
n_per_stratum = n_for(0.08)

# A2 人工分类抽样：比例估计的半宽
def n_prop(hw, p=0.5): return math.ceil(1.96**2 * p * (1-p) / hw**2)
a2 = {f"±{int(h*100)}%": n_prop(h) for h in (0.10, 0.07, 0.05, 0.035, 0.025)}

out = {"generated_at": "2026-10-02",
       "observed": {"n_examples": len(js), "mean": round(mean, 4), "sd": round(sd, 4),
                    "sd_conservative": round(sd_cons, 4),
                    "full_29_mean": agg["mean_skill_jaccard"]},
       "plans": rows, "n_for_half_width": targets,
       "n_to_separate_from_lit_lower_bound": n_sep, "n_per_stratum_hw0.08": n_per_stratum,
       "a2_manual_sample_sizes": a2, "tokens_per_doc": TOK_PER_DOC}
os.makedirs(OUT, exist_ok=True)
json.dump(out, io.open(os.path.join(OUT, "power_analysis.json"), "w", encoding="utf-8"), ensure_ascii=False, indent=2)

L=[]; w=L.append
w("# S3 · T8 样本量规划\n")
w("> T8 计划把同文双解析从 29 组扩到 500 组。**500 是拍脑袋的数**，本文给出依据和花费。\n")
w(f"> 离散度估计：现有 10 条逐例 Jaccard 的 SD = **{sd:.4f}**（均值 {mean:.4f}）。")
w(f"> 因为只有 10 个点，SD 本身不稳，**保守上调 25% 取 {sd_cons:.4f}** 做规划。\n")
w(f"> 单条抽取成本按语料实测中位：{TOK_PER_DOC:,} token（input 2,328 + output 5,295）。\n")
w("## 一、不同样本量能达到的精度\n")
w("| 组数 | 均值 95% CI 半宽 | 预期区间（以 0.2493 为中心） | token | 占已花费 |")
w("|---:|---:|---|---:|---:|")
for r in rows:
    w(f"| {r['n_pairs']} | ±{r['ci_half_width']:.4f} | [{r['ci'][0]}, {r['ci'][1]}] | "
      f"{r['tokens']/1e6:.2f} M | {100*r['share_of_spent']:.2f}% |")
w("")
w("## 二、关键问题需要多少组\n")
w("| 要回答的问题 | 需要的组数 |")
w("|---|---:|")
w(f"| 「我们的一致性显著低于文献下界 0.53」 | **{n_sep}** |")
w(f"| 均值精确到 ±0.03 | {targets[0.03]} |")
w(f"| 均值精确到 ±0.02 | {targets[0.02]} |")
w(f"| 均值精确到 ±0.01 | {targets[0.01]} |")
w(f"| 按 17 个行业各自报告（每层 ±0.08） | 每层 {n_per_stratum}，共约 {17*n_per_stratum} |")
w("")
w("## 三、结论与建议\n")
w(f"**「显著低于文献」这个核心主张，{n_sep} 组就够了**——差距（0.53 − 0.25 ≈ 0.28）远大于抽样误差。")
w("扩样的真正目的不是证明主张，而是：\n")
w("1. **分层报告**（按行业、技能类别、JD 长度）——这需要每层几十组")
w("2. **给 A2 机制分解提供足够多的分歧项**")
w("3. **堵住「29 组太少」这个审稿意见**\n")
w(f"> **建议：300 组。** 均值精度 ±{rows[4]['ci_half_width']:.3f}，足够做 5–6 个主要行业的分层；")
w(f"> 花费约 {rows[4]['tokens']/1e6:.1f} M token，**是已花费的 {100*rows[4]['share_of_spent']:.1f}%**。")
w(f"> 500 组的边际收益不大（半宽只从 ±{rows[4]['ci_half_width']:.3f} 降到 ±{rows[5]['ci_half_width']:.3f}），")
w(f"> 但成本多出 {(rows[5]['tokens']-rows[4]['tokens'])/1e6:.1f} M token。\n")
w("> ⚠️ **但要注意第 7 章的 A3 结论**：如果第二个模型和第一个的漏抽率差异大，")
w("> 那么样本越大、门禁越容易报假变化。选第二个模型时要**选同一量级、同类型的模型**，")
w("> 不要用 0.8B 这种小模型（分支已核实其技能子任务解析成功率仅 42.31%）。\n")
w("## 四、A2 机制分解的人工抽样量\n")
w("各类占比估计的精度（最保守的 p=0.5）：\n")
w("| 目标半宽 | 需要人工分类的项数 | 按 20 秒/项 |")
w("|---|---:|---:|")
for k, v in a2.items():
    w(f"| {k} | {v} | {v*20/3600:.1f} 小时 |")
w("")
w("> ±5% 需要 385 项、约 2.1 小时——与 A2 报告里估的「400 项、2.2 小时」一致。")
io.open(os.path.join(OUT, "power_analysis.md"), "w", encoding="utf-8").write("\n".join(L))
print("SD=%.4f (保守 %.4f) | 区分文献下界需 %d 组 | ±0.02 需 %d 组" % (sd, sd_cons, n_sep, targets[0.02]))
for r in rows: print("  n=%4d  ±%.4f  %.2fM token (%.2f%%)" % (r["n_pairs"], r["ci_half_width"], r["tokens"]/1e6, 100*r["share_of_spent"]))
