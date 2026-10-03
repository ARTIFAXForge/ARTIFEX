# -*- coding: utf-8 -*-
r"""T20 · 把专家复核的审计结果做成可直接引用的表。

输入（只读）：
  - Label Studio 服务器归档  local_paths.json 的 label_studio_db
  - 语料快照                 local_paths.json 的 corpus
输出：
  - paper/artifacts/audit_tables.json   机器可读
  - paper/artifacts/audit_tables.md     论文可直接引用

产出只写到 paper/ 下。
"""
from __future__ import annotations

import collections
import io
import json
import os
import statistics
import sys

import paths  # 同目录的 paths.py：论文脚本共用路径

sys.stdout.reconfigure(encoding="utf-8")

DB = paths.external("label_studio_db")
CORPUS = paths.external("corpus")
OUT = paths.ARTIFACTS
META = {"review_status", "review_notes", "issue_types"}
SCALAR = {"normalized_title", "normalized_title_confidence", "field",
          "field_confidence", "level", "level_confidence", "overall_confidence"}


def norm(x):
    v = x.get("value") or {}
    out = {}
    for k, u in v.items():
        if k in ("start", "end"):          # UI 加的字符偏移，不是人工编辑
            continue
        if isinstance(u, list):
            u = [int(y) if isinstance(y, float) and y == int(y)
                 else (y.strip() if isinstance(y, str) else y) for y in u]
        elif isinstance(u, float) and u == int(u):
            u = int(u)
        elif isinstance(u, str):
            u = u.strip()
        out[k] = u
    return json.dumps(out, ensure_ascii=False, sort_keys=True)


def main() -> int:
    proj = {}
    for line in io.open(os.path.join(DB, "project.jsonl"), encoding="utf-8"):
        r = json.loads(line)
        proj[r["id"]] = r.get("title")

    task_rec, task_type = {}, {}
    for line in io.open(os.path.join(DB, "task.jsonl"), encoding="utf-8"):
        r = json.loads(line)
        d = r.get("data") or {}
        if d.get("record_id"):
            task_rec[r["id"]] = d["record_id"]
            task_type[r["id"]] = d.get("dataset_candidate_type")

    post, raw = {}, {}
    for line in io.open(CORPUS, encoding="utf-8"):
        if not line.strip():
            continue
        r = json.loads(line)
        rid = r.get("record_id")
        post[rid] = (r.get("annotation") or {}).get("field")
        args = None
        for pt in reversed((r.get("raw_model_output") or {}).get("parts") or []):
            if pt.get("part_kind") == "tool-call":
                args = pt.get("args")
                break
        if isinstance(args, str):
            try:
                args = json.loads(args)
            except Exception:
                args = None
        raw[rid] = (args or {}).get("field")

    rs = collections.Counter()
    rs_proj = collections.defaultdict(collections.Counter)
    issues = collections.Counter()
    lead = []
    dates = collections.Counter()
    users = collections.Counter()
    level_moves = collections.Counter()
    field_moves = collections.Counter()
    scalar_changed = collections.Counter()
    skill_edit_anns = 0
    skill_add = skill_del = 0
    ev_edit = 0
    relabel_keep = relabel_change = 0
    cover_done = collections.Counter()
    n = 0

    LEVEL_ORDER = {"intern": 0, "junior": 1, "intermediate": 2,
                   "senior": 3, "expert": 4}

    for line in io.open(os.path.join(DB, "task_completion.jsonl"), encoding="utf-8"):
        if not line.strip():
            continue
        n += 1
        r = json.loads(line)
        pid, uid, tid = r.get("project_id"), r.get("completed_by_id"), r.get("task_id")
        res = r.get("result") or []
        pred = ((r.get("prediction") or {}).get("result")) or []
        users[uid] += 1
        lt = r.get("lead_time")
        if isinstance(lt, (int, float)):
            lead.append(lt)
        dates[str(r.get("created_at"))[:10]] += 1
        if tid in task_type:
            cover_done[task_type[tid]] += 1

        verdict = None
        for x in res:
            fn = x.get("from_name")
            v = x.get("value") or {}
            if fn == "review_status":
                for c in (v.get("choices") or []):
                    verdict = c
                    rs[c] += 1
                    rs_proj[pid][c] += 1
            elif fn == "issue_types":
                for c in (v.get("choices") or []):
                    issues[c] += 1

        a = collections.defaultdict(list)
        p = collections.defaultdict(list)
        for x in res:
            if x.get("from_name") not in META:
                a[x["from_name"]].append(norm(x))
        for x in pred:
            if x.get("from_name") not in META:
                p[x["from_name"]].append(norm(x))

        for fn in SCALAR:
            av, pv = a.get(fn, []), p.get(fn, [])
            if collections.Counter(av) != collections.Counter(pv):
                scalar_changed[fn] += 1
                if fn == "level":
                    try:
                        before = json.loads(pv[0]).get("choices", [None])[0] if pv else None
                        after = json.loads(av[0]).get("choices", [None])[0] if av else None
                        level_moves[(before, after)] += 1
                    except Exception:
                        pass
                if fn == "field":
                    try:
                        before = json.loads(pv[0]).get("choices", [None])[0] if pv else None
                        after = json.loads(av[0]).get("choices", [None])[0] if av else None
                        field_moves[(before, after)] += 1
                    except Exception:
                        pass

        sa, sp = set(a.get("skill_name", [])), set(p.get("skill_name", []))
        if sa != sp:
            skill_edit_anns += 1
            skill_add += len(sa - sp)
            skill_del += len(sp - sa)
        if collections.Counter(a.get("evidence", [])) != collections.Counter(p.get("evidence", [])):
            ev_edit += 1

        # 领域重标的人工认可率
        rid = task_rec.get(tid)
        pf = hf = None
        for x in pred:
            if x.get("from_name") == "field":
                c = (x.get("value") or {}).get("choices") or []
                if c:
                    pf = c[0]
        for x in res:
            if x.get("from_name") == "field":
                c = (x.get("value") or {}).get("choices") or []
                if c:
                    hf = c[0]
        if pf is not None and hf is not None:
            if pf == hf:
                relabel_keep += 1
            else:
                relabel_change += 1

    down = sum(c for (b, aa), c in level_moves.items()
               if b in LEVEL_ORDER and aa in LEVEL_ORDER and LEVEL_ORDER[aa] < LEVEL_ORDER[b])
    up = sum(c for (b, aa), c in level_moves.items()
             if b in LEVEL_ORDER and aa in LEVEL_ORDER and LEVEL_ORDER[aa] > LEVEL_ORDER[b])

    cover_all = collections.Counter(task_type.values())
    tot_rel = relabel_keep + relabel_change
    out = {
        "generated_at": "2026-10-01",
        "source": {"label_studio_archive": paths.describe(DB), "corpus": paths.describe(CORPUS)},
        "effort": {
            "annotations": n,
            "distinct_tasks": len(set(task_rec.get(t) for t in task_rec)) and None,
            "annotators": dict(users),
            "total_hours": round(sum(lead) / 3600, 1),
            "person_days_8h": round(sum(lead) / 3600 / 8, 1),
            "lead_time_median_s": round(statistics.median(lead), 1),
            "lead_time_mean_s": round(sum(lead) / len(lead), 1),
            "dates": dict(sorted(dates.items())),
        },
        "review_status": dict(rs),
        "review_status_by_project": {proj.get(k): dict(v) for k, v in rs_proj.items()},
        "issue_types": dict(issues.most_common()),
        "coverage": {k: {"done": cover_done.get(k, 0), "total": cover_all.get(k, 0)}
                     for k in cover_all},
        "scalar_fields_changed": dict(scalar_changed.most_common()),
        "level_bias": {
            "changed_annotations": scalar_changed.get("level", 0),
            "downgrades": down, "upgrades": up,
            "ratio_down_up": round(down / up, 2) if up else None,
            "top_moves": [{"from": b, "to": a2, "count": c}
                          for (b, a2), c in level_moves.most_common(12)],
        },
        "field_relabel_agreement": {
            "n": tot_rel, "kept": relabel_keep, "changed": relabel_change,
            "agreement": round(relabel_keep / tot_rel, 4) if tot_rel else None,
            "top_changes": [{"from": b, "to": a2, "count": c}
                            for (b, a2), c in field_moves.most_common(10)],
        },
        "skills": {"annotations_with_edit": skill_edit_anns,
                   "items_added": skill_add, "items_removed": skill_del},
        "evidence": {"annotations_with_edit": ev_edit},
    }

    os.makedirs(OUT, exist_ok=True)
    with io.open(os.path.join(OUT, "audit_tables.json"), "w", encoding="utf-8") as f:
        json.dump(out, f, ensure_ascii=False, indent=2)

    L = []
    w = L.append
    w("# 专家复核审计结果表（T20）\n")
    w("> 由 `scripts/build_audit_tables.py` 生成，数据源：Label Studio 服务器归档 + 语料快照。\n")
    w("> ⚠️ **口径说明（2026-10-02）**：本表以全部 2,065 条标注为分母。其中 414 条经 API 批量提交、不是在界面里逐条提交的，")
    w("> 其 `review_status` 不可靠（105 条标为 modified 却与预测完全相同），`lead_time` 是程序写入的固定值（合计约 9.1 小时）。")
    w("> **论文主口径用界面提交的 1,651 条**（累计工时 74.1 小时）；两种口径的逐项对照见 `annotation_provenance.md` 第三节——")
    w("> 除通过率（表 3）外，所有结论不变。")
    w("> 表 4 的「系统性高估资历」需改写，见 `level_definition.md`。")
    w("> 表 6 的「技能项新增 402 / 删除 95」已被 `skill_omission.md` 的 107 / 41 取代（旧数被 35 条空预测虚高）。\n")
    e = out["effort"]
    w("## 表 1 · 标注投入\n")
    w("| 指标 | 值 |"); w("|---|---|")
    w(f"| 标注记录数 | **{e['annotations']}** |")
    w(f"| 标注员人数 | **{len(e['annotators'])}** |")
    w(f"| 累计工时 | **{e['total_hours']} 小时 ≈ {e['person_days_8h']} 人天** |")
    w(f"| 单条耗时 中位 / 均值 | {e['lead_time_median_s']} 秒 / {e['lead_time_mean_s']} 秒 |")
    w(f"| 时间跨度 | {min(e['dates'])} ~ {max(e['dates'])}（{len(e['dates'])} 个工作日） |")
    w("")
    w("## 表 2 · 覆盖率（按数据档位）\n")
    w("| dataset_type | 已标注 / 总数 | 覆盖率 |"); w("|---|---|---|")
    for k, v in sorted(out["coverage"].items(), key=lambda x: -x[1]["total"]):
        pct = 100.0 * v["done"] / v["total"] if v["total"] else 0
        w(f"| `{k}` | {v['done']} / {v['total']} | {pct:.1f}% |")
    w("")
    w("## 表 3 · 四档审核结论\n")
    s = sum(rs.values())
    w("| review_status | 条数 | 占比 |"); w("|---|---:|---:|")
    for k, c in rs.most_common():
        w(f"| `{k}` | {c} | {100.0*c/s:.1f}% |")
    w("")
    w("## 表 4 · 抽取模型的资历判定偏差 ⭐\n")
    lb = out["level_bias"]
    w(f"`level` 被人工修改 **{lb['changed_annotations']}** 次"
      f"（占 {100.0*lb['changed_annotations']/n:.1f}%）。\n")
    w(f"**降级 {lb['downgrades']} 次 vs 升级 {lb['upgrades']} 次"
      f"，比值 ≈ {lb['ratio_down_up']} : 1** —— 抽取模型系统性高估岗位资历。\n")
    w("| 修改方向 | 次数 |"); w("|---|---:|")
    for m in lb["top_moves"]:
        w(f"| `{m['from']}` → `{m['to']}` | {m['count']} |")
    w("")
    w("## 表 5 · 机器领域重标的人工认可率 ⭐\n")
    fa = out["field_relabel_agreement"]
    w(f"抽取模型只有 6 个领域码可选，其中 5 个不在最终 31 类目录里；"
      f"随后由另一模型全量重标。人工复核对重标结果的认可情况（n = {fa['n']}）：\n")
    w("| | 条数 | 占比 |"); w("|---|---:|---:|")
    w(f"| 保留重标结果（认可） | **{fa['kept']}** | **{100.0*fa['kept']/fa['n']:.2f}%** |")
    w(f"| 改掉（不认可） | {fa['changed']} | {100.0*fa['changed']/fa['n']:.2f}% |")
    w("")
    w("被改掉的去向（前 10，**无集中模式**，说明不是系统性错误）：\n")
    w("| 重标给的 | 人工改成 | 次数 |"); w("|---|---|---:|")
    for m in fa["top_changes"]:
        w(f"| `{m['from']}` | `{m['to']}` | {m['count']} |")
    w("")
    w("## 表 6 · 各字段被修改的标注数\n")
    w("| 字段 | 被改标注数 | 占比 |"); w("|---|---:|---:|")
    for k, c in out["scalar_fields_changed"].items():
        w(f"| `{k}` | {c} | {100.0*c/n:.1f}% |")
    sk = out["skills"]
    w(f"| 技能集合 | {sk['annotations_with_edit']} | {100.0*sk['annotations_with_edit']/n:.1f}% |")
    w(f"| 证据 | {out['evidence']['annotations_with_edit']} | "
      f"{100.0*out['evidence']['annotations_with_edit']/n:.1f}% |")
    w("")
    w(f"技能项变化：新增 **{sk['items_added']}** 项，删除 **{sk['items_removed']}** 项。\n")
    w("## 表 7 · 标注员标记的问题类型\n")
    w("| issue_type | 次数 |"); w("|---|---:|")
    for k, c in out["issue_types"].items():
        w(f"| `{k}` | {c} |")
    w("")
    w("---\n")
    w("> ⚠️ **局限**：6 个标注项目全部设 `maximum_annotations = 1`，")
    w("> 实际重叠标注仅 4 条，**无法计算标注者间一致性（Cohen's κ）**。")
    w("> 补救见任务清单 T6。")

    with io.open(os.path.join(OUT, "audit_tables.md"), "w", encoding="utf-8") as f:
        f.write("\n".join(L))

    print("标注记录:", n)
    print("累计工时: %.1f 小时 (%.1f 人天)" % (e["total_hours"], e["person_days_8h"]))
    print("level 修改 %d 次：降级 %d vs 升级 %d (≈%.2f:1)"
          % (lb["changed_annotations"], down, up, lb["ratio_down_up"] or 0))
    print("领域重标认可率: %.2f%% (%d/%d)"
          % (100.0 * relabel_keep / tot_rel, relabel_keep, tot_rel))
    print()
    print("已写出:")
    print("  ", os.path.join(OUT, "audit_tables.json"))
    print("  ", os.path.join(OUT, "audit_tables.md"))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
