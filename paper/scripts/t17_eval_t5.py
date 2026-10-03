# -*- coding: utf-8 -*-
"""T17 · 在 T5 盲标测试集上评测各模型（T5 标完、导出后一条命令出结果）

输入：
  --export   T5 项目的 Label Studio JSON 导出（data/annotation_results/ 下）
  预测       data/t17_predictions/*.jsonl  每行 {"record_id", "field", "level", "skills": [{"name", "requirement_type"}]}
             data/t8/runs/*.jsonl          T8 的运行结果（自动识别，"annotation" 字段）
  --build-teacher  从语料取出老师模型（deepseek-v4-flash）在这 300 条上的结果，写入 data/t17_predictions/（不花 API）

指标：
  领域准确率；等级准确率（只在人工判为「证据充足」的记录上算）；「证据不足」记录上各模型给了什么（检验默认居中）；
  按 JD 写明的年限分档的「模型 − 人工」平均等级（**不受锚定影响**地检验两端压缩，对照 level_definition.md）；
  技能 P / R / F1（规范名精确匹配，可选 bge-m3 语义）、漏抽率、多抽率；
  模型两两比较：领域、等级用精确 McNemar，技能 F1 用配对 bootstrap；
  双标部分：领域、等级的 Cohen's κ，技能的标注员间 F1；
  试标速度：每位标注员的 lead_time 中位，给出 300 / 200 条的建议。

用法：python t17_eval_t5.py --export <导出.json> [--semantic]
     python t17_eval_t5.py --build-teacher
     python t17_eval_t5.py --self-test        （合成数据，不写 artifacts）
"""
from __future__ import annotations

import argparse
import collections
import glob
import importlib.util
import io
import json
import math
import os
import random
import re
import shutil
import sys
import tempfile

import paths  # 同目录的 paths.py：论文脚本共用路径

sys.stdout.reconfigure(encoding="utf-8")
W = paths.PAPER
sys.path.insert(0, paths.BACKEND_SRC)
from artifex.ontology.skill import normalize_ontology_name  # noqa: E402

CORPUS = paths.external("corpus")
T5_INDEX = os.path.join(W, "data", "annotation_samples", "T5_test_set_300_index.jsonl")
PRED_DIR = os.path.join(W, "data", "t17_predictions")
T8_RUNS = os.path.join(W, "data", "t8", "runs")
OUT = os.path.join(W, "artifacts")
ORDER = {"intern": 0, "junior": 1, "intermediate": 2, "senior": 3, "expert": 4}
INSUFFICIENT = "insufficient_evidence"
SPLIT = re.compile(r"[\n,，;；、]+")
B_REPS, SEED = 2000, 20261008

_spec = importlib.util.spec_from_file_location("t8a", os.path.join(W, "scripts", "t8_analyze.py"))
t8a = importlib.util.module_from_spec(_spec)
_spec.loader.exec_module(t8a)                  # 复用：bucket（年限分档）、semantic_matches（bge-m3 贪心配对）


# ———————————————————————————— 读入 ————————————————————————————

def norm_skill(s: str) -> str:
    return normalize_ontology_name(s.strip())


_VOCAB = {}


def train_vocab():
    """4B 模型训练目标里出现过的技能名（规范化后）。用于检验「新技能偏差」。"""
    if "v" not in _VOCAB:
        v = set()
        p = os.path.join(W, "data", "reclassified", "train_all_reclassified.jsonl")
        for line in io.open(p, encoding="utf-8"):
            if line.strip():
                o = json.loads(line)
                a = next((m["content"] for m in o["messages"] if m["role"] == "assistant"), "{}")
                try:
                    d = json.loads(a)
                except ValueError:
                    continue
                v.update(norm_skill(s["name"]) for s in d.get("skills") or [] if (s.get("name") or "").strip())
        _VOCAB["v"] = v
    return _VOCAB["v"]


def parse_export(path):
    """Label Studio JSON 导出 → {record_id: [annotation, ...]}（按创建时间排序）"""
    tasks = json.load(io.open(path, encoding="utf-8"))
    out = {}
    for t in tasks:
        rid = (t.get("data") or {}).get("record_id")
        anns = [a for a in t.get("annotations") or [] if not a.get("was_cancelled")]
        anns.sort(key=lambda a: (a.get("created_at") or "", a.get("id") or 0))
        parsed = []
        for a in anns:
            g = {"annotator": a.get("completed_by"), "lead_time": a.get("lead_time"),
                 "skills_required": set(), "skills_preferred": set()}
            for x in a.get("result") or []:
                fn, v = x.get("from_name"), x.get("value") or {}
                if fn in ("field", "level", "annotator_confidence") and v.get("choices"):
                    g[fn] = v["choices"][0]
                elif fn in ("skills_required", "skills_preferred"):
                    for entry in v.get("text") or []:
                        for s in SPLIT.split(str(entry)):
                            if s.strip():
                                g[fn].add(norm_skill(s))
            g["skills"] = g["skills_required"] | g["skills_preferred"]
            parsed.append(g)
        if rid and parsed:
            out[rid] = parsed
    return out


def parse_export_primary(path):
    """每条只取第一位标注员的结果（T6 B 臂用）。"""
    return {rid: anns[0] for rid, anns in parse_export(path).items()}


def load_predictions():
    preds = {}
    for p in sorted(glob.glob(os.path.join(PRED_DIR, "*.jsonl"))):
        name = os.path.basename(p)[:-6]
        preds[name] = {}
        for line in io.open(p, encoding="utf-8"):
            if line.strip():
                r = json.loads(line)
                preds[name][r["record_id"]] = r
    for p in sorted(glob.glob(os.path.join(T8_RUNS, "*.jsonl"))):
        name = "T8_" + os.path.basename(p)[:-6]
        rows = {}
        for line in io.open(p, encoding="utf-8"):
            if line.strip():
                r = json.loads(line)
                if r.get("status") == "succeeded":
                    rows[r["record_id"]] = {"record_id": r["record_id"], **r["annotation"]}
        preds[name] = rows
    for name, rows in preds.items():
        for r in rows.values():
            r["_skills"] = {norm_skill(s["name"]) for s in r.get("skills") or [] if (s.get("name") or "").strip()}
    return preds


def build_teacher():
    ids = {json.loads(l)["record_id"] for l in io.open(T5_INDEX, encoding="utf-8") if l.strip()}
    os.makedirs(PRED_DIR, exist_ok=True)
    path = os.path.join(PRED_DIR, "teacher_deepseek-v4-flash_prompt1.2.0.jsonl")
    n = 0
    with io.open(path, "w", encoding="utf-8") as f, io.open(CORPUS, encoding="utf-8") as src:
        for line in src:
            if not line.strip():
                continue
            r = json.loads(line)
            if r["record_id"] not in ids:
                continue
            a = r.get("annotation") or {}
            f.write(json.dumps({"record_id": r["record_id"], "model": r.get("model_name"),
                                "prompt_version": r.get("prompt_version"), "field": a.get("field"), "level": a.get("level"),
                                "skills": [{"name": s.get("name"), "requirement_type": s.get("requirement_type")}
                                           for s in a.get("skills") or []]}, ensure_ascii=False) + "\n")
            n += 1
    print(f"老师模型在 T5 上的结果：{n} 条 → {path}")
    print("注意：这是 7 月用 prompt 1.2.0 抽的（领域经另一模型重标为 31 类），与 1.3.x 的命名规则略有差异；论文里写明。")


# ———————————————————————————— 统计 ————————————————————————————

def wilson(k, n, z=1.96):
    if not n:
        return [None, None]
    p = k / n
    d = 1 + z * z / n
    c = (p + z * z / (2 * n)) / d
    h = z * math.sqrt(p * (1 - p) / n + z * z / (4 * n * n)) / d
    return [round(c - h, 4), round(c + h, 4)]


def kappa(pairs):
    if not pairs:
        return None
    n = len(pairs)
    po = sum(a == b for a, b in pairs) / n
    ca, cb = collections.Counter(a for a, _ in pairs), collections.Counter(b for _, b in pairs)
    pe = sum(ca[k] * cb.get(k, 0) for k in ca) / (n * n)
    return round((po - pe) / (1 - pe), 4) if pe < 1 else None


def mcnemar(b, c):
    m = b + c
    if m == 0:
        return 1.0
    k = min(b, c)
    return min(1.0, 2 * sum(math.comb(m, i) for i in range(k + 1)) / 2 ** m)


def prf(gold_sets, pred_sets):
    tp = sum(len(g & p) for g, p in zip(gold_sets, pred_sets))
    fp = sum(len(p - g) for g, p in zip(gold_sets, pred_sets))
    fn = sum(len(g - p) for g, p in zip(gold_sets, pred_sets))
    P = tp / (tp + fp) if tp + fp else 0.0
    R = tp / (tp + fn) if tp + fn else 0.0
    return {"precision": round(P, 4), "recall": round(R, 4),
            "f1": round(2 * P * R / (P + R), 4) if P + R else 0.0,
            "omission_rate": round(1 - R, 4), "extra_rate": round(1 - P, 4), "tp": tp, "fp": fp, "fn": fn}


def doc_f1(g, p):
    tp = len(g & p)
    if not g and not p:
        return 1.0
    P = tp / len(p) if p else 0.0
    R = tp / len(g) if g else 0.0
    return 2 * P * R / (P + R) if P + R else 0.0


def evaluate(gold, preds, docs_meta, semantic=False):
    rng = random.Random(SEED)
    primary = {rid: anns[0] for rid, anns in gold.items()}
    out = {"n_gold": len(primary), "models": {}, "pairwise": {}, "iaa": {}, "pilot": {}}
    for name, rows in preds.items():
        ids = sorted(set(primary) & set(rows))
        if not ids:
            continue
        fld = [(primary[i].get("field"), rows[i].get("field")) for i in ids if primary[i].get("field")]
        lv_ok = [(primary[i]["level"], rows[i].get("level")) for i in ids
                 if primary[i].get("level") in ORDER]
        insuff = [rows[i].get("level") for i in ids if primary[i].get("level") == INSUFFICIENT]
        m = {"n": len(ids),
             "field_accuracy": round(sum(a == b for a, b in fld) / len(fld), 4) if fld else None,
             "field_ci": wilson(sum(a == b for a, b in fld), len(fld)),
             "level_accuracy_evidence": round(sum(a == b for a, b in lv_ok) / len(lv_ok), 4) if lv_ok else None,
             "level_ci": wilson(sum(a == b for a, b in lv_ok), len(lv_ok)), "level_n": len(lv_ok),
             "insufficient_n": len(insuff),
             "insufficient_pred_dist": dict(collections.Counter(insuff).most_common())}
        by = collections.defaultdict(list)
        for i in ids:
            g, p = primary[i].get("level"), rows[i].get("level")
            if g in ORDER and p in ORDER:
                meta = docs_meta.get(i, {})
                by[t8a.s9.bucket(meta.get("title") or "", meta.get("jd_text") or "")].append(ORDER[p] - ORDER[g])
        m["level_model_minus_gold_by_years"] = {k: {"n": len(v), "mean": round(sum(v) / len(v), 3)} for k, v in by.items()}
        gs = [primary[i]["skills"] for i in ids]
        ps = [rows[i]["_skills"] for i in ids]
        m["skills_exact"] = prf(gs, ps)
        if semantic:
            for thr in (0.97, 0.85):
                tp = fp = fn = 0
                for g, p in zip(gs, ps):
                    k = t8a.semantic_matches(g - p, p - g, thr)
                    tp += len(g & p) + k
                    fp += len(p - g) - k
                    fn += len(g - p) - k
                P, R = tp / (tp + fp) if tp + fp else 0, tp / (tp + fn) if tp + fn else 0
                m[f"skills_sem_{thr}"] = {"precision": round(P, 4), "recall": round(R, 4),
                                          "f1": round(2 * P * R / (P + R), 4) if P + R else 0}
        # 新技能偏差：人工答案里「4B 训练时见过 / 没见过」的技能，各模型分别召回多少
        vocab = train_vocab()
        seen_hit = seen_n = new_hit = new_n = 0
        for g, p in zip(gs, ps):
            for s in g:
                if s in vocab:
                    seen_n += 1
                    seen_hit += s in p
                else:
                    new_n += 1
                    new_hit += s in p
        m["recall_seen_in_4b_training"] = round(seen_hit / seen_n, 4) if seen_n else None
        m["recall_unseen_in_4b_training"] = round(new_hit / new_n, 4) if new_n else None
        m["gold_skills_seen_unseen"] = [seen_n, new_n]
        m["_doc_f1"] = {i: doc_f1(primary[i]["skills"], rows[i]["_skills"]) for i in ids}
        m["_field_ok"] = {i: primary[i].get("field") == rows[i].get("field") for i in ids if primary[i].get("field")}
        m["_level_ok"] = {i: primary[i]["level"] == rows[i].get("level") for i in ids if primary[i].get("level") in ORDER}
        out["models"][name] = m
    names = sorted(out["models"])
    for a_i, a in enumerate(names):
        for b in names[a_i + 1:]:
            A, B = out["models"][a], out["models"][b]
            res = {}
            for key in ("_field_ok", "_level_ok"):
                common = set(A[key]) & set(B[key])
                b_ = sum(1 for i in common if A[key][i] and not B[key][i])
                c_ = sum(1 for i in common if B[key][i] and not A[key][i])
                res[key.strip("_")] = {"n": len(common), "a_only_right": b_, "b_only_right": c_, "mcnemar_p": round(mcnemar(b_, c_), 4)}
            common = sorted(set(A["_doc_f1"]) & set(B["_doc_f1"]))
            d = [B["_doc_f1"][i] - A["_doc_f1"][i] for i in common]
            if d:
                bs = sorted(sum(d[rng.randrange(len(d))] for _ in d) / len(d) for _ in range(B_REPS))
                res["skill_f1_b_minus_a"] = {"mean": round(sum(d) / len(d), 4),
                                             "ci": [round(bs[int(.025 * (B_REPS - 1))], 4), round(bs[int(.975 * (B_REPS - 1))], 4)]}
            out["pairwise"][f"{a} vs {b}"] = res
    for m in out["models"].values():
        for k in ("_doc_f1", "_field_ok", "_level_ok"):
            m.pop(k)
    # 双标一致性
    dbl = {rid: anns[:2] for rid, anns in gold.items() if len(anns) >= 2}
    if dbl:
        out["iaa"] = {
            "n": len(dbl),
            "field_kappa": kappa([(a.get("field"), b.get("field")) for a, b in dbl.values() if a.get("field") and b.get("field")]),
            "level_kappa": kappa([(a.get("level"), b.get("level")) for a, b in dbl.values() if a.get("level") and b.get("level")]),
            "skills_f1_between_annotators": prf([a["skills"] for a, _ in dbl.values()], [b["skills"] for _, b in dbl.values()])["f1"],
        }
    # 试标速度
    lt = collections.defaultdict(list)
    for anns in gold.values():
        for a in anns:
            if isinstance(a.get("lead_time"), (int, float)):
                lt[str(a["annotator"])].append(a["lead_time"] / 60)
    for k, v in lt.items():
        v.sort()
        med = v[len(v) // 2]
        out["pilot"][k] = {"n": len(v), "median_minutes": round(med, 2),
                           "advice": "按 300 条" if med <= 3 else ("降到 200 条" if med <= 5 else "先检查规程")}
    return out


def write_md(o, path):
    L = []
    w = L.append
    w("# T17 · 各模型在 T5 盲标测试集上的表现\n")
    w(f"> 由 `scripts/t17_eval_t5.py` 生成。人工答案 {o['n_gold']} 条（每条取第一位标注员；双标部分用于一致性）。\n")
    w("## 主表\n")
    w("| 模型 | 条数 | 领域准确率 [95% CI] | 等级准确率（证据充足）[95% CI] | 技能 P | 技能 R | 技能 F1 | 漏抽率 | 多抽率 |")
    w("|---|---:|---|---|---:|---:|---:|---:|---:|")
    for k, m in sorted(o["models"].items()):
        s = m["skills_exact"]
        fa = "—" if m["field_accuracy"] is None else f"{100*m['field_accuracy']:.1f}% [{100*m['field_ci'][0]:.1f}, {100*m['field_ci'][1]:.1f}]"
        la = "—" if m["level_accuracy_evidence"] is None else f"{100*m['level_accuracy_evidence']:.1f}% [{100*m['level_ci'][0]:.1f}, {100*m['level_ci'][1]:.1f}]（n={m['level_n']}）"
        w(f"| {k} | {m['n']} | {fa} | {la} | {s['precision']:.3f} | {s['recall']:.3f} | **{s['f1']:.3f}** | {100*s['omission_rate']:.1f}% | {100*s['extra_rate']:.1f}% |")
    w("\n## 新技能偏差：4B 训练时没见过的技能，各模型召回多少\n")
    w("人工答案里的技能分成「4B 训练数据里出现过」和「从没出现过」两组（T5 那 300 条上，老师模型的技能约 24% 属于后者）。"
      "如果 4B 在后一组上的召回明显更低，用它做长期监测会系统性漏掉新出现的技能——而那正是变化检测最想抓到的东西。\n")
    w("| 模型 | 见过的技能召回 | 没见过的技能召回 | 两组人工技能数 |"); w("|---|---:|---:|---|")
    for k, m in sorted(o["models"].items()):
        w(f"| {k} | {m['recall_seen_in_4b_training']} | {m['recall_unseen_in_4b_training']} | {m['gold_skills_seen_unseen']} |")
    w("\n## 「证据不足」的记录上，模型给了什么（检验默认居中）\n")
    for k, m in sorted(o["models"].items()):
        w(f"- **{k}**（{m['insufficient_n']} 条）：`{json.dumps(m['insufficient_pred_dist'], ensure_ascii=False)}`")
    w("\n## 模型 − 人工的平均等级，按 JD 写明的年限分档（盲标，不受锚定影响）\n")
    w("低年限档为正、高年限档为负 = 两端压缩（与 `level_definition.md` 的复核数据相互印证）。\n")
    for k, m in sorted(o["models"].items()):
        cells = "；".join(f"{b} {v['mean']:+.2f}（n={v['n']}）" for b, v in m["level_model_minus_gold_by_years"].items())
        w(f"- **{k}**：{cells}")
    if o["pairwise"]:
        w("\n## 两两比较\n")
        w("| 比较 | 领域：只有 A 对 / 只有 B 对，p | 等级：只有 A 对 / 只有 B 对，p | 技能 F1（B − A）[95% CI] |")
        w("|---|---|---|---|")
        for k, r in o["pairwise"].items():
            f_, l_ = r["field_ok"], r["level_ok"]
            sf = r.get("skill_f1_b_minus_a") or {}
            w(f"| {k} | {f_['a_only_right']} / {f_['b_only_right']}，p={f_['mcnemar_p']} | {l_['a_only_right']} / {l_['b_only_right']}，p={l_['mcnemar_p']} | "
              f"{sf.get('mean', '—')} {sf.get('ci', '')} |")
    if o["iaa"]:
        i = o["iaa"]
        w(f"\n## 测试集本身的可靠性（双标 {i['n']} 条）\n")
        w(f"领域 κ = {i['field_kappa']}；等级 κ = {i['level_kappa']}；技能的标注员间 F1 = {i['skills_f1_between_annotators']}。")
    if o["pilot"]:
        w("\n## 标注速度\n")
        w("| 标注员 | 条数 | lead_time 中位（分钟） | 建议 |"); w("|---|---:|---:|---|")
        for k, v in o["pilot"].items():
            w(f"| {k} | {v['n']} | {v['median_minutes']} | {v['advice']} |")
    io.open(path, "w", encoding="utf-8").write("\n".join(L))


def docs_meta():
    meta = {}
    p = os.path.join(W, "data", "t8", "T8_docs.jsonl")
    for line in io.open(p, encoding="utf-8"):
        if line.strip():
            d = json.loads(line)
            meta[d["record_id"]] = {"title": d.get("title"), "jd_text": "\n".join(
                s["text"] for s in d["cleaning_result"]["segments"] if s.get("kind") != "title")}
    return meta


# ———————————————————————————— 自检 ————————————————————————————

def self_test():
    rng = random.Random(3)
    meta = docs_meta()
    teacher = {}
    for line in io.open(CORPUS, encoding="utf-8"):
        if line.strip():
            r = json.loads(line)
            if r["record_id"] in meta:
                a = r.get("annotation") or {}
                teacher[r["record_id"]] = a
    levels = list(ORDER)
    tasks = []
    for k, (rid, a) in enumerate(teacher.items()):
        def ann(uid, noise):
            sk = [s["name"] for s in a.get("skills") or [] if rng.random() > noise]
            lv = a.get("level") if rng.random() > noise else rng.choice(levels + [INSUFFICIENT])
            return {"id": uid * 1000 + k, "completed_by": uid, "lead_time": rng.uniform(100, 260),
                    "created_at": f"2026-10-0{uid}", "result": [
                        {"from_name": "field", "type": "choices", "value": {"choices": [a.get("field")]}},
                        {"from_name": "level", "type": "choices", "value": {"choices": [lv]}},
                        {"from_name": "skills_required", "type": "textarea", "value": {"text": sk[: len(sk) // 2]}},
                        {"from_name": "skills_preferred", "type": "textarea", "value": {"text": ["、".join(sk[len(sk) // 2:])] if sk[len(sk) // 2:] else []}},
                        {"from_name": "annotator_confidence", "type": "choices", "value": {"choices": ["high"]}}]}
        anns = [ann(1, 0.1)] + ([ann(2, 0.15)] if k % 5 == 0 else [])
        tasks.append({"data": {"record_id": rid}, "annotations": anns})
    tmp = tempfile.mkdtemp(prefix="t17_selftest_")
    exp = os.path.join(tmp, "export.json")
    json.dump(tasks, io.open(exp, "w", encoding="utf-8"), ensure_ascii=False)
    gold = parse_export(exp)
    good = {rid: {"record_id": rid, "field": a.get("field"), "level": a.get("level"),
                  "_skills": {norm_skill(s["name"]) for s in a.get("skills") or []}} for rid, a in teacher.items()}
    bad = {rid: {**v, "level": "intermediate", "_skills": set(list(v["_skills"])[: len(v["_skills"]) // 2])}
           for rid, v in good.items()}
    o = evaluate(gold, {"good": good, "bad": bad}, meta)
    g, b = o["models"]["good"], o["models"]["bad"]
    assert g["skills_exact"]["f1"] > b["skills_exact"]["f1"], (g["skills_exact"], b["skills_exact"])
    assert g["skills_exact"]["recall"] > b["skills_exact"]["recall"]
    assert o["iaa"]["n"] == 60 and o["iaa"]["level_kappa"] is not None
    assert o["pairwise"]["bad vs good"]["skill_f1_b_minus_a"]["mean"] > 0
    assert set(o["pilot"]) == {"1", "2"}
    write_md(o, os.path.join(tmp, "t17_results.md"))
    shutil.rmtree(tmp, ignore_errors=True)
    print(f"自检通过（合成数据）：good F1 {g['skills_exact']['f1']:.3f} > bad F1 {b['skills_exact']['f1']:.3f}；"
          f"双标 {o['iaa']['n']} 条 κ 可算；两两比较、试标速度均正常。临时文件已清理。")


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--export")
    ap.add_argument("--semantic", action="store_true")
    ap.add_argument("--build-teacher", action="store_true")
    ap.add_argument("--self-test", action="store_true")
    a = ap.parse_args()
    if a.self_test:
        self_test()
        return 0
    if a.build_teacher:
        build_teacher()
        return 0
    if not a.export:
        raise SystemExit("需要 --export <T5 的 Label Studio JSON 导出>")
    o = evaluate(parse_export(a.export), load_predictions(), docs_meta(), semantic=a.semantic)
    json.dump(o, io.open(os.path.join(OUT, "t17_results.json"), "w", encoding="utf-8"), ensure_ascii=False, indent=2)
    write_md(o, os.path.join(OUT, "t17_results.md"))
    print("已写出 artifacts/t17_results.{md,json}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
