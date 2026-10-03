# -*- coding: utf-8 -*-
"""S2 · 九场景门禁对比的置信区间（配对、按批次聚类的 bootstrap）

现状：`count-free-1.3` vs `legacy-1.0` 的 P / R / F1 / 稳定技能误报率全是**点估计**。
顶会审稿会要求区间，而且要求区间算对：

1. **按批次聚类**：10,250 次判断分在 380 个批次里，同一批次内的判断共享时间线，
   不独立。逐判断重采样会**低估**方差。正确做法是对批次重采样。
2. **配对**：两个 profile 跑在**完全相同的批次**上。论文要主张的是「改进幅度」，
   所以对同一组重采样批次同时算两者，直接给出**差值**的区间。

实现：直接调用仓库的 `load_evaluation_dataset` / `build_evaluation_batches` /
`diff_skill_profile` / `LEGACY_PROFILE` / `GUARDED_PROFILE`，指标定义逐字照搬
`classification_metrics`，保证与原报告口径一致。
"""
from __future__ import annotations

import collections
import io
import json
import os
import random
import sys
import zlib
from pathlib import Path

import paths  # 同目录的 paths.py：论文脚本共用路径

sys.path.insert(0, paths.BACKEND_SRC)
sys.stdout.reconfigure(encoding="utf-8")

from artifex.evaluation.job_evolution import (  # noqa: E402
    GUARDED_PROFILE, LEGACY_PROFILE, build_evaluation_batches, load_evaluation_dataset,
)
from artifex.evolution.pipeline import diff_skill_profile  # noqa: E402

DATASET = Path(paths.BACKEND, "tests", "fixtures", "job_evolution_golden.json")
OUT = paths.ARTIFACTS
B = 2000
SEED = 20261002
LABELS = ("added", "removed", "strengthened", "weakened", "stable")


def batch_confusion(batch, profile):
    res = diff_skill_profile(batch.timeline, **profile.options)
    pred = {c.skill_id: (c.change_type if c.change_type is not None else "stable") for c in res.changes}
    return collections.Counter((t, pred.get(sid, "stable")) for sid, t in batch.labels.items())


def metrics(conf):
    true_change = sum(c for (t, _), c in conf.items() if t != "stable")
    pred_change = sum(c for (_, p), c in conf.items() if p != "stable")
    tp = sum(c for (t, p), c in conf.items() if t != "stable" and p != "stable")
    stable = sum(c for (t, _), c in conf.items() if t == "stable")
    sfp = sum(c for (t, p), c in conf.items() if t == "stable" and p != "stable")
    P = tp / pred_change if pred_change else 0.0
    R = tp / true_change if true_change else 0.0
    F = 2 * P * R / (P + R) if P + R else 0.0
    f1s = []
    for lab in LABELS:
        ltp = conf.get((lab, lab), 0)
        lfp = sum(c for (t, p), c in conf.items() if p == lab and t != lab)
        lfn = sum(c for (t, p), c in conf.items() if t == lab and p != lab)
        lp = ltp / (ltp + lfp) if ltp + lfp else 0.0
        lr = ltp / (ltp + lfn) if ltp + lfn else 0.0
        f1s.append(2 * lp * lr / (lp + lr) if lp + lr else 0.0)
    return {"precision": P, "recall": R, "f1": F, "macro_f1": sum(f1s) / len(f1s),
            "stable_fpr": sfp / stable if stable else 0.0}


def ci(xs):
    xs = sorted(xs)
    return [round(xs[int(0.025 * len(xs))], 4), round(xs[int(0.975 * len(xs)) - 1], 4)]


def boot(batch_ids, confs_l, confs_g, rng):
    """对给定批次集合做配对聚类 bootstrap。"""
    keys = ("precision", "recall", "f1", "macro_f1", "stable_fpr")
    acc = {p: {k: [] for k in keys} for p in ("legacy", "guarded", "diff")}
    n = len(batch_ids)
    for _ in range(B):
        samp = [batch_ids[rng.randrange(n)] for _ in range(n)]
        cl, cg = collections.Counter(), collections.Counter()
        for i in samp:
            cl.update(confs_l[i]); cg.update(confs_g[i])
        ml, mg = metrics(cl), metrics(cg)
        for k in keys:
            acc["legacy"][k].append(ml[k]); acc["guarded"][k].append(mg[k])
            acc["diff"][k].append(mg[k] - ml[k])
    return {p: {k: ci(v) for k, v in d.items()} for p, d in acc.items()}


def main() -> int:
    ds = load_evaluation_dataset(DATASET)
    batches = build_evaluation_batches(ds)
    confs_l = [batch_confusion(b, LEGACY_PROFILE) for b in batches]
    confs_g = [batch_confusion(b, GUARDED_PROFILE) for b in batches]
    scen = [b.scenario_id for b in batches]
    allc_l, allc_g = sum(confs_l, collections.Counter()), sum(confs_g, collections.Counter())
    point = {"legacy": metrics(allc_l), "guarded": metrics(allc_g)}
    rng = random.Random(SEED)

    overall = boot(list(range(len(batches))), confs_l, confs_g, rng)
    by_scen = {}
    for s in sorted(set(scen)):
        ids = [i for i, x in enumerate(scen) if x == s]
        cl = sum((confs_l[i] for i in ids), collections.Counter())
        cg = sum((confs_g[i] for i in ids), collections.Counter())
        by_scen[s] = {"batches": len(ids), "point": {"legacy": metrics(cl), "guarded": metrics(cg)},
                      "ci": boot(ids, confs_l, confs_g, random.Random(SEED + zlib.crc32(s.encode("utf-8")) % 1000))}
        # 不用 hash(s)：字符串 hash 每次启动随机化，分场景区间会无法复现

    out = {"generated_at": "2026-10-02", "method": "配对、按批次聚类的 percentile bootstrap",
           "B": B, "seed": SEED, "batches": len(batches),
           "examples": sum(sum(c.values()) for c in confs_g),
           "overall": {"point": point, "ci": overall}, "by_scenario": by_scen}
    os.makedirs(OUT, exist_ok=True)
    json.dump(out, io.open(os.path.join(OUT, "evolution_bootstrap_ci.json"), "w", encoding="utf-8"),
              ensure_ascii=False, indent=2)

    def fmt(v): return f"{v:.4f}"
    L = []; w = L.append
    w("# S2 · 九场景门禁对比的置信区间\n")
    w(f"> 方法：**配对、按批次聚类**的 percentile bootstrap，B = {B}，seed = {SEED}。")
    w(f"> {len(batches)} 个批次、{out['examples']:,} 次判断。")
    w("> 直接调用仓库的数据加载、批次构建与检测函数，指标定义逐字照搬 `classification_metrics`。\n")
    w("> **为什么按批次聚类**：同一批次内的判断共享一条时间线，不独立。逐判断重采样会低估方差。\n")
    w("> **为什么配对**：两个 profile 跑在完全相同的批次上。论文要主张的是「改进幅度」，")
    w("> 所以直接给**差值**的区间，而不是两个各自的区间（后者会因为忽略配对而过宽）。\n")
    w("## 一、总体（点估计 + 95% CI）\n")
    w("| 指标 | legacy-1.0 | count-free-1.3 | **差值（count-free − legacy）** |")
    w("|---|---|---|---|")
    labs = {"precision": "Change Precision", "recall": "Change Recall", "f1": "Change F1",
            "macro_f1": "Macro-F1", "stable_fpr": "稳定技能误报率"}
    for k, lab in labs.items():
        pl, pg = point["legacy"][k], point["guarded"][k]
        cl, cg, cd = overall["legacy"][k], overall["guarded"][k], overall["diff"][k]
        w(f"| {lab} | {fmt(pl)} [{cl[0]}, {cl[1]}] | **{fmt(pg)}** [{cg[0]}, {cg[1]}] | "
          f"**{pg - pl:+.4f}** [{cd[0]:+.4f}, {cd[1]:+.4f}] |")
    w("")
    sig = [lab for k, lab in labs.items()
           if (overall["diff"][k][0] > 0 or overall["diff"][k][1] < 0)]
    w(f"**差值区间不跨 0 的指标**：{', '.join(sig)}。\n")
    w("## 二、分场景（重点看统计陷阱场景）\n")
    w("| 场景 | 批次 | legacy 误报率 | count-free 误报率 | 误报率差值 95% CI | count-free F1 |")
    w("|---|---:|---|---|---|---|")
    for s, v in by_scen.items():
        pl, pg = v["point"]["legacy"]["stable_fpr"], v["point"]["guarded"]["stable_fpr"]
        cd = v["ci"]["diff"]["stable_fpr"]; fg = v["point"]["guarded"]["f1"]
        flag = " ⚠️" if s in ("low_prevalence_trap", "large_n_trivial_effect", "threshold_crossing") else ""
        w(f"| `{s}`{flag} | {v['batches']} | {fmt(pl)} | **{fmt(pg)}** | [{cd[0]:+.4f}, {cd[1]:+.4f}] | {fmt(fg)} |")
    w("")
    w("## 三、可以写进论文的句子\n")
    d = overall["diff"]
    w(f"> 在 {len(batches)} 个批次、{out['examples']:,} 次判断上，count-free-1.3 相对阈值型 legacy-1.0 "
      f"将稳定技能误报率从 {point['legacy']['stable_fpr']:.4f} 降至 {point['guarded']['stable_fpr']:.4f}"
      f"（差值 95% CI [{d['stable_fpr'][0]:+.4f}, {d['stable_fpr'][1]:+.4f}]，配对聚类 bootstrap），"
      f"变化精确率提高 {point['guarded']['precision'] - point['legacy']['precision']:+.4f}"
      f"（[{d['precision'][0]:+.4f}, {d['precision'][1]:+.4f}]）。\n")
    w("## 局限\n")
    w("- 这份 gold 是**固定种子的合成场景**，原报告自己也写明「不等价于人工标注真实招聘市场数据」")
    w("- bootstrap 区间反映的是**这组合成场景内**的抽样不确定性，不反映合成场景与真实市场之间的差距")
    w("- 部分场景（如 `low_prevalence_trap`）没有真实变化，change precision/recall 在该场景内无定义，只看误报率")
    io.open(os.path.join(OUT, "evolution_bootstrap_ci.md"), "w", encoding="utf-8").write("\n".join(L))

    print("批次 %d | 判断 %d | B=%d" % (len(batches), out["examples"], B))
    for k, lab in labs.items():
        print("  %-16s legacy %.4f  guarded %.4f  diff %+.4f  CI[%+.4f, %+.4f]"
              % (lab, point["legacy"][k], point["guarded"][k],
                 point["guarded"][k] - point["legacy"][k], overall["diff"][k][0], overall["diff"][k][1]))
    print("已写出:", os.path.join(OUT, "evolution_bootstrap_ci.md"))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
