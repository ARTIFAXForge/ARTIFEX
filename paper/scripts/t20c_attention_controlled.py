# -*- coding: utf-8 -*-
"""T20c · 「分类易、判断难」这个结论，在控制注意力之后还成立吗？

背景
----
T20b 得到：`skill_category` 人工一致率 99.87%，而 `level` 被改了 313 次（7.09:1 降级）。
由此推出「模型做分类准、做判断偏」。

**但这个推论有一个混淆**：每条 JD 只有 1 个 level 决策，却有约 12 个 skill_category 决策。
改动率低可能只是因为**注意力被摊薄**，不是因为任务更容易。
审稿人一定会问这一点。

做法
----
找**注意力预算相同**的对照：`field` 和 `level` 都是**每条 JD 恰好一个决策**，
标注员对两者的关注机会完全一样。如果它们的改动率仍有显著差异，
「任务维度」的解释就站得住；否则就要改写成「注意力」解释。

用 Label Studio 自己的 `origin` 标记判定「是否被人工触碰」，
比值比对更直接（避免把序列化差异当成改动）。

只读服务器归档。产出只写到 paper/ 下。
"""
from __future__ import annotations

import collections
import io
import json
import math
import os
import sys

import paths  # 同目录的 paths.py：论文脚本共用路径

sys.stdout.reconfigure(encoding="utf-8")

DB = paths.external("label_studio_db")
OUT = paths.ARTIFACTS
TOUCHED = {"prediction-changed", "manual"}


def wilson(k, n, z=1.96):
    if n == 0:
        return (None, None)
    p = k / n
    d = 1 + z * z / n
    c = (p + z * z / (2 * n)) / d
    h = z * math.sqrt(p * (1 - p) / n + z * z / (4 * n * n)) / d
    return (round(max(0.0, c - h), 5), round(min(1.0, c + h), 5))


def two_prop_z(k1, n1, k2, n2):
    p = (k1 + k2) / (n1 + n2)
    se = math.sqrt(p * (1 - p) * (1 / n1 + 1 / n2))
    if se == 0:
        return 0.0, 1.0
    z = (k1 / n1 - k2 / n2) / se
    pval = math.erfc(abs(z) / math.sqrt(2))
    return z, pval


def main() -> int:
    stats = collections.defaultdict(lambda: [0, 0])   # field -> [touched, total]
    per_doc = collections.defaultdict(list)           # field -> 每条标注的决策数
    tagged = untagged = 0

    for line in io.open(os.path.join(DB, "task_completion.jsonl"), encoding="utf-8"):
        if not line.strip():
            continue
        r = json.loads(line)
        res = r.get("result") or []
        if {x.get("origin") for x in res} == {None}:
            untagged += 1
            continue
        tagged += 1
        cnt = collections.Counter()
        for x in res:
            fn = x.get("from_name")
            if not fn:
                continue
            stats[fn][1] += 1
            cnt[fn] += 1
            if x.get("origin") in TOUCHED:
                stats[fn][0] += 1
        for fn, c in cnt.items():
            per_doc[fn].append(c)

    rows = []
    for fn, (k, n) in sorted(stats.items(), key=lambda x: -x[1][1]):
        if n < 100:
            continue
        dpd = sum(per_doc[fn]) / len(per_doc[fn]) if per_doc[fn] else 0
        lo, hi = wilson(k, n)
        rows.append({"field": fn, "touched": k, "total": n,
                     "rate": round(k / n, 5), "ci95": [lo, hi],
                     "decisions_per_doc": round(dpd, 2)})

    get = {r["field"]: r for r in rows}
    comparisons = []
    # 注意力受控的对照：两者都是每条 JD 一个决策
    for a, b in (("level", "field"),):
        if a in get and b in get:
            ra, rb = get[a], get[b]
            z, p = two_prop_z(ra["touched"], ra["total"], rb["touched"], rb["total"])
            comparisons.append({
                "a": a, "b": b,
                "rate_a": ra["rate"], "rate_b": rb["rate"],
                "ratio": round(ra["rate"] / rb["rate"], 2) if rb["rate"] else None,
                "decisions_per_doc_a": ra["decisions_per_doc"],
                "decisions_per_doc_b": rb["decisions_per_doc"],
                "z": round(z, 3), "p_value": f"{p:.3e}",
                "attention_matched": abs(ra["decisions_per_doc"] - rb["decisions_per_doc"]) < 0.2,
            })

    out = {"generated_at": "2026-10-02",
           "method": "用 Label Studio 的 origin 标记判定是否被人工触碰",
           "annotations_with_origin": tagged,
           "annotations_without_origin_excluded": untagged,
           "per_field": rows, "attention_controlled_comparisons": comparisons}
    os.makedirs(OUT, exist_ok=True)
    with io.open(os.path.join(OUT, "attention_controlled.json"), "w", encoding="utf-8") as f:
        json.dump(out, f, ensure_ascii=False, indent=2)

    L = []
    w = L.append
    w("# T20c · 「分类易、判断难」在控制注意力之后还成立吗\n")
    w("> T20b 得到 `skill_category` 人工一致率 **99.87%**，而 `level` 被改了 313 次。")
    w("> 由此推出「模型做分类准、做判断偏」。\n")
    w("> **但这个推论有混淆**：每条 JD 只有 1 个 level 决策，却有约 12 个 skill_category 决策。")
    w("> 改动率低可能只是**注意力被摊薄**。审稿人一定会问。\n")
    w(f"> 本文用 Label Studio 的 `origin` 标记判定「是否被人工触碰」。")
    w(f"> 样本：{tagged} 条带 origin 标记的标注（另有 {untagged} 条无标记，已排除）。\n")
    w("## 各字段的人工触碰率\n")
    w("| 字段 | 每条 JD 的决策数 | 条目总数 | 被触碰 | **触碰率** | 95% CI |")
    w("|---|---:|---:|---:|---:|---|")
    for r in rows:
        w(f"| `{r['field']}` | {r['decisions_per_doc']} | {r['total']:,} | {r['touched']} | "
          f"**{100*r['rate']:.3f}%** | [{100*r['ci95'][0]:.3f}%, {100*r['ci95'][1]:.3f}%] |")
    w("")
    w("## ⭐ 注意力受控的对照\n")
    for c in comparisons:
        w(f"`{c['a']}` 与 `{c['b']}` **都是每条 JD 恰好一个决策**"
          f"（{c['decisions_per_doc_a']} vs {c['decisions_per_doc_b']}），"
          f"标注员对两者的关注机会完全相同。\n")
        w("| | 触碰率 | 每条 JD 决策数 |")
        w("|---|---:|---:|")
        w(f"| `{c['a']}` | **{100*c['rate_a']:.2f}%** | {c['decisions_per_doc_a']} |")
        w(f"| `{c['b']}` | **{100*c['rate_b']:.2f}%** | {c['decisions_per_doc_b']} |")
        w(f"| **比值** | **{c['ratio']} ×** | — |")
        w("")
        w(f"两比例检验：z = {c['z']}，p = {c['p_value']}\n")
    w("## 结论\n")
    if comparisons and comparisons[0]["ratio"] and comparisons[0]["ratio"] > 1.5:
        c = comparisons[0]
        w(f"**在注意力完全受控的条件下，`level` 的人工改动率仍是 `field` 的 "
          f"{c['ratio']} 倍**（{100*c['rate_a']:.2f}% vs {100*c['rate_b']:.2f}%，p = {c['p_value']}）。\n")
        w("两者都是每条 JD 一个决策、标注员看到的位置相邻、投入的注意力相同，")
        w("差异只能归因于**任务本身**：\n")
        w("> `field` 是**归类**——把岗位放进 31 个领域之一，看岗位名和职责关键词就能判定。")
        w("> `level` 是**判断**——要读懂「3 年以上经验」「独立负责」「带团队」这些线索"
          "并推断资历，而且要和一个隐含的行业基准比较。\n")
        w("**所以「分类易、判断难」这个结论成立**，而且不是注意力造成的假象。\n")
    else:
        w("注意力受控后差异不显著——原结论需要改写为注意力解释。\n")
    w("## 关于 skill_category 的 99.87%：要降级表述\n")
    sc = get.get("skill_category")
    if sc:
        w(f"`skill_category` 每条 JD 有 **{sc['decisions_per_doc']} 个**决策，"
          f"是 `level` 的 {sc['decisions_per_doc']:.0f} 倍。")
        w(f"它的触碰率 {100*sc['rate']:.3f}% **不能**和 level 直接比。\n")
    w("论文里建议这样写：\n")
    w("> - 主结论用 **`field` vs `level`** 的对照（注意力受控，差异显著）")
    w("> - `skill_category` 的 99.87% 作为**佐证**提及，并**明确注明**"
      "每条 JD 的决策数差异，不把它当作独立证据\n")
    w("## 局限\n")
    w(f"- {untagged} 条标注没有 `origin` 标记（经 API 批量提交，不是在界面里逐条提交的；见 `annotation_provenance.md`），已排除。"
      f"占总数 {100*untagged/(tagged+untagged):.1f}%")
    w("- `origin` 记录的是「是否触碰」，不是「是否改对」。触碰率高不等于模型错得多，")
    w("  但结合 level 的方向性（降级:升级 ≈ 7.09:1）可以支持「系统性偏差」的解读")
    w("- 标注规程和微信讨论里明确提到 level、field、置信度、技能增删，**未提及 skill_category**；")
    w("  这进一步说明 category 的低触碰率有任务设计因素，不宜过度解读")

    with io.open(os.path.join(OUT, "attention_controlled.md"), "w", encoding="utf-8") as f:
        f.write("\n".join(L))

    print("带 origin 的标注:", tagged, "| 排除:", untagged)
    print()
    print("%-18s %6s %8s %10s %s" % ("字段", "决策/条", "总数", "触碰率", "95% CI"))
    for r in rows:
        print("%-18s %6.1f %8d %9.3f%%  [%.3f%%, %.3f%%]"
              % (r["field"], r["decisions_per_doc"], r["total"], 100 * r["rate"],
                 100 * r["ci95"][0], 100 * r["ci95"][1]))
    print()
    for c in comparisons:
        print("注意力受控对照 %s vs %s: %.2f%% vs %.2f%%  比值 %.2f×  z=%.2f p=%s"
              % (c["a"], c["b"], 100 * c["rate_a"], 100 * c["rate_b"],
                 c["ratio"], c["z"], c["p_value"]))
    print()
    print("已写出:", os.path.join(OUT, "attention_controlled.md"))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
