"""对新领域发现的岗位作"软技能清洗"（规则线）。

真实 JD 的 ``required`` 常被大量软性词汇污染：学习能力、团队合作、沟通能力、
责任心、抗压能力……这些词在每条 JD 都是 required，却既不属于可考核的技术技能，
又达不到任意领域画像门槛，结果：

1. 主题技能并集被软词放大，被画像覆盖的比例下降 -> 覆盖新颖度虚高，常规岗位误报；
2. Jaccard 相似度被软词稀释，不相干岗位（仅软词重叠）被强行并簇 -> 过度合并。

本模块为确定性、可离线复现的清洗层：在聚类 / 画像 / 共现统计之前剔除软词，
保证主评分管线干净。识别采用"精确黑名单 + 保守后缀规则"，并以技术特征词白名单
防止误杀真实技术技能（如"数据分析能力"含"数据"应保留）。

LLM 线（可插拔）可在黑名单之外识别新软词并回写增量黑名单，见 ``discovery/llm``。
"""

from __future__ import annotations

import re
from dataclasses import replace

from artifex.discovery.schema import JobListing, ListingSkill

# 精确黑名单：明确判定为非技能/软性/资质/协作类词汇。
# 命中即判定为软技能（优先于后缀规则），即使在技术上误含特征词（如"软件工程能力"）。
SOFT_SKILLS: frozenset[str] = frozenset(
    {
        # 态度 / 特质
        "责任心", "责任心强", "进取心", "抗压能力", "抗压性", "承压能力",
        "学习能力", "快速学习能力", "学习能力与创新能力", "自我驱动", "自我驱动能力",
        "自驱力", "主动性", "主动性强", "积极主动", "认真负责", "耐心", "耐心细致",
        "细心严谨", "注重细节", "敬业", "钻研精神", "好奇心",
        # 协作 / 沟通
        "团队合作", "团队合作能力", "团队协作", "团队协作能力", "团队沟通能力",
        "沟通能力", "沟通技巧", "沟通协调能力", "沟通协作能力", "团队意识", "跨团队协作",
        "协作能力", "协调能力", "表达能力", "文字表达能力", "语言表达能力", "演讲能力",
        "沟通", "协作", "配合度", "亲和力",
        # 泛化思维 / 软性能力
        "逻辑思维", "逻辑思维能力", "逻辑分析能力", "分析能力", "问题分析与解决能力",
        "问题解决能力", "解决问题能力", "多任务处理", "时间管理", "时间管理能力",
        "执行能力", "执行力", "落地能力", "复盘能力", "应变能力", "适应能力",
        "结构化思考", "结构化思维", "系统思考", "全局思维", "目标导向", "结果导向",
        "洞察力", "判断力", "决策能力", "规划能力", "计划能力", "推动能力", "闭环能力",
        "主人翁意识", "成本意识", "质量意识", "服务意识", "保密意识", "安全意识",
        "组织能力", "领导力", "影响力",
        # 资质 / 背景 / 产出软性词
        "技术文档写作", "文档写作能力", "学术发表能力", "软件工程能力", "业务逻辑理解",
        "业务理解能力", "计算机相关专业学历", "相关专业学历", "责任心强", "主动性",
        "抗压", "逻辑思维强", "责任心强",
    }
)

# 明确的技术特征词：包含它们的"XX能力"通常指真实技术能力，予以保留。
_TECH_TOKENS: tuple[str, ...] = (
    "数据", "架构", "工程", "开发", "建模", "编程", "编码", "算法", "接口",
    "api", "API", "部署", "运维", "监控", "调优", "优化", "测试", "调试",
    "设计", "数据库", "Linux", "SQL", "Docker", "系统", "前端", "后端", "安全",
    "机器人", "平台", "框架", "引擎", "求解", "性能", "并发", "检索", "推理",
    "训练", "模型", "仿真", "编译", "封装", "存储", "网络", "云", "服务器",
    "Kubernetes", "ROS", "Golang", "Java", "Python", "C++", "Go", "Node",
    "React", "Vue", "Kafka", "Redis", "MySQL", "Oracle",
)
_TECH_TOKEN_RE = re.compile("|".join(map(re.escape, _TECH_TOKENS)))

# 软性后缀：以这些结尾的词（含"能力"视为软）除非含技术特征词。
_SOFT_SUFFIX_RE = re.compile(
    r"(意识|精神|素质|素养|心态|态度|性格|品质|意愿|热忱|激情|"
    r"责任心|进取心|自驱力|执行力|领导力|影响力|洞察力|判断力|决策力|"
    r"沟通力|协作力|适应力|学习力)$"
)
_ABILITY_SUFFIX_RE = re.compile(r"能力$")


def is_soft_skill(name: str, /, *, extra: frozenset[str] = frozenset()) -> bool:
    """判断一个技能名是否为软性 / 非技术词汇（确定性、无 I/O）。

    ``extra`` 是运行时增量软词集合（由 LLM 线识别后回写），优先于规则判定。

    判定优先级：
    1. 精确黑名单或 ``extra`` 命中 -> 软技能；
    2. ``能力`` 后缀且不含技术特征词 -> 软技能（如"学习能力"）；
       含技术特征词则保留（如"数据分析能力"）；
    3. 其它明确软性后缀 -> 软技能；
    4. 否则视为技术技能。
    """
    if name in soft_skill_union(extra):
        return True
    if _ABILITY_SUFFIX_RE.search(name):
        return not bool(_TECH_TOKEN_RE.search(name))
    return bool(_SOFT_SUFFIX_RE.search(name))


def soft_skill_union(extra: frozenset[str]) -> frozenset[str]:
    """规则黑名单与增量软词的并集（无 I/O）。"""
    if not extra:
        return SOFT_SKILLS
    return SOFT_SKILLS | frozenset(name.strip() for name in extra if name.strip())


def filter_skills(
    skills: tuple[ListingSkill, ...],
    *,
    extra_soft_skills: frozenset[str] = frozenset(),
) -> tuple[ListingSkill, ...]:
    """剔除技能元组中的软性词汇（用于候选技能画像过滤）。"""
    return tuple(
        skill for skill in skills if not is_soft_skill(skill.name, extra=extra_soft_skills)
    )


def clean_listings(
    listings: tuple[JobListing, ...],
    *,
    extra_soft_skills: frozenset[str] = frozenset(),
) -> tuple[JobListing, ...]:
    """返回剔除软技能后的岗位概念（保留其余字段语义）。

    ``extra_soft_skills`` 是增量软词（LLM 线识别后回写），与规则黑名单合并清洗。
    仅保留未被判为软技能的 ``ListingSkill``；一个岗位若 required 全为软词，
    清洗后 required 为空，其覆盖新颖度自然回落为 0（不报出）。
    """
    cleaned: list[JobListing] = []
    for listing in listings:
        kept = filter_skills(listing.skills, extra_soft_skills=extra_soft_skills)
        if len(kept) != len(listing.skills):
            listing = replace(listing, skills=kept)
        cleaned.append(listing)
    return tuple(cleaned)


def count_soft_skills(listings: tuple[JobListing, ...]) -> int:
    """统计语料中被判为软技能的总条数（供评测报告展示污染规模）。"""
    return sum(1 for listing in listings for skill in listing.skills if is_soft_skill(skill.name))


__all__ = [
    "SOFT_SKILLS",
    "clean_listings",
    "count_soft_skills",
    "filter_skills",
    "is_soft_skill",
    "soft_skill_union",
]