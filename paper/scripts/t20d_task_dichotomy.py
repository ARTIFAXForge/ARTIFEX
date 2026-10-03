# -*- coding: utf-8 -*-
"""T20d · 把注意力受控的对照扩成完整分析：哪一类任务模型做得可靠？

T20c 只比了 level vs field。但表里**所有「每条 JD 恰好一个决策」的字段都互相可比**
——标注员对它们的注意力预算完全相同。本文把这组字段全部纳入，做分组检验。
"""
from __future__ import annotations
import collections, io, json, math, os, sys
import paths  # 同目录的 paths.py：论文脚本共用路径
sys.stdout.reconfigure(encoding="utf-8")
DB=paths.external("label_studio_db")
OUT=paths.ARTIFACTS
TOUCHED={"prediction-changed","manual"}
# 只保留每条 JD 恰好一个决策、且是模型产出的字段（排除 review_* 这类人工必填项）
SINGLE={"normalized_title","normalized_title_confidence","field","field_confidence",
        "level","level_confidence","overall_confidence"}
ASSIGN={"field","normalized_title"}                       # 归类/抄写
ESTIM={"level","level_confidence","overall_confidence",
       "normalized_title_confidence","field_confidence"}  # 估计/判断

def wilson(k,n,z=1.96):
    if n==0: return (None,None)
    p=k/n; d=1+z*z/n
    c=(p+z*z/(2*n))/d
    h=z*math.sqrt(p*(1-p)/n+z*z/(4*n*n))/d
    return (round(max(0,c-h),5),round(min(1,c+h),5))

def two_prop(k1,n1,k2,n2):
    p=(k1+k2)/(n1+n2); se=math.sqrt(p*(1-p)*(1/n1+1/n2))
    if se==0: return 0.0,1.0
    z=(k1/n1-k2/n2)/se
    return z, math.erfc(abs(z)/math.sqrt(2))

st=collections.defaultdict(lambda:[0,0]); tagged=0; untagged=0
for line in io.open(os.path.join(DB,"task_completion.jsonl"),encoding="utf-8"):
    if not line.strip(): continue
    r=json.loads(line); res=r.get("result") or []
    if {x.get("origin") for x in res}=={None}: untagged+=1; continue
    tagged+=1
    for x in res:
        fn=x.get("from_name")
        if fn in SINGLE:
            st[fn][1]+=1
            if x.get("origin") in TOUCHED: st[fn][0]+=1

rows=[]
for fn in sorted(st,key=lambda f:-st[f][0]/max(1,st[f][1])):
    k,n=st[fn]; lo,hi=wilson(k,n)
    rows.append({"field":fn,"group":"估计/判断" if fn in ESTIM else "归类/抄写",
                 "touched":k,"total":n,"rate":round(k/n,5),"ci95":[lo,hi]})
ka=sum(st[f][0] for f in ASSIGN); na=sum(st[f][1] for f in ASSIGN)
ke=sum(st[f][0] for f in ESTIM);  ne=sum(st[f][1] for f in ESTIM)
z,p=two_prop(ke,ne,ka,na)
out={"generated_at":"2026-10-02","annotations_with_origin":tagged,"excluded":untagged,
     "per_field":rows,
     "group_test":{"estimation":{"touched":ke,"total":ne,"rate":round(ke/ne,5),"ci95":wilson(ke,ne)},
                   "assignment":{"touched":ka,"total":na,"rate":round(ka/na,5),"ci95":wilson(ka,na)},
                   "ratio":round((ke/ne)/(ka/na),2),"z":round(z,3),"p_value":f"{p:.3e}"}}
os.makedirs(OUT,exist_ok=True)
json.dump(out,io.open(os.path.join(OUT,"task_dichotomy.json"),"w",encoding="utf-8"),
          ensure_ascii=False,indent=2)

L=[];w=L.append
w("# T20d · 模型在哪类任务上可靠：注意力受控的完整分析\n")
w("> T20c 比了 `level` vs `field`。但**所有「每条 JD 恰好一个决策」的字段都互相可比**")
w("> ——标注员对它们的注意力预算相同。本文把这 7 个字段全部纳入。\n")
w(f"> 样本：{tagged} 条带 `origin` 标记的标注（另 {untagged} 条无标记已排除）。")
w("> 判定依据是 Label Studio 自己记录的「人工是否触碰」，不是值比对。\n")
w("## 逐字段（全部每条 JD 一个决策）\n")
w("| 字段 | 任务类型 | 条目数 | 被触碰 | **触碰率** | 95% CI |")
w("|---|---|---:|---:|---:|---|")
for r in rows:
    w(f"| `{r['field']}` | {r['group']} | {r['total']:,} | {r['touched']} | "
      f"**{100*r['rate']:.2f}%** | [{100*r['ci95'][0]:.2f}%, {100*r['ci95'][1]:.2f}%] |")
w("")
g=out["group_test"]
w("## ⭐ 分组检验\n")
w("| 任务类型 | 包含字段 | 条目数 | 触碰率 | 95% CI |")
w("|---|---|---:|---:|---|")
w(f"| **估计/判断** | level · 各项 confidence | {g['estimation']['total']:,} | "
  f"**{100*g['estimation']['rate']:.2f}%** | [{100*g['estimation']['ci95'][0]:.2f}%, {100*g['estimation']['ci95'][1]:.2f}%] |")
w(f"| **归类/抄写** | field · normalized_title | {g['assignment']['total']:,} | "
  f"**{100*g['assignment']['rate']:.2f}%** | [{100*g['assignment']['ci95'][0]:.2f}%, {100*g['assignment']['ci95'][1]:.2f}%] |")
w(f"| **比值** | | | **{g['ratio']} ×** | |")
w("")
w(f"两比例检验：z = {g['z']}，**p = {g['p_value']}**\n")
w("## 结论\n")
w(f"**在注意力完全受控的条件下，模型在「估计/判断」类任务上被人工修正的频率")
w(f"是「归类/抄写」类的 {g['ratio']} 倍**（{100*g['estimation']['rate']:.2f}% vs "
  f"{100*g['assignment']['rate']:.2f}%，p = {g['p_value']}）。\n")
w("这七个字段标注员看到的位置相邻、每条 JD 各判一次、投入注意力相同，")
w("差异只能归因于**任务性质**：\n")
w("> **归类/抄写**（把岗位放进 31 个领域、把岗位名规范化）——看关键词即可，模型可靠。\n")
w("> **估计/判断**（资历层级、各项置信度）——要读懂「3 年以上」「独立负责」「带团队」")
w("> 这类线索并与隐含的行业基准比较，模型系统性偏离。\n")
w("配合 `level` 的方向性（人工降级 241 次 vs 升级 34 次，≈ 7.09:1），")
w("可以进一步说：**不只是不准，而是朝一个方向偏**。\n")
w("## 对 T20b 那个 99.87% 的处理\n")
w("`skill_category` 每条 JD 有约 12 个决策，不在本文的受控集合内，")
w("它的 99.87% 一致率**不能**与上表直接比较。\n")
w("> 论文建议：主结论用本文的分组检验；`skill_category` 的高一致率作为佐证提及，")
w("> 并注明决策密度差异。\n")
w("## 局限\n")
w(f"- {untagged} 条标注无 `origin` 标记已排除（占 {100*untagged/(tagged+untagged):.1f}%）")
w("- `origin` 记的是「是否触碰」，不是「是否改对」")
w("- 分组是我们定义的；`field_confidence` 归入「估计」但其触碰率（4.18%）接近归类组，")
w("  这一点在论文里要如实呈现，不要为了分组好看而调整")
io.open(os.path.join(OUT,"task_dichotomy.md"),"w",encoding="utf-8").write("\n".join(L))
print("%-30s %8s %9s"%("字段","总数","触碰率"))
for r in rows: print("%-30s %8d %8.2f%%  [%s]"%(r["field"],r["total"],100*r["rate"],r["group"]))
print()
print("分组检验: 估计/判断 %.2f%% vs 归类/抄写 %.2f%%  比值 %.2f×  z=%.2f  p=%s"
      %(100*g["estimation"]["rate"],100*g["assignment"]["rate"],g["ratio"],g["z"],g["p_value"]))
print("已写出:",os.path.join(OUT,"task_dichotomy.md"))
