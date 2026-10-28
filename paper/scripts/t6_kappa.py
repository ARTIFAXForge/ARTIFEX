# -*- coding: utf-8 -*-
"""T6 · 标注一致性（Cohen's κ）与锚定效应（两臂之差）

第一次标注：服务器归档 task_completion.jsonl 里这 200 个任务的原始标注（都是界面提交的，见 s6）。
第二次标注：
  A 臂（看得到预测）：新建项目导入 T6_armA_*_tasks_with_predictions.json 后的 Label Studio 导出（原配置）
  B 臂（盲标）      ：新建项目导入 T6_armB_blind.json 后的导出（T6B_blind_label_config.xml）
指标：每臂的领域 κ、等级 κ（bootstrap 区间）、技能的标注员间 F1；A 臂 − B 臂的 κ 差与区间（= 锚定效应的估计）。
功效提醒：每臂约 100 条时，κ 差要到约 0.2 才有八成把握测出（artifacts/annotation_power.md）——测不出不等于没有。

用法：python t6_kappa.py --arm-a <A臂导出1.json> [<A臂导出2.json> ...] --arm-b <B臂导出1.json> [<B臂导出2.json> ...]
     python t6_kappa.py --self-test        （合成数据，不写 artifacts）
"""
from __future__ import annotations

import argparse
import collections
import importlib.util
import io
import json
import os
import random
import shutil
import sys
import tempfile

import paths  # 同目录的 paths.py：论文脚本共用路径

sys.stdout.reconfigure(encoding="utf-8")
W = paths.PAPER
DB = paths.external("label_studio_db")
INDEX = os.path.join(W, "data", "annotation_samples", "T6_iaa_200_index.jsonl")
OUT = os.path.join(W, "artifacts")
B_REPS, SEED = 2000, 20261009

_spec = importlib.util.spec_from_file_location("t17", os.path.join(W, "scripts", "t17_eval_t5.py"))
t17 = importlib.util.module_from_spec(_spec)
_spec.loader.exec_module(t17)                  # 复用：skill_keys、parse_export（盲标配置）、kappa、prf


def parse_review_result(result):
    """原复核配置（看得到预测的那套）的 result → {field, level, skills}"""
    g, texts = {}, []
    for x in result or []:
        fn, v = x.get("from_name"), x.get("value") or {}
        if fn in ("field", "level") and v.get("choices"):
            g[fn] = v["choices"][0]
        elif fn == "skill_name":
            texts += [str(t) for t in v.get("text") or [] if str(t).strip()]
    g["skills"] = t17.skill_keys(texts)          # 与 T17、B 臂同一套技能名规范化
    return g


def first_annotations(task_ids):
    out = {}
    for line in io.open(os.path.join(DB, "task_completion.jsonl"), encoding="utf-8"):
        if line.strip():
            c = json.loads(line)
            if c["task_id"] in task_ids and c["task_id"] not in out:
                out[c["task_id"]] = parse_review_result(c.get("result"))
    return out


def parse_review_export(path):
    tasks = json.load(io.open(path, encoding="utf-8"))
    out = {}
    for t in tasks:
        rid = (t.get("data") or {}).get("record_id")
        anns = [a for a in t.get("annotations") or [] if not a.get("was_cancelled")]
        if rid and anns:
            anns.sort(key=lambda a: (a.get("created_at") or "", a.get("id") or 0))
            out[rid] = parse_review_result(anns[0].get("result"))
    return out


def boot_kappa(pairs, rng):
    if len(pairs) < 2:
        return None, [None, None], []
    ks = []
    for _ in range(B_REPS):
        k = t17.kappa([pairs[rng.randrange(len(pairs))] for _ in pairs])
        if k is not None:
            ks.append(k)
    ks.sort()
    return t17.kappa(pairs), [round(ks[int(.025 * (len(ks) - 1))], 4), round(ks[int(.975 * (len(ks) - 1))], 4)], ks


def analyze(first, second_by_arm, arm_of):
    rng = random.Random(SEED)
    out = {"arms": {}, "difference": {}}
    draws = {}
    for arm, second in second_by_arm.items():
        recs = [rid for rid, a in arm_of.items() if a == arm and rid in second and rid in first]
        res = {"n": len(recs)}
        for key in ("field", "level"):
            pairs = [(first[r].get(key), second[r].get(key)) for r in recs if first[r].get(key) and second[r].get(key)]
            k, ci, ks = boot_kappa(pairs, rng)
            res[f"{key}_kappa"], res[f"{key}_ci"], res[f"{key}_n"] = k, ci, len(pairs)
            draws[(arm, key)] = ks
        res["skills_f1"] = t17.prf([first[r]["skills"] for r in recs], [second[r]["skills"] for r in recs])["f1"]
        out["arms"][arm] = res
    if "A" in out["arms"] and "B" in out["arms"]:
        for key in ("field", "level"):
            a, b = draws.get(("A", key)) or [], draws.get(("B", key)) or []
            if a and b:
                rng2 = random.Random(SEED + 1)
                d = sorted(a[rng2.randrange(len(a))] - b[rng2.randrange(len(b))] for _ in range(B_REPS))
                out["difference"][key] = {"a_minus_b": round(out["arms"]["A"][f"{key}_kappa"] - out["arms"]["B"][f"{key}_kappa"], 4),
                                          "ci": [round(d[int(.025 * (B_REPS - 1))], 4), round(d[int(.975 * (B_REPS - 1))], 4)]}
    return out


def write_md(o, path):
    L = []
    w = L.append
    w("# T6 · 标注一致性与锚定效应\n")
    w("> 由 `scripts/t6_kappa.py` 生成。第一次标注取自服务器归档；第二次标注取自新建项目的导出。\n")
    w("| 臂 | 条数 | 领域 κ [95% CI] | 等级 κ [95% CI] | 技能 F1（两人之间） |")
    w("|---|---:|---|---|---:|")
    names = {"A": "A 臂（看得到预测）", "B": "B 臂（盲标）"}
    for arm, r in sorted(o["arms"].items()):
        w(f"| {names.get(arm, arm)} | {r['n']} | {r['field_kappa']} {r['field_ci']} | {r['level_kappa']} {r['level_ci']} | {r['skills_f1']} |")
    if o["difference"]:
        w("\n## 锚定效应（A 臂 κ − B 臂 κ）\n")
        for key, d in o["difference"].items():
            w(f"- {'领域' if key == 'field' else '等级'}：{d['a_minus_b']:+.3f}，95% CI {d['ci']}")
        w("\n区间不含 0：存在锚定效应（看得到预测时，第二位标注员与第一位更一致）。")
        w("区间含 0：**没有测出**——每臂约 100 条只能可靠测出约 0.2 以上的 κ 差（`annotation_power.md`），不能写成「没有锚定」。")
    io.open(path, "w", encoding="utf-8").write("\n".join(L))


def self_test():
    rng = random.Random(5)
    idx = [json.loads(l) for l in io.open(INDEX, encoding="utf-8") if l.strip()]
    first_t = first_annotations({r["task_id"] for r in idx})
    first = {r["record_id"]: first_t[r["task_id"]] for r in idx if r["task_id"] in first_t}
    arm_of = {r["record_id"]: ("A" if r["arm"].startswith("A") else "B") for r in idx}
    fields = sorted({v.get("field") for v in first.values() if v.get("field")})
    levels = ["intern", "junior", "intermediate", "senior", "expert"]

    def noisy(g, p):
        return {"field": g.get("field") if rng.random() > p else rng.choice(fields),
                "level": g.get("level") if rng.random() > p else rng.choice(levels),
                "skills": {s for s in g["skills"] if rng.random() > p}}
    tmp = tempfile.mkdtemp(prefix="t6_selftest_")
    exp_a = [{"data": {"record_id": rid}, "annotations": [{"id": 1, "result":
             [{"from_name": "field", "value": {"choices": [n["field"]]}}, {"from_name": "level", "value": {"choices": [n["level"]]}}]
             + [{"from_name": "skill_name", "value": {"text": [s]}} for s in n["skills"]]}]}
             for rid, a in arm_of.items() if a == "A" and rid in first for n in [noisy(first[rid], 0.05)]]
    exp_b = [{"data": {"record_id": rid}, "annotations": [{"id": 1, "result":
             [{"from_name": "field", "value": {"choices": [n["field"]]}}, {"from_name": "level", "value": {"choices": [n["level"]]}},
              {"from_name": "skills_required", "value": {"text": sorted(n["skills"])}}]}]}
             for rid, a in arm_of.items() if a == "B" and rid in first for n in [noisy(first[rid], 0.40)]]
    pa, pb = os.path.join(tmp, "a.json"), os.path.join(tmp, "b.json")
    json.dump(exp_a, io.open(pa, "w", encoding="utf-8"), ensure_ascii=False)
    json.dump(exp_b, io.open(pb, "w", encoding="utf-8"), ensure_ascii=False)
    o = analyze(first, {"A": parse_review_export(pa), "B": t17.parse_export_primary(pb)}, arm_of)
    assert o["arms"]["A"]["n"] == 99 and o["arms"]["B"]["n"] == 101, o["arms"]
    assert o["difference"]["level"]["a_minus_b"] > 0 and o["difference"]["level"]["ci"][0] > 0
    write_md(o, os.path.join(tmp, "t6.md"))
    shutil.rmtree(tmp, ignore_errors=True)
    print(f"自检通过（合成数据）：A 臂 99 条、B 臂 101 条对齐；等级 κ A {o['arms']['A']['level_kappa']} > B {o['arms']['B']['level_kappa']}，"
          f"差值区间 {o['difference']['level']['ci']} 不含 0。临时文件已清理。")


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--arm-a", nargs="*", default=[])
    ap.add_argument("--arm-b", nargs="*", default=[])     # 按人分项目时有多份导出
    ap.add_argument("--self-test", action="store_true")
    a = ap.parse_args()
    if a.self_test:
        self_test()
        return 0
    idx = [json.loads(l) for l in io.open(INDEX, encoding="utf-8") if l.strip()]
    first_t = first_annotations({r["task_id"] for r in idx})
    first = {r["record_id"]: first_t[r["task_id"]] for r in idx if r["task_id"] in first_t}
    arm_of = {r["record_id"]: ("A" if r["arm"].startswith("A") else "B") for r in idx}
    second = {}
    if a.arm_a:
        second["A"] = {}
        for p in a.arm_a:
            second["A"].update(parse_review_export(p))
    if a.arm_b:
        second["B"] = {}
        for p in a.arm_b:
            second["B"].update(t17.parse_export_primary(p))
    if not second:
        raise SystemExit("至少给一个臂的导出：--arm-a ... / --arm-b ...")
    o = analyze(first, second, arm_of)
    json.dump(o, io.open(os.path.join(OUT, "t6_results.json"), "w", encoding="utf-8"), ensure_ascii=False, indent=2)
    write_md(o, os.path.join(OUT, "t6_results.md"))
    print("已写出 artifacts/t6_results.{md,json}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
