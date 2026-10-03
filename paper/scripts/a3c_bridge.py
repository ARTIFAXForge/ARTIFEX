# -*- coding: utf-8 -*-
"""A3c · 把实测的 Jaccard 接到仿真的 ε 上：我们落在临界线哪一侧？"""
from __future__ import annotations
import io, json, os, sys
import paths  # 同目录的 paths.py：论文脚本共用路径
sys.stdout.reconfigure(encoding="utf-8")
SRC = os.path.join(paths.BACKEND, "evaluation", "job_evolution_real_jd_replay.json")
OUT = paths.ARTIFACTS

d = json.load(io.open(SRC, encoding="utf-8"))
ab = d["skill_resolution_ablation"]["corpus"]
rows = []
for tag, label in (("before", "仅归一化"), ("after", "归一化 + OpenFuse")):
    s = ab[tag]
    n1 = s["before_skill_occurrences"]; n2 = s["after_skill_occurrences"]
    sh = s["shared_skill_occurrences"]
    # 独立性假设： sh = |T|(1-e1)(1-e2),  n1 = |T|(1-e1),  n2 = |T|(1-e2)
    T = n1 * n2 / sh
    e1, e2 = 1 - n1 / T, 1 - n2 / T
    rows.append({"variant": label, "n1": n1, "n2": n2, "shared": sh,
                 "implied_true_size": round(T, 1),
                 "eps1": round(e1, 4), "eps2": round(e2, 4),
                 "asymmetry": round(abs(e2 - e1), 4),
                 "jaccard": round(sh / (n1 + n2 - sh), 4)})

crit = {100: 0.24, 200: 0.18, 500: 0.12, 1000: 0.08}
L = []; w = L.append
w("# A3c · 把实测 Jaccard 接到仿真参数上\n")
w("> A3/A3b 给出的是「不对称度超过多少会失控」。")
w("> 本文反过来问：**我们实测的跨模型分歧，对应多大的不对称度？落在临界线哪一侧？**\n")
w("## 反推方法\n")
w("设两个模型面对同一份 JD、存在一个共同的「真实技能集」T，各自以 (1−ε₁)、(1−ε₂) 的比例抽到，")
w("且两者的漏抽**相互独立**。则：\n")
w("```\n|S₁| = |T|(1−ε₁)      |S₂| = |T|(1−ε₂)      |S₁∩S₂| = |T|(1−ε₁)(1−ε₂)\n```\n")
w("三式联立可解出 |T|、ε₁、ε₂。\n")
w("## 反推结果\n")
w("| 条件 | \|S₁\| | \|S₂\| | 共有 | Jaccard | 推得 \|T\| | ε₁ | ε₂ | **不对称度** |")
w("|---|---:|---:|---:|---:|---:|---:|---:|---:|")
for r in rows:
    w(f"| {r['variant']} | {r['n1']} | {r['n2']} | {r['shared']} | {r['jaccard']:.4f} | "
      f"{r['implied_true_size']} | {r['eps1']:.3f} | {r['eps2']:.3f} | **{r['asymmetry']:.3f}** |")
w("")
r = rows[-1]
w("## 两个结论\n")
w(f"**① 两个模型的漏抽率都超过 50%**（ε₁≈{rows[-1]['eps1']:.2f}、ε₂≈{rows[-1]['eps2']:.2f}）。")
w("也就是说，任一单模型抽取都只覆盖了推定真实技能集的不到一半。\n")
w(f"**② 但不对称度只有 {r['asymmetry']:.3f}** —— 两个模型「漏得一样多」，只是漏的**不是同一批**。\n")
w("把这个数放到 A3b 的临界线上：\n")
w("| 每窗岗位数 | 临界不对称度 | 我们的 {:.3f} | 判定 |".format(r["asymmetry"]))
w("|---:|---:|---:|---|")
for n, c in crit.items():
    ok = r["asymmetry"] < c
    w(f"| {n} | {c} | {r['asymmetry']:.3f} | {'✅ 安全' if ok else '❌ 失控'} |")
w("")
w("**所以：在当前规模（每窗几十到几百条）下，跨模型比较勉强安全；")
w("但到每窗 1000 条时就逼近临界线了。**\n")
w("> 这把论文的两半接上了：第 4 章测出「抽取很不稳」，")
w("> 第 6 章的门禁之所以还能用，**不是因为它识破了噪声，而是因为两个模型的漏抽率恰好接近**。")
w("> 一旦换成漏抽率差异更大的两个模型（或同一模型的两个版本），门禁就会开始报假变化。\n")
w("## 重要局限：独立性假设\n")
w("反推依赖**漏抽相互独立**这个假设。真实情况多半是**正相关**的——")
w("两个模型都容易抽到显眼的技能、都容易漏掉隐晦的。若正相关，则：\n")
w("- 实际共有量会**高于**独立假设的预测")
w("- 反推出的 |T| 偏大、ε 偏高")
w("- **不对称度的估计方向不确定**\n")
w("> 因此上表应读作**数量级参考**，不是精确测量。")
w("> 要得到可靠的 ε，需要一个人工标注的「真实技能集」做金标准——")
w("> 这正好是 T5（标 300 条独立测试集）的副产品之一。**建议 T5 标注时一并记录"
  "「模型漏掉的技能」**，就能直接测 ε 而不用反推。")
io.open(os.path.join(OUT, "jaccard_to_epsilon.md"), "w", encoding="utf-8").write("\n".join(L))
json.dump({"rows": rows, "critical": crit},
          io.open(os.path.join(OUT, "jaccard_to_epsilon.json"), "w", encoding="utf-8"),
          ensure_ascii=False, indent=2)
for r in rows:
    print("%-20s |T|=%.1f  eps1=%.3f eps2=%.3f  不对称=%.3f  Jaccard=%.4f"
          % (r["variant"], r["implied_true_size"], r["eps1"], r["eps2"],
             r["asymmetry"], r["jaccard"]))
print("已写出:", os.path.join(OUT, "jaccard_to_epsilon.md"))
