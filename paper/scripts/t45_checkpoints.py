# -*- coding: utf-8 -*-
"""T45 · 蒸馏要训练多久才能「冻住」旧尺子：检查点 600、2100、2184 对 DeepSeek（只描述）

按 artifacts/t45_distill_checkpoints_plan.md 执行。T8 的 300 条上，三个检查点（4B600_r1、4B_r1、4B2184_r1）各自和老师
（DeepSeek 存档）比：
  1. 逐技能配对 McNemar（≥ 10 次，BH）的显著个数，宽松归一、只算原文有据的各一遍（T35 的 paired_prevalence）；
  2. 技能 Jaccard（300 条均值）、领域和等级的 κ（T35）；
  3. 逐技能读数相关 ρ 的中位数，S 组、T 组分开（t42 的 h8，T40 的 200 个技能名单）；
  4. 与人工答案比（T17 的 evaluate）：技能 P/R/F1、领域准确率、有依据的等级准确率；老师也列一行；
  5. 格式失败：4B 运行记录里 parse_error 或 problems 非空的条数。
另读出各检查点的训练量（trainer_state.json 的步数、轮数、验证损失；条数 = 轮数 × 训练集条数）。
对照两行：独立模型（DeepSeek 对 GLM-5.3 r1）、同模型重跑（GLM-5.3 r1 对 r2）。
T35 的计算原样调用，只把尺子限定为老师、三个检查点和 GLM-5.3 r1/r2，结果写进 T45 自己的文件，不动 t35_instruments.*。
只分析一次（--final）；两个新检查点都要读完 300 条，并已导出成 T17 的格式（接力链第 4 步会做）。

用法（在 paper/ 下，用后端的 Python）：
  python scripts/t45_checkpoints.py --export data/annotation_results/T5_export_20261028-2256.json --final
  python scripts/t45_checkpoints.py --self-test
输出：artifacts/t45_checkpoints.{md,json}
"""
from __future__ import annotations

import argparse
import collections
import datetime
import glob
import importlib.util
import io
import json
import os
import random
import sys

import paths  # 同目录的 paths.py：论文脚本共用路径

sys.stdout.reconfigure(encoding="utf-8")
W = paths.PAPER


def _load(name: str, file: str):
    spec = importlib.util.spec_from_file_location(name, os.path.join(W, "scripts", file))
    mod = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mod)
    return mod


t46 = _load("t46", "t46_t5_pairs.py")         # 带进 t35（含 t17）、t42，以及老师的运行名
t35, t42, t17 = t46.t35, t46.t42, t46.t17
TEACHER = t46.TEACHER
CKPTS = {600: "4b_ckpt600_T5_r1", 2100: "4b_ckpt2100_T5_r1", 2184: "4b_ckpt2184_T5_r1"}
GLM = ("T8_glm53flash_r1", "T8_glm53flash_r2")
KEEP = (TEACHER, *CKPTS.values(), *GLM)
N_DOCS = 300


def run_file(c: int) -> str:
    return os.path.join(W, "data", "model_runs", f"4b_ckpt{c}", "T5_r1.jsonl")


def format_failures(c: int) -> dict:
    rows = [json.loads(l) for l in io.open(run_file(c), encoding="utf-8") if l.strip()]
    return {"n": len(rows), "parse_error": sum(1 for r in rows if r.get("parse_error")),
            "problems": sum(1 for r in rows if r.get("problems")),
            "kinds": dict(collections.Counter(p for r in rows for p in r.get("problems") or []))}


def n_train() -> int | None:
    """与 t31_run_4b.py 的 training_file() 同一条规则找训练集，只数行数。"""
    for d in sorted(glob.glob(os.path.join(paths.external("split_4b_dir"), "归*"))):
        p = os.path.join(d, "train.jsonl")
        if os.path.exists(p):
            return sum(1 for l in io.open(p, encoding="utf-8") if l.strip())
    return None


def training(c: int, n: int | None) -> dict:
    p = os.path.join(paths.external("model_4b_root"), "qwen35-4b-lora", f"checkpoint-{c}", "trainer_state.json")
    s = json.load(io.open(p, encoding="utf-8"))
    ev = [h["eval_loss"] for h in s["log_history"] if "eval_loss" in h and h.get("step") == c]
    return {"step": s["global_step"], "epochs": round(s["epoch"], 3), "examples_seen": round(s["epoch"] * n) if n else None,
            "eval_loss": round(ev[-1], 4) if ev else None}


def pick(r: dict) -> dict:
    return {k: r[k] for k in ("n_docs", "skills_tested", "significant", "share_significant", "top")}


def rho_groups(preds: dict, a: str, b: str, group_of: dict) -> dict:
    ids = sorted(set(preds[a]) & set(preds[b]))
    A = [t42.t34.names(preds[a][i].get("skills")) for i in ids]
    B = [t42.t34.names(preds[b][i].get("skills")) for i in ids]
    h = t42.h8(A, B, group_of)["H8a"]
    return {k: h[k] for k in ("rho_median_S", "n_S", "rho_median_T", "n_T")}


def analyze(gold: dict, preds: dict, meta: dict, group_of: dict) -> dict:
    o35 = t35.analyze(gold, {n: preds[n] for n in KEEP if n in preds}, meta)
    out = {}
    for c, name in CKPTS.items():
        s = t35.short_name(name)
        key = f"{s} vs DeepSeek"
        lab = o35["labels"][key]
        out[str(c)] = {"name": s, "paired": pick(o35["paired_prevalence"][key]),
                       "paired_loose": pick(o35["paired_prevalence_loose"][key]),
                       "paired_verbatim": pick(o35["paired_prevalence_verbatim"][key]),
                       "jaccard": o35["skills_on_all"][key]["mean_jaccard"], "jaccard_ci": o35["skills_on_all"][key]["ci"],
                       "field_kappa": lab["field"].get("kappa"), "level_kappa": lab["level"].get("kappa"),
                       "rho": rho_groups(preds, TEACHER, name, group_of),
                       "vs_human": {**o35["recall_vs_primary"][s],
                                    "field_kappa": o35["labels"][f"人工首标 vs {s}"]["field"].get("kappa"),
                                    "level_kappa": o35["labels"][f"人工首标 vs {s}"]["level"].get("kappa")}}
    ctx = {}
    for label, (a, b), key in (("独立模型：DeepSeek 对 GLM-5.3 r1", (TEACHER, GLM[0]), "DeepSeek vs GLM_r1"),
                               ("同模型重跑：GLM-5.3 r1 对 r2", GLM, "GLM_r1 vs GLM_r2")):
        if key in o35["paired_prevalence"]:
            ctx[label] = {"paired": pick(o35["paired_prevalence"][key]), "jaccard": o35["skills_on_all"][key]["mean_jaccard"],
                          "rho": rho_groups(preds, a, b, group_of)}
    zero = [c for c in CKPTS if out[str(c)]["paired"]["significant"] == 0]
    if len(zero) == len(CKPTS):
        reading = "三个检查点都是 0 个显著：较早的检查点已经保住老师的尺度"
    elif zero and zero == list(CKPTS)[-len(zero):]:
        reading = f"从 {zero[0]} 步起才是 0 个显著：要训练到这一步才够"
    else:
        reading = "显著个数不随步数单调变为 0：如实列出，不下结论"
    return {"checkpoints": out, "context": ctx, "reading": reading}


def run(export: str) -> int:
    short = [c for c in CKPTS if not os.path.exists(run_file(c)) or format_failures(c)["n"] < N_DOCS]
    preds = t17.load_predictions()
    missing = [n for n in KEEP if n not in preds]
    if short or missing:
        raise SystemExit(f"还没读完 {N_DOCS} 条的检查点：{short}；还没有 T17 格式预测的：{missing}。按计划都齐了才分析一次")
    group_of = json.load(io.open(t42.CATS, encoding="utf-8"))["group_of_skill"]
    gold, meta = t17.parse_export(export), t17.docs_meta()
    o = analyze(gold, preds, meta, group_of)
    t17o = t17.evaluate(gold, {n: preds[n] for n in (TEACHER, *CKPTS.values())}, meta)["models"]   # 第 4 项：T17 的口径
    n = n_train()
    for c, name in CKPTS.items():
        o["checkpoints"][str(c)]["training"] = training(c, n)
        o["checkpoints"][str(c)]["format"] = format_failures(c)
        o["checkpoints"][str(c)]["t17"] = {k: t17o[name].get(k) for k in ("n", "skills_exact", "field_accuracy",
                                                                            "level_accuracy_evidence", "level_n")}
    o["teacher_t17"] = {k: t17o[TEACHER].get(k) for k in ("n", "skills_exact", "field_accuracy", "level_accuracy_evidence", "level_n")}
    o["meta"] = {"run_at": datetime.datetime.now().isoformat(timespec="seconds"), "export": os.path.basename(export),
                 "n_train": n}
    json.dump(o, io.open(os.path.join(paths.ARTIFACTS, "t45_checkpoints.json"), "w", encoding="utf-8"), ensure_ascii=False, indent=1)
    write_md(o, os.path.join(paths.ARTIFACTS, "t45_checkpoints.md"))
    print(f"已写出 artifacts/t45_checkpoints.{{md,json}}：{o['reading']}")
    return 0


def write_md(o: dict, path: str) -> None:
    sig = lambda p: f"{p['significant']}/{p['skills_tested']}"   # noqa: E731
    rho = lambda r: f"{r['rho_median_S']}（{r['n_S']}）/ {r['rho_median_T']}（{r['n_T']}）"   # noqa: E731
    L = ["# T45 · 检查点 600、2100、2184 对 DeepSeek（只描述）\n",
         f"> 由 `scripts/t45_checkpoints.py` 生成，{o['meta']['run_at']}。按 `artifacts/t45_distill_checkpoints_plan.md` 执行，只分析这一次。"
         f"T8 的 300 条；人工答案取自 `{o['meta']['export']}`；训练集 {o['meta']['n_train']} 条。只有三个点，不做趋势检验。\n",
         f"**读法（事先说定的规则）**：{o['reading']}。\n",
         "## 与老师（DeepSeek 存档）比\n",
         "| 检查点 | 训练（步 / 轮 / 条） | 验证损失 | 显著：主口径 | 宽松 | 原文有据 | 技能 Jaccard | 领域 κ | 等级 κ | ρ 中位数 S / T（技能数） |",
         "|---|---|---:|---:|---:|---:|---:|---:|---:|---|"]
    for c, r in o["checkpoints"].items():
        t = r["training"]
        L.append(f"| {c}（{r['name']}） | {t['step']} / {t['epochs']} / {t['examples_seen']} | {t['eval_loss']} | {sig(r['paired'])} | "
                 f"{sig(r['paired_loose'])} | {sig(r['paired_verbatim'])} | {r['jaccard']:.3f} | {r['field_kappa']} | {r['level_kappa']} | {rho(r['rho'])} |")
    for label, r in o["context"].items():
        L.append(f"| 对照：{label} | — | — | {sig(r['paired'])} | — | — | {r['jaccard']:.3f} | — | — | {rho(r['rho'])} |")
    L += ["\n## 与人工答案比（T17 的口径），以及格式失败\n",
          "| 尺子 | 技能 P | 技能 R | 技能 F1 | 领域准确率 | 等级准确率（有依据的 n） | 解析失败 | 缺键或取值不合规 |",
          "|---|---:|---:|---:|---:|---|---:|---:|"]
    rows = [(f"检查点 {c}", r["t17"], r["format"]) for c, r in o["checkpoints"].items()] + [("老师 DeepSeek", o["teacher_t17"], None)]
    for label, t, f in rows:
        s = t["skills_exact"]
        L.append(f"| {label} | {s['precision']} | {s['recall']} | {s['f1']} | {t['field_accuracy']} | "
                 f"{t['level_accuracy_evidence']}（{t['level_n']}） | {f['parse_error'] if f else '—'} | {f['problems'] if f else '—'} |")
    io.open(path, "w", encoding="utf-8").write("\n".join(L) + "\n")


def self_test() -> int:
    """合成数据：600 步的检查点软技能少抽六成，2100、2184 与老师完全相同；读法应为「从 2100 步起」。"""
    rng = random.Random(2)
    ids = [f"d{i}" for i in range(300)]
    group_of = json.load(io.open(t42.CATS, encoding="utf-8"))["group_of_skill"]
    soft = [k for k, g in group_of.items() if g == "S"][:8]
    tech = [k for k, g in group_of.items() if g == "T"][:8]
    base = {}
    for i in ids:
        names = [n for n in soft + tech if rng.random() < 0.25]
        base[i] = {"skills": [{"name": n} for n in names], "_skills": set(names), "field": "f1", "level": "l1"}
    drop = {i: {n for n in soft if rng.random() < 0.6} for i in ids}
    early = {i: {**v, "skills": [s for s in v["skills"] if s["name"] not in drop[i]], "_skills": v["_skills"] - drop[i]}
             for i, v in base.items()}
    preds = {TEACHER: base, CKPTS[600]: early, CKPTS[2100]: base, CKPTS[2184]: base, GLM[0]: base, GLM[1]: base}
    gold = {i: [{"skills": v["_skills"], "field": "f1", "level": "l1"}] * (2 if k < 60 else 1) for k, (i, v) in enumerate(base.items())}
    meta = {i: {"jd_text": " ".join(sorted(v["_skills"]))} for i, v in base.items()}
    o = analyze(gold, preds, meta, group_of)
    ck = o["checkpoints"]
    assert ck["600"]["paired"]["significant"] > 0 and ck["2100"]["paired"]["significant"] == 0 == ck["2184"]["paired"]["significant"], ck
    assert o["reading"].startswith("从 2100 步起"), o["reading"]
    assert ck["2100"]["jaccard"] == 1.0 and ck["600"]["jaccard"] < 1.0
    assert set(o["context"]) == {"独立模型：DeepSeek 对 GLM-5.3 r1", "同模型重跑：GLM-5.3 r1 对 r2"}
    t = {"n": 300, "skills_exact": {"precision": 0.5, "recall": 0.4, "f1": 0.44}, "field_accuracy": 0.8,
         "level_accuracy_evidence": 0.6, "level_n": 120}
    for r in ck.values():                                   # 真跑时由 run() 填的几项，用假值走一遍写表
        r.update(training={"step": 600, "epochs": 0.82, "examples_seen": 9600, "eval_loss": 0.0655},
                 format={"parse_error": 0, "problems": 1}, t17=t)
    o.update(teacher_t17=t, meta={"run_at": "self-test", "export": "x.json", "n_train": 11642})
    import tempfile
    with tempfile.TemporaryDirectory() as d:
        write_md(o, os.path.join(d, "t45.md"))
        assert "从 2100 步起" in io.open(os.path.join(d, "t45.md"), encoding="utf-8").read()
    print(f"自检通过：600 步 {ck['600']['paired']['significant']} 个显著、2100 和 2184 为 0，读法「{o['reading']}」；对照两行齐全")
    return 0


def main() -> int:
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--export", help="T5 的 Label Studio 导出（与 T35 相同）")
    ap.add_argument("--final", action="store_true", help="确认这是分析计划规定的那一次分析")
    ap.add_argument("--self-test", action="store_true")
    a = ap.parse_args()
    if a.self_test:
        return self_test()
    if not (a.export and a.final):
        raise SystemExit("需要 --export，并加 --final 确认这是计划规定的那一次分析")
    return run(a.export)


if __name__ == "__main__":
    raise SystemExit(main())
