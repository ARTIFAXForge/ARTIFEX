# -*- coding: utf-8 -*-
"""T69 amendment 3（事后修正，在看过登记的那一次分析之后）：退化规则不再因为个别失败的评论把整个运行判成退化。

登记的那一次（scripts/t69_glm.py --final，2026-11-24 10:42 +0800，结果登记在 a162006）沿用了 T66 的退化规则
t66_criterion.degenerate。其中「d 里有 NaN」一条，在 T66 里指逐类分数出了技术故障；T69 却把失败的评论记成 NaN 行，
所以 5,000 条里只失败 1 条的运行也被判退化，T69 计划自己加的「失败或缺的评论超过 10%」一条永远用不上。
修正只有一处：T66 规则的理由里去掉「NaN rows」这一条；「全是 NaN」、每条标签数、出现至少 10 次的类别数照旧
（都只在有标签的评论上算），再加计划的 10% 失败规则。各检验本来就只用两边都有标签的评论
（t66.k1_pair、k2_pair、flips_by_r 和 H3 都按两边非 NaN 取评论），不变。
其余一律照 scripts/t69_glm.py（那个文件不改，这里只在调用期间换掉它的 degenerate），
结果写到 artifacts/t69_glm_am1.{md,json}，不覆盖登记的那一次；这两个文件已存在时不再分析。
用法（在 paper/ 下）：
  python scripts/t69_glm_am1.py --self-test
  python scripts/t69_glm_am1.py --final      只跑一次
"""
from __future__ import annotations

import argparse
import importlib.util
import io
import json
import os
import sys
import tempfile

import numpy as np

import paths  # 同目录的 paths.py：论文脚本共用路径

sys.stdout.reconfigure(encoding="utf-8")
W = paths.PAPER
_spec = importlib.util.spec_from_file_location("t69_glm", os.path.join(W, "scripts", "t69_glm.py"))
t69 = importlib.util.module_from_spec(_spec)
_spec.loader.exec_module(t69)
t66 = t69.t66
A_RUN, B_RUN, B_RERUN = t69.A_RUN, t69.B_RUN, t69.B_RERUN
REGISTERED_DEGENERATE = t69.degenerate
OUT = os.path.join(paths.ARTIFACTS, "t69_glm_am1")
NOTE = "T69 amendment 3: degeneracy without the 'NaN rows' reason of the T66 rule, plus the plan's 10% failure rule"


def degenerate(d, info) -> list:
    """amendment 3 的退化规则：T66 的规则去掉「NaN rows」一条，再加计划的 10% 失败规则。"""
    why = [w for w in t66.degenerate(d) if not w.startswith("NaN rows")]
    if info["failed_or_missing"] > t69.MAX_FAIL_SHARE * d.shape[0]:
        why.append(f"failed or missing {info['failed_or_missing']}")
    return why


def analyze(*args, **kw) -> dict:
    """t69.analyze，只是退化规则换成上面的 degenerate。"""
    t69.degenerate = degenerate
    try:
        o = t69.analyze(*args, **kw)
    finally:
        t69.degenerate = REGISTERED_DEGENERATE
    o["amendment"] = NOTE
    return o


def write_md(o: dict, path: str) -> None:
    t69.write_md(o, path)
    body = io.open(path, encoding="utf-8").read().split("\n", 1)[1]
    head = "# T69 · 结果（amendment 3：退化规则修正后再分析一次；其余按 artifacts/t69_glm_plan.md 执行）"
    io.open(path, "w", encoding="utf-8", newline="\n").write(head + "\n" + body)


def self_test() -> int:
    rows, dA, dB = t66.synth(n=3000)
    lab = lambda d: np.where(d > 0, 1.0, -1.0)     # noqa: E731  托管模型只有标签
    rng = np.random.default_rng(4)
    A, B = lab(dA), lab(dB)
    R = B.copy()
    R[rng.random(R.shape) < 0.01] *= -1                # 重跑：少量对称翻转
    info0 = {"rows_seen": 3000, "failed_or_missing": 0, "served_models": {"x": 3000}}
    infos = {k: dict(info0) for k in (A_RUN, B_RUN, B_RERUN)}

    # 1. 没有失败的评论时，和登记的分析逐项相同
    o_reg = t69.analyze(rows, {A_RUN: A, B_RUN: B, B_RERUN: R}, infos, sizes=(1000, None), r_splits=40)
    o_am = analyze(rows, {A_RUN: A, B_RUN: B, B_RERUN: R}, infos, sizes=(1000, None), r_splits=40)
    o_am.pop("amendment")
    assert json.dumps(t66.jsonable(o_reg), sort_keys=True) == json.dumps(t66.jsonable(o_am), sort_keys=True)

    # 2. 两遍各失败 1 条：登记的规则判两遍都退化（重现那一次），修正后不判；检验只用两边都有标签的评论
    A1, B1 = A.copy(), B.copy()
    A1[5], B1[17] = np.nan, np.nan
    infos1 = {A_RUN: dict(info0, failed_or_missing=1), B_RUN: dict(info0, failed_or_missing=1), B_RERUN: dict(info0)}
    o1_reg = t69.analyze(rows, {A_RUN: A1, B_RUN: B1, B_RERUN: R}, infos1, sizes=(1000,), r_splits=5)
    assert o1_reg["status"] == "not testable" and set(o1_reg["degenerate"]) == {A_RUN, B_RUN}, o1_reg["degenerate"]
    o1 = analyze(rows, {A_RUN: A1, B_RUN: B1, B_RERUN: R}, infos1, sizes=(1000, None), r_splits=40)
    assert not o1["degenerate"] and o1["verdicts"]["H1"] and o1["verdicts"]["H2"] and o1["verdicts"]["H3"], o1["verdicts"]
    assert o1["H3"]["n_both"] == 2998
    sw = t66.k1_pair(A1, B1)
    assert (o1["H1"]["switch"]["significant"], o1["H1"]["switch"]["tested"]) == (sw["significant"], sw["tested"])
    keep = np.ones(3000, bool)
    keep[[5, 17]] = False
    sw_drop = t66.k1_pair(A[keep], B[keep])
    assert (sw["significant"], sw["tested"]) == (sw_drop["significant"], sw_drop["tested"])

    # 3. 失败超过 10% 仍判退化（理由是失败比例，不是 NaN 行）
    bad = B.copy()
    bad[:400] = np.nan
    infos_bad = dict(infos, **{B_RUN: dict(info0, failed_or_missing=400)})
    ob = analyze(rows, {A_RUN: A, B_RUN: bad, B_RERUN: R}, infos_bad, sizes=(1000,), r_splits=5)
    assert ob["verdicts"]["H1"] is None and ob["degenerate"][B_RUN] == ["failed or missing 400"], ob["degenerate"]

    # 4. T66 规则的另两条照旧：每条标签数大于 8 判退化
    many = np.ones_like(B)
    many[:, :3] = -1
    od = analyze(rows, {A_RUN: A, B_RUN: many, B_RERUN: R}, infos, sizes=(1000,), r_splits=5)
    assert od["verdicts"]["H1"] is None and od["degenerate"][B_RUN][0].startswith("labels per comment"), od["degenerate"]

    # 5. 登记的函数调用后原样恢复；输出能写
    assert t69.degenerate is REGISTERED_DEGENERATE
    fd, tmp = tempfile.mkstemp(suffix=".md")
    os.close(fd)
    write_md(o1, tmp)
    assert io.open(tmp, encoding="utf-8").read().startswith("# T69 · 结果（amendment 3")
    os.remove(tmp)
    json.dumps(t66.jsonable(o1))
    print("T69 amendment 3 自检通过：没有失败时与登记的分析逐项相同；两遍各失败 1 条时登记的规则判退化、修正后不判，"
          "H1–H3 照常算且只用两边都有标签的评论；失败超过 10% 和每条标签数大于 8 仍判退化；登记的函数原样恢复；输出能写。")
    return 0


def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--final", action="store_true")
    ap.add_argument("--self-test", action="store_true")
    a = ap.parse_args()
    if a.self_test:
        return self_test()
    if not a.final:
        print("真跑要加 --final（只分析一次）")
        return 2
    if os.path.exists(OUT + ".json") or os.path.exists(OUT + ".md"):
        print("artifacts/t69_glm_am1.{md,json} 已存在：只分析一次，不再写")
        return 1
    rows = t66.load_sample()[:t69.N_USE]
    ids = [r["record_id"] for r in rows]
    runs, infos = {}, {}
    for k in (A_RUN, B_RUN, B_RERUN):
        runs[k], infos[k] = t69.load_run(k, ids)
    o = analyze(rows, runs, infos)
    os.makedirs(paths.ARTIFACTS, exist_ok=True)
    json.dump(t66.jsonable(o), io.open(OUT + ".json", "w", encoding="utf-8"), ensure_ascii=False, indent=1)
    write_md(o, OUT + ".md")
    print(f"已写出 artifacts/t69_glm_am1.{{md,json}}：H1 {o['verdicts']['H1']}，H2 {o['verdicts']['H2']}，H3 {o['verdicts']['H3']}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
