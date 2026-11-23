# -*- coding: utf-8 -*-
"""T68 · 在第二个数据集（Measuring Hate Speech，评论针对哪些人群）上重复 T66 的 K1–K4

按 artifacts/t68_mhs_plan.md 执行，只分析一次，真跑必须加 --final。
分析函数全部直接用 scripts/t66_criterion.py（不改一行）：先把它的类别、换法、重跑、投票组、数据路径换成 T68 的，
再调用它的 analyze()。只有 K2 的判定按 T68 计划改成「进入判定的换法不少于 4 个」（T66 写死的是 6 个，T68 只有 6 次升级），
其余判定（K1、K3、K4）沿用 T66 的规则和代码。
数据：data/mhs/t68/t68_pool.jsonl 的前 10,000 条；运行：data/mhs/t68/runs/<运行>.npz、.json。
用法（在 paper/ 下）：
  python scripts/t68_criterion.py --self-test        合成数据，不碰真结果（调用 T66 的自检流程，用 T68 的设置）
  python scripts/t68_criterion.py --final            写 artifacts/t68_mhs.{md,json}
"""
from __future__ import annotations

import argparse
import importlib.util
import io
import json
import os
import sys

import numpy as np

import paths  # 同目录的 paths.py：论文脚本共用路径

sys.stdout.reconfigure(encoding="utf-8")
W = paths.PAPER


def _load(name: str, file: str):
    spec = importlib.util.spec_from_file_location(name, os.path.join(W, "scripts", file))
    mod = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mod)
    return mod


t66 = _load("t66", "t66_criterion.py")
LABELS = ("asian", "black", "latinx", "middle_eastern", "native_american", "pacific_islander", "white",
          "atheist", "christian", "hindu", "jewish", "mormon", "muslim",
          "immigrant", "migrant_worker", "specific_country", "undocumented",
          "men", "non_binary", "transgender", "transgender_men", "transgender_women", "women",
          "bisexual", "gay", "heterosexual", "lesbian", "cognitive_disability")
T68 = os.path.join(W, "data", "mhs", "t68")
POOL = os.path.join(T68, "t68_pool.jsonl")
RUNS_DIR = os.path.join(T68, "runs")
SWITCHES = [("U1", "upgrade", "mhs68_qwen2_15b_r1", "mhs68_qwen25_15b_r1"),
            ("U2", "upgrade", "mhs68_qwen25_3b_r1", "mhs68_qwen3_4b_r1"),
            ("U3", "upgrade", "mhs68_phi3_mini_r1", "mhs68_phi35_mini_r1"),
            ("U4", "upgrade", "mhs68_phi35_mini_r1", "mhs68_phi4_mini_r1"),
            ("U5", "upgrade", "mhs68_granite31_2b_r1", "mhs68_granite33_2b_r1"),
            ("U6", "upgrade", "mhs68_smollm2_17b_r1", "mhs68_smollm3_3b_r1")]
RERUNS = [("R1", "mhs68_qwen3_4b_r1", "mhs68_qwen3_4b_r2"), ("R2", "mhs68_phi4_mini_r1", "mhs68_phi4_mini_r2")]
PANELS = {"panel1": (("mhs68_qwen25_3b_r1", "mhs68_phi35_mini_r1", "mhs68_granite31_2b_r1"), ("U2", "U4", "U5")),
          "panel2": (("mhs68_qwen2_15b_r1", "mhs68_phi3_mini_r1", "mhs68_smollm2_17b_r1"), ("U1", "U3", "U6"))}
MIN_JUDGED_K2 = 4


def configure() -> None:
    """把 T66 分析模块的全局设置换成 T68 的（它的函数在调用时才读这些名字）。"""
    t66.LABELS, t66.K = LABELS, len(LABELS)
    t66.POOL, t66.RUNS_DIR = POOL, RUNS_DIR
    t66.SWITCHES, t66.RERUNS, t66.PANELS = SWITCHES, RERUNS, PANELS


def k2_verdict(k2: dict) -> bool:
    judged = k2["judged"]
    return bool(len(judged) >= MIN_JUDGED_K2 and k2["criterion_wins"] >= 0.8 * len(judged)
                and k2["median_share_c"] is not None and k2["median_share_c"] >= 0.8)


def analyze(rows: list, runs: dict, **kw) -> dict:
    configure()
    o = t66.analyze(rows, runs, **kw)
    o["K2"]["holds_t66_rule"] = o["K2"]["holds"]
    o["K2"]["holds"] = k2_verdict(o["K2"])
    o["K2"]["min_judged"] = MIN_JUDGED_K2
    return o


def write_md(o: dict, path: str) -> None:
    tmp = path + ".tmp"
    t66.write_md(o, tmp)
    lines = io.open(tmp, encoding="utf-8").read().split("\n")
    os.remove(tmp)
    lines[0] = "# T68 · 结果（按 artifacts/t68_mhs_plan.md 执行；分析函数与 T66 相同，K2 的最少换法数为 4）"
    txt = "\n".join(lines).replace("| neutral 比例 |", "| 最后一类（cognitive_disability）比例 |")
    io.open(path, "w", encoding="utf-8", newline="\n").write(txt)


def self_test() -> int:
    """与 T66 自检同样的几项核对，用 T68 的类别、换法、重跑、投票组和 K2 规则。合成数据每个换法一对独立的尺子
    （T66 的自检里 U3、U4 共用 Phi-3.5，按顺序赋值会把 U3 变成「没换」；T68 只有 6 个换法，所以这里逐个换法生成）。"""
    configure()
    rows, dA, dB = t66.synth()
    runs = {}
    for sid, kind, a, b in SWITCHES:                  # 每个换法：旧尺子 dA，新尺子 dB（挪门槛），组员之间互不覆盖
        runs.setdefault(a, dA)
        runs[b] = dB if runs.get(b) is None else runs[b]
    runs["mhs68_phi35_mini_r1"] = dB                  # U3 的新尺子 = U4 的旧尺子：U4 的新尺子再挪一次门槛
    runs["mhs68_phi4_mini_r1"] = dB - 0.5 * np.cos(5 * np.arange(dB.shape[1]))   # 只挪门槛（逐类有升有降），排序不变
    for rid, a, b in RERUNS:
        runs[b] = runs[a] + 1e-4 * np.random.default_rng(5).normal(size=dB.shape)
    # 1) 安慰剂部分与 t34.analyze 逐位一致
    A, B = (dA > 0).astype(np.int8), (dB > 0).astype(np.int8)
    mine = t66.k3a_pair(A, B, dB, sizes=(400, 1000), r=12, seed=7)["results"]
    ref = t66.t34.analyze(A, B, sizes=(400, 1000), r=12, seed=7)
    for size in ref:
        for f in ref[size]:
            for m in t66.t34.METHODS:
                assert mine[size][f][m] == ref[size][f][m], (size, f, m)
    # 2) 全流程：挪门槛 → K1、K2（T68 规则）成立，6 个换法都进入判定；门槛对齐受控、比按比例换算准
    o = analyze(rows, runs, sizes=(1000, None), r_splits=40, r_plant=40)
    assert o["K1"]["holds"], o["K1"]["upgrades_exceeding"]
    assert o["K2"]["holds"] and len(o["K2"]["judged"]) == 6, o["K2"]["judged"]
    assert o["K3"]["K3a"]["U1"]["bridge_thr_focus_mean"] <= 0.15
    assert o["K3"]["K3b"]["U1"]["thr_beats_ratio"], o["K3"]["K3b"]["U1"]["median_rel_rmse"]
    assert o["K3"]["item_level"]["U1"]["flip_bmatched"] <= o["K3"]["item_level"]["U1"]["flip_b0"]
    # 3) 什么也没变：K1 不成立，K2 没有可判的换法
    rows0, dA0, _ = t66.synth(shift=False)
    runs0 = {k: dA0 + 1e-4 * np.random.default_rng(i).normal(size=dA0.shape) for i, k in enumerate(sorted(runs))}
    o0 = analyze(rows0, runs0, sizes=(1000,), r_splits=10, r_plant=10)
    assert not o0["K1"]["holds"] and not o0["K2"]["judged"] and not o0["K2"]["holds"]
    # 4) 投票缓冲：组员各带独立噪声，换一个组员时投票组变得比单个模型少
    rng = np.random.default_rng(3)
    runs4 = {}
    for name, (members, sw) in PANELS.items():
        for m in members:
            runs4[m] = dA + 0.8 * rng.normal(size=dA.shape)
    for sid, kind, a, b in SWITCHES:
        runs4[b] = runs4[a] + (dB - dA)
    k4o = t66.k4(runs4, set(runs4))
    assert len(k4o["ratios"]) == 6 and 0 < k4o["median_ratio"] < 0.8, k4o["ratios"]
    # 5) K2 判定规则：至少 4 个换法进入判定
    assert k2_verdict({"judged": list("abcd"), "criterion_wins": 4, "median_share_c": 0.9})
    assert not k2_verdict({"judged": list("abc"), "criterion_wins": 3, "median_share_c": 0.9})
    assert not k2_verdict({"judged": list("abcd"), "criterion_wins": 4, "median_share_c": 0.7})
    assert not k2_verdict({"judged": list("abcde"), "criterion_wins": 3, "median_share_c": 0.9})
    tmp = os.path.join(os.path.dirname(os.path.abspath(__file__)), ".t68_selftest.md")
    write_md(o, tmp)
    head = io.open(tmp, encoding="utf-8").read()
    os.remove(tmp)
    assert head.startswith("# T68") and "neutral 比例" not in head
    json.dumps(t66.jsonable(o))
    print("T68 自检通过：安慰剂部分与 t34.analyze 逐位一致；只挪门槛时 K1、K2（最少 4 个换法）成立、6 个换法都进入判定，"
          "门槛对齐受控且比按比例换算准、对齐后翻转变少；什么也没变时 K1 不成立、K2 无可判换法；"
          f"投票缓冲 ρ 中位数 {k4o['median_ratio']:.2f}；K2 判定规则正确；输出能写。")
    return 0


def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--final", action="store_true")
    ap.add_argument("--self-test", action="store_true")
    a = ap.parse_args()
    if a.self_test:
        return self_test()
    if not a.final:
        print("真跑要加 --final（计划规定只分析一次）")
        return 2
    configure()
    rows = t66.load_sample(POOL)
    ids = [r["record_id"] for r in rows]
    names = sorted({lab for s in SWITCHES for lab in s[2:]} | {lab for r in RERUNS for lab in r[1:]})
    runs = {k: t66.load_run(k, ids) for k in names}
    o = analyze(rows, runs)
    os.makedirs(paths.ARTIFACTS, exist_ok=True)
    json.dump(t66.jsonable(o), io.open(os.path.join(paths.ARTIFACTS, "t68_mhs.json"), "w", encoding="utf-8"),
              ensure_ascii=False, indent=1)
    write_md(o, os.path.join(paths.ARTIFACTS, "t68_mhs.md"))
    print(f"已写出 artifacts/t68_mhs.{{md,json}}：K1 {o['K1']['holds']}，K2 {o['K2']['holds']}，K3 {o['K3']['holds']}，K4 {o['K4']['holds']}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
