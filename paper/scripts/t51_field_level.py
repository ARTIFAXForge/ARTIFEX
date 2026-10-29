# -*- coding: utf-8 -*-
"""T51 · 换尺子对领域、等级两种构念的影响（只描述）

文档池上同一批岗位，A = DeepSeek 存档，B = GLM-5.3（或文档池跑完后的 4B），比较两把尺子给出的领域（field）和等级（level）：
  - 一致率与 Cohen κ（T17 的 kappa）；
  - 各类别的比例与逐类配对 McNemar 精确检验（是这一类 / 不是），BH（q = 0.05），与 T34 同一实现；
  - 各类别的临界窗口 n*（与 T50 同一公式：前后两窗各 n 条时，假变化有一半机会被报成显著；不做多重比较校正）；
  - 等级按 intern < junior < intermediate < senior < expert 排序，报 B 比 A 高、低的岗位比例和平均差几级。
B 没给出标签的岗位（解析失败或缺这一项）不进这一构念的配对，条数照报。

用法（在 paper/ 下，用后端的 Python）：
  python scripts/t51_field_level.py --pair glm
  python scripts/t51_field_level.py --pair 4b       文档池跑完后
  python scripts/t51_field_level.py --self-test
输出：artifacts/t51_field_level_<pair>.{md,json}
"""
from __future__ import annotations

import argparse
import datetime
import importlib.util
import io
import json
import os
import sys

import paths  # 同目录的 paths.py：论文脚本共用路径

sys.stdout.reconfigure(encoding="utf-8")
W = paths.PAPER
LEVELS = ("intern", "junior", "intermediate", "senior", "expert")
Z50 = 1.96


def _load(name: str, file: str):
    spec = importlib.util.spec_from_file_location(name, os.path.join(W, "scripts", file))
    mod = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mod)
    return mod


t50 = _load("t50", "t50_critical_window.py")   # B 的路径；t50.t34：文档池、McNemar、BH（t34.t32）
t34 = t50.t34
t17 = _load("t35", "t35_instruments.py").t17  # kappa()


def labels_a(ids: list) -> dict:
    want, out = set(ids), {}
    for line in io.open(t34.CORPUS, encoding="utf-8"):
        if line.strip():
            r = json.loads(line)
            if r["record_id"] in want:
                a = r.get("annotation") or {}
                out[r["record_id"]] = {"field": a.get("field"), "level": a.get("level")}
    return out


def labels_b(path: str) -> dict:
    """4B 的行在 parsed 里，GLM 的行在 annotation 里（同 t34.b_readings）；失败记为没有标签。"""
    out = {}
    for line in io.open(path, encoding="utf-8"):
        if line.strip():
            r = json.loads(line)
            a = r.get("parsed") if "parsed" in r else (r.get("annotation") if r.get("status") == "succeeded" else None)
            out[r["record_id"]] = {"field": (a or {}).get("field"), "level": (a or {}).get("level")}
    return out


def compare(pairs: list) -> dict:
    """pairs：[(A 的标签, B 的标签)]，两边都有标签的岗位。"""
    n = len(pairs)
    cats = sorted({x for p in pairs for x in p})
    rows, pv = [], {}
    for c in cats:
        a, b = sum(x == c for x, _ in pairs), sum(y == c for _, y in pairs)
        only_a = sum(x == c and y != c for x, y in pairs)
        only_b = sum(x != c and y == c for x, y in pairs)
        pv[c] = t34.binom_two_sided(min(only_a, only_b), only_a + only_b)
        d, pbar = (b - a) / n, (a + b) / (2 * n)
        rows.append({"category": c, "rate_A": round(a / n, 4), "rate_B": round(b / n, 4), "diff": round(d, 4),
                     "p": float(f"{pv[c]:.3g}"), "n_star": round(2 * pbar * (1 - pbar) * (Z50 / d) ** 2) if d else None})
    rej = set(t34.t32.benjamini_hochberg_rejections(pv, false_discovery_rate=0.05))
    for r in rows:
        r["significant"] = r["category"] in rej
    rows.sort(key=lambda r: -abs(r["diff"]))
    return {"n": n, "agreement": round(sum(x == y for x, y in pairs) / n, 4), "kappa": t17.kappa(pairs),
            "categories": len(rows), "significant": len(rej), "rows": rows}


def ordinal(pairs: list) -> dict:
    rank = {v: i for i, v in enumerate(LEVELS)}
    d = [rank[y] - rank[x] for x, y in pairs if x in rank and y in rank]
    return {"n": len(d), "share_B_higher": round(sum(v > 0 for v in d) / len(d), 4),
            "share_B_lower": round(sum(v < 0 for v in d) / len(d), 4), "mean_shift": round(sum(d) / len(d), 4)}


def analyze(A: dict, B: dict, ids: list) -> dict:
    o = {}
    for k in ("field", "level"):
        pairs = [(A[i][k], B[i][k]) for i in ids if A.get(i, {}).get(k) and B.get(i, {}).get(k)]
        o[k] = {**compare(pairs), "missing_A": sum(1 for i in ids if not A.get(i, {}).get(k)),
                "missing_B": sum(1 for i in ids if not B.get(i, {}).get(k))}
    o["level"]["ordinal"] = ordinal([(A[i]["level"], B[i]["level"]) for i in ids
                                     if A.get(i, {}).get("level") and B.get(i, {}).get("level")])
    return o


def run(pair: str) -> int:
    ids = t34.pool_ids()
    B = labels_b(t50.B_RUNS[pair])
    if len(B) < len(ids):
        raise SystemExit(f"B 只读了 {len(B)}/{len(ids)} 条：文档池跑完后再算")
    o = {"pair": pair, "n_docs": len(ids), **analyze(labels_a(ids), B, ids),
         "meta": {"run_at": datetime.datetime.now().isoformat(timespec="seconds"), "b_run": os.path.relpath(t50.B_RUNS[pair], W)}}
    json.dump(o, io.open(os.path.join(paths.ARTIFACTS, f"t51_field_level_{pair}.json"), "w", encoding="utf-8"), ensure_ascii=False, indent=1)
    write_md(o, os.path.join(paths.ARTIFACTS, f"t51_field_level_{pair}.md"))
    print(f"已写出 artifacts/t51_field_level_{pair}.{{md,json}}：领域 κ {o['field']['kappa']}、{o['field']['significant']}/"
          f"{o['field']['categories']} 类显著；等级 κ {o['level']['kappa']}、{o['level']['significant']}/{o['level']['categories']} 级显著")
    return 0


def write_md(o: dict, path: str) -> None:
    name = {"glm": "GLM-5.3-Flash", "4b": "4B（ckpt-2100）"}[o["pair"]]
    yes = lambda v: "是" if v else "否"   # noqa: E731
    L = [f"# T51 · 换尺子对领域、等级的影响：DeepSeek → {name}（只描述）\n",
         f"> 由 `scripts/t51_field_level.py` 生成，{o['meta']['run_at']}。文档池 {o['n_docs']} 条，同一批岗位。"
         "n* 与 T50 同一公式（不做多重比较校正，是乐观的下界）。\n"]
    for k, title in (("level", "等级"), ("field", "领域")):
        r = o[k]
        L += [f"## {title}\n", f"两边都有标签 {r['n']} 条（A 缺 {r['missing_A']}、B 缺 {r['missing_B']}）；一致率 {r['agreement']}，"
              f"κ = {r['kappa']}；{r['significant']}/{r['categories']} 类比例显著不同（BH 5%）。\n"]
        if k == "level":
            d = r["ordinal"]
            L.append(f"B 比 A 判得高的岗位 {d['share_B_higher']:.1%}，判得低的 {d['share_B_lower']:.1%}，平均差 {d['mean_shift']:+.3f} 级。\n")
        L += ["| 类别 | A | B | 差 | p | 显著 | n* |", "|---|---:|---:|---:|---:|---|---:|"]
        L += [f"| {x['category']} | {x['rate_A']:.3f} | {x['rate_B']:.3f} | {x['diff']:+.3f} | {x['p']} | {yes(x['significant'])} | "
              f"{x['n_star'] if x['n_star'] is not None else '—'} |" for x in r["rows"][:15]]
        L.append("")
    io.open(path, "w", encoding="utf-8").write("\n".join(L) + "\n")


def self_test() -> int:
    import random
    rng = random.Random(4)
    ids = [f"d{i}" for i in range(2000)]
    A = {i: {"field": rng.choice(["sales", "it", "hr"]), "level": rng.choice(LEVELS[1:4])} for i in ids}
    up = {"junior": "intermediate", "intermediate": "senior", "senior": "senior"}
    B = {i: {"field": A[i]["field"], "level": up[A[i]["level"]] if rng.random() < 0.3 else A[i]["level"]} for i in ids}
    B["d0"] = {"field": None, "level": None}
    o = analyze(A, B, ids)
    assert o["field"]["significant"] == 0 and o["field"]["kappa"] == 1.0 and o["field"]["missing_B"] == 1, o["field"]
    assert o["level"]["significant"] >= 2 and o["level"]["ordinal"]["share_B_lower"] == 0 and o["level"]["ordinal"]["mean_shift"] > 0.1
    print(f"自检通过：领域不变时 0 类显著、κ = 1；等级整体上移时 {o['level']['significant']} 级显著，平均上移 "
          f"{o['level']['ordinal']['mean_shift']} 级；缺标签的岗位单独计数")
    return 0


def main() -> int:
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--pair", choices=sorted(t50.B_RUNS))
    ap.add_argument("--self-test", action="store_true")
    a = ap.parse_args()
    if a.self_test:
        return self_test()
    if not a.pair:
        raise SystemExit("需要 --pair glm|4b")
    return run(a.pair)


if __name__ == "__main__":
    raise SystemExit(main())
