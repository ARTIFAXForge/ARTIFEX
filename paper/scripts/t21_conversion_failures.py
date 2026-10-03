# -*- coding: utf-8 -*-
"""T21 · 那 380 条 review_conversion_error 是什么样的记录？

2026-08-02 导出训练集时，2,065 条人工标注里有 380 条（18.4%）因
`review_conversion_error` 被排除。manifest 只记了数量，没记原因。

重现当时的失败需要取出 08-02 版本的转换器及其依赖链，成本高。
**改为刻画**：把被排除的那批和被选中的那批在可观测特征上对比，
看有没有系统性模式。有模式 → 是个发现；没模式 → 也是结论（随机失败）。
"""
from __future__ import annotations
import collections, io, json, math, os, statistics, sys
import paths  # 同目录的 paths.py：论文脚本共用路径
sys.stdout.reconfigure(encoding="utf-8")
DB=paths.external("label_studio_db")
TRAIN=os.path.join(paths.external("server_files"), "home", "ubuntu", "artifex-label-studio-training-20260802")
OUT=paths.ARTIFACTS

# 1) 被选中的（含人工复核的）
selected=set()
for l in io.open(os.path.join(TRAIN,"selected_review_provenance.jsonl"),encoding="utf-8"):
    if not l.strip(): continue
    r=json.loads(l)
    if r.get("review_status") in ("approved","modified"):
        selected.add(r["record_id"])

# 2) task -> record
tr={}
for l in io.open(os.path.join(DB,"task.jsonl"),encoding="utf-8"):
    if not l.strip(): continue
    r=json.loads(l); d=r.get("data") or {}
    if d.get("record_id"): tr[r["id"]]=d["record_id"]

# 3) 全部标注，分成"被选中"和"被排除"
groups=collections.defaultdict(list)
for l in io.open(os.path.join(DB,"task_completion.jsonl"),encoding="utf-8"):
    if not l.strip(): continue
    r=json.loads(l)
    rid=tr.get(r["task_id"])
    if not rid: continue
    res=r.get("result") or []
    rs=None
    for x in res:
        if x.get("from_name")=="review_status":
            c=(x.get("value") or {}).get("choices") or []
            if c: rs=c[0]
    if rs not in ("approved","modified"):   # rejected/uncertain 按规则排除，不算转换失败
        continue
    bucket = "selected" if rid in selected else "excluded"
    n_sk=len([x for x in res if x.get("from_name")=="skill_name"])
    n_ev=len([x for x in res if x.get("from_name")=="evidence"])
    tagged = {x.get("origin") for x in res}!={None}
    n_touch=sum(1 for x in res if x.get("origin") in ("prediction-changed","manual"))
    has_notes=any(x.get("from_name")=="review_notes" for x in res)
    n_issues=sum(1 for x in res if x.get("from_name")=="issue_types")
    groups[bucket].append({
        "record_id":rid,"user":r.get("completed_by_id"),"project":r.get("project_id"),
        "status":rs,"lead_time":r.get("lead_time"),"result_count":len(res),
        "n_skills":n_sk,"n_evidence":n_ev,"origin_tagged":tagged,
        "n_touched":n_touch,"has_notes":has_notes,"n_issues":n_issues,
        "date":str(r.get("created_at"))[:10],
    })

sel,exc=groups["selected"],groups["excluded"]
print("被选中 %d 条 | 被排除 %d 条"%(len(sel),len(exc)))

def prof(rows,key,fn=None):
    vals=[fn(x) if fn else x[key] for x in rows if (fn or x.get(key) is not None)]
    vals=[v for v in vals if v is not None]
    if not vals: return {}
    if isinstance(vals[0],(int,float)):
        return {"n":len(vals),"mean":round(statistics.mean(vals),2),
                "median":round(statistics.median(vals),2)}
    return dict(collections.Counter(vals).most_common(8))

def two_prop(k1,n1,k2,n2):
    if n1==0 or n2==0: return 0.0,1.0
    p=(k1+k2)/(n1+n2); se=math.sqrt(p*(1-p)*(1/n1+1/n2))
    if se==0: return 0.0,1.0
    z=(k1/n1-k2/n2)/se
    return z, math.erfc(abs(z)/math.sqrt(2))

PROJ={7:"JD-Gold-Review",6:"JD-Hard-Cases-Review",9:"JD-Silver-B-Review"}
out={"generated_at":"2026-10-02","selected":len(sel),"excluded":len(exc),
     "exclusion_rate":round(len(exc)/(len(sel)+len(exc)),4),"features":{}}
for key,label in (("user","标注员"),("project","项目"),("status","审核结论"),
                  ("date","标注日期"),("origin_tagged","有 origin 标记")):
    out["features"][key]={"label":label,
        "selected":prof(sel,key),"excluded":prof(exc,key)}
for key,label in (("lead_time","耗时(秒)"),("result_count","result 条目数"),
                  ("n_skills","技能数"),("n_evidence","证据数"),("n_touched","人工触碰数"),
                  ("n_issues","问题标记数")):
    out["features"][key]={"label":label,
        "selected":prof(sel,key),"excluded":prof(exc,key)}

# origin_tagged 的显著性检验（最可疑的一个特征）
ks=sum(1 for x in sel if x["origin_tagged"]); ke=sum(1 for x in exc if x["origin_tagged"])
z,p=two_prop(ke,len(exc),ks,len(sel))
out["origin_tagged_test"]={"excluded_rate":round(ke/len(exc),4),
    "selected_rate":round(ks/len(sel),4),"z":round(z,3),"p_value":f"{p:.3e}"}

os.makedirs(OUT,exist_ok=True)
json.dump(out,io.open(os.path.join(OUT,"conversion_failures.json"),"w",encoding="utf-8"),
          ensure_ascii=False,indent=2)

L=[];w=L.append
w("# T21 · 那 380 条 `review_conversion_error` 的画像\n")
w("> 2026-08-02 导出训练集时，人工复核过的记录里有一批因 `review_conversion_error` 被排除。")
w("> manifest 只记了数量（gold 195 + hard 185 + silver_b 1 = **381**），没记原因。\n")
w("> 重现当时的失败要取出 08-02 版本的转换器及其依赖链，成本高。")
w("> 本文**改为刻画**：把被排除的和被选中的在可观测特征上对比。\n")
w(f"**被选中 {len(sel)} 条，被排除 {len(exc)} 条，排除率 {100*out['exclusion_rate']:.1f}%**\n")
w("（只统计 `approved`/`modified` 的记录；`rejected`/`uncertain` 按规则排除，不算转换失败）\n")
w("## ⭐ 最强的信号：`origin` 标记\n")
t=out["origin_tagged_test"]
w("| | 有 `origin` 标记的比例 |")
w("|---|---:|")
w(f"| 被选中 | **{100*t['selected_rate']:.1f}%** |")
w(f"| 被排除 | **{100*t['excluded_rate']:.1f}%** |")
w(f"\n两比例检验：z = {t['z']}，**p = {t['p_value']}**\n")
w("## 其余特征对比\n")
for key,d in out["features"].items():
    w(f"**{d['label']}**\n")
    w("| | 被选中 | 被排除 |")
    w("|---|---|---|")
    w(f"| | `{json.dumps(d['selected'],ensure_ascii=False)}` | `{json.dumps(d['excluded'],ensure_ascii=False)}` |")
    w("")
io.open(os.path.join(OUT,"conversion_failures.md"),"w",encoding="utf-8").write("\n".join(L))
print()
print("origin 标记: 被选中 %.1f%% vs 被排除 %.1f%%  z=%.2f p=%s"
      %(100*t["selected_rate"],100*t["excluded_rate"],t["z"],t["p_value"]))
for key in ("user","project","status","date"):
    d=out["features"][key]
    print()
    print(key,'被选中:',d["selected"])
    print(' '*len(key),'被排除:',d["excluded"])
