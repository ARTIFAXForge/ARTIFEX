# -*- coding: utf-8 -*-
"""S9 · 「模型系统性高估资历」还是「等级缺少操作化定义」？

审计表 4：人工改 level 313 次，降级 241 : 升级 34 ≈ 7.09 : 1，论文骨架写作
「抽取模型系统性高估岗位资历」。

但抽取 prompt（1.3.2 / 1.3.3）**没有给 level 任何操作化定义**——只说「使用 Schema 允许的枚举值」。
仓库里唯一的年限映射在 evolution/web_supplement.py：
    intern 实习 · junior 初级 1-3年 · intermediate 社招 3-5年 · senior 高级 5年以上 · expert 专家 8年以上
模型没见过这条规则，人工复核时却可能按类似的年限直觉来判。

如果降级集中在「JD 明确写了年限、模型偏离年限映射、人工改到与映射一致」的记录上，
那 7:1 更准确的表述是**定义不一致**（模型缺少规则时默认偏高），而不是笼统的「高估」。

做法：只用界面提交的标注（见 S8）；从 JD 原文用正则抽取经验年限下限；按年限分档，
比较模型原判与人工终判各自与年限映射的一致率。全部确定性规则，无模型调用。
只读：服务器归档。输出：artifacts/level_definition.{md,json}
"""
from __future__ import annotations

import collections
import io
import json
import math
import os
import re
import sys

import paths  # 同目录的 paths.py：论文脚本共用路径

sys.stdout.reconfigure(encoding="utf-8")
DB = paths.external("label_studio_db")
OUT = paths.ARTIFACTS
ORDER = {"intern": 0, "junior": 1, "intermediate": 2, "senior": 3, "expert": 4}
CN = {"一": 1, "两": 2, "二": 2, "三": 3, "四": 4, "五": 5, "六": 6, "七": 7, "八": 8, "九": 9, "十": 10}
NUM = r"(\d{1,2}|[一两二三四五六七八九十])"
# 只认「年限 + 经验/工作」语境，避免把「3 年合同」「成立 10 年」之类算进来
PATTERNS = [
    re.compile(NUM + r"\s*(?:年|年度)?\s*[-~～—至到]\s*" + NUM + r"\s*年[^。；;\n]{0,8}?(?:经验|经历|工作)"),
    re.compile(NUM + r"\s*\+?\s*年(?:或|及)?(?:以上|左右|及以上)?[^。；;\n]{0,8}?(?:经验|经历|工作)"),
    re.compile(r"(?:经验|工作年限|工作经历)[^。；;\n]{0,6}?" + NUM + r"\s*年"),
]
FRESH = re.compile(r"应届|经验不限|不限经验|无经验|零经验|接受小白|无需经验|在校生|毕业生")
INTERN = re.compile(r"实习")


def to_int(s: str) -> int:
    return int(s) if s.isdigit() else CN.get(s, 0)


def min_years(text: str):
    best = None
    for p in PATTERNS:
        for m in p.finditer(text):
            y = to_int(m.group(1))
            if 0 < y <= 20:
                best = y if best is None else min(best, y)
    return best


def bucket(title: str, text: str):
    if INTERN.search(title or ""):
        return "实习岗"
    y = min_years(text)
    if y is not None:
        if y < 3:
            return "1-2年"
        if y < 5:
            return "3-4年"
        if y < 8:
            return "5-7年"
        return "8年+"
    if FRESH.search(text):
        return "应届/不限"
    return "未写年限"


MAPPING = {"实习岗": "intern", "应届/不限": "junior", "1-2年": "junior", "3-4年": "intermediate",
           "5-7年": "senior", "8年+": "expert"}
BUCKETS = ["实习岗", "应届/不限", "1-2年", "3-4年", "5-7年", "8年+", "未写年限"]


def first_choice(items, fn):
    for x in items:
        if x.get("from_name") == fn:
            c = (x.get("value") or {}).get("choices") or []
            if c:
                return c[0]
    return None


def main() -> int:
    tasks = {}
    for line in io.open(os.path.join(DB, "task.jsonl"), encoding="utf-8"):
        if line.strip():
            t = json.loads(line)
            d = t.get("data") or {}
            text = d.get("annotation_text") or ""
            title = text.split("\n", 1)[0]
            tasks[t["id"]] = (title, text)

    rows = []
    for line in io.open(os.path.join(DB, "task_completion.jsonl"), encoding="utf-8"):
        if not line.strip():
            continue
        c = json.loads(line)
        res = c.get("result") or []
        ui = (any(x.get("origin") is not None for x in res) or bool(c.get("draft_created_at"))
              or c.get("parent_prediction_id") is not None)
        if not ui:
            continue
        pred = ((c.get("prediction") or {}).get("result")) or []
        m, h = first_choice(pred, "level"), first_choice(res, "level")
        if m not in ORDER or h not in ORDER or c["task_id"] not in tasks:
            continue
        title, text = tasks[c["task_id"]]
        rows.append({"bucket": bucket(title, text), "model": m, "human": h})

    n = len(rows)
    moves = collections.Counter((r["model"], r["human"]) for r in rows if r["model"] != r["human"])
    down = [r for r in rows if ORDER[r["human"]] < ORDER[r["model"]]]
    up = [r for r in rows if ORDER[r["human"]] > ORDER[r["model"]]]

    per = {}
    for b in BUCKETS:
        sub = [r for r in rows if r["bucket"] == b]
        if not sub:
            continue
        exp = MAPPING.get(b)
        d = sum(1 for r in sub if ORDER[r["human"]] < ORDER[r["model"]])
        u = sum(1 for r in sub if ORDER[r["human"]] > ORDER[r["model"]])
        per[b] = {
            "n": len(sub), "down": d, "up": u,
            "model_dist": dict(collections.Counter(r["model"] for r in sub).most_common()),
            "human_dist": dict(collections.Counter(r["human"] for r in sub).most_common()),
            "mapping": exp,
            "model_matches_mapping": round(sum(r["model"] == exp for r in sub) / len(sub), 4) if exp else None,
            "human_matches_mapping": round(sum(r["human"] == exp for r in sub) / len(sub), 4) if exp else None,
        }

    # 两端压缩（中心趋势）：每档模型与人工的平均等级；低端、高端各做一次符号检验
    for b, p in per.items():
        sub = [r for r in rows if r["bucket"] == b]
        p["model_mean"] = round(sum(ORDER[r["model"]] for r in sub) / len(sub), 3)
        p["human_mean"] = round(sum(ORDER[r["human"]] for r in sub) / len(sub), 3)
        p["model_minus_human"] = round(p["model_mean"] - p["human_mean"], 3)

    def sign_test(k_up, k_down):
        n = k_up + k_down
        k = min(k_up, k_down)
        p = 2 * sum(math.comb(n, i) for i in range(k + 1)) / 2 ** n
        return min(1.0, p)

    segs = {"低端（应届/不限、1–2 年）": ["应届/不限", "1-2年"], "未写年限": ["未写年限"],
            "高端（5 年以上）": ["5-7年", "8年+"]}
    compression = {}
    for name, bs in segs.items():
        d_ = sum(per[b]["down"] for b in bs if b in per)
        u_ = sum(per[b]["up"] for b in bs if b in per)
        compression[name] = {"down": d_, "up": u_, "sign_test_p": float("%.3g" % sign_test(u_, d_))}

    # 降级中「模型偏离映射、人工改到映射」的占比
    explicit = [r for r in down if r["bucket"] in MAPPING]
    to_mapping = [r for r in explicit if r["human"] == MAPPING[r["bucket"]] and r["model"] != MAPPING[r["bucket"]]]
    out = {
        "generated_at": "2026-10-02", "n_ui_annotations_with_levels": n,
        "changed": len(down) + len(up), "down": len(down), "up": len(up),
        "top_moves": [{"from": a, "to": b, "count": k} for (a, b), k in moves.most_common(10)],
        "by_bucket": per,
        "downgrades_in_buckets_with_explicit_signal": len(explicit),
        "downgrades_moving_to_mapping": len(to_mapping),
        "downgrades_in_unstated_bucket": sum(1 for r in down if r["bucket"] == "未写年限"),
        "compression": compression,
    }
    with io.open(os.path.join(OUT, "level_definition.json"), "w", encoding="utf-8") as f:
        json.dump(out, f, ensure_ascii=False, indent=2)
    print(json.dumps(out, ensure_ascii=False, indent=1))
    return 0


def write_md() -> None:
    d = json.load(io.open(os.path.join(OUT, "level_definition.json"), encoding="utf-8"))
    L = []
    w = L.append
    w("# S9 · 等级偏差：「高估资历」还是「缺少定义」？\n")
    w("> 由 `scripts/s9_level_definition.py` 生成。只用**界面提交**的标注（见 `annotation_provenance.md`），")
    w("> 全部确定性规则，无模型调用。\n")
    w("## 背景\n")
    w("审计表 4 写的是「降级 241 : 升级 34 ≈ 7.09 : 1 → 抽取模型系统性高估岗位资历」。")
    w("但抽取 prompt（1.3.2 / 1.3.3）**没有给 level 任何操作化定义**，只要求使用枚举值。")
    w("仓库里唯一的年限映射在 `evolution/web_supplement.py`，模型从未见过：\n")
    w("| 等级 | 映射 |"); w("|---|---|")
    for k, v in (("intern", "实习"), ("junior", "初级 1–3 年"), ("intermediate", "社招 3–5 年"),
                 ("senior", "高级 5 年以上"), ("expert", "专家 8 年以上")):
        w(f"| `{k}` | {v} |")
    w("\n本文从 JD 原文用正则抽取经验年限下限（只认「年限 + 经验/工作」语境），按年限分档，")
    w("看降级发生在哪里、模型和人工各自离这条映射多远。\n")
    w(f"## 总体（界面标注，n = {d['n_ui_annotations_with_levels']:,}）\n")
    w(f"level 被改 **{d['changed']}** 次：降级 **{d['down']}**、升级 **{d['up']}**"
      f"（{d['down']/d['up']:.2f} : 1；含 API 批次时为 7.09 : 1）。\n")
    w("## ⭐ 按 JD 写明的年限分档\n")
    w("| 年限档 | 记录数 | 降级 | 升级 | 映射等级 | 模型原判符合映射 | 人工终判符合映射 |")
    w("|---|---:|---:|---:|---|---:|---:|")
    for b in BUCKETS:
        p = d["by_bucket"].get(b)
        if not p:
            continue
        mm = "—" if p["model_matches_mapping"] is None else f"{100*p['model_matches_mapping']:.1f}%"
        hm = "—" if p["human_matches_mapping"] is None else f"{100*p['human_matches_mapping']:.1f}%"
        w(f"| {b} | {p['n']} | {p['down']} | {p['up']} | {p['mapping'] or '—'} | {mm} | {hm} |")
    un = d["by_bucket"]["未写年限"]
    share_un = d["downgrades_in_unstated_bucket"] / d["down"]
    one2 = d["by_bucket"]["1-2年"]
    w("\n## 结论\n")
    w(f"**① 降级的 {100*share_un:.0f}%（{d['downgrades_in_unstated_bucket']}/{d['down']}）发生在 JD 根本没写年限的记录上。**")
    w(f"这一档有 {un['n']} 条（占 {100*un['n']/d['n_ui_annotations_with_levels']:.0f}%），"
      f"模型最常给 `intermediate`（{un['model_dist'].get('intermediate', 0)} 条，"
      f"{100*un['model_dist'].get('intermediate', 0)/un['n']:.1f}%），人工更常给 `junior`"
      f"（{un['human_dist'].get('junior', 0)} 条，{100*un['human_dist'].get('junior', 0)/un['n']:.1f}%）。")
    w("没有证据时该判什么，prompt 没有规定——这是**默认值的分歧**，不是「判错了」。\n")
    w(f"**② 另有 {one2['down']} 次降级（{100*one2['down']/d['down']:.0f}%）在「1–2 年」档。**")
    w(f"模型在这一档有 {one2['model_dist'].get('intermediate', 0)} 条判成 `intermediate`"
      f"（{100*one2['model_dist'].get('intermediate', 0)/one2['n']:.0f}%），"
      f"符合年限映射的只有 {100*one2['model_matches_mapping']:.1f}%；人工改后升到 {100*one2['human_matches_mapping']:.1f}%——"
      "人工往映射方向改，但也远没有严格执行它。\n")
    t34, t57 = d["by_bucket"]["3-4年"], d["by_bucket"]["5-7年"]
    rate = lambda p: 100 * p["down"] / p["n"]
    w(f"**③ 年限越高，降级越少：3–4 年档降级率 {rate(t34):.1f}%（{t34['down']}/{t34['n']}），"
      f"对比 1–2 年档 {rate(one2):.1f}%、未写年限档 {rate(un):.1f}%；"
      f"5–7 年档反而升级多于降级（{t57['up']} vs {t57['down']}）。**")
    w("所以不是全量程的「高估」，偏差集中在**量表低端、证据弱或缺失**的记录上。\n")
    w(f"**④ 在写明年限的档里，{d['downgrades_moving_to_mapping']}/{d['downgrades_in_buckets_with_explicit_signal']} 次降级"
      "是把模型偏离映射的判断改到了与映射一致。**\n")
    w("## ⭐ 更准确的描述：两端向中间压缩（中心趋势）\n")
    w("每档里模型原判与人工终判的**平均等级**（实习 0 · 初级 1 · 中级 2 · 高级 3 · 专家 4）：\n")
    w("| 年限档 | 记录数 | 模型平均 | 人工平均 | 模型 − 人工 |"); w("|---|---:|---:|---:|---:|")
    for b in BUCKETS:
        p = d["by_bucket"].get(b)
        if p:
            w(f"| {b} | {p['n']} | {p['model_mean']:.3f} | {p['human_mean']:.3f} | **{p['model_minus_human']:+.3f}** |")
    w("\n低年限档模型比人工**高**，3–4 年档接近，5 年以上档模型比人工**低**——两端都被往中间拉。")
    w("这和 LLM 在有序量表上的**中心趋势**一致（Zhang et al. 2026 在临床评分上报告了同样的「两端压缩」，"
      "且 few-shot 和改写 prompt 都消除不了；见 `literature_review.md` §2.8）。\n")
    w("| 区段 | 降级 | 升级 | 符号检验 p（双侧） | 证据强度 |"); w("|---|---:|---:|---:|---|")
    for name, c in d["compression"].items():
        strength = "**强**" if c["sign_test_p"] < 0.001 else ("提示性" if c["sign_test_p"] < 0.1 else "弱")
        w(f"| {name} | {c['down']} | {c['up']} | {c['sign_test_p']} | {strength} |")
    w("\n**如实写**：低端的压缩非常显著；高端方向相反但条数少，只能算**提示性**证据（p≈0.06）。")
    w("岗位样本集中在低年限，所以两端压缩在总数上表现为「降级远多于升级」——这就是 7.09 : 1 的来源。")
    w("另外，复核是看着模型预测做的，锚定会把人工终判往模型拉，**真实的压缩幅度很可能更大**（观测值偏保守）。\n")
    w("## 对论文的影响\n")
    w("| 原表述 | 建议改为 |"); w("|---|---|")
    w("| 抽取模型**系统性高估**岗位资历（7.09 : 1） | 模型的等级判断**向中间压缩**：资历证据弱或缺失时默认 `intermediate`，"
      "低年限岗位被判高、5 年以上岗位被判低（后者为提示性证据）；抽取 prompt 未给出等级的操作化定义。"
      "由于岗位集中在低年限，压缩在总数上表现为降级远多于升级 |")
    w("\n这个改写**更强**而不是更弱：它给出了机制（缺少定义 + 中心趋势），有外部文献的同类发现，并指向可检验的问题——")
    w("在 prompt 里写明定义能否缓解？注意 Yang et al. (2025) 与 Zhang et al. (2026) 都发现**补定义或改 prompt 未必有效**，"
      "所以这只能作为待检验的问题，不能预设结果。T17 在 T5 的盲标答案上会直接检验压缩是否存在（不受锚定影响）。\n")
    w("## 对 T5 的直接要求\n")
    w("T5 是独立测试集，等级必须有**写下来的**判定规则，否则测出来的是标注员各自的默认值。")
    w("规则见 `data/annotation_samples/标注细则.md` 第四节：JD 写明实习、年限或资历词的，按年限映射判；")
    w("都没写的（T5 里约四成）正是上面「默认值分歧」所在的一档，必须有人工答案才能比，所以按职责综合判断。")
    w("细则给出参考线索，但**不设固定默认值**：设了就等于替人工选了答案，模型偏高还是偏低就成了规则定出来的。")
    w("只有 JD 几乎没内容、实在判断不了时才选「证据不足」，这部分单独报告，不计入等级准确率。")
    w("T17 分「写明的」和「按职责判断的」两档报告等级准确率；后一档没有客观规则，可靠性用双标 κ 说明。\n")
    w("## 局限\n")
    w("- 年限靠正则抽取，会漏掉不规范写法（例如「三年左右相关从业背景」）；漏掉的记录落进「未写年限」档，使①偏保守")
    w("- 只用了界面标注；界面标注仍是**看着模型预测改**的，存在锚定（见 `literature_review.md` §2.5），人工终判本身也偏向模型原判")
    w("- 年限映射取自仓库代码，不是行业标准；它在这里只用作参照系，不用作「正确答案」")
    io.open(os.path.join(OUT, "level_definition.md"), "w", encoding="utf-8").write("\n".join(L))


if __name__ == "__main__":
    rc = main()
    write_md()
    raise SystemExit(rc)
