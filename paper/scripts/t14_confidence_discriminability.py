# -*- coding: utf-8 -*-
"""T14 · 模型置信度有没有区分度？

问题：全库 98.6% 的技能 mention 置信度 ≥ 0.8。如果置信度和"人工是否认可"之间
没有单调关系，那么任何基于置信度阈值的分析（包括 T19 选择性预测的 2 人周）都是
无效的。

做法：拿 2,065 条专家复核当基准，对三个层面分别检验——
  1. field_confidence  vs  人工是否改了 field
  2. level_confidence  vs  人工是否改了 level
  3. 技能的 confidence  vs  人工是否保留了该技能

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
CORPUS = paths.external("corpus")
OUT = paths.ARTIFACTS

TASK_REC: dict = {}
CORPUS_SKILLS: dict = {}


def load_joins() -> None:
    """task_id -> record_id，以及 record_id -> {技能名: 置信度}（取自语料）。

    预测侧的 result 条目不带 meta，所以技能置信度要从语料里取。
    """
    for line in io.open(os.path.join(DB, "task.jsonl"), encoding="utf-8"):
        if not line.strip():
            continue
        r = json.loads(line)
        d = r.get("data") or {}
        if d.get("record_id"):
            TASK_REC[r["id"]] = d["record_id"]
    need = set(TASK_REC.values())
    for line in io.open(CORPUS, encoding="utf-8"):
        if not line.strip():
            continue
        r = json.loads(line)
        rid = r.get("record_id")
        if rid not in need:
            continue
        m = {}
        for sk in ((r.get("annotation") or {}).get("skills") or []):
            nm = (sk.get("name") or "").strip()
            if nm and isinstance(sk.get("confidence"), (int, float)):
                m[nm] = sk["confidence"]
        CORPUS_SKILLS[rid] = m

BINS = [(0.0, 0.5), (0.5, 0.7), (0.7, 0.8), (0.8, 0.85),
        (0.85, 0.9), (0.9, 0.95), (0.95, 1.0), (1.0, 1.01)]


def binof(c):
    for lo, hi in BINS:
        if lo <= c < hi:
            return (lo, hi)
    return None


def wilson(k, n, z=1.96):
    """二项比例的 Wilson 置信区间，小样本比正态近似稳。"""
    if n == 0:
        return (None, None)
    p = k / n
    d = 1 + z * z / n
    c = (p + z * z / (2 * n)) / d
    h = z * math.sqrt(p * (1 - p) / n + z * z / (4 * n * n)) / d
    return (round(max(0.0, c - h), 4), round(min(1.0, c + h), 4))


def scalar_val(items, fn):
    for x in items:
        if x.get("from_name") == fn:
            v = x.get("value") or {}
            for k in ("choices", "text", "number"):
                if k in v:
                    u = v[k]
                    if isinstance(u, list):
                        u = u[0] if u else None
                    return u
    return None


def main() -> int:
    load_joins()
    print("关联: task->record %d 条，带技能的 record %d 条"
          % (len(TASK_REC), len(CORPUS_SKILLS)))
    # field / level：标量，干净
    field_bins = collections.defaultdict(lambda: [0, 0])   # bin -> [kept, total]
    level_bins = collections.defaultdict(lambda: [0, 0])
    # 技能：按预测侧的 confidence 分桶，看是否被保留
    skill_bins = collections.defaultdict(lambda: [0, 0])
    n = 0

    for line in io.open(os.path.join(DB, "task_completion.jsonl"), encoding="utf-8"):
        if not line.strip():
            continue
        n += 1
        r = json.loads(line)
        res = r.get("result") or []
        pred = ((r.get("prediction") or {}).get("result")) or []

        # --- field ---
        pc = scalar_val(pred, "field_confidence")
        pf, hf = scalar_val(pred, "field"), scalar_val(res, "field")
        if isinstance(pc, (int, float)) and pf is not None and hf is not None:
            b = binof(float(pc))
            if b:
                field_bins[b][1] += 1
                if pf == hf:
                    field_bins[b][0] += 1

        # --- level ---
        lc = scalar_val(pred, "level_confidence")
        pl, hl = scalar_val(pred, "level"), scalar_val(res, "level")
        if isinstance(lc, (int, float)) and pl is not None and hl is not None:
            b = binof(float(lc))
            if b:
                level_bins[b][1] += 1
                if pl == hl:
                    level_bins[b][0] += 1

        # --- 技能：置信度取自语料（预测侧 result 不带 meta），按 record_id 关联 ---
        rid = TASK_REC.get(r.get("task_id"))
        pred_skills = CORPUS_SKILLS.get(rid, {})
        kept = set()
        for x in res:
            if x.get("from_name") == "skill_name":
                v = (x.get("value") or {}).get("text")
                if isinstance(v, list) and v:
                    kept.add(str(v[0]).strip())
                m = (x.get("meta") or {}).get("item")
                if isinstance(m, dict) and m.get("name"):
                    kept.add(m["name"].strip())
        for name, conf in pred_skills.items():
            if not isinstance(conf, (int, float)):
                continue
            b = binof(float(conf))
            if not b:
                continue
            skill_bins[b][1] += 1
            if name in kept:
                skill_bins[b][0] += 1

    def table(d, label):
        rows = []
        for b in BINS:
            k, t = d.get(b, [0, 0])
            if t == 0:
                continue
            lo, hi = wilson(k, t)
            rows.append({"bin": f"[{b[0]:.2f}, {b[1]:.2f})", "n": t,
                         "kept": k, "rate": round(k / t, 4),
                         "ci_low": lo, "ci_high": hi})
        return {"label": label, "rows": rows}

    out = {
        "generated_at": "2026-10-01",
        "question": "模型置信度能否预测人工是否认可",
        "annotations_scanned": n,
        "field": table(field_bins, "field_confidence vs 人工保留 field"),
        "level": table(level_bins, "level_confidence vs 人工保留 level"),
        "skills": table(skill_bins, "skill confidence vs 人工保留该技能"),
    }

    # 单调性判定：最低桶与最高桶的保留率差，且 CI 不重叠
    def verdict(t):
        rows = [r for r in t["rows"] if r["n"] >= 30]
        if len(rows) < 2:
            return "样本不足，无法判定"
        lo, hi = rows[0], rows[-1]
        gap = hi["rate"] - lo["rate"]
        sep = lo["ci_high"] is not None and hi["ci_low"] is not None and lo["ci_high"] < hi["ci_low"]
        if gap > 0.05 and sep:
            return f"✅ 有区分度（最低桶 {lo['rate']:.3f} → 最高桶 {hi['rate']:.3f}，差 {gap:+.3f}，CI 不重叠）"
        if gap > 0.02:
            return f"⚠️ 弱区分度（差 {gap:+.3f}，CI {'不' if sep else ''}重叠）"
        return f"❌ 无区分度（最低桶 {lo['rate']:.3f} → 最高桶 {hi['rate']:.3f}，差 {gap:+.3f}）"

    for k in ("field", "level", "skills"):
        out[k]["verdict"] = verdict(out[k])

    os.makedirs(OUT, exist_ok=True)
    with io.open(os.path.join(OUT, "confidence_discriminability.json"), "w", encoding="utf-8") as f:
        json.dump(out, f, ensure_ascii=False, indent=2)

    L = []
    w = L.append
    w("# T14 · 置信度区分度检验\n")
    w("> 问题：全库 98.6% 的技能 mention 置信度 ≥ 0.8。")
    w("> 如果置信度预测不了人工是否认可，基于阈值的选择性预测（T19，2 人周）就不成立。\n")
    w(f"> 基准：{n} 条专家复核。由 `scripts/t14_confidence_discriminability.py` 生成。\n")
    for key, title in (("field", "表 1 · field_confidence"),
                       ("level", "表 2 · level_confidence"),
                       ("skills", "表 3 · 技能 confidence")):
        t = out[key]
        w(f"## {title}\n")
        w(f"**{t['label']}**\n")
        w("| 置信度区间 | 样本数 | 人工保留 | 保留率 | 95% Wilson CI |")
        w("|---|---:|---:|---:|---|")
        for r in t["rows"]:
            w(f"| `{r['bin']}` | {r['n']} | {r['kept']} | **{r['rate']:.4f}** | "
              f"[{r['ci_low']}, {r['ci_high']}] |")
        w("")
        w(f"**判定**：{t['verdict']}\n")
    w("---\n")
    w("## 对 T19（选择性预测重构）的结论\n")
    verds = [out[k]["verdict"] for k in ("field", "level", "skills")]
    if all(v.startswith("❌") for v in verds):
        w("三个层面**都没有区分度**。按置信度排序做 risk–coverage 曲线会接近水平线，")
        w("AURC 没有区分力。**建议取消 T19，把 2 人周挪给 T8（扩大同文双解析样本）。**")
    elif any(v.startswith("✅") for v in verds):
        w("至少一个层面**有区分度**。T19 可以做，但只在有区分度的那个层面上做，")
        w("并在论文里说明另外几个层面为什么不行——**这本身也是一个发现**。")
    else:
        w("区分度很弱。T19 风险较高，建议先用半天做一张 risk–coverage 草图再决定是否投入。")
    with io.open(os.path.join(OUT, "confidence_discriminability.md"), "w", encoding="utf-8") as f:
        f.write("\n".join(L))

    print("扫描标注:", n)
    for k in ("field", "level", "skills"):
        print(f"  {k:7s} {out[k]['verdict']}")
    print()
    print("已写出:", os.path.join(OUT, "confidence_discriminability.md"))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
