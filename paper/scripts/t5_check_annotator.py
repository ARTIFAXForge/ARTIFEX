# -*- coding: utf-8 -*-
"""T5 · 检查某位标注员的标注：哪些改过、有没有旧版本还留着、有没有明显违反细则的地方

只按《标注细则》里写死的规则检查，不替标注员做判断题（领域选哪个、没写年限时判几级、哪些算技能，这些不评）：
  1. 改过没有：updated_at 晚于 created_at 的，说明提交后又改过；同一任务同一人有多条标注的，旧版本可能还在
  2. 等级（机械规则）：JD 写了年限或在招实习生，但所选等级和细则 4.1–4.2 的换算不一致 → 标出来请人看
     （多个年限的情况细则取总经验或最大值，脚本取最小值，所以只算「请人看」，不算错）
  3. 「证据不足」：只该用在 JD 几乎没内容时；JD 正文较长却选了的 → 标出来
  4. 技能：JD 有「岗位职责」一节，但技能里没有任何一段出自职责 → 可能漏标职责（之前按旧口径删掉的就在这里）
  5. 技能里混进学历、专业、年限、出差这类内容 → 标出来（不影响评测太多，提醒即可）
只在屏幕上打印，不写文件：导出含账号信息。

用法（在 paper/ 下）：
  python scripts/t5_check_annotator.py --export data/annotation_results/<T5 导出>.json --annotator <Label Studio 用户 ID>
  python scripts/t5_check_annotator.py --self-test
"""
from __future__ import annotations

import argparse
import importlib.util
import io
import json
import os
import re
import sys
import tempfile
import unicodedata

import paths  # 同目录的 paths.py：论文脚本共用路径

sys.stdout.reconfigure(encoding="utf-8")
_spec = importlib.util.spec_from_file_location("s9", os.path.join(paths.PAPER, "scripts", "s9_level_definition.py"))
s9 = importlib.util.module_from_spec(_spec)
_spec.loader.exec_module(s9)

DUTY = re.compile(r"(岗位职责|工作职责|职位描述|工作内容|岗位描述|职责描述|主要职责|你将负责|工作描述)")
REQ = re.compile(r"(任职要求|任职资格|岗位要求|职位要求|任职条件|我们希望你|招聘要求|岗位条件|能力要求|应聘要求|职位要求)")
NON_SKILL = re.compile(r"学历|本科|大专|硕士|博士|专业$|\d+\s*年|出差|倒班|加班|年龄|性别|五险一金")
SEN = re.compile(r"初级|中级|高级|资深|专家|首席")
ZH = {"intern": "实习", "junior": "初级", "intermediate": "中级", "senior": "高级", "expert": "专家",
      "insufficient_evidence": "证据不足"}
FIELDS = ("skills_required", "skills_preferred")


def norm(s: str) -> str:
    return re.sub(r"\s+", "", unicodedata.normalize("NFKC", s or ""))


def duty_text(text: str) -> str:
    out, cur = [], None
    for ln in text.split("\n"):
        d, r = DUTY.search(ln[:20]), REQ.search(ln[:20])
        if d and not r:
            cur = "duty"
            continue
        if r and not d:
            cur = "req"
            continue
        if cur == "duty":
            out.append(ln)
    return norm("\n".join(out))


def parse(a):
    g = {"level": None, "field": None, "skills": []}
    for x in a.get("result") or []:
        v = x.get("value") or {}
        if x.get("from_name") in ("level", "field") and v.get("choices"):
            g[x["from_name"]] = v["choices"][0]
        elif x.get("from_name") in FIELDS:
            g["skills"] += [str(s) for s in v.get("text") or [] if str(s).strip()]
    return g


def check(tasks, annotator) -> list:
    rows = []
    for t in tasks:
        d = t.get("data") or {}
        title, text = d.get("title") or "", d.get("jd_text") or ""
        mine = [a for a in t.get("annotations") or [] if not a.get("was_cancelled")
                and str((a.get("completed_by") or {}).get("id") if isinstance(a.get("completed_by"), dict)
                        else a.get("completed_by")) == str(annotator)]
        if not mine:
            continue
        mine.sort(key=lambda a: a.get("created_at") or "")
        a = mine[-1]
        g = parse(a)
        notes = []
        if len(mine) > 1:
            notes.append(f"同一任务有 {len(mine)} 条标注，较早的那条可能就是旧版本（标注 ID {[m.get('id') for m in mine[:-1]]}）")
        if (a.get("updated_at") or "")[:19] > (a.get("created_at") or "")[:19]:
            notes.append(f"提交后改过（{(a.get('created_at') or '')[:16]} 提交，{(a.get('updated_at') or '')[:16]} 最后修改）")
        b = s9.bucket(title, text)
        expect = s9.MAPPING.get(b)
        if expect and g["level"] and g["level"] != expect and not (b == "未写年限"):
            notes.append(f"等级请人看：JD 属于「{b}」，按换算应为{ZH[expect]}，所选为{ZH.get(g['level'], g['level'])}")
        if g["level"] == "insufficient_evidence" and len(norm(text)) >= 150:
            notes.append(f"选了「证据不足」，但 JD 正文有 {len(norm(text))} 字，按细则 4.6 应按职责判断")
        dt = duty_text(text)
        if len(dt) >= 30 and g["skills"]:
            pieces = [p for s in g["skills"] for p in re.split(r"[、，,；;/\n]", norm(s)) if len(p) >= 2]
            if not any(p in dt for p in pieces):
                notes.append("JD 有「岗位职责」一节，但技能里没有一段出自职责，可能漏标了职责里的技能")
        bad = [s for s in g["skills"] if NON_SKILL.search(norm(s))]
        if bad:
            notes.append(f"技能里混进学历、年限、出差一类内容：{bad[:3]}")
        if notes:
            rows.append((t.get("id"), title, notes))
    return rows


def self_test() -> int:
    tasks = [
        {"id": 1, "data": {"title": "Java开发工程师", "jd_text": "岗位职责：\n负责后端服务的设计与开发，参与系统架构评审\n负责代码评审和线上问题排查\n任职要求：\n3年以上Java开发经验\n熟悉Spring"},
         "annotations": [{"id": 10, "completed_by": 7, "created_at": "2026-10-05T01:00:00Z", "updated_at": "2026-10-09T02:00:00Z",
                          "result": [{"from_name": "level", "value": {"choices": ["junior"]}},
                                     {"from_name": "skills_required", "value": {"text": ["熟悉Spring", "本科学历"]}}]}]},
        {"id": 2, "data": {"title": "销售", "jd_text": "岗位职责：\n" + "负责客户开发与维护，" * 20},
         "annotations": [{"id": 20, "completed_by": {"id": 7}, "created_at": "2026-10-05T01:00:00Z", "updated_at": "2026-10-05T01:00:00Z",
                          "result": [{"from_name": "level", "value": {"choices": ["insufficient_evidence"]}}]},
                         {"id": 21, "completed_by": 8, "result": []}]},
    ]
    rows = check(tasks, 7)
    got = {tid: notes for tid, _, notes in rows}
    assert any("提交后改过" in n for n in got[1]) and any("按换算应为中级" in n for n in got[1])
    assert any("可能漏标了职责" in n for n in got[1]) and any("本科学历" in n for n in got[1])
    assert any("证据不足" in n for n in got[2]) and len(got) == 2
    print("自检通过：改动记录、等级换算、证据不足、职责漏标、非技能内容都能标出来。")
    return 0


def main() -> int:
    p = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    p.add_argument("--export")
    p.add_argument("--annotator", help="Label Studio 用户 ID（导出里的 completed_by）")
    p.add_argument("--self-test", action="store_true")
    a = p.parse_args()
    if a.self_test:
        return self_test()
    if not (a.export and a.annotator):
        raise SystemExit("需要 --export 和 --annotator")
    tasks = json.load(io.open(a.export, encoding="utf-8"))
    total = sum(1 for t in tasks for x in t.get("annotations") or []
                if str((x.get("completed_by") or {}).get("id") if isinstance(x.get("completed_by"), dict)
                       else x.get("completed_by")) == str(a.annotator))
    rows = check(tasks, a.annotator)
    print(f"标注员 {a.annotator}：共 {total} 条标注，需要看一下的 {len(rows)} 条\n")
    for tid, title, notes in rows:
        print(f"任务 {tid} · {title[:30]}")
        for n in notes:
            print(f"  - {n}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
