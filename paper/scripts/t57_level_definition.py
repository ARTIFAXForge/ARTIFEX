# -*- coding: utf-8 -*-
"""T57 · 等级补定义臂：提示词写明等级规则以后，同一家升级在等级上的差距会不会变小

按 artifacts/t57_level_definition_plan.md 第三、四节执行，只分析一次，真跑必须加 --final。四次运行都在 T5 的 300 条上：
  原提示词（U1）：data/t8/runs/ 的 glm47flash_r1（A，旧）、glm53flash_r1（B，新）
  补定义臂：data/t8/def_runs/ 的 glm47flash_deflevel_r1、glm53flash_deflevel_r1（t8_run_legacy 1.7.0 --level-definition）
等级取模型输出的 level 原值，缺失或不在枚举里的归为一类「缺」，共六类。只用四次运行都成功的岗位。
每条最多两次机会：两次都失败的不进配对，报条数；第三次及以后的尝试不算（补跑窗口误开第二次也不会多给机会）。

  - L1（主要判定）：两个模型等级分布的总变差距离 TVD = ½ Σ_l |p_A(l) − p_B(l)|。成立：TVD_def < TVD_orig，
    且 TVD_def − TVD_orig 的单侧 95% 上界 < 0。四次运行一起按岗位重抽 10,000 次（numpy default_rng，
    种子 20261103，integers(0, n, (B, n))），上界取重抽分布的 95% 分位数
  - L2：两个模型逐条等级的 Cohen's κ。成立：κ_def − κ_orig 的单侧 95% 下界（同一组重抽的 5% 分位数）> 0
  - L3（操作检查）：年限规则能判定的岗位上（S9/T38 同一套规则：s9.bucket 分档、s9.MAPPING 给等级，即标题写实习、
    写明经验年限下限，或写应届、经验不限），两个模型补定义后与规则一致的比例都比原提示词高（点估计）。
    不通过时 L1、L2 照报，注明模型没有照规则判
  - 只描述，各项再按 T17 的两档分别报（t17.level_basis：「写明的」= JD 写了实习、年限或资历词；「按职责判断的」= 都没写）：
    对人工盲标的等级准确率（T17 口径：每条取第一位标注员，去掉人工选「证据不足」的）；「中级」的比例；
    每个模型自己补定义前后改判的比例；同一模型原提示词对补定义臂的逐条技能 Jaccard（T35 技能名，同 T54）。
    另加三项（看结果以前加的，计划第四节没有列）：六类的分布；两档各自的 TVD、κ 和一致率；年限规则按档的一致率

用法（在 paper/ 下，用后端的 Python）：
  python scripts/t57_level_definition.py --final
  python scripts/t57_level_definition.py --self-test        合成读数，不碰补定义臂的数据
输出：artifacts/t57_level_definition.{md,json}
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
import shutil
import statistics
import sys
import tempfile

import numpy as np

import paths  # 同目录的 paths.py：论文脚本共用路径

sys.stdout.reconfigure(encoding="utf-8")
W = paths.PAPER
DOCS = os.path.join(W, "data", "t8", "T8_docs.jsonl")
DEF_RUNS = os.path.join(W, "data", "t8", "def_runs")
RUNS = {"A_orig": os.path.join(W, "data", "t8", "runs", "glm47flash_r1.jsonl"),
        "B_orig": os.path.join(W, "data", "t8", "runs", "glm53flash_r1.jsonl"),
        "A_def": os.path.join(DEF_RUNS, "glm47flash_deflevel_r1.jsonl"),
        "B_def": os.path.join(DEF_RUNS, "glm53flash_deflevel_r1.jsonl")}
EXPORT = os.path.join(W, "data", "annotation_results", "T5_export_20261028-2256.json")
B_BOOT, SEED, MAX_TRIES = 10_000, 20261103, 2
MISSING = "missing"


def _load(name: str, file: str):
    spec = importlib.util.spec_from_file_location(name, os.path.join(W, "scripts", file))
    mod = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mod)
    return mod


t35 = _load("t35", "t35_instruments.py")   # jaccard；也带进 t17（人工答案、两档、κ、技能名）
t17 = t35.t17
s9 = t17.t8a.s9                            # 年限分档与映射（S9、T38、T17 同一套）
LEVELS = list(t17.ORDER) + [MISSING]
STRATA = ("all", "written", "judged")


def level_of(r: dict) -> str:
    lv = r.get("level")
    return lv if lv in t17.ORDER else MISSING


def load_run(path: str) -> tuple:
    """一次 T8 运行 → (成功的岗位 → 读数, 每条岗位的尝试次数)。按文件顺序数尝试，只认前两次里的成功。"""
    rows, tries = {}, collections.Counter()
    for line in io.open(path, encoding="utf-8"):
        if line.strip():
            r = json.loads(line)
            rid = r["record_id"]
            if rid in rows:
                continue
            tries[rid] += 1
            if r.get("status") == "succeeded" and tries[rid] <= MAX_TRIES:
                rows[rid] = {"record_id": rid, **r["annotation"]}
    for r in rows.values():                # T35 的技能名，做法与 t17.load_predictions 相同
        r["_skills"] = t17.skill_keys([s["name"] for s in r.get("skills") or [] if (s.get("name") or "").strip()])
    return rows, tries


def failed_after_two(name: str, rows: dict, tries: dict, ids: list) -> int:
    """每条都要读过；没成功的要已经用满两次机会（计划第二节）。返回两次都失败的条数。"""
    unread = sum(1 for i in ids if not tries[i])
    short = sum(1 for i in ids if i not in rows and 0 < tries[i] < MAX_TRIES)
    if unread or short:
        raise SystemExit(f"{name}：{unread} 条还没读，{short} 条失败了还没用第二次机会：按计划补完以后才分析一次")
    return sum(1 for i in ids if i not in rows)


def gap_stats(a: np.ndarray, b: np.ndarray) -> dict:
    """两个模型在同一批岗位上的等级（LEVELS 的下标）→ TVD、κ、一致率。"""
    if not len(a):
        return {"tvd": None, "kappa": None, "agreement": None}
    k = len(LEVELS)
    pa, pb = np.bincount(a, minlength=k) / len(a), np.bincount(b, minlength=k) / len(b)
    po, pe = float(np.mean(a == b)), float(pa @ pb)
    return {"tvd": round(float(0.5 * np.abs(pa - pb).sum()), 4),
            "kappa": round((po - pe) / (1 - pe), 4) if pe < 1 else None, "agreement": round(po, 4)}


def boot(lv: dict, n: int) -> dict:
    """四次运行一起按岗位重抽：每次重抽记各岗位被抽中的次数 w（B × n），分布和一致率都按 w 加权，与逐条抽出来再算相同。"""
    idx = np.random.default_rng(SEED).integers(0, n, size=(B_BOOT, n))
    w = np.bincount((np.arange(B_BOOT)[:, None] * n + idx).ravel(), minlength=B_BOOT * n).reshape(B_BOOT, n) / n
    eye = np.eye(len(LEVELS))
    out = {}
    with np.errstate(divide="ignore", invalid="ignore"):
        for x in ("orig", "def"):
            a, b = lv[f"A_{x}"], lv[f"B_{x}"]
            pa, pb = w @ eye[a], w @ eye[b]
            po, pe = w @ (a == b), (pa * pb).sum(axis=1)
            out[x] = {"tvd": 0.5 * np.abs(pa - pb).sum(axis=1), "kappa": (po - pe) / (1 - pe)}
    return out


def share(flags: list):
    return round(sum(flags) / len(flags), 4) if flags else None


def analyze(preds: dict, meta: dict, gold: dict) -> dict:
    """preds：A_orig、B_orig、A_def、B_def → {岗位: 读数}（只含成功的）；meta：岗位 → 标题、正文；gold：岗位 → 第一位标注员的答案。"""
    ids = sorted(set.intersection(*(set(v) for v in preds.values())))
    n, code = len(ids), {l: k for k, l in enumerate(LEVELS)}
    lab = {run: [level_of(preds[run][i]) for i in ids] for run in preds}
    lv = {run: np.array([code[l] for l in v], dtype=int) for run, v in lab.items()}
    basis = [t17.level_basis(meta[i]) for i in ids]
    bucket = [s9.bucket(meta[i].get("title") or "", meta[i].get("jd_text") or "") for i in ids]
    rule = [s9.MAPPING.get(b) for b in bucket]

    # L1、L2：四次都成功的岗位上，四次运行一起重抽
    pt = {x: gap_stats(lv[f"A_{x}"], lv[f"B_{x}"]) for x in ("orig", "def")}
    bs = boot(lv, n)
    d_tvd, d_kappa = bs["def"]["tvd"] - bs["orig"]["tvd"], bs["def"]["kappa"] - bs["orig"]["kappa"]
    ci = lambda v: [round(float(np.quantile(v, 0.025)), 4), round(float(np.quantile(v, 0.975)), 4)]   # noqa: E731
    upper, lower = float(np.quantile(d_tvd, 0.95)), float(np.quantile(d_kappa, 0.05))
    boot_note = {"B": B_BOOT, "seed": SEED, "rng": "numpy default_rng, integers(0, n, (B, n))"}
    l1 = {"tvd_orig": pt["orig"]["tvd"], "tvd_def": pt["def"]["tvd"], "diff": round(pt["def"]["tvd"] - pt["orig"]["tvd"], 4),
          "upper95_one_sided": round(upper, 4), "ci95_orig": ci(bs["orig"]["tvd"]), "ci95_def": ci(bs["def"]["tvd"]),
          "bootstrap": boot_note, "holds": bool(pt["def"]["tvd"] < pt["orig"]["tvd"] and upper < 0)}
    k0, k1 = pt["orig"]["kappa"], pt["def"]["kappa"]
    l2 = {"kappa_orig": k0, "kappa_def": k1, "diff": None if None in (k0, k1) else round(k1 - k0, 4),
          "lower95_one_sided": round(lower, 4), "ci95_orig": ci(bs["orig"]["kappa"]), "ci95_def": ci(bs["def"]["kappa"]),
          "agreement_orig": pt["orig"]["agreement"], "agreement_def": pt["def"]["agreement"], "holds": bool(lower > 0)}

    # L3：年限规则能判定的岗位
    rk = [k for k in range(n) if rule[k]]
    agree = {run: share([lab[run][k] == rule[k] for k in rk]) for run in preds}
    by_bucket = {b: {"rule_level": s9.MAPPING[b], "n": sum(bucket[k] == b for k in rk),
                     **{run: share([lab[run][k] == rule[k] for k in rk if bucket[k] == b]) for run in preds}}
                 for b in s9.BUCKETS if b in s9.MAPPING}
    l3 = {"n_docs": len(rk), "agreement": agree, "by_bucket": by_bucket,
          "glm47_higher": bool(rk) and agree["A_def"] > agree["A_orig"], "glm53_higher": bool(rk) and agree["B_def"] > agree["B_orig"]}
    l3["holds"] = l3["glm47_higher"] and l3["glm53_higher"]

    # 只描述：全部和 T17 的两档
    desc = {}
    for s in STRATA:
        ks = [k for k in range(n) if s == "all" or basis[k] == s]
        gk = [k for k in ks if (gold.get(ids[k]) or {}).get("level") in t17.ORDER]
        d = {"n_docs": len(ks),
             "distribution": {run: {l: sum(lab[run][k] == l for k in ks) for l in LEVELS} for run in preds},
             "gap": {x: gap_stats(lv[f"A_{x}"][ks], lv[f"B_{x}"][ks]) for x in ("orig", "def")},
             "intermediate_share": {run: share([lab[run][k] == "intermediate" for k in ks]) for run in preds},
             "relabel_share": {m: share([lab[f"{m}_orig"][k] != lab[f"{m}_def"][k] for k in ks]) for m in "AB"},
             "human_accuracy": {"n_docs": len(gk), **{run: share([lab[run][k] == gold[ids[k]]["level"] for k in gk])
                                                       for run in preds}},
             "jaccard_orig_vs_def": {}}
        for m in "AB":
            js = [t35.jaccard(preds[f"{m}_orig"][ids[k]]["_skills"], preds[f"{m}_def"][ids[k]]["_skills"]) for k in ks]
            d["jaccard_orig_vs_def"][m] = {"mean": round(statistics.fmean(js), 4) if js else None,
                                           "median": round(statistics.median(js), 4) if js else None}
        desc[s] = d
    desc["human_insufficient_n"] = sum((gold.get(i) or {}).get("level") == t17.INSUFFICIENT for i in ids)
    return {"n_docs": n, "L1": l1, "L2": l2, "L3": l3, "descriptive": desc}


def write_md(o: dict, path: str) -> None:
    yes = lambda v: "是" if v else "否"                                       # noqa: E731
    pct = lambda v: "—" if v is None else f"{v:.1%}"                          # noqa: E731
    num = lambda v: "—" if v is None else f"{v:.3f}"                          # noqa: E731
    l1, l2, l3, ds = o["L1"], o["L2"], o["L3"], o["descriptive"]
    order = ("A_orig", "A_def", "B_orig", "B_def")
    head = {"A_orig": "GLM-4.7 原提示词", "A_def": "GLM-4.7 补定义", "B_orig": "GLM-5.3 原提示词", "B_def": "GLM-5.3 补定义"}
    tier = {"all": "全部", "written": "写明的", "judged": "按职责判断的"}
    L = ["# T57 · 等级补定义臂：写明等级规则以后，同一家升级在等级上的差距\n",
         f"> 由 `scripts/t57_level_definition.py` 生成，{o['meta']['run_at']}。按 `artifacts/t57_level_definition_plan.md` 执行，只分析这一次。"
         "A = GLM-4.7-Flash，B = GLM-5.3-Flash；原提示词 = U1 的两次运行，补定义臂 = 7 月提示词多一段等级规则。"
         f"四次都成功的岗位 {o['n_docs']} 条；两次机会都失败的：{'、'.join(f'{k} {v} 条' for k, v in o['failed'].items())}。"
         "等级缺失或不在枚举里的记为「缺」。\n",
         "## 判定\n", "| 检验 | 结果 | 成立 |", "|---|---|---|",
         f"| L1 等级分布的差距变小（主要判定） | TVD {num(l1['tvd_orig'])} → {num(l1['tvd_def'])}，差 {l1['diff']:+.3f}，"
         f"单侧 95% 上界 {l1['upper95_one_sided']:+.3f}（按岗位重抽 {l1['bootstrap']['B']:,} 次） | {yes(l1['holds'])} |",
         f"| L2 逐条一致变高 | κ {num(l2['kappa_orig'])} → {num(l2['kappa_def'])}，单侧 95% 下界 {l2['lower95_one_sided']:+.3f}；"
         f"一致率 {pct(l2['agreement_orig'])} → {pct(l2['agreement_def'])} | {yes(l2['holds'])} |",
         f"| L3 操作检查：两个模型与年限规则的一致率都变高（规则能判定的 {l3['n_docs']} 条） | "
         f"A {pct(l3['agreement']['A_orig'])} → {pct(l3['agreement']['A_def'])}，B {pct(l3['agreement']['B_orig'])} → "
         f"{pct(l3['agreement']['B_def'])} | {yes(l3['holds'])} |"]
    if not l3["holds"]:
        L.append("\n**至少一个模型补定义后与年限规则的一致率没有变高**：按计划第四节，说明模型没有照规则判；L1、L2 照报，但要注明。")
    L.append(f"\n区间（只描述，按岗位重抽的 2.5%–97.5% 分位数）：TVD 原提示词 {l1['ci95_orig']}，补定义 {l1['ci95_def']}；"
             f"κ 原提示词 {l2['ci95_orig']}，补定义 {l2['ci95_def']}。")
    L += ["\n### 年限规则按档的一致率\n", "| 年限档 | 规则给的等级 | 条数 | " + " | ".join(head[r] for r in order) + " |",
          "|---|---|---:|" + "---:|" * len(order)]
    L += [f"| {b} | {v['rule_level']} | {v['n']} | " + " | ".join(pct(v[r]) for r in order) + " |"
          for b, v in l3["by_bucket"].items() if v["n"]]
    L += ["\n## 只描述：全部与 T17 的两档\n", "「写明的」= JD 写了实习、年限或资历词；「按职责判断的」= 都没写（T17 的分档）。"
          f"人工选「证据不足」的 {ds['human_insufficient_n']} 条不算准确率。\n",
          "| 指标 | " + " | ".join(tier[s] for s in STRATA) + " |", "|---|" + "---|" * len(STRATA),
          "| 岗位数 | " + " | ".join(str(ds[s]["n_docs"]) for s in STRATA) + " |"]
    for key, name in (("tvd", "两个模型的 TVD"), ("kappa", "两个模型的 κ"), ("agreement", "两个模型逐条一致率")):
        f = pct if key == "agreement" else num
        L.append(f"| {name}（原提示词 → 补定义） | " + " | ".join(
            f"{f(ds[s]['gap']['orig'][key])} → {f(ds[s]['gap']['def'][key])}" for s in STRATA) + " |")
    for m, model in (("A", "GLM-4.7"), ("B", "GLM-5.3")):
        L.append(f"| {model} 对人工的准确率 | " + " | ".join(
            f"{pct(ds[s]['human_accuracy'][m + '_orig'])} → {pct(ds[s]['human_accuracy'][m + '_def'])}（n={ds[s]['human_accuracy']['n_docs']}）"
            for s in STRATA) + " |")
        L.append(f"| {model}「中级」的比例 | " + " | ".join(
            f"{pct(ds[s]['intermediate_share'][m + '_orig'])} → {pct(ds[s]['intermediate_share'][m + '_def'])}" for s in STRATA) + " |")
        L.append(f"| {model} 自己改判的比例 | " + " | ".join(pct(ds[s]["relabel_share"][m]) for s in STRATA) + " |")
        L.append(f"| {model} 技能 Jaccard（原提示词对补定义，平均 / 中位数） | " + " | ".join(
            f"{num(ds[s]['jaccard_orig_vs_def'][m]['mean'])} / {num(ds[s]['jaccard_orig_vs_def'][m]['median'])}" for s in STRATA) + " |")
    for s in STRATA:
        L += [f"\n### 等级分布（{tier[s]}，{ds[s]['n_docs']} 条，条数）\n", "| 等级 | " + " | ".join(head[r] for r in order) + " |",
              "|---|" + "---:|" * len(order)]
        L += [f"| {l} | " + " | ".join(str(ds[s]["distribution"][r][l]) for r in order) + " |" for l in LEVELS]
    io.open(path, "w", encoding="utf-8").write("\n".join(L) + "\n")


def run() -> int:
    if glob.glob(os.path.join(DEF_RUNS, "glm47flash_deflevel_r1.s*of*.jsonl")):
        raise SystemExit("glm47flash_deflevel_r1 还有没合并的分份结果：先跑 t8_run_legacy.py --merge-shards")
    ids = [json.loads(l)["record_id"] for l in io.open(DOCS, encoding="utf-8") if l.strip()]
    preds, failed = {}, {}
    for run_name, p in RUNS.items():
        if not os.path.exists(p):
            raise SystemExit(f"{p} 还不存在：按计划四次运行都跑完以后才分析一次")
        rows, tries = load_run(p)
        failed[run_name] = failed_after_two(run_name, rows, tries, ids)
        preds[run_name] = {i: rows[i] for i in ids if i in rows}
    ref = t17.load_predictions()                     # 原提示词两次运行的读数要与 T17、U1 当时用的完全相同
    for run_name in ("A_orig", "B_orig"):
        old = ref["T8_" + os.path.basename(RUNS[run_name])[:-6]]
        assert {i: (old[i].get("level"), old[i]["_skills"]) for i in ids if i in old} == \
               {i: (r.get("level"), r["_skills"]) for i, r in preds[run_name].items()}, run_name
    gold = {rid: anns[0] for rid, anns in t17.parse_export(EXPORT).items()}
    o = analyze(preds, t17.docs_meta(), gold)
    o["failed"] = failed
    o["meta"] = {"run_at": datetime.datetime.now().isoformat(timespec="seconds"),
                 "runs": {k: os.path.relpath(v, W) for k, v in RUNS.items()}, "human_export": os.path.relpath(EXPORT, W)}
    json.dump(o, io.open(os.path.join(paths.ARTIFACTS, "t57_level_definition.json"), "w", encoding="utf-8"), ensure_ascii=False, indent=1)
    write_md(o, os.path.join(paths.ARTIFACTS, "t57_level_definition.md"))
    l1, l2, l3 = o["L1"], o["L2"], o["L3"]
    print(f"已写出 artifacts/t57_level_definition.{{md,json}}：L1 {l1['holds']}（TVD {l1['tvd_orig']} → {l1['tvd_def']}，"
          f"上界 {l1['upper95_one_sided']:+.3f}），L2 {l2['holds']}（κ {l2['kappa_orig']} → {l2['kappa_def']}，下界 {l2['lower95_one_sided']:+.3f}），"
          f"L3 {l3['holds']}（{l3['agreement']}）")
    return 0


def self_test() -> int:
    rng = random.Random(1)
    ids = [f"d{i}" for i in range(300)]
    kinds = [("销售实习生", "负责门店销售"), ("工程师", "要求3年以上相关工作经验"), ("工程师", "5年以上工作经验"),
             ("行政专员", "负责日常行政事务"), ("运营经理", "带领团队完成年度目标")]
    meta = {i: {"title": kinds[k % 5][0], "jd_text": kinds[k % 5][1]} for k, i in enumerate(ids)}
    rule = {i: s9.MAPPING.get(s9.bucket(m["title"], m["jd_text"])) for i, m in meta.items()}
    assert [rule[f"d{k}"] for k in range(5)] == ["intern", "intermediate", "senior", None, None], rule
    assert [t17.level_basis(meta[f"d{k}"]) for k in range(5)] == ["written"] * 3 + ["judged"] * 2
    truth = {i: rule[i] or ("junior" if k % 5 == 3 else "senior") for k, i in enumerate(ids)}
    a_orig = {i: truth[i] if rule[i] and rng.random() < 0.8 else "intermediate" for i in ids}          # 旧模型：写明的多半照年限，其余判中级
    b_orig = {i: (truth[i] if rng.random() < 0.5 else "intermediate") if rule[i]                       # 新模型：照年限的少，按职责的偏初级
              else ("junior" if rng.random() < 0.6 else "intermediate") for i in ids}
    b_orig.update({i: None for i in ids[7::40]})                                                       # 几条没给等级：归为「缺」
    mk = lambda lv, sk: {i: {"record_id": i, "level": lv[i], "_skills": sk} for i in ids}                # noqa: E731
    works = {"A_orig": mk(a_orig, {"沟通能力", "excel"}), "B_orig": mk(b_orig, {"沟通能力"}),
             "A_def": mk(truth, {"沟通能力", "excel"}), "B_def": mk(truth, {"沟通能力", "excel"})}           # 写明规则以后：两边都照规则判
    gold = {i: {"level": truth[i]} for i in ids}
    gold.update({i: {"level": t17.INSUFFICIENT} for i in ids[::50]})
    o = analyze(works, meta, gold)
    assert o["L1"]["holds"] and o["L1"]["tvd_def"] == 0 and o["L1"]["tvd_orig"] > 0.1, o["L1"]
    assert o["L2"]["holds"] and o["L2"]["kappa_def"] == 1 and o["L2"]["lower95_one_sided"] > 0, o["L2"]
    assert o["L3"]["holds"] and o["L3"]["n_docs"] == 180 and o["L3"]["agreement"]["A_def"] == 1, o["L3"]
    lab = lambda run: [level_of(works[run][i]) for i in ids]                                            # noqa: E731
    assert o["L2"]["kappa_orig"] == t17.kappa(list(zip(lab("A_orig"), lab("B_orig")))), "κ 要与 T17 的算法一致"
    ds = o["descriptive"]
    assert ds["all"]["distribution"]["B_orig"][MISSING] == len(ids[7::40]) and ds["human_insufficient_n"] == 6
    assert ds["all"]["human_accuracy"]["n_docs"] == 294 and ds["all"]["human_accuracy"]["A_def"] == 1
    assert ds["written"]["n_docs"] == 180 and ds["judged"]["n_docs"] == 120 and ds["judged"]["gap"]["def"]["tvd"] == 0
    assert ds["all"]["jaccard_orig_vs_def"]["A"]["mean"] == 1 and ds["all"]["jaccard_orig_vs_def"]["B"]["mean"] == 0.5
    assert ds["judged"]["intermediate_share"]["A_orig"] == 1 and ds["judged"]["relabel_share"]["A"] == 1
    same = {**works, "A_def": works["A_orig"], "B_def": works["B_orig"]}                              # 规则没起作用：与原提示词一样
    o2 = analyze(same, meta, gold)
    assert not o2["L1"]["holds"] and o2["L1"]["upper95_one_sided"] == 0, o2["L1"]
    assert not o2["L2"]["holds"] and o2["L2"]["lower95_one_sided"] == 0 and not o2["L3"]["holds"], (o2["L2"], o2["L3"])
    a, b = np.array([0, 0, 1, 1]), np.array([0, 1, 1, 1])                                               # 手算：TVD 0.25，κ 0.5
    assert gap_stats(a, b)["tvd"] == 0.25 and gap_stats(a, b)["kappa"] == 0.5
    tmp = tempfile.mkdtemp(prefix="t57_selftest_")                                                     # 尝试次数：只认前两次里的成功
    try:
        p = os.path.join(tmp, "run.jsonl")
        ok = lambda rid: {"record_id": rid, "status": "succeeded", "annotation": {"level": "junior", "skills": [{"name": "沟通能力"}]}}   # noqa: E731
        bad = lambda rid: {"record_id": rid, "status": "failed", "error": "format"}                                                     # noqa: E731
        lines = [bad("x0"), bad("x0"), ok("x0"), bad("x1"), ok("x1"), ok("x2"), ok("x2"), bad("x3")]
        io.open(p, "w", encoding="utf-8").write("".join(json.dumps(r) + "\n" for r in lines))
        rows, tries = load_run(p)
        assert sorted(rows) == ["x1", "x2"] and tries["x0"] == 3 and tries["x2"] == 1, (rows, tries)
        assert rows["x1"]["_skills"] == {"沟通能力"} and failed_after_two("x", rows, tries, ["x0", "x1", "x2"]) == 1
        for bad_ids in (["x0", "x1", "x2", "x3"], ["x1", "x2", "x4"]):                                   # 只失败一次的、还没读的：挡住
            try:
                failed_after_two("x", rows, tries, bad_ids)
                raise AssertionError(f"{bad_ids} 应当被挡住")
            except SystemExit:
                pass
    finally:
        shutil.rmtree(tmp, ignore_errors=True)
    assert analyze({**works, "A_def": {i: works["A_def"][i] for i in ids[1:]}}, meta, gold)["n_docs"] == 299
    print("自检通过：写明规则后两边都照规则判时 L1、L2、L3 成立；规则没起作用时三项都不成立；κ 与 T17 一致；"
          "等级缺失归为「缺」；只认前两次尝试里的成功，只失败过一次的和没读的会被挡住")
    return 0


def main() -> int:
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--final", action="store_true", help="确认这是分析计划规定的那一次分析")
    ap.add_argument("--self-test", action="store_true")
    a = ap.parse_args()
    if a.self_test:
        return self_test()
    if not a.final:
        raise SystemExit("加 --final 确认这是计划规定的那一次分析")
    return run()


if __name__ == "__main__":
    raise SystemExit(main())
