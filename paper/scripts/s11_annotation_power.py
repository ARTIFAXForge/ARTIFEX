# -*- coding: utf-8 -*-
"""S11 · T5 / T6 / T17 的统计功效：样本量够不够回答各自的问题

三个问题：
  ① T6 两臂设计（A 臂 99 条看预测 / B 臂 101 条盲标）能检出多大的锚定效应？
  ② T5 的 20% 双标（60 条）给出的 κ 有多精确？
  ③ T17 在 T5 的 300 条上比较两个模型的准确率，能检出多大的差距？

方法：κ 部分用蒙特卡洛（按给定的类别分布和一致率生成两位标注员的标签，算 Cohen's κ 的抽样分布）；
准确率差异用配对的 McNemar 精确检验做模拟功效。全部是计算，不涉及任何真实标注。
类别分布取自真实数据：等级用界面标注的人工终判分布，领域用语料的领域分布（前若干类 + 其他）。
输出：artifacts/annotation_power.{md,json}
"""
from __future__ import annotations

import collections
import io
import json
import math
import os
import random
import sys

import paths  # 同目录的 paths.py：论文脚本共用路径

sys.stdout.reconfigure(encoding="utf-8")
W = paths.PAPER
OUT = os.path.join(W, "artifacts")
SEED = 20261004
R = 4000                                   # 每个格子的模拟次数

# 等级的人工终判分布（界面标注，level_definition.json 各档 human_dist 汇总）
LEVEL_P = None


def level_dist():
    d = json.load(io.open(os.path.join(OUT, "level_definition.json"), encoding="utf-8"))
    c = collections.Counter()
    for b in d["by_bucket"].values():
        c.update(b["human_dist"])
    tot = sum(c.values())
    return {k: v / tot for k, v in c.items()}


def field_dist():
    c = collections.Counter()
    with io.open(paths.external("corpus"), encoding="utf-8") as f:
        for line in f:
            if line.strip():
                c[(json.loads(line).get("annotation") or {}).get("field")] += 1
    tot = sum(c.values())
    return {k: v / tot for k, v in c.items()}


def draw(dist, rng):
    x, acc = rng.random(), 0.0
    for k, p in dist.items():
        acc += p
        if x <= acc:
            return k
    return k


def kappa(a, b):
    n = len(a)
    po = sum(x == y for x, y in zip(a, b)) / n
    ca, cb = collections.Counter(a), collections.Counter(b)
    pe = sum(ca[k] * cb.get(k, 0) for k in ca) / (n * n)
    return (po - pe) / (1 - pe) if pe < 1 else 0.0


def simulate_pair(dist, n, p_agree, rng):
    """两位标注员：第一位按 dist 出标签；第二位以 p_agree 照抄，否则按 dist 独立重抽（可能碰巧相同）。"""
    a, b = [], []
    for _ in range(n):
        x = draw(dist, rng)
        a.append(x)
        b.append(x if rng.random() < p_agree else draw(dist, rng))
    return a, b


def kappa_of(dist, p_agree, rng, n=20000):
    a, b = simulate_pair(dist, n, p_agree, rng)
    return kappa(a, b)


def p_for_kappa(dist, target, rng):
    lo, hi = 0.0, 1.0
    for _ in range(18):
        mid = (lo + hi) / 2
        if kappa_of(dist, mid, rng, 8000) < target:
            lo = mid
        else:
            hi = mid
    return (lo + hi) / 2


def kappa_sd(dist, p_agree, n, rng):
    ks = [kappa(*simulate_pair(dist, n, p_agree, rng)) for _ in range(R)]
    m = sum(ks) / R
    return m, math.sqrt(sum((k - m) ** 2 for k in ks) / (R - 1))


def mde_kappa_diff(sd_a, sd_b, alpha=0.05, power=0.80):
    z = 1.959964 + 0.841621
    return z * math.sqrt(sd_a ** 2 + sd_b ** 2)


def mcnemar_power(n, acc_a, delta, discord, rng, reps=R):
    """配对比较：模型 A 准确率 acc_a，模型 B 高 delta；不一致比例 discord。返回精确 McNemar 检验的功效。"""
    # 不一致格：b = A 对 B 错，c = A 错 B 对；c - b = delta, b + c = discord
    pc = (discord + delta) / 2
    pb = (discord - delta) / 2
    if pb < 0:
        return float("nan")
    hits = 0
    for _ in range(reps):
        b = c = 0
        for _ in range(n):
            x = rng.random()
            if x < pb:
                b += 1
            elif x < pb + pc:
                c += 1
        m = b + c
        if m == 0:
            continue
        k = min(b, c)
        p = sum(math.comb(m, i) for i in range(0, k + 1)) / 2 ** m * 2
        hits += p < 0.05
    return hits / reps


def main() -> int:
    rng = random.Random(SEED)
    ld = level_dist()
    fd = field_dist()
    out = {"seed": SEED, "reps": R, "level_dist": ld}

    # ① T6：κ 的抽样标准差与两臂可检出的最小差
    t6 = []
    for name, dist in (("level", ld), ("field", fd)):
        for k_target in (0.6, 0.7, 0.8):
            p = p_for_kappa(dist, k_target, rng)
            m_a, sd_a = kappa_sd(dist, p, 99, rng)
            m_b, sd_b = kappa_sd(dist, p, 101, rng)
            m_60, sd_60 = kappa_sd(dist, p, 60, rng)
            m_200, sd_200 = kappa_sd(dist, p, 200, rng)
            t6.append({"label": name, "kappa": k_target,
                       "sd_n99": round(sd_a, 4), "sd_n101": round(sd_b, 4),
                       "mde_two_arm": round(mde_kappa_diff(sd_a, sd_b), 3),
                       "ci_halfwidth_n60": round(1.96 * sd_60, 3),
                       "ci_halfwidth_n200": round(1.96 * sd_200, 3),
                       "mde_two_arm_if_200_per_arm": round(mde_kappa_diff(sd_200, sd_200), 3)})
    out["t6_kappa"] = t6

    # ② 文献里锚定效应的量级，换算到 κ 尺度做参照
    # ACL Findings 2025：专家–LLM 一致率 43.9% → 71.5%（+27.6 个百分点）。按等级分布换算成 κ
    def kappa_from_po(dist, po_target):
        lo, hi = 0.0, 1.0
        for _ in range(18):
            mid = (lo + hi) / 2
            a, b = simulate_pair(dist, 8000, mid, rng)
            po = sum(x == y for x, y in zip(a, b)) / len(a)
            if po < po_target:
                lo = mid
            else:
                hi = mid
        a, b = simulate_pair(dist, 20000, (lo + hi) / 2, rng)
        return kappa(a, b)
    lit = {"po_before": 0.439, "po_after": 0.715,
           "kappa_before_level": round(kappa_from_po(ld, 0.439), 3),
           "kappa_after_level": round(kappa_from_po(ld, 0.715), 3)}
    lit["kappa_diff_level"] = round(lit["kappa_after_level"] - lit["kappa_before_level"], 3)
    out["literature_anchoring_effect"] = lit

    # ③ T17：配对准确率比较的功效
    t17 = []
    for n in (200, 300):
        for acc, delta, disc in ((0.76, 0.05, 0.15), (0.76, 0.08, 0.15), (0.76, 0.10, 0.20),
                                 (0.86, 0.05, 0.10), (0.86, 0.08, 0.12)):
            t17.append({"n": n, "acc_a": acc, "delta": delta, "discordant": disc,
                        "power": round(mcnemar_power(n, acc, delta, disc, rng, 1500), 3)})
    out["t17_mcnemar"] = t17
    for n in (200, 300):
        out.setdefault("accuracy_ci_halfwidth", {})[str(n)] = {
            str(p): round(1.96 * math.sqrt(p * (1 - p) / n), 3) for p in (0.76, 0.86)}

    with io.open(os.path.join(OUT, "annotation_power.json"), "w", encoding="utf-8") as f:
        json.dump(out, f, ensure_ascii=False, indent=2)
    write_md(out)
    print(json.dumps({k: out[k] for k in ("t6_kappa", "literature_anchoring_effect")}, ensure_ascii=False, indent=1))
    return 0


def write_md(o: dict) -> None:
    L = []
    w = L.append
    w("# S11 · T5 / T6 / T17 的统计功效\n")
    w(f"> 由 `scripts/s11_annotation_power.py` 生成（蒙特卡洛，每格 {o['reps']} 次，种子 {o['seed']}）。")
    w("> 类别分布取自真实数据（等级：界面标注的人工终判；领域：语料）。不涉及任何真实标注。\n")
    w("## 一、T6 两臂设计能检出多大的锚定效应\n")
    w("| 字段 | 假设 κ | 单臂 κ 的标准差（≈100 条） | **两臂可检出的最小 κ 差**（80% 功效） | 若每臂 200 条 |")
    w("|---|---:|---:|---:|---:|")
    for r in o["t6_kappa"]:
        w(f"| {r['label']} | {r['kappa']} | {r['sd_n99']} | **{r['mde_two_arm']}** | {r['mde_two_arm_if_200_per_arm']} |")
    lit = o["literature_anchoring_effect"]
    w(f"\n**参照**：文献测得的锚定效应是一致率 {100*lit['po_before']:.1f}% → {100*lit['po_after']:.1f}%。"
      f"按我们的等级分布换算到 κ 尺度，约为 {lit['kappa_before_level']} → {lit['kappa_after_level']}，"
      f"**差 {lit['kappa_diff_level']}**。\n")
    mde_lv = [r for r in o["t6_kappa"] if r["label"] == "level" and r["kappa"] == 0.7][0]["mde_two_arm"]
    w("**结论**：")
    w(f"- 每臂约 100 条时，两臂 κ 差要达到约 **{mde_lv}** 才能有 80% 的把握检出（等级、κ≈0.7 时）。")
    w(f"- 文献量级的锚定效应（κ 差约 {lit['kappa_diff_level']}）**能检出**；只有它的一半左右的效应，大概率测不出来。")
    w("- 所以：两臂设计适合回答「有没有大的锚定效应」，**测不出不等于没有**——写论文时要这样表述。")
    w("- 想测得更细，每臂要到约 200 条（见右列），T6 的工时随之翻倍。\n")
    w("## 二、T5 双标 60 条，κ 有多精确\n")
    w("| 字段 | 假设 κ | 95% 区间半宽（60 条） | 若 200 条 |")
    w("|---|---:|---:|---:|")
    for r in o["t6_kappa"]:
        w(f"| {r['label']} | {r['kappa']} | ±{r['ci_halfwidth_n60']} | ±{r['ci_halfwidth_n200']} |")
    w("\n60 条足以说明「测试集本身可靠到什么程度」（例如 κ 在 0.6–0.8 之间），够写进论文的数据描述。\n")
    w("## 三、T17：在 T5 上比较两个模型，能检出多大的准确率差\n")
    w("配对比较（同一批 JD 上两个模型各判一次），精确 McNemar 检验，α = 0.05：\n")
    w("| 条数 | 模型 A 准确率 | B 比 A 高 | 两模型判法不同的比例 | 功效 |")
    w("|---:|---:|---:|---:|---:|")
    for r in o["t17_mcnemar"]:
        w(f"| {r['n']} | {r['acc_a']} | +{r['delta']} | {r['discordant']} | {r['power']} |")
    w("\n**结论**：300 条能可靠检出 8–10 个百分点的差距，5 个百分点的差距检出把握不大；降到 200 条时功效明显下降。")
    w("所以试标后如果速度允许，**尽量保持 300 条**；降到 200 条只适合「只报各模型准确率、不做两两显著性比较」。\n")
    ci = o["accuracy_ci_halfwidth"]
    w(f"单个模型准确率的 95% 区间半宽：300 条时约 ±{ci['300']['0.76']}（准确率 0.76）/ ±{ci['300']['0.86']}（0.86）；"
      f"200 条时约 ±{ci['200']['0.76']} / ±{ci['200']['0.86']}。\n")
    w("## 局限\n")
    w("- κ 模拟假设分歧是随机的；真实分歧集中在相邻等级（如中级↔初级），加权 κ 会更高，但两臂比较的功效结论不变")
    w("- 「两模型判法不同的比例」是假设值，T17 跑完后可用实测值重算")
    io.open(os.path.join(OUT, "annotation_power.md"), "w", encoding="utf-8").write("\n".join(L))


if __name__ == "__main__":
    raise SystemExit(main())
