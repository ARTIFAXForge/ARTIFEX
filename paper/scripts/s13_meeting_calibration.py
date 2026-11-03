# -*- coding: utf-8 -*-
"""S13 · 第一次全队会议的「标注口径对齐练习」材料

从 gold 项目已经在界面里复核过的记录里，挑 3 条最能暴露口径分歧的 JD：
  ① 写明 1–2 年经验、模型判 intermediate、复核者改成 junior        → 练「按年限判等级」
  ② 没写年限、模型判 intermediate、复核者改成 junior              → 练「没写年限时按职责判断」
  ③ 列举了多个具体工具/语言                                        → 练「分开列的技能分开写」
排除 T5（测试集）和 T6（一致性样本）用到的记录，避免污染。每类取 JD 最短的一条（会上练习要快）。

输出：
  data/annotation_samples/会议对齐练习_3条.md          发给大家盲标（只有岗位名和 JD 原文）
  data/annotation_samples/会议对齐练习_主持人参考.md   只给主持人：模型原判、复核者终判、对应规程条款、讨论要点
只读：服务器归档。
"""
from __future__ import annotations

import importlib.util
import io
import json
import os
import re
import sys

import paths  # 同目录的 paths.py：论文脚本共用路径

sys.stdout.reconfigure(encoding="utf-8")
W = paths.PAPER
DB = paths.external("label_studio_db")
OUT = os.path.join(W, "data", "annotation_samples")

_spec = importlib.util.spec_from_file_location("s9", os.path.join(W, "scripts", "s9_level_definition.py"))
s9 = importlib.util.module_from_spec(_spec)
_spec.loader.exec_module(s9)

ENUM = re.compile(r"[A-Za-z][A-Za-z0-9+#.]{0,15}(?:\s*[/、,，]\s*[A-Za-z][A-Za-z0-9+#.]{0,15}){2,}")


def first_choice(items, fn):
    for x in items:
        if x.get("from_name") == fn:
            c = (x.get("value") or {}).get("choices") or []
            if c:
                return c[0]
    return None


def skill_names(items):
    out = []
    for x in items:
        if x.get("from_name") == "skill_name":
            for t in (x.get("value") or {}).get("text") or []:
                t = str(t).strip()
                if t and t not in out:
                    out.append(t)
    return out


def main() -> int:
    excluded = set()
    for fn in ("T5_test_set_300_index.jsonl", "T6_iaa_200_index.jsonl"):
        for line in io.open(os.path.join(OUT, fn), encoding="utf-8"):
            if line.strip():
                excluded.add(json.loads(line)["record_id"])
    tasks = {}
    for line in io.open(os.path.join(DB, "task.jsonl"), encoding="utf-8"):
        if line.strip():
            t = json.loads(line)
            d = t.get("data") or {}
            if t.get("project_id") == 7 and d.get("record_id") and d["record_id"] not in excluded:
                tasks[t["id"]] = d
    cands = {"years": [], "unstated": [], "enum": []}
    for line in io.open(os.path.join(DB, "task_completion.jsonl"), encoding="utf-8"):
        if not line.strip():
            continue
        c = json.loads(line)
        if c["task_id"] not in tasks:
            continue
        res = c.get("result") or []
        if not any(x.get("origin") is not None for x in res):       # 只用界面提交的
            continue
        pred = ((c.get("prediction") or {}).get("result")) or []
        d = tasks[c["task_id"]]
        text = d.get("annotation_text") or ""
        title = text.split("\n", 1)[0]
        body = text.split("\n", 1)[1] if "\n" in text else ""
        b = s9.bucket(title, body)
        m_lv, h_lv = first_choice(pred, "level"), first_choice(res, "level")
        row = {"record_id": d["record_id"], "title": title, "body": body, "len": len(text),
               "model_level": m_lv, "human_level": h_lv,
               "model_field": first_choice(pred, "field"), "human_field": first_choice(res, "field"),
               "model_skills": skill_names(pred), "human_skills": skill_names(res),
               "prediction_summary": d.get("prediction_summary") or ""}
        if 120 <= len(text) <= 650:
            if b == "1-2年" and m_lv == "intermediate" and h_lv == "junior":
                cands["years"].append(row)
            if b == "未写年限" and m_lv == "intermediate" and h_lv == "junior":
                cands["unstated"].append(row)
            if ENUM.search(body) and len(row["model_skills"]) >= 4:
                cands["enum"].append(row)
    picks = {k: sorted(v, key=lambda r: r["len"])[0] for k, v in cands.items() if v}
    labels = {"years": "练习一", "unstated": "练习二", "enum": "练习三"}

    L = ["# 会议口径对齐练习（3 条）\n",
         "> 每人**独立**按 `标注规程.md` 标这 3 条：岗位领域、岗位等级、技能清单（必需 / 优先）。**不要讨论、不要查任何模型结果**。",
         "> 每条约 3 分钟。标完再一起对答案。\n"]
    for k in ("years", "unstated", "enum"):
        if k not in picks:
            continue
        r = picks[k]
        L += [f"## {labels[k]} · {r['title']}\n", "```", r["body"].strip(), "```\n",
              "| 岗位领域 | 岗位等级 | 必需技能 | 优先技能 |", "|---|---|---|---|", "|  |  |  |  |\n"]
    io.open(os.path.join(OUT, "会议对齐练习_3条.md"), "w", encoding="utf-8").write("\n".join(L))

    points = {
        "years": ("规程第三节第 2 条：写明 1–2 年 → 初级 `junior`。",
                  "模型判了中级，复核者改成初级——这正是「低年限被判高」的典型。看大家是否都按年限判了初级。"),
        "unstated": ("规程第三节第 4 条（细则 4.5、4.6）：没写年限、名称里也没有资历词 → 按职责综合判断；"
                     "只有 JD 几乎没内容时才选「证据不足」。",
                     "模型判中级、复核者判初级。这条有职责描述，不该选「证据不足」；要讨论的是职责线索怎么读："
                     "「负责……方案设计、数据分析、报告编制」算独立负责一整块（中级），还是执行具体事务（初级）？"
                     "看大家的判断和依据是否一致；这种两可的情况，把握程度应选「中」或「低」。"),
        "enum": ("规程第四节第 4 条：举了例子写例子，分开列的工具、语言都要标，不合并成上位词；拆分和格式交给脚本。",
                 "对照模型和复核者的技能清单，看大家有没有把分开列的都标上、有没有补上模型漏掉的技能（职责里的也算）。"),
    }
    # 针对本次选中记录的补充观察（按 record_id；换了记录就不显示）
    extra = {
        "job_a3dd50b4163ea12e6e76": "技能清单模型与复核者**完全相同**，JD 里的「机台安装、保养、维修、设备拆装改造、机台校正」都没抽到，复核者也没补——"
                                    "漏抽 + 锚定的现场例子。看大家盲标时补了多少。",
        "job_8b299d22d17c05378d80": "两边都只给了两个绘图软件，「振动试验方案设计、试验数据分析、仿真分析、报告编制」全漏；「航天行业背景」应是优先技能。"
                                    "领域判成 `hardware_electronics` 也值得讨论——按职能更像 `mechanical_electrical_engineering`。",
        "job_bf9813f1d39a0db2fe84": "① 复核者把领域从 `software_development` 改成了 `design_creative`，明显是误点——**人工复核也会出错**，所以测试集要双标。"
                                    "② 「掌握常用语言之一，如 java、go、python」：规程只说了「分开列的分开写」「只给上位词才写上位词」，"
                                    "**没覆盖「之一 + 举例」**。会上要定一条（建议：举了的例子分开写，没举例才写「编程语言」），然后补进规程。",
    }
    H = ["# 会议口径对齐练习 · 主持人参考（不要发给组员）\n",
         "> 这 3 条来自 gold 项目、已在界面里复核过的记录，已排除 T5 和 T6 用到的记录。",
         "> 下面给出模型原判和复核者终判，供对答案时讨论。**复核者终判也是看着预测改的，不等于标准答案**——",
         "> 对齐的依据是标注规程，不是哪一方的旧标签。\n"]
    for k in ("years", "unstated", "enum"):
        if k not in picks:
            continue
        r = picks[k]
        rule, talk = points[k]
        H += [f"## {labels[k]} · {r['title']}（`{r['record_id']}`）\n",
              "| | 模型原判 | 复核者终判 |", "|---|---|---|",
              f"| 领域 | `{r['model_field']}` | `{r['human_field']}` |",
              f"| 等级 | `{r['model_level']}` | `{r['human_level']}` |",
              f"| 技能 | {'、'.join(r['model_skills']) or '—'} | {'、'.join(r['human_skills']) or '—'} |\n",
              f"**按规程应当**：{rule}\n", f"**讨论要点**：{talk}\n"]
        if r["record_id"] in extra:
            H += [f"**补充观察**：{extra[r['record_id']]}\n"]
    io.open(os.path.join(OUT, "会议对齐练习_主持人参考.md"), "w", encoding="utf-8").write("\n".join(H))
    print({k: (v["record_id"], v["title"], v["len"]) for k, v in picks.items()})
    print({k: len(v) for k, v in cands.items()})
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
