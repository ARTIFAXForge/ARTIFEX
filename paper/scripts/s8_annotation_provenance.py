# -*- coding: utf-8 -*-
"""S8 · 标注的提交通道溯源 + 论文审计数字的敏感性分析

S7 测工时时发现：2,065 条标注里有一批不是在 Label Studio 界面里逐条提交的——
没有草稿、没有关联预测、没有前端写入的 `origin` 标记，`lead_time` 全部落在 80 秒附近，
相邻提交间隔不到 1 秒。这是**程序通过 API 提交**的特征。

API 提交本身不说明内容有问题（可能是离线复核后批量上传），但论文写的是
「2,065 条人工复核」，审计表里的修改率、降级比、认可率都以全部标注为分母。
本脚本回答三个问题：
  ① 这批有多少、长什么样（只陈述可观测事实，不推测动机）
  ② 它的内容和界面提交的标注有没有系统差异
  ③ 去掉它之后，论文要引用的每个审计数字变不变

指标定义与原脚本**逐行一致**：
  审计表   build_audit_tables.py（以标注内嵌的预测快照为基准）
  漏抽率   t14b_omission.py（以语料为基准）
  分类一致 t20b_category_agreement.py
  转换失败 t21_conversion_failures.py

只读：服务器归档、语料快照、训练集归档。输出：artifacts/annotation_provenance.{md,json}
"""
from __future__ import annotations

import collections
import datetime
import importlib.util
import io
import json
import math
import os
import statistics
import sys

import paths  # 同目录的 paths.py：论文脚本共用路径

sys.stdout.reconfigure(encoding="utf-8")
W = paths.PAPER
DB = paths.external("label_studio_db")
TRAIN = os.path.join(paths.external("server_files"), "home", "ubuntu", "artifex-label-studio-training-20260802")
CORPUS = paths.external("corpus")
OUT = os.path.join(W, "artifacts")

# 复用审计脚本的归一化与字段集合，保证口径一致
_spec = importlib.util.spec_from_file_location("audit", os.path.join(W, "scripts", "build_audit_tables.py"))
audit = importlib.util.module_from_spec(_spec)
_spec.loader.exec_module(audit)
META, SCALAR, norm = audit.META, audit.SCALAR, audit.norm
LEVEL_ORDER = {"intern": 0, "junior": 1, "intermediate": 2, "senior": 3, "expert": 4}
SUBSTANTIVE = ("normalized_title", "field", "level")
CONFIDENCE = ("normalized_title_confidence", "field_confidence", "level_confidence", "overall_confidence")


def first_choice(items, fn):
    for x in items:
        if x.get("from_name") == fn:
            c = (x.get("value") or {}).get("choices") or []
            if c:
                return c[0]
    return None


def wilson(k, n, z=1.96):
    if n == 0:
        return (None, None)
    p = k / n
    d = 1 + z * z / n
    c = (p + z * z / (2 * n)) / d
    h = z * math.sqrt(p * (1 - p) / n + z * z / (4 * n * n)) / d
    return (round(c - h, 4), round(c + h, 4))


def two_prop(k1, n1, k2, n2):
    if not n1 or not n2:
        return None, None
    p = (k1 + k2) / (n1 + n2)
    se = math.sqrt(p * (1 - p) * (1 / n1 + 1 / n2))
    if se == 0:
        return 0.0, 1.0
    z = (k1 / n1 - k2 / n2) / se
    return round(z, 2), float("%.3g" % math.erfc(abs(z) / math.sqrt(2)))


# ———————————————————————————— 载入 ————————————————————————————

def load():
    task_rec, task_type = {}, {}
    for line in io.open(os.path.join(DB, "task.jsonl"), encoding="utf-8"):
        if line.strip():
            r = json.loads(line)
            d = r.get("data") or {}
            if d.get("record_id"):
                task_rec[r["id"]] = d["record_id"]
                task_type[r["id"]] = d.get("dataset_candidate_type")
    need = set(task_rec.values())

    corpus_skills, corpus_cat = {}, {}
    for line in io.open(CORPUS, encoding="utf-8"):
        if not line.strip():
            continue
        r = json.loads(line)
        rid = r.get("record_id")
        if rid not in need:
            continue
        sk = (r.get("annotation") or {}).get("skills") or []
        corpus_skills[rid] = {(s.get("name") or "").strip() for s in sk if (s.get("name") or "").strip()}
        corpus_cat[rid] = {(s.get("name") or "").strip(): s["category"] for s in sk
                           if (s.get("name") or "").strip() and s.get("category")}

    anns = []
    for line in io.open(os.path.join(DB, "task_completion.jsonl"), encoding="utf-8"):
        if not line.strip():
            continue
        r = json.loads(line)
        res = r.get("result") or []
        tagged = any(x.get("origin") is not None for x in res)
        ui = tagged or bool(r.get("draft_created_at")) or r.get("parent_prediction_id") is not None
        anns.append({
            "raw": r, "res": res, "pred": ((r.get("prediction") or {}).get("result")) or [],
            "user": r.get("completed_by_id"), "channel": "ui" if ui else "api",
            "tagged": tagged, "lead_time": r.get("lead_time"),
            "created": datetime.datetime.fromisoformat(r["created_at"]),
            "record_id": task_rec.get(r.get("task_id")), "task_type": task_type.get(r.get("task_id")),
            "status": first_choice(res, "review_status"),
        })
    return anns, corpus_skills, corpus_cat


# ———————————————————————————— ① 可观测事实 ————————————————————————————

def facts(anns):
    out = {}
    by = collections.defaultdict(list)
    for a in anns:
        by[(a["user"], a["channel"])].append(a)
    for (u, ch), lst in sorted(by.items(), key=lambda kv: (str(kv[0][0]), kv[0][1])):
        lst.sort(key=lambda a: a["created"])
        gaps = [(b["created"] - a["created"]).total_seconds() for a, b in zip(lst, lst[1:])]
        lts = [a["lead_time"] for a in lst if a["lead_time"] is not None]
        # 连发：相邻提交间隔 < 2 秒的连续段
        bursts, cur = [], 1
        for g in gaps:
            if g < 2.0:
                cur += 1
            else:
                if cur > 1:
                    bursts.append(cur)
                cur = 1
        if cur > 1:
            bursts.append(cur)
        out[f"user{u}_{ch}"] = {
            "n": len(lst),
            "dates": sorted({a["created"].date().isoformat() for a in lst}),
            "lead_time_min": round(min(lts), 2) if lts else None,
            "lead_time_median": round(statistics.median(lts), 2) if lts else None,
            "lead_time_max": round(max(lts), 2) if lts else None,
            "share_lead_time_79_81": round(sum(79 <= v <= 81 for v in lts) / len(lts), 4) if lts else None,
            "median_gap_s": round(statistics.median(gaps), 2) if gaps else None,
            "share_gap_under_2s": round(sum(g < 2 for g in gaps) / len(gaps), 4) if gaps else None,
            "bursts_ge2": len(bursts), "largest_burst": max(bursts) if bursts else 0,
            "with_origin_tags": sum(a["tagged"] for a in lst),
            "with_draft": sum(bool(a["raw"].get("draft_created_at")) for a in lst),
            "with_parent_prediction": sum(a["raw"].get("parent_prediction_id") is not None for a in lst),
            "task_types": dict(collections.Counter(a["task_type"] for a in lst)),
        }
    return out


# ———————————————————————————— ② 内容画像 ————————————————————————————

def norm_cmp(x):
    """内容比较用的归一化。

    界面提交时，挂在文本片段上的选项（如每个技能的 skill_category）会在 value 里附带
    片段原文 `text`，而预测快照里没有——不处理的话每条界面标注都会被误判为「改过」。
    choices 的内容是所选项，`text` 只是所挂片段的原文，比较时去掉。
    textarea 的 `text` 是内容本身、labels 的 `text` 是证据片段，二者保留。
    """
    v = dict(x.get("value") or {})
    if "choices" in v:
        v.pop("text", None)
    return norm({"value": v})


def profile(lst):
    n = len(lst)
    st = collections.Counter(a["status"] for a in lst)
    comp = [a for a in lst if a["pred"]]
    identical = substantive = conf_only = 0
    mod_identical = appr_changed = 0
    field_chg = collections.Counter()
    notes = issues = 0
    for a in lst:
        notes += any(x.get("from_name") == "review_notes" for x in a["res"])
        issues += any(x.get("from_name") == "issue_types" for x in a["res"])
    for a in comp:
        A, P = collections.defaultdict(list), collections.defaultdict(list)
        for x in a["res"]:
            if x.get("from_name") not in META:
                A[x["from_name"]].append(norm_cmp(x))
        for x in a["pred"]:
            if x.get("from_name") not in META:
                P[x["from_name"]].append(norm_cmp(x))
        changed = {fn for fn in set(A) | set(P) if collections.Counter(A.get(fn, [])) != collections.Counter(P.get(fn, []))}
        for fn in changed:
            field_chg[fn] += 1
        subst = bool(changed & {"normalized_title", "field", "level", "skill_name", "skill_category",
                                "skill_requirement"})
        if not changed:
            identical += 1
        elif subst:
            substantive += 1
        elif changed <= set(CONFIDENCE) | {"item_confidence", "evidence", "skill_weight"}:
            conf_only += 1
        if a["status"] == "modified" and not changed:
            mod_identical += 1
        if a["status"] == "approved" and subst:
            appr_changed += 1
    m = len(comp)
    pct = lambda k, d: round(k / d, 4) if d else None
    return {
        "n": n, "status": {k: st.get(k, 0) for k in ("approved", "modified", "rejected", "uncertain")},
        "approved_share": pct(st.get("approved", 0), n),
        "compared_with_prediction": m,
        "identical_to_prediction": pct(identical, m),
        "substantive_change": pct(substantive, m),
        "confidence_or_evidence_only_change": pct(conf_only, m),
        "modified_but_identical": mod_identical,
        "approved_but_substantive_change": appr_changed,
        "field_change_rate": {fn: pct(c, m) for fn, c in sorted(field_chg.items(), key=lambda kv: (-kv[1], kv[0]))},
        "has_review_notes": pct(notes, n), "has_issue_types": pct(issues, n),
    }


# ———————————————————————————— ③ 审计数字的敏感性 ————————————————————————————

def audit_metrics(lst, corpus_skills, corpus_cat):
    n = len(lst)
    st = collections.Counter(a["status"] for a in lst)
    level_changed, moves = 0, collections.Counter()
    keep = change = 0
    for a in lst:
        A, P = collections.defaultdict(list), collections.defaultdict(list)
        for x in a["res"]:
            if x.get("from_name") not in META:
                A[x["from_name"]].append(norm(x))
        for x in a["pred"]:
            if x.get("from_name") not in META:
                P[x["from_name"]].append(norm(x))
        if collections.Counter(A.get("level", [])) != collections.Counter(P.get("level", [])):
            level_changed += 1
            try:
                b = json.loads(P["level"][0]).get("choices", [None])[0] if P.get("level") else None
                af = json.loads(A["level"][0]).get("choices", [None])[0] if A.get("level") else None
                moves[(b, af)] += 1
            except Exception:
                pass
        pf, hf = first_choice(a["pred"], "field"), first_choice(a["res"], "field")
        if pf is not None and hf is not None:
            keep += pf == hf
            change += pf != hf
    down = sum(c for (b, af), c in moves.items() if b in LEVEL_ORDER and af in LEVEL_ORDER
               and LEVEL_ORDER[af] < LEVEL_ORDER[b])
    up = sum(c for (b, af), c in moves.items() if b in LEVEL_ORDER and af in LEVEL_ORDER
             and LEVEL_ORDER[af] > LEVEL_ORDER[b])

    # 漏抽（t14b 口径）
    added = removed = kept = before_tot = 0
    for a in lst:
        rid = a["record_id"]
        if rid not in corpus_skills:
            continue
        before = corpus_skills[rid]
        after = set()
        for x in a["res"]:
            if x.get("from_name") == "skill_name":
                v = (x.get("value") or {}).get("text")
                if isinstance(v, list) and v:
                    after.add(str(v[0]).strip())
                mm = (x.get("meta") or {}).get("item")
                if isinstance(mm, dict) and mm.get("name"):
                    after.add(mm["name"].strip())
        if not after:
            continue
        added += len(after - before)
        removed += len(before - after)
        kept += len(before & after)
        before_tot += len(before)

    # 技能分类一致（t20b 口径）
    agree = disagree = 0
    for a in lst:
        mc = corpus_cat.get(a["record_id"]) or {}
        if not mc:
            continue
        groups = collections.defaultdict(dict)
        for x in a["res"]:
            gk = (x.get("meta") or {}).get("group_key")
            if not gk:
                continue
            v = x.get("value") or {}
            if x.get("from_name") == "skill_name":
                t = v.get("text")
                if isinstance(t, list) and t:
                    groups[gk]["name"] = str(t[0]).strip()
            elif x.get("from_name") == "skill_category":
                c = v.get("choices")
                if isinstance(c, list) and c:
                    groups[gk]["cat"] = str(c[0])
        for g in groups.values():
            nm, hc = g.get("name"), g.get("cat")
            if nm and hc and mc.get(nm) is not None:
                agree += mc[nm] == hc
                disagree += mc[nm] != hc

    r4 = lambda x: round(x, 4)
    return {
        "n": n,
        "approved": st.get("approved", 0), "modified": st.get("modified", 0),
        "rejected": st.get("rejected", 0), "uncertain": st.get("uncertain", 0),
        "level_changed": level_changed, "level_changed_rate": r4(level_changed / n) if n else None,
        "level_changed_ci": wilson(level_changed, n),
        "level_down": down, "level_up": up, "level_down_up_ratio": round(down / up, 2) if up else None,
        "field_kept": keep, "field_n": keep + change,
        "field_agreement": r4(keep / (keep + change)) if keep + change else None,
        "skills_added": added, "skills_removed": removed, "skills_before": before_tot,
        "omission_rate": r4(added / before_tot) if before_tot else None,
        "deletion_rate": r4(removed / before_tot) if before_tot else None,
        "retention_rate": r4(kept / before_tot) if before_tot else None,
        "category_pairs": agree + disagree,
        "category_agreement": r4(agree / (agree + disagree)) if agree + disagree else None,
    }


# ———————————————————————————— ④ 与 T21 转换失败、⑤ 与 4B 训练集的关系 ————————————————————————————

def conversion_and_training(anns):
    selected, prov_status = set(), {}
    for line in io.open(os.path.join(TRAIN, "selected_review_provenance.jsonl"), encoding="utf-8"):
        if line.strip():
            r = json.loads(line)
            if r.get("review_status") in ("approved", "modified"):
                selected.add(r["record_id"])
                prov_status[r["record_id"]] = r["review_status"]
    tab = collections.Counter()
    for a in anns:
        if a["status"] not in ("approved", "modified") or not a["record_id"]:
            continue
        tab[(a["channel"], a["status"], "selected" if a["record_id"] in selected else "excluded")] += 1
    rows = {}
    for ch in ("ui", "api"):
        for s in ("approved", "modified"):
            sel, exc = tab[(ch, s, "selected")], tab[(ch, s, "excluded")]
            rows[f"{ch}_{s}"] = {"selected": sel, "excluded": exc,
                                 "excluded_rate": round(exc / (sel + exc), 4) if sel + exc else None}
    exc_total = sum(v for (ch, s, b), v in tab.items() if b == "excluded")
    exc_api = sum(v for (ch, s, b), v in tab.items() if b == "excluded" and ch == "api")
    sel_api = sum(v for (ch, s, b), v in tab.items() if b == "selected" and ch == "api")
    sel_total = sum(v for (ch, s, b), v in tab.items() if b == "selected")
    return {"by_channel_status": rows, "excluded_total": exc_total, "excluded_from_api": exc_api,
            "selected_total": sel_total, "selected_from_api": sel_api}


# ———————————————————————————— ④b T21 精确口径：按导出时间切分 + 失败机制 ————————————————————————————

def conversion_detail(anns, corpus_skills):
    # 导出读取标注的时刻：取已选记录里最晚的 reviewed_at（15:16:02 UTC）。
    # 不用 dataset_manifest.json 的写出时间（15:18:05）——中间两分钟更新的标注当时并未被读入。
    # 用这个切点算出的失败数与清单完全吻合（gold 195 + hard 185 + silver_b 1 = 381 + 1）。
    selected, latest = set(), None
    for line in io.open(os.path.join(TRAIN, "selected_review_provenance.jsonl"), encoding="utf-8"):
        if line.strip():
            r = json.loads(line)
            if r.get("review_status") in ("approved", "modified"):
                selected.add(r["record_id"])
                if r.get("reviewed_at") and (latest is None or r["reviewed_at"] > latest):
                    latest = r["reviewed_at"]
    EXPORT_AT = datetime.datetime.fromisoformat(latest.replace("Z", "+00:00"))
    tab = collections.Counter()
    mech = collections.defaultdict(lambda: [0, 0])      # 改动类型 -> [失败, 总数]（界面 modified、导出前）
    surv = collections.Counter()
    for a in anns:
        if a["status"] not in ("approved", "modified") or not a["record_id"]:
            continue
        after_export = datetime.datetime.fromisoformat(a["raw"]["updated_at"]) > EXPORT_AT
        sel = a["record_id"] in selected
        tab[(a["channel"], a["status"], "after_export" if after_export else "before_export",
             "selected" if sel else "excluded")] += 1
        if after_export:
            continue
        # 人工对技能的修正有多少进了训练集（t14b 口径）
        rid = a["record_id"]
        if rid in corpus_skills and a["channel"] == "ui":
            before = corpus_skills[rid]
            aft = set()
            for x in a["res"]:
                if x.get("from_name") == "skill_name":
                    v = (x.get("value") or {}).get("text")
                    if isinstance(v, list) and v:
                        aft.add(str(v[0]).strip())
                    mm = (x.get("meta") or {}).get("item")
                    if isinstance(mm, dict) and mm.get("name"):
                        aft.add(mm["name"].strip())
            if aft:
                surv["added_total"] += len(aft - before)
                surv["removed_total"] += len(before - aft)
                if sel:
                    surv["added_in_training"] += len(aft - before)
                    surv["removed_in_training"] += len(before - aft)
        if a["channel"] != "ui" or a["status"] != "modified" or not a["pred"]:
            continue
        A, P = collections.defaultdict(list), collections.defaultdict(list)
        for x in a["res"]:
            if x.get("from_name") not in META:
                A[x["from_name"]].append(norm_cmp(x))
        for x in a["pred"]:
            if x.get("from_name") not in META:
                P[x["from_name"]].append(norm_cmp(x))
        changed = {fn for fn in set(A) | set(P) if collections.Counter(A.get(fn, [])) != collections.Counter(P.get(fn, []))}
        for key, hit in (("改了证据片段", "evidence" in changed),
                         ("没改证据片段", "evidence" not in changed),
                         ("改了技能名", "skill_name" in changed),
                         ("改了 level", "level" in changed),
                         ("只改了置信度", bool(changed) and changed <= set(CONFIDENCE) | {"item_confidence"})):
            if hit:
                mech[key][0] += not sel
                mech[key][1] += 1
    rows = {}
    for ch in ("ui", "api"):
        for s in ("approved", "modified"):
            sel_n = tab[(ch, s, "before_export", "selected")]
            exc_n = tab[(ch, s, "before_export", "excluded")]
            rows[f"{ch}_{s}"] = {"selected": sel_n, "failed": exc_n,
                                 "failure_rate": round(exc_n / (sel_n + exc_n), 4) if sel_n + exc_n else None,
                                 "after_export_not_included": tab[(ch, s, "after_export", "excluded")]
                                 + tab[(ch, s, "after_export", "selected")]}
    return {"export_at_utc": EXPORT_AT.isoformat(), "before_export_by_channel_status": rows,
            "mechanism_ui_modified": {k: {"failed": v[0], "n": v[1], "rate": round(v[0] / v[1], 4)}
                                      for k, v in mech.items()},
            "human_skill_corrections_reaching_training": dict(surv)}


def corpus_model_mix():
    by = collections.defaultdict(collections.Counter)
    for line in io.open(CORPUS, encoding="utf-8"):
        if line.strip():
            r = json.loads(line)
            by[r.get("industry")][r.get("model_name")] += 1
    rows = []
    for ind, c in by.items():
        tot = sum(c.values())
        rows.append({"industry": ind, "total": tot, "qwen3.7-plus": c.get("qwen3.7-plus", 0),
                     "qwen_share": round(c.get("qwen3.7-plus", 0) / tot, 4)})
    rows.sort(key=lambda r: -r["qwen3.7-plus"])
    return rows


# ———————————————————————————— 主程序 ————————————————————————————

def main() -> int:
    anns, cs, cc = load()
    out = {"generated_at": "2026-10-02", "n_annotations": len(anns)}
    out["facts"] = facts(anns)

    groups = {
        "ui_users_8_9_10": [a for a in anns if a["channel"] == "ui" and a["user"] in (8, 9, 10)],
        "ui_user_7": [a for a in anns if a["channel"] == "ui" and a["user"] == 7],
        "api_user_7": [a for a in anns if a["channel"] == "api" and a["user"] == 7],
        "api_user_16": [a for a in anns if a["channel"] == "api" and a["user"] == 16],
    }
    out["profile"] = {k: profile(v) for k, v in groups.items()}

    subsets = {
        "all": anns,
        "ui_only": [a for a in anns if a["channel"] == "ui"],
        "api_only": [a for a in anns if a["channel"] == "api"],
    }
    out["sensitivity"] = {k: audit_metrics(v, cs, cc) for k, v in subsets.items()}

    # 差异检验：界面 vs API（两比例 z）
    u, p = out["sensitivity"]["ui_only"], out["sensitivity"]["api_only"]
    out["ui_vs_api_tests"] = {
        "approved_share": two_prop(u["approved"], u["n"], p["approved"], p["n"]),
        "level_changed_rate": two_prop(u["level_changed"], u["n"], p["level_changed"], p["n"]),
        "field_agreement": two_prop(u["field_kept"], u["field_n"], p["field_kept"], p["field_n"]),
        "omission_rate": two_prop(u["skills_added"], u["skills_before"], p["skills_added"], p["skills_before"]),
    }
    out["conversion_and_training"] = conversion_and_training(anns)
    out["conversion_detail"] = conversion_detail(anns, cs)
    out["corpus_model_by_industry"] = corpus_model_mix()

    with io.open(os.path.join(OUT, "annotation_provenance.json"), "w", encoding="utf-8") as f:
        json.dump(out, f, ensure_ascii=False, indent=2, default=str)
    write_md(out)
    print(json.dumps({k: out[k] for k in ("conversion_detail",)}, ensure_ascii=False, indent=1, default=str))
    return 0


def write_md(o: dict) -> None:
    L = []
    w = L.append
    F, P, S = o["facts"], o["profile"], o["sensitivity"]
    w("# S8 · 标注的提交通道溯源，及论文审计数字的敏感性分析\n")
    w("> 由 `scripts/s8_annotation_provenance.py` 生成。只读服务器归档、语料快照、训练集归档。")
    w("> **本文只陈述可观测事实，不推测动机。** API 提交本身不说明内容有问题——离线复核后批量上传是常见做法。\n")
    w("## 一、发现：有 414 条标注不是在界面里逐条提交的\n")
    w("Label Studio 在界面里提交时，会在每个结果项写入 `origin` 标记，通常还会留下草稿和关联预测。")
    w("2,065 条标注里有 414 条**三者皆无**：\n")
    w("| 账号 · 通道 | 条数 | 日期 | lead_time（秒） | 相邻提交间隔中位 | origin / 草稿 / 关联预测 |")
    w("|---|---:|---|---|---:|---|")
    for k, v in F.items():
        lt = f"{v['lead_time_min']}–{v['lead_time_max']}（中位 {v['lead_time_median']}）"
        w(f"| {k.replace('user', '账号 ').replace('_ui', ' · 界面').replace('_api', ' · API')} | {v['n']} | "
          f"{v['dates'][0]} ~ {v['dates'][-1]} | {lt} | {v['median_gap_s']} 秒 | "
          f"{v['with_origin_tags']} / {v['with_draft']} / {v['with_parent_prediction']} |")
    a7 = F["user7_api"]
    w(f"\n账号 7 的 API 批次：{a7['n']} 条，`lead_time` **全部**落在 {a7['lead_time_min']}–{a7['lead_time_max']} 秒，"
      f"相邻提交间隔中位 **{a7['median_gap_s']} 秒**，{100*a7['share_gap_under_2s']:.0f}% 的间隔不到 2 秒，最大一串连发 {a7['largest_burst']} 条。")
    w("人不可能 0.3 秒复核一条 JD，所以这批是**程序通过 API 提交**的；`lead_time` 是提交时写入的值，不是实测耗时。")
    w("服务器归档里的工具代码没有设置 `lead_time` 的逻辑，提交是在服务器外完成的。\n")
    w("## 二、这批的内容和界面标注有没有系统差异\n")
    w("以每条标注内嵌的预测快照为基准比较（界面提交时挂在片段上的选项会附带片段原文，比较前已去掉，否则每条都会被误判为改过）：\n")
    w("| 指标 | 界面 · 账号 8/9/10 | 界面 · 账号 7 | **API · 账号 7** |")
    w("|---|---:|---:|---:|")
    g = (P["ui_users_8_9_10"], P["ui_user_7"], P["api_user_7"])
    pc = lambda x: "—" if x is None else f"{100*x:.1f}%"
    w(f"| 条数 | {g[0]['n']} | {g[1]['n']} | {g[2]['n']} |")
    w(f"| 标为 approved | {pc(g[0]['approved_share'])} | {pc(g[1]['approved_share'])} | **{pc(g[2]['approved_share'])}** |")
    w(f"| 与预测完全相同 | {pc(g[0]['identical_to_prediction'])} | {pc(g[1]['identical_to_prediction'])} | {pc(g[2]['identical_to_prediction'])} |")
    w(f"| **标为 modified 却与预测完全相同** | {g[0]['modified_but_identical']} | {g[1]['modified_but_identical']} | **{g[2]['modified_but_identical']}** |")
    w(f"| 有实质改动（标题/领域/等级/技能） | {pc(g[0]['substantive_change'])} | {pc(g[1]['substantive_change'])} | {pc(g[2]['substantive_change'])} |")
    w(f"| level 被改 | {pc(g[0]['field_change_rate'].get('level'))} | {pc(g[1]['field_change_rate'].get('level'))} | {pc(g[2]['field_change_rate'].get('level'))} |")
    w(f"| 技能名被改 | {pc(g[0]['field_change_rate'].get('skill_name'))} | {pc(g[1]['field_change_rate'].get('skill_name'))} | {pc(g[2]['field_change_rate'].get('skill_name'))} |")
    w(f"| 写了复核备注 | {pc(g[0]['has_review_notes'])} | {pc(g[1]['has_review_notes'])} | {pc(g[2]['has_review_notes'])} |")
    w("\n**解读**：")
    w("- 内容层面并非空白：API 批次与预测完全相同的比例（31.9%）与界面标注相近，level 修改率相同（14.3%）——**更像离线复核后批量上传**，")
    w("  改动集中在 level 和置信度这类在表格里容易改的字段；技能**一个都没有补**（界面标注补了 107 个）")
    w(f"- **审核状态不可靠**：{g[2]['modified_but_identical']} 条标为 modified 却没有任何改动，而界面标注员会把这类标成 approved。")
    w("  所以凡是用到 `review_status` 的统计（通过率、T21 的失败率），**必须**分通道或只用界面标注\n")
    w("## 三、⭐ 去掉这批，论文要引用的审计数字变不变\n")
    w("| 数字 | 全部 2,065 条 | **只用界面 1,651 条** | 只用 API 414 条 | 结论变吗 |")
    w("|---|---:|---:|---:|---|")
    A_, U_, I_ = S["all"], S["ui_only"], S["api_only"]
    w(f"| 通过率（approved） | {100*A_['approved']/A_['n']:.1f}% | **{100*U_['approved']/U_['n']:.1f}%** | {100*I_['approved']/I_['n']:.1f}% | ⚠️ 用界面口径 |")
    w(f"| level 修改率 | {100*A_['level_changed_rate']:.1f}% | **{100*U_['level_changed_rate']:.1f}%** | {100*I_['level_changed_rate']:.1f}% | 不变 |")
    w(f"| 降级 : 升级 | {A_['level_down']}:{A_['level_up']} = {A_['level_down_up_ratio']} | **{U_['level_down']}:{U_['level_up']} = {U_['level_down_up_ratio']}** | {I_['level_down']}:{I_['level_up']} = {I_['level_down_up_ratio']} | 方向不变，更强（解读见 `level_definition.md`） |")
    w(f"| 领域重标认可率 | {100*A_['field_agreement']:.2f}% | **{100*U_['field_agreement']:.2f}%** | {100*I_['field_agreement']:.2f}% | 不变 |")
    w(f"| 技能分类一致率 | {100*A_['category_agreement']:.2f}% | **{100*U_['category_agreement']:.2f}%** | 无法计算 | 本来就只来自界面标注 |")
    w(f"| 漏抽率（人工补的技能） | {100*A_['omission_rate']:.2f}% | **{100*U_['omission_rate']:.2f}%** | {100*I_['omission_rate']:.2f}% | 不变，略高 |")
    w(f"| 补 : 删 | {A_['skills_added']}:{A_['skills_removed']} | **{U_['skills_added']}:{U_['skills_removed']}** | {I_['skills_added']}:{I_['skills_removed']} | 方向不变，更强 |")
    w("\n**所有实质结论都成立。** 建议论文以**界面 1,651 条为主口径**，全量 2,065 条作敏感性分析放附录。")
    w("（T20c 的 2.88× 当时就只用了带 origin 标记的标注，不受影响。）\n")
    cd = o["conversion_detail"]
    r = cd["before_export_by_channel_status"]
    w("## 四、⭐ 对 T21（转换失败）的更正\n")
    w(f"训练集导出时读取标注的时刻为 {cd['export_at_utc'][:19].replace('T', ' ')} UTC（已选记录里最晚的审核时间）。"
      "之后才提交或更新的标注不在导出里，**不算**转换失败。按通道分开：\n")
    w("| 通道 · 审核结论 | 进了训练集 | 转换失败 | 失败率 |"); w("|---|---:|---:|---:|")
    for k, lab in (("ui_approved", "界面 · approved"), ("ui_modified", "**界面 · modified**"),
                   ("api_approved", "API · approved"), ("api_modified", "API · modified")):
        v = r[k]
        w(f"| {lab} | {v['selected']} | {v['failed']} | **{100*v['failure_rate']:.1f}%** |")
    tot_f = r["ui_modified"]["failed"] + r["api_modified"]["failed"]
    tot_n = tot_f + r["ui_modified"]["selected"] + r["api_modified"]["selected"]
    w(f"\n合计 modified：{tot_f}/{tot_n} = {100*tot_f/tot_n:.1f}%（按标注计），与训练集清单一致"
      "（清单按任务计：gold 195 + hard 185 + silver_b 1）。")
    w("但这个 27.3% 把 API 批次（结构上就是预测 JSON 的拷贝，几乎不会失败）混了进去，")
    w(f"**界面里真正改过的记录失败率是 {100*r['ui_modified']['failure_rate']:.1f}%**。\n")
    w("**失败机制：改了证据片段。**（界面 · modified · 导出前）\n")
    w("| 改动类型 | 失败 / 总数 | 失败率 |"); w("|---|---:|---:|")
    for k, v in cd["mechanism_ui_modified"].items():
        w(f"| {k} | {v['failed']} / {v['n']} | **{100*v['rate']:.1f}%** |")
    w("\n**原因已在代码里核实**：转换器要求每个证据片段与一个**完整的清洗片段逐字符对齐**，"
      "否则报错「Evidence 必须选择完整清洗片段，不能伪造 segment_id」"
      "（`backend/src/artifex/evaluation/label_studio/converters.py` 第 438–442 行）。")
    w("而标注界面允许框选任意字符范围，提交时也不做校验——标注员只要改了证据范围（框多一点或少一点），这条修改就注定无法回流。")
    sv = cd["human_skill_corrections_reaching_training"]
    if sv.get("added_total"):
        w(f"\n**后果**：界面标注员补的 {sv['added_total']} 个技能里，只有 **{sv.get('added_in_training', 0)}** 个"
          f"（{100*sv.get('added_in_training', 0)/sv['added_total']:.0f}%）进了 4B 的训练集；"
          f"删掉的 {sv['removed_total']} 个里进了 {sv.get('removed_in_training', 0)} 个。")
        w("**人工对技能最有价值的修正，大部分没有回流到训练数据。**\n")
    w("### T21 原报告里需要撤回的论证\n")
    w("- 「标注员分布 均值 8.47 vs 8.59，无差异 → 不是某个人的问题」：**无效**。标注员 ID 是类别变量，比较均值没有意义")
    w("- 「失败与标注员无关」：结论仍成立，但理由应换成上面的机制表——失败由**改证据片段**这一操作触发，与谁来改无关\n")
    ct = o["conversion_and_training"]
    w("## 五、对 4B 训练集的影响\n")
    w(f"训练集里带人工审核标记的 {ct['selected_total']:,} 条中，**{ct['selected_from_api']} 条（{100*ct['selected_from_api']/ct['selected_total']:.1f}%）来自 API 批次**。")
    w("论文描述 4B 模型的训练数据时，「人工复核」要写成「其中约四分之一为批量提交、以等级和置信度修改为主」，")
    w("或在 T17 里加一组「去掉 API 批次」的对照（需要重训，属于模型线，可选）。\n")
    w("## 六、顺带：语料本身的模型 × 行业混杂\n")
    mix = o["corpus_model_by_industry"]
    q_tot = sum(m["qwen3.7-plus"] for m in mix)
    w(f"语料 16,935 条中有 {q_tot} 条由 `qwen3.7-plus` 补抽（其余为 `deepseek-v4-flash`），此事此前已记录。新细节是**它集中在一个行业**：\n")
    w("| 行业 | 总数 | qwen3.7-plus 抽取 | 占比 |"); w("|---|---:|---:|---:|")
    for m in mix[:4]:
        w(f"| {m['industry']} | {m['total']:,} | {m['qwen3.7-plus']} | {100*m['qwen_share']:.1f}% |")
    w("\n第 6 章的结论（不同模型抽取 = 差异性错分）在这里直接适用：**任何把金融和其他行业比较的分析，都混着模型差异**。")
    w("这正好是论文可以举的「我们自己的语料就有这个问题」的实例。\n")
    w("## 七、需要人工确认的事（不需要追责，只需要说明）\n")
    w("请提交这批标注的同学说明：**这 404 条是怎么复核的**（例如离线表格复核后用脚本上传、借助了什么工具），以及 `review_status` 是怎么设的。")
    w("说明之后再定论文里这批算不算「人工复核」。在那之前，论文统计一律用界面口径，结论不受影响。")
    io.open(os.path.join(OUT, "annotation_provenance.md"), "w", encoding="utf-8").write("\n".join(L))


if __name__ == "__main__":
    raise SystemExit(main())
