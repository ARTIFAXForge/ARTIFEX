# -*- coding: utf-8 -*-
"""T40 · 把 T33 定下的 200 个技能分到 Deming & Kahn (2018) 的技能类别，供 T33 分析计划改动 4（H8）使用

在 GLM 跑文档池之前写定：只用技能名，不看任何一把尺子在文档池上的读数。
类别（Deming & Kahn 2018, JOLE, Table 1）：social、character、cognitive、writing、customer_service、project_management、
people_management、financial、computer（通用办公软件）、software（编程语言与专门软件）；
另加 language（外语、普通话）和 domain（行业职能技能，不在他们的十类里）、other（不是技能）。
H8 比较的两组：S = social ∪ character（通常说的软技能），T = computer ∪ software（技术技能）；其余类别只描述。
规则按顺序匹配关键词，先匹配到的类别为准；规则覆盖不到的放进 OVERRIDES，并写明理由。
概念层（同一概念的不同叫法合在一起）：CONCEPTS 里每个概念一组词干，岗位上任何一个技能名含有其中一个词干，就算有这个概念。

用法（在 paper/ 下，用后端的 Python）：
  python scripts/t40_skill_categories.py            → data/t33/skills_top200_categories.json
  python scripts/t40_skill_categories.py --self-test
"""
from __future__ import annotations

import argparse
import hashlib
import io
import json
import os
import sys

import paths  # 同目录的 paths.py：论文脚本共用路径

sys.stdout.reconfigure(encoding="utf-8")
SKILLS = os.path.join(paths.PAPER, "data", "t33", "skills_top200.json")
OUT = os.path.join(paths.PAPER, "data", "t33", "skills_top200_categories.json")

RULES = [  # (类别, 关键词)：按顺序，技能名（已规范化、小写）包含其中任一关键词即归入
    ("software", ("python", "java", "c++", "sql", "linux", "sap", "erp", "cad", "photoshop", "spss", "机器学习", "数据挖掘",
                  "seo", "关键词优化", "直通车", "钻展", "淘宝客", "财务软件")),
    ("computer", ("excel", "word", "ppt", "powerpoint", "office", "办公软件", "电脑操作")),
    ("language", ("英语", "日语", "普通话")),
    ("writing", ("文案", "文字", "书面表达", "报告撰写")),
    ("project_management", ("项目管理",)),
    ("people_management", ("团队管理", "团队建设", "管理能力", "领导", "员工关系", "培训", "绩效", "招聘", "人力资源", "薪酬",
                           "组织管理")),
    ("financial", ("成本", "预算", "财务")),
    ("customer_service", ("客户", "服务意识", "销售")),
    ("social", ("沟通", "表达", "团队合作", "团队协作", "团队精神", "团队意识", "合作精神", "协调", "人际", "亲和力", "谈判")),
    ("cognitive", ("数据分析", "逻辑", "分析", "解决问题", "问题解决", "思考", "理解能力", "创新", "创意", "学习", "思维",
                   "洞察", "敏感度")),
    ("character", ("抗压", "承压", "责任", "执行", "主动", "吃苦", "上进", "进取", "事业心", "敬业", "耐心", "细心", "诚实",
                   "职业", "应变", "适应能力", "独立工作", "自驱", "驱动", "导向", "计划", "保密", "情绪", "乐观")),
]
OVERRIDES = {  # 规则分错或分不到的，逐个写明
    "资源整合": "domain", "资源整合能力": "domain",   # 职能性的统筹，不是人际技能
    "审美能力": "other",                               # 不在十类里
    "适应出差": "other",                               # 工作条件，不是技能
    "销售数据分析": "cognitive",                       # 数据分析，不是客户服务
    "市场数据分析": "cognitive",
    "powerpoint": "computer",                          # 词里含「erp」，规则会误归 software
    "ps": "software",                                  # Photoshop 的简称
    "组织能力": "character",                           # Deming & Kahn 的 organized
}
S_GROUP, T_GROUP = ("social", "character"), ("computer", "software")

CONCEPTS = {  # 概念层：(组, 词干)。S = 软技能，C = 认知，T = 技术，L = 外语
    "communication": ("S", ("沟通", "表达")),
    "teamwork": ("S", ("团队合作", "团队协作", "团队精神", "团队意识", "合作精神", "协作")),
    "coordination": ("S", ("协调",)),
    "responsibility": ("S", ("责任",)),
    "dedication": ("S", ("敬业",)),
    "stress_tolerance": ("S", ("抗压", "承压")),
    "initiative": ("S", ("主动", "进取", "上进", "自驱", "事业心")),
    "execution": ("S", ("执行",)),
    "learning": ("C", ("学习",)),
    "problem_solving": ("C", ("解决问题", "问题解决", "问题分析", "分析问题")),
    "logic": ("C", ("逻辑",)),
    "innovation": ("C", ("创新", "创意")),
    "office_software": ("T", ("excel", "office", "办公软件", "word", "ppt", "powerpoint")),
    "programming": ("T", ("python", "java", "c++", "sql", "linux")),
    "design_software": ("T", ("photoshop", "cad")),
    "english": ("L", ("英语",)),
}


def category(skill: str) -> str:
    if skill in OVERRIDES:
        return OVERRIDES[skill]
    s = skill.lower()
    for cat, words in RULES:
        if any(w in s for w in words):
            return cat
    return "domain"


def concepts_of(skills: set) -> set:
    return {c for c, (_, stems) in CONCEPTS.items() if any(any(t in k.lower() for t in stems) for k in skills)}


def build() -> dict:
    frozen = json.load(io.open(SKILLS, encoding="utf-8"))
    cats = {k: category(k) for k in frozen["skills"]}
    groups = {k: "S" if c in S_GROUP else "T" if c in T_GROUP else "other" for k, c in cats.items()}
    return {
        "source": "data/t33/skills_top200.json", "source_sha256": frozen["sha256"],
        "taxonomy": "Deming & Kahn (2018) ten categories + language/domain/other; rules in scripts/t40_skill_categories.py",
        "groups": {"S": list(S_GROUP), "T": list(T_GROUP)},
        "categories": cats, "group_of_skill": groups,
        "concepts": {c: {"group": g, "stems": list(st)} for c, (g, st) in CONCEPTS.items()},
    }


def self_test() -> int:
    assert category("沟通协调能力") == "social" and category("团队管理能力") == "people_management"
    assert category("python") == "software" and category("office办公软件") == "computer"
    assert category("数据分析能力") == "cognitive" and category("责任心") == "character"
    assert category("销售数据分析") == "cognitive" and category("适应出差") == "other"
    assert category("新媒体运营") == "domain"
    assert concepts_of({"沟通协调", "c++"}) == {"communication", "coordination", "programming"}
    assert concepts_of({"团队协作能力"}) == {"teamwork"}
    print("自检通过")
    return 0


def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--self-test", action="store_true")
    if ap.parse_args().self_test:
        return self_test()
    o = build()
    text = json.dumps(o, ensure_ascii=False, indent=1)
    io.open(OUT, "w", encoding="utf-8", newline="\n").write(text)     # 不转成 CRLF：文件的哈希与下面打印的一致
    counts = {}
    for c in o["categories"].values():
        counts[c] = counts.get(c, 0) + 1
    print(json.dumps(counts, ensure_ascii=False))
    for cat in sorted(counts):
        print(f"{cat}: " + "、".join(k for k, c in o["categories"].items() if c == cat))
    print(f"已写出 {os.path.relpath(OUT, paths.PAPER)}，sha256 {hashlib.sha256(text.encode('utf-8')).hexdigest()}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
