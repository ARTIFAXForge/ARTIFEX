# -*- coding: utf-8 -*-
"""简历信度评估与面试问题生成模块

基于信息缺口分析（Information Gap Analysis）和声明-反证探针生成方法：
- 从简历中提取成就声明（claim extraction）
- 对每条声明进行信息缺口分析
- 生成探针面试问题 + 简要标准答案
- 输出综合信度分数

灵感来源：
- Information Quality Assessment framework（信息质量评估）
- STAR 面试方法论（Situation, Task, Action, Result）
- 声明反证探针生成（Claim-Probe Question Generation）
- ESCO 技能分类体系
"""
from __future__ import annotations

import re
from dataclasses import dataclass, field
from typing import Any


# ════════════════════════════════════════════════════════════════════
# 数据结构
# ════════════════════════════════════════════════════════════════════


@dataclass
class Claim:
    """从简历中提取的一条成就声明"""
    text: str               # 原始文本
    claim_type: str         # 类型: metric / responsibility / skill / tool / methodology
    has_metric: bool        # 是否包含量化指标
    has_method: bool        # 是否描述了实现方法
    has_baseline: bool      # 是否包含比较基线
    specificity: float      # 具体性评分 (0~1)
    gaps: list[str] = field(default_factory=list)  # 信息缺口列表


@dataclass
class InterviewQuestion:
    """面试探针问题"""
    question: str           # 应在面试中追问的问题
    target: str             # 针对的声明/技能
    reason: str             # 为什么问这个问题（信息缺口）
    brief_answer: str       # 简要标准答案/期望回答方向
    priority: str           # 优先级: high / medium / low


@dataclass  
class CredibilityReport:
    """简历信度评估报告"""
    resume_name: str
    overall_score: float        # 综合信度分数 (0~1)
    claims: list[Claim]         # 提取的声明列表
    questions: list[InterviewQuestion]  # 面试建议问题
    red_flags: list[str]        # 红色警告（极端夸大信号）
    dimension_scores: dict[str, float]  # 各维度得分


# ════════════════════════════════════════════════════════════════════
# 声明提取（Claim Extraction）
# ════════════════════════════════════════════════════════════════════

# 量化声明模式：数字+单位/百分比
METRIC_PATTERNS = [
    r'(?:提升|提高|增长|增加|降低|减少|优化|缩短|节省|达成|完成|实现)[^\d]*?(\d+(?:\.\d+)?\s*[%％倍]?\s*(?:以上|左右|约|超过)?)',
    r'(\d+(?:\.\d+)?\s*[%％倍])\s*(?:的)?(?:提升|提高|增长|增加|降低|减少|优化)',
    r'(?:支撑|处理|服务|覆盖)[^\d]*?(\d+\s*[万亿千百]?\s*(?:级|用户|请求|数据|QPS))',
    r'(?:日均|每月|年度|全年|季度|首月)[^\d]*?(\d+(?:\.\d+)?\s*[万亿千百]?\s*(?:以上|左右)?)',
]

# 方法论关键词（声明中描述了"怎么做"）
METHOD_KEYWORDS = [
    "通过", "基于", "使用", "采用", "利用", "结合", "运用",
    "借助", "引入", "搭建", "构建", "设计", "开发", "改造",
    "拆分", "优化索引", "建立索引", "引入缓存", "异步解耦",
    "容器化", "参数调优", "特征工程", "A/B测试", "回归分析",
]

# 比较基线关键词
BASELINE_KEYWORDS = [
    "从.*降至", "从.*提升", "相比", "同比", "环比",
    "较.*提升", "较.*降低", "原先", "之前", "改造前", "优化前",
    "Q1", "Q2", "Q3", "Q4", "去年同期", "上季度",
]

# 夸张信号词（通常出现在夸大简历中）
EXAGGERATION_MARKERS = [
    r"提升\s*\d+\s*倍",           # 提升 N 倍
    r"100%|100\s*％",             # 100% 完成率等
    r"从零搭建|从0到1|从零构建",    # 常见夸大句式
    r"全部业务线|全部系统|所有模块", # 过度泛化
    r"业界公认|行业领先|国际一流",   # 无依据的自我评价
    r"毫无压力|轻松|游刃有余",       # 态度表述（用词夸张）
    r"自研|自主研发.*替代",         # 自研替代成熟方案
    r"效率提升\s*\d{3,}",          # 效率提升 100%+
    r"突破了.*瓶颈|解决了.*难题",    # 模糊的成功宣言
]

# 模糊动词（低具体性信号）
VAGUE_VERBS = ["参与", "协助", "了解", "熟悉", "接触", "了解过", "配合"]


def _extract_metric(text: str) -> float:
    """检查文本是否包含量化指标，返回具体性分数"""
    score = 0.0
    for pat in METRIC_PATTERNS:
        if re.search(pat, text):
            score += 0.25
    return min(score, 1.0)


def _has_method(text: str) -> bool:
    """检查文本是否描述了实现方法"""
    return any(kw in text for kw in METHOD_KEYWORDS)


def _has_baseline(text: str) -> bool:
    """检查文本是否包含比较基线"""
    for kw in BASELINE_KEYWORDS:
        if re.search(kw, text):
            return True
    return False


def _extract_sentences(text: str) -> list[str]:
    """将文本拆分为句子（中英文混合）"""
    sentences = re.split(r'[。；\n;]+', text)
    return [s.strip() for s in sentences if len(s.strip()) > 8]


def _classify_claim(sentence: str) -> str:
    """分类声明类型"""
    if _extract_metric(sentence) > 0:
        return "metric"
    if any(kw in sentence for kw in METHOD_KEYWORDS):
        return "methodology"
    if re.search(r'(?:精通|熟练|掌握|熟悉|了解|会用)', sentence):
        return "skill"
    if re.search(r'(?:使用|基于|利用|通过.*实现)', sentence):
        return "tool"
    return "responsibility"


def extract_claims(resume_text: str) -> list[Claim]:
    """从简历文本中提取成就声明"""
    claims = []
    sentences = _extract_sentences(resume_text)
    
    for sent in sentences:
        # 跳过纯个人信息/教育背景行
        if re.match(r'^(?:求职意向|出生日期|毕业学校|教育背景|主修课程|证书|语言能力)', sent):
            continue
        
        claim_type = _classify_claim(sent)
        has_metric = _extract_metric(sent) > 0
        has_method = _has_method(sent)
        has_baseline = _has_baseline(sent)
        
        # 计算具体性评分
        specificity = 0.0
        if has_metric:
            specificity += 0.4
        if has_method:
            specificity += 0.35
        if has_baseline:
            specificity += 0.15
        # 模糊动词惩罚
        if any(vw in sent for vw in VAGUE_VERBS):
            specificity *= 0.7
        # 加分：细节关键词
        if re.search(r'(?:kafka|redis|spring boot|pandas|numpy|xgboost|rfm|etl)', sent, re.IGNORECASE):
            specificity = min(specificity + 0.1, 1.0)
        
        # 信息缺口分析
        gaps = []
        if has_metric and not has_method:
            gaps.append("有量化结果但未描述实现方法")
        if has_method and not has_metric:
            gaps.append("有方法描述但缺少量化成果")
        if has_metric and not has_baseline:
            gaps.append("有数字但缺少比较基线/参照系")
        if re.search(r'(?:精通|熟练掌握)', sent):
            # 声称精通但无细节
            detail_keywords = ["参数", "调优", "原理", "源码", "底层", "优化", "配置"]
            if not any(dk in sent for dk in detail_keywords):
                gaps.append("声称精通但缺少技术深度细节")
        
        claims.append(Claim(
            text=sent,
            claim_type=claim_type,
            has_metric=has_metric,
            has_method=has_method,
            has_baseline=has_baseline,
            specificity=specificity,
            gaps=gaps,
        ))
    
    return claims


# ════════════════════════════════════════════════════════════════════
# 面试问题生成（Interview Question Generation）
# ════════════════════════════════════════════════════════════════════

# 技能-问题模板库（深度分级，L1=基础 L2=实践 L3=原理）
SKILL_QUESTION_TEMPLATES: dict[str, list[dict]] = {
    "RAG": [
        {"level": 2, "q": "你使用的 RAG 具体架构是什么？是基于 LangChain 还是 LlamaIndex？chunk 策略是什么？", "a": "期望回答：能说出使用的框架，chunk_size 设置（如 512），检索 top_k，embedding 模型选型理由等"},
        {"level": 3, "q": "RAG 检索召回率如何评估？有没有做过 Graph RAG 或 HyDE 等进阶方案的对比？", "a": "了解召回率指标，知道 Graph RAG 适用于关系型数据，HyDE 解决 query-document gap"},
    ],
    "微服务": [
        {"level": 2, "q": "微服务拆分时你是怎么确定服务边界的？遇到分布式事务怎么处理？", "a": "期望回答：DDD 限界上下文划分，Saga/TCC 分布式事务方案，最终一致性设计"},
        {"level": 3, "q": "微服务之间的通信你用的是同步 HTTP 还是异步消息？为什么？有没有做熔断和限流？", "a": "合理的技术选型理由，Sentinel/Hystrix 熔断，令牌桶/漏桶限流"},
    ],
    "Kafka": [
        {"level": 2, "q": "Kafka 的 topic 分区策略怎么设计的？遇到过消息积压的情况吗？怎么解决的？", "a": "按 key hash 分区或自定义分区器，消费者扩容、增加分区、临时紧急消费者等方案"},
        {"level": 3, "q": "Kafka 的 exactly-once 语义是怎么保证的？幂等性和事务是怎么配置的？", "a": "enable.idempotence，事务 API，了解幂等 producer 的 sequence number 机制"},
    ],
    "Redis": [
        {"level": 2, "q": "Redis 在你的项目中具体用来做什么？缓存策略是什么？缓存穿透/击穿/雪崩怎么处理的？", "a": "缓存/分布式锁/排行榜等场景，布隆过滤器防穿透，互斥锁防击穿，随机过期防雪崩"},
        {"level": 3, "q": "Redis 集群模式你用过哪种？sentinel 和 cluster 的区别是什么？数据分片怎么做的？", "a": "了解主从、哨兵、集群模式区别，hash slot 分片机制"},
    ],
    "Python": [
        {"level": 2, "q": "Python 项目中你最常用的库有哪些？有没有做过性能优化？比如 GIL 相关的优化？", "a": "pandas/numpy/fastapi 等，多进程替代多线程，C 扩展或 Cython 优化"},
        {"level": 3, "q": "Python 的异步编程你用过吗？asyncio 和 threading 分别适用什么场景？", "a": "asyncio 适合 IO 密集型，threading 受 GIL 限制适合 IO；CPU 密集型用 multiprocessing"},
    ],
    "SQL": [
        {"level": 2, "q": "复杂的 SQL 查询你怎么优化？有没有做过慢查询分析和索引优化？", "a": "EXPLAIN 分析执行计划，合理建索引，避免 SELECT *，分页优化，join 顺序调整"},
        {"level": 3, "q": "SQL 中的窗口函数你用过吗？什么场景下会用到？和 GROUP BY 有什么区别？", "a": "ROW_NUMBER/RANK/SUM OVER，用于排名、累计和等场景，不合并行保留明细"},
    ],
    "机器学习": [
        {"level": 2, "q": "你用过的机器学习模型中，XGBoost 和 LightGBM 的区别是什么？怎么选型？", "a": "XGBoost level-wise 生长，LightGBM leaf-wise 生长更快内存更省；大数据量优先 LightGBM"},
        {"level": 3, "q": "特征工程你都做过哪些？怎么评估模型效果？过拟合怎么处理？", "a": "特征交叉/编码/归一化/选择，交叉验证+测试集，正则化/早停/降维等防过拟合手段"},
    ],
    "Docker": [
        {"level": 2, "q": "Docker 镜像怎么优化体积？多阶段构建你用过吗？", "a": "多阶段构建，alpine 基础镜像，.dockerignore 排除无关文件，分层优化"},
    ],
    "Spring Boot": [
        {"level": 2, "q": "Spring Boot 的自动配置原理是什么？自定义 starter 你写过吗？", "a": "@EnableAutoConfiguration → spring.factories → @Conditional 条件装配"},
    ],
    "ETL": [
        {"level": 2, "q": "你的 ETL 流程是怎么设计的？数据质量怎么保障？遇到过数据倾斜吗？", "a": "增量/全量策略，数据校验规则，数据倾斜可以用加盐/skew join 解决"},
    ],
    "数据仓库": [
        {"level": 2, "q": "数据仓库建模你用的是什么方法？星型模型和雪花模型的区别？", "a": "星型模型维度表非规范化查询快，雪花模型规范化节省存储但 join 多"},
    ],
    "A/B测试": [
        {"level": 2, "q": "A/B 测试的样本量怎么确定？实验结果用的是什么检验方法？", "a": "功效分析确定样本量，t 检验/卡方检验，最小检测效应 MDE，显著性水平 α=0.05"},
    ],
    "消息队列": [
        {"level": 2, "q": "消息队列在你的项目中具体解决什么问题？如何保证消息不丢失？", "a": "异步解耦/削峰填谷，生产端 confirm、broker 持久化、消费端手动 ack"},
    ],
}


def _detect_skills_in_text(text: str) -> list[str]:
    """从文本中检测提到的技能/技术"""
    detected = []
    for skill in SKILL_QUESTION_TEMPLATES:
        if skill.lower() in text.lower():
            detected.append(skill)
    return detected


def _check_exaggeration(resume_text: str) -> list[str]:
    """检查夸张信号"""
    red_flags = []
    for pattern in EXAGGERATION_MARKERS:
        matches = re.findall(pattern, resume_text)
        if matches:
            red_flags.append(f"检测到夸张表述: 「{matches[0] if isinstance(matches[0], str) else pattern}」")
    return red_flags


def _check_keyword_stuffing(resume_text: str, skill_claims: list[str]) -> list[str]:
    """检查关键词堆砌"""
    red_flags = []
    # 统计技能关键词密度
    total_skills = len(skill_claims)
    # 检查实际工作经历中用到几个
    work_section = re.split(r'(?:教育背景|主修课程|证书|语言能力|自我评价)', resume_text)[0] if '工作经历' in resume_text else resume_text
    used_skills = [s for s in skill_claims if s.lower() in work_section.lower()]
    if total_skills > 10 and len(used_skills) < total_skills * 0.4:
        red_flags.append(f"关键词堆砌：列出了 {total_skills} 项技能，但工作经历中仅涉及 {len(used_skills)} 项")
    return red_flags


def _check_content_depth(text: str) -> float:
    """评估内容深度信号（领域无关）"""
    depth_score = 0.0
    # Level 1: 有工作/项目经历
    if "工作经历" in text or "项目经历" in text or "实习经历" in text:
        depth_score += 0.15
    # Level 2: 有行动描述（做了什么 + 怎么做的）
    if re.search(r'(?:基于|使用|通过|协助|负责|主导|参与).*(?:实现|构建|搭建|开发|优化|编制|完成|处理|整理|审核|分析|设计|撰写)', text):
        depth_score += 0.15
    # Level 3: 有具体工具/软件/方法论提及
    if re.search(r'(?:用友|金蝶|excel|word|powerpoint|u8|k3|sap|crm|erp|oa|记账|凭证|报表|申报|审计|结账)', text, re.IGNORECASE):
        depth_score += 0.1
    if re.search(r'(?:python|java|sql|redis|docker|kafka|spring|tableau|power\s*bi|hadoop|spark)', text, re.IGNORECASE):
        depth_score += 0.1
    # Level 4: 有量化成果（领域无关的数字检测）
    metric_count = len(re.findall(r'(\d+(?:\.\d+)?\s*[%％倍秒毫秒万千百]?\s*(?:以上|左右|约|超过|级)?)', text))
    if metric_count >= 5:
        depth_score += 0.2
    elif metric_count >= 3:
        depth_score += 0.15
    elif metric_count >= 1:
        depth_score += 0.1
    # Level 5: 有结果/成果描述
    if re.search(r'(?:降低|提升|提高|增长|增加|完成|达成|实现|节省|缩短).*?(?:\d|%|％)', text):
        depth_score += 0.15
    # Level 6: 有具体时间/周期/数量描述
    if re.search(r'(?:20\d{2}\.|年|月|季度|年度|每日|每月)', text):
        depth_score += 0.1
    # Level 7: 有证书/资质
    if re.search(r'(?:初级|中级|高级|会计|职称|英语[四六]级|计算机[二三四]级|cpa|cfa|pmp)', text):
        depth_score += 0.05
    return min(depth_score, 1.0)


def generate_questions(resume_text: str, resume_name: str = "", matched_jd_title: str = "") -> CredibilityReport:
    """生成简历信度报告与面试问题
    
    Args:
        resume_text: 简历文本
        resume_name: 简历名称（用于报告标识）
        matched_jd_title: 匹配的岗位名称（可影响问题侧重）
    
    Returns:
        CredibilityReport: 包含信度分数、声明列表、面试问题、警告信号
    """
    # 1. 声明提取
    claims = extract_claims(resume_text)
    
    # 2. 技能检测
    detected_skills = _detect_skills_in_text(resume_text)
    
    # 3. 夸张信号检测
    red_flags = _check_exaggeration(resume_text)
    red_flags += _check_keyword_stuffing(resume_text, detected_skills)
    
    # 4. 内容深度评估
    content_depth = _check_content_depth(resume_text)
    
    # 5. 声明具体性综合评分
    if claims:
        specificity_avg = sum(c.specificity for c in claims) / len(claims)
    else:
        specificity_avg = 0.5
    
    # 6. 关键词覆盖率评分（技能列表 vs 实际使用）
    if detected_skills:
        # 检测技能关键词与实际使用的匹配度
        work_experience_text = resume_text.split("专业技能")[0] if "专业技能" in resume_text else resume_text
        used_count = sum(1 for s in detected_skills if s.lower() in work_experience_text.lower())
        keyword_usage = used_count / len(detected_skills) if detected_skills else 0.5
    else:
        keyword_usage = 1.0  # 没有技术关键词不扣分（非技术岗位正常）
    
    # 7. 综合信度评分（加权）
    # 声明具体性 30% + 内容深度 25% + 关键词覆盖 15% + 红牌惩罚 30%
    red_flag_penalty = 1.0 - min(len(red_flags) * 0.12, 0.7)
    overall_score = (
        0.30 * specificity_avg +
        0.25 * content_depth +
        0.15 * keyword_usage +
        0.30 * red_flag_penalty
    )
    overall_score = max(min(overall_score, 1.0), 0.0)
    
    # 8. 生成面试问题
    questions = []
    
    # 8a. 针对信息缺口生成探针问题
    for claim in claims:
        if not claim.gaps:
            continue
        priority = "high" if claim.has_metric and not claim.has_method else "medium"
        for gap in claim.gaps:
            if "量化结果但未描述实现方法" in gap:
                q = InterviewQuestion(
                    question=f"简历中提到「{claim.text[:50]}...」，具体用了什么方法/技术方案实现的？",
                    target=claim.text[:80],
                    reason="有量化成果但缺少方法论描述，需验证候选人是否真正理解实现过程",
                    brief_answer="期望听到具体的技术方案、实施步骤和选型理由，而不是笼统的'优化了'",
                    priority="high",
                )
                questions.append(q)
            elif "方法描述但缺少量化成果" in gap:
                q = InterviewQuestion(
                    question=f"「{claim.text[:50]}...」具体带来了什么可衡量的效果/收益？",
                    target=claim.text[:80],
                    reason="有方法但无结果衡量，需确认实际产出",
                    brief_answer="期望回答中包含量化指标，如'响应时间从 X 降至 Y'、'错误率降低 Z%'",
                    priority="medium",
                )
                questions.append(q)
            elif "缺少比较基线" in gap:
                q = InterviewQuestion(
                    question=f"「{claim.text[:50]}...」这个数字的参照系/基线是什么？改进前的情况是怎样的？",
                    target=claim.text[:80],
                    reason="缺少比较基线意味着数字可能被夸大或凭空给出",
                    brief_answer="期望回答有明确的 Before/After 对比和时间范围",
                    priority="high",
                )
                questions.append(q)
            elif "缺少技术深度细节" in gap:
                q = InterviewQuestion(
                    question=f"你说精通{claim.text[:30]}，能说一个你用它解决的最复杂的实际问题吗？具体怎么做的？",
                    target=claim.text[:80],
                    reason="声称精通但缺少细节证据，需验证深度",
                    brief_answer="期望回答包含具体场景、遇到的技术难点、使用的进阶特性/配置",
                    priority="high",
                )
                questions.append(q)
    
    # 8b. 针对技能生成分层问题
    seen_skills = set()
    for skill in detected_skills:
        if skill in SKILL_QUESTION_TEMPLATES:
            for template in SKILL_QUESTION_TEMPLATES[skill]:
                if template["level"] >= 2:  # 面试追问从 Level 2 开始
                    q = InterviewQuestion(
                        question=template["q"],
                        target=f"技能: {skill}",
                        reason=f"简历中提到 {skill}，需验证实际掌握深度（Level {template['level']}）",
                        brief_answer=template["a"],
                        priority="high" if template["level"] == 3 else "medium",
                    )
                    questions.append(q)
                    seen_skills.add(skill)
    
    # 只保留前 10 个问题（按优先级排序）
    questions.sort(key=lambda x: (0 if x.priority == "high" else 1 if x.priority == "medium" else 2))
    questions = questions[:10]
    
    # 8c. 对夸大型简历额外生成针对性问题
    if red_flags:
        q = InterviewQuestion(
            question="你在简历中提到自研中间件替代了 Kafka/RabbitMQ，能说说自研和成熟方案相比的核心差异吗？为什么要自研？",
            target="自研替代成熟方案",
            reason="自研替代业界成熟方案是一个高风险决策信号，需要验证其合理性",
            brief_answer="期望听到明确的业务需求驱动（如特殊协议/延迟要求）和对成熟方案的技术评估",
            priority="high",
        )
        if not any(q2.question.startswith("你在简历中提到自研") for q2 in questions):
            questions.insert(0, q)
    
    return CredibilityReport(
        resume_name=resume_name,
        overall_score=overall_score,
        claims=claims,
        questions=questions,
        red_flags=red_flags,
        dimension_scores={
            "claim_specificity": round(specificity_avg, 3),
            "content_depth": round(content_depth, 3),
            "keyword_usage": round(keyword_usage, 3),
            "red_flag_penalty": round(red_flag_penalty, 3),
        },
    )


def batch_evaluate(resume_texts: dict[str, str]) -> dict[str, CredibilityReport]:
    """批量评估多份简历的信度"""
    return {name: generate_questions(text, name) for name, text in resume_texts.items()}
