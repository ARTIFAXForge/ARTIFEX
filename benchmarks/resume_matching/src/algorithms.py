"""简历-岗位匹配算法实现库（基准测试用）

共 12 种算法实现，每种对应一个真实的开源项目或学术论文来源，见 README 对照表。
所有实现均为可复现的轻量级实现，输入为简历文本与岗位文本，输出匹配分数（越高越匹配）。
"""
from __future__ import annotations

import difflib
import re
from abc import ABC, abstractmethod
from typing import Any

import jieba
import numpy as np
from rank_bm25 import BM25Okapi
from sklearn.decomposition import TruncatedSVD
from sklearn.feature_extraction.text import TfidfVectorizer
from sklearn.naive_bayes import MultinomialNB
from sklearn.pipeline import make_pipeline

# ---------------------------------------------------------------------------
# 通用工具
# ---------------------------------------------------------------------------

STOPWORDS = {
"的", "了", "和", "与", "及", "在", "是", "我", "你", "他", "她", "我们", "你们", "他们", "一个", "这个", "那个", "相关", "负责", "进行", "通过", "对于", "作为", "工作", "岗位", "任职", "要求", "职责", "岗位职责", "任职要求", "以上", "以下", "优先", "具有", "具备", "熟悉", "掌握", "了解", "有", "等", "以及", "或", "并", "而", "从", "到", "中", "上", "下", "能力", "经验", "项目", "完成", "参与", "使用", "基于", "能够", "配合", "协助", "公司", "数据",
}



def tokenize(text: str) -> list[str]:
    """jieba 分词 + 停用词过滤（保留英文/数字/技能词）"""
    text = text.lower()
    toks = []
    for w in jieba.cut(text):
        w = w.strip()
        if not w:
            continue
        if w in STOPWORDS:
            continue
        if re.fullmatch(r"[\s\d\-\./：:，。、；]+", w):
            continue
        toks.append(w)
    return toks


def char_ngrams(text: str, n_min: int = 2, n_max: int = 3) -> list[str]:
    """字符级 n-gram"""
    text = re.sub(r"\s+", "", text.lower())
    ngs = []
    for n in range(n_min, n_max + 1):
        ngs += [text[i : i + n] for i in range(max(0, len(text) - n + 1))]
    return ngs


# 技能词典与同义词（与 data_gen.py 保持一致，避免循环依赖，此处内联）
from pathlib import Path

_DATA_DIR = Path(__file__).resolve().parents[1] / "data"


def load_skill_data():
    import json as _json

    idx = _json.loads((_DATA_DIR / "index.json").read_text(encoding="utf-8"))
    jds = idx["jds"]
    return jds


def build_skill_dict(jds: list[dict[str, Any]]) -> dict[str, list[str]]:
    """从 JD 标注技能构建技能字典：skill -> [别名...]"""
    d: dict[str, list[str]] = {}
    for jd in jds:
        for s in jd.get("required_skills", []) + jd.get("preferred_skills", []):
            d.setdefault(s, [])
    return d


ALIASES: dict[str, list[str]] = {
    "财务会计": ["会计", "财务核算", "账务处理", "中级财务会计", "财务会计"],
    "财务报表": ["报表编制", "编制报表", "财务报表编制", "财务报表"],
    "财务分析": ["财务数据分析", "经营分析", "财务分析"],
    "会计凭证": ["凭证", "记账凭证", "编制凭证", "会计凭证"],
    "财务软件": ["用友", "金蝶", "财务系统", "财务软件"],
    "Excel": ["excel", "电子表格", "数据处理", "数据透视表"],
    "审计": ["审计学", "审计工作", "配合审计", "年度审计"],
    "税法": ["税务", "纳税申报", "增值税", "税务申报", "汇算清缴", "一般纳税人"],
    "预算管理": ["预算编制", "年度预算", "预算执行", "预算监控"],
    "成本管理": ["成本会计", "成本核算", "成本控制", "管理会计"],
    "对账": ["账目核对", "往来对账", "对账"],
    "报销": ["报销审核", "费用报销", "报销单据", "报销流程"],
    "Python": ["python", "py", "pandas", "numpy"],
    "SQL": ["sql", "sql查询", "sql优化", "数据库查询"],
    "数据清洗": ["清洗数据", "数据预处理", "数据清洗"],
    "数据分析": ["业务分析", "分析报告", "数据分析", "数据效果"],
    "数据可视化": ["可视化", "tableau", "power bi", "报表"],
    "机器学习": ["xgboost", "rfm模型", "预测模型", "机器学习", "数据挖掘"],
    "统计建模": ["回归分析", "统计分析", "数理统计", "多元统计"],
    "Java": ["java", "spring boot", "mybatis", "spring"],
    "后端开发": ["后端", "服务端", "后端开发"],
    "数据库": ["mysql", "postgresql", "数据库设计", "数据库"],
    "REST API": ["api", "restful", "接口", "rest api"],
    "Git": ["git", "版本管理"],
    "Linux": ["linux", "shell"],
    "Docker": ["docker", "容器化", "容器"],
    "Redis": ["redis", "缓存"],
    "消息队列": ["kafka", "rabbitmq", "消息队列", "异步"],
    "微服务": ["微服务架构", "服务拆分", "微服务"],
    "分布式": ["分布式任务", "高可用", "分布式"],
    "Spring": ["spring boot", "spring"],
    "市场调研": ["市场调研", "调研", "竞品分析", "市场调研方法"],
    "营销策划": ["营销策划", "推广方案", "策划", "营销"],
    "品牌推广": ["品牌策划", "品牌运营", "品牌焕新", "品牌"],
    "文案撰写": ["文案", "种草文案", "广告文案", "撰写文案"],
    "活动策划": ["活动执行", "促销活动", "线下活动", "活动"],
    "新媒体运营": ["公众号", "小红书", "抖音", "新媒体"],
    "SEO": ["seo优化", "seo"],
    "用户增长": ["增长运营", "拉新", "用户增长"],
    "内容运营": ["内容营销", "内容运营"],
    "ETL": ["etl", "数据仓库"],
    "Tableau": ["tableau", "power bi"],
    "A/B测试": ["a/b测试", "ab测试", "a/b实验"],
    "Power BI": ["power bi", "可视化"],
    "经营分析": ["经营分析报告", "经营分析", "多维分析", "专项分析报告"],
    "招聘": ["招聘流程", "简历筛选", "招聘"],
    "员工关系": ["员工关系", "员工入离职", "劳动合同管理", "员工关系问题"],
    "劳动法": ["劳动法", "劳动风险"],
    "绩效管理": ["绩效考核", "绩效管理", "kpi", "okr"],
    "面试": ["面试安排", "面试"],
    "薪酬管理": ["薪酬核算", "薪酬"],
    "培训": ["培训活动", "新员工培训", "培训"],
    "OKR": ["okr", "kpi"],
    "人事管理": ["人力资源管理", "招聘管理系统", "人事"],
}

RELATED: dict[str, list[str]] = {
    "财务会计": ["成本管理", "财务报表", "财务分析", "审计"],
    "财务分析": ["数据分析", "统计建模"],
    "数据分析": ["财务分析", "统计建模", "机器学习", "ETL"],
    "Python": ["SQL", "数据分析", "机器学习"],
    "SQL": ["Python", "数据库"],
    "后端开发": ["数据库", "分布式", "微服务", "Java"],
    "数据库": ["Redis", "SQL"],
    "营销策划": ["活动策划", "品牌推广", "内容运营"],
    "文案撰写": ["新媒体运营", "内容运营"],
    "市场调研": ["竞品分析", "数据分析"],
}


def extract_skills(text: str, skill_dict: dict[str, list[str]]) -> set[str]:
    """基于技能词典（含别名）从文本中抽取命中的技能"""
    low = text.lower()
    found: set[str] = set()
    for skill in skill_dict:
        if skill.lower() in low:
            found.add(skill)
            continue
        for alias in ALIASES.get(skill, []):
            if alias.lower() in low:
                found.add(skill)
                break
    return found


def skill_related_score(resume_skills: set[str], skill: str) -> float:
    """技能映射得分：精确命中 1.0，相关命中 0.4（对应 ARTIFEX EXACT/RELATED 映射）"""
    if skill in resume_skills:
        return 1.0
    for rel in RELATED.get(skill, []):
        if rel in resume_skills:
            return 0.4
    return 0.0


def minmax_norm(values: list[float]) -> list[float]:
    arr = np.asarray(values, dtype=float)
    if arr.size == 0 or arr.max() == arr.min():
        return [0.5] * len(arr)
    return ((arr - arr.min()) / (arr.max() - arr.min())).tolist()


# ---------------------------------------------------------------------------
# 算法抽象基类
# ---------------------------------------------------------------------------


class BaseMatcher(ABC):
    name: str = ""
    short: str = ""
    source: str = ""
    source_url: str = ""
    description: str = ""

    def __init__(self, skill_dict: dict[str, list[str]], jds: list[dict[str, Any]]):
        self.skill_dict = skill_dict
        self.jds = jds

    @abstractmethod
    def fit(self, resume_texts: list[str]) -> None:
        ...

    @abstractmethod
    def score(self, resume_idx: int, jd_idx: int) -> float:
        ...

    def scores_matrix(self, resume_texts: list[str], jd_texts: list[str]) -> np.ndarray:
        """返回 简历数 x JD数 的分数矩阵"""
        self.fit(resume_texts)
        n_r, n_j = len(resume_texts), len(jd_texts)
        mat = np.zeros((n_r, n_j))
        for i in range(n_r):
            for j in range(n_j):
                mat[i, j] = self.score(i, j)
        return mat


# ---------------------------------------------------------------------------
# A1. Jaccard 词集重合（精确匹配基线）
# ---------------------------------------------------------------------------
class JaccardMatcher(BaseMatcher):
    name = "A1 Jaccard 词集重合度"
    short = "A1"
    source = "通用文本相似度基线（无外部依赖）"
    source_url = ""
    description = "简历与岗位分词后词集合的 Jaccard 系数（交集/并集），衡量精确关键词重合程度。"

    def fit(self, resume_texts: list[str]) -> None:
        self._sets = [set(tokenize(t)) for t in resume_texts]

    def score(self, resume_idx: int, jd_idx: int) -> float:
        jd_set = set(tokenize(self.jds[jd_idx]["description"]))
        rs = self._sets[resume_idx]
        if not rs or not jd_set:
            return 0.0
        return len(rs & jd_set) / len(rs | jd_set)


# ---------------------------------------------------------------------------
# A2. TF-IDF 词级 + 余弦相似度
# ---------------------------------------------------------------------------
class TfidfCosineMatcher(BaseMatcher):
    name = "A2 TF-IDF 词袋 + 余弦"
    short = "A2"
    source = "TF-IDF + 余弦相似度（经典 IR 基线，同 srbhr/Resume-Matcher 的 TF-IDF 分支思路）"
    source_url = "https://github.com/srbhr/Resume-Matcher"
    description = "jieba 分词后用 TF-IDF 向量化简历与岗位，计算余弦相似度。"

    def fit(self, resume_texts: list[str]) -> None:
        corpus = resume_texts + [jd["description"] for jd in self.jds]
        self._vec = TfidfVectorizer(tokenizer=tokenize, token_pattern=None)
        self._mat = self._vec.fit_transform(corpus)
        self._n_resume = len(resume_texts)

    def score(self, resume_idx: int, jd_idx: int) -> float:
        a = self._mat[resume_idx]
        b = self._mat[self._n_resume + jd_idx]
        dot = (a @ b.T).toarray()[0, 0]
        na = np.sqrt((a @ a.T).toarray()[0, 0])
        nb = np.sqrt((b @ b.T).toarray()[0, 0])
        return float(dot / (na * nb)) if na and nb else 0.0


# ---------------------------------------------------------------------------
# A3. BM25 检索打分
# ---------------------------------------------------------------------------
class BM25Matcher(BaseMatcher):
    name = "A3 BM25 检索打分"
    short = "A3"
    source = "BM25（Okapi BM25，经典信息检索排序模型）"
    source_url = "https://github.com/dorianbrown/rank_bm25"
    description = "以简历作为文档语料，岗位描述作为查询，使用 BM25 计算检索相关性分数。"

    def fit(self, resume_texts: list[str]) -> None:
        self._corpus = [tokenize(t) for t in resume_texts]
        self._bm25 = BM25Okapi(self._corpus)

    def score(self, resume_idx: int, jd_idx: int) -> float:
        scores = self._bm25.get_scores(tokenize(self.jds[jd_idx]["description"]))
        return float(scores[resume_idx])


# ---------------------------------------------------------------------------
# A4. 字符级 n-gram TF-IDF + 余弦
# ---------------------------------------------------------------------------
class CharNgramMatcher(BaseMatcher):
    name = "A4 字符 n-gram TF-IDF + 余弦"
    short = "A4"
    source = "字符 n-gram + TF-IDF（处理拼写/词形变体，经典跨语言 IR 技术）"
    source_url = "https://github.com/NTMC-Community/MatchZoo"
    description = "基于字符 2-3 gram 的 TF-IDF 余弦相似度，可捕捉词内模式与近似形态。"

    def fit(self, resume_texts: list[str]) -> None:
        corpus = resume_texts + [jd["description"] for jd in self.jds]
        self._vec = TfidfVectorizer(analyzer=char_ngrams)
        self._mat = self._vec.fit_transform(corpus)
        self._n_resume = len(resume_texts)

    def score(self, resume_idx: int, jd_idx: int) -> float:
        a = self._mat[resume_idx]
        b = self._mat[self._n_resume + jd_idx]
        dot = (a @ b.T).toarray()[0, 0]
        na = np.sqrt((a @ a.T).toarray()[0, 0])
        nb = np.sqrt((b @ b.T).toarray()[0, 0])
        return float(dot / (na * nb)) if na and nb else 0.0


# ---------------------------------------------------------------------------
# A5. 技能加权匹配（复刻 ARTIFEX 现有实现：必备/偏好/项目/领域 45/25/15/15）
# ---------------------------------------------------------------------------
class SkillWeightedMatcher(BaseMatcher):
    name = "A5 技能加权匹配（ARTIFEX 复刻）"
    short = "A5"
    source = "ARTIFEX 项目现有人岗匹配实现（PR #93），维度权重 45/25/15/15，映射分 EXACT=1.0/RELATED=0.4"
    source_url = "https://github.com/ARTIFAXForge/ARTIFEX/blob/feature/job-resume-matching/backend/src/artifex/matching/service.py"
    description = "从岗位中抽取必备/偏好技能，与简历技能做精确/相关映射，按 0.45/0.25/0.15/0.15 加权汇总。"

    def fit(self, resume_texts: list[str]) -> None:
        self._rskills = [extract_skills(t, self.skill_dict) for t in resume_texts]

    def score(self, resume_idx: int, jd_idx: int) -> float:
        jd = self.jds[jd_idx]
        rskills = self._rskills[resume_idx]
        req = [skill_related_score(rskills, s) for s in jd.get("required_skills", [])]
        pref = [skill_related_score(rskills, s) for s in jd.get("preferred_skills", [])]
        req_score = sum(req) / len(req) if req else 0.0
        pref_score = sum(pref) / len(pref) if pref else 0.0
        # 项目经验维度：岗位项目关键词在简历文本中的覆盖率
        rtext = "".join(resume_texts_cache[resume_idx].lower())
        proj = [1.0 if k.lower() in rtext else 0.0 for k in jd.get("project_keywords", [])]
        proj_score = sum(proj) / len(proj) if proj else 0.0
        # 领域经验维度：岗位领域关键词在简历文本中的覆盖率
        dom = [1.0 if k.lower() in rtext else 0.0 for k in jd.get("domain_keywords", [])]
        dom_score = sum(dom) / len(dom) if dom else 0.0
        return (
            0.45 * req_score + 0.25 * pref_score + 0.15 * proj_score + 0.15 * dom_score
        )


# ---------------------------------------------------------------------------
# A6. 技能覆盖度评分
# ---------------------------------------------------------------------------
class SkillCoverageMatcher(BaseMatcher):
    name = "A6 技能覆盖度"
    short = "A6"
    source = "技能覆盖度（HR ATS 常见做法：岗位技能在简历中的命中比例）"
    source_url = "https://github.com/OmkarPathak/pyresparser"
    description = "计算岗位必备/偏好技能在简历中的命中比例，必备技能权重为偏好的 2 倍。"

    def fit(self, resume_texts: list[str]) -> None:
        self._rskills = [extract_skills(t, self.skill_dict) for t in resume_texts]

    def score(self, resume_idx: int, jd_idx: int) -> float:
        jd = self.jds[jd_idx]
        rskills = self._rskills[resume_idx]
        req = [1.0 if s in rskills else 0.0 for s in jd.get("required_skills", [])]
        pref = [1.0 if s in rskills else 0.0 for s in jd.get("preferred_skills", [])]
        if not req and not pref:
            return 0.0
        req_avg = sum(req) / len(req) if req else 0.0
        pref_avg = sum(pref) / len(pref) if pref else 0.0
        return 0.67 * req_avg + 0.33 * pref_avg


# ---------------------------------------------------------------------------
# A7. 内容过滤 + 基于岗位的协同过滤（推荐引擎）
# ---------------------------------------------------------------------------
class ContentCFMatcher(BaseMatcher):
    name = "A7 内容过滤 + 岗位-协同过滤"
    short = "A7"
    source = "推荐引擎思路（协同过滤 + 内容过滤），参考 CatCora98/Automated-Resume-Screening-System"
    source_url = "https://github.com/CatCora98/Automated-Resume-Screening-System"
    description = "先以 TF-IDF 计算简历-岗位内容相似度，再用岗位间相似度做基于物品的协同过滤加权推荐。"

    def fit(self, resume_texts: list[str]) -> None:
        corpus = resume_texts + [jd["description"] for jd in self.jds]
        self._vec = TfidfVectorizer(tokenizer=tokenize, token_pattern=None)
        mat = self._vec.fit_transform(corpus)
        n_r = len(resume_texts)
        self._res_mat = mat[:n_r]
        self._jd_mat = mat[n_r:]
        self._n_resume = n_r

    def _cos(self, a, b) -> float:
        dot = (a @ b.T).toarray()[0, 0]
        na = np.sqrt((a @ a.T).toarray()[0, 0])
        nb = np.sqrt((b @ b.T).toarray()[0, 0])
        return float(dot / (na * nb)) if na and nb else 0.0

    def score(self, resume_idx: int, jd_idx: int) -> float:
        n_j = self._jd_mat.shape[0]
        content = self._cos(self._res_mat[resume_idx], self._jd_mat[jd_idx])
        # 基于岗位的协同过滤：其他岗位与本岗位的相似度加权其与简历的内容相似度
        cf_num = 0.0
        cf_den = 0.0
        for j in range(n_j):
            if j == jd_idx:
                continue
            sim = self._cos(self._jd_mat[jd_idx], self._jd_mat[j])
            if sim <= 0:
                continue
            cf_num += sim * self._cos(self._res_mat[resume_idx], self._jd_mat[j])
            cf_den += sim
        cf = cf_num / cf_den if cf_den else 0.0
        return 0.6 * content + 0.4 * cf


# ---------------------------------------------------------------------------
# A8. LSA 潜在语义分析（SVD 降维）+ 余弦
# ---------------------------------------------------------------------------
class LSAMatcher(BaseMatcher):
    name = "A8 LSA 潜在语义分析（SVD）"
    short = "A8"
    source = "Latent Semantic Analysis（潜在语义分析，经典无监督语义匹配）"
    source_url = "https://github.com/NTMC-Community/MatchZoo"
    description = "对 TF-IDF 矩阵做截断 SVD 降到 20 维潜在语义空间，再计算余弦相似度。"

    def fit(self, resume_texts: list[str]) -> None:
        corpus = resume_texts + [jd["description"] for jd in self.jds]
        vec = TfidfVectorizer(tokenizer=tokenize, token_pattern=None)
        mat = vec.fit_transform(corpus)
        svd = TruncatedSVD(n_components=min(20, mat.shape[1] - 1))
        self._lat = svd.fit_transform(mat)
        self._n_resume = len(resume_texts)

    def score(self, resume_idx: int, jd_idx: int) -> float:
        a = self._lat[resume_idx]
        b = self._lat[self._n_resume + jd_idx]
        na = np.linalg.norm(a)
        nb = np.linalg.norm(b)
        return float(np.dot(a, b) / (na * nb)) if na and nb else 0.0


# ---------------------------------------------------------------------------
# A9. 编辑距离/序列相似度（Levenshtein 类）
# ---------------------------------------------------------------------------
class LevenshteinMatcher(BaseMatcher):
    name = "A9 序列相似度（编辑距离）"
    short = "A9"
    source = "编辑距离相似度（difflib.SequenceMatcher，标准库实现）"
    source_url = ""
    description = "基于最长公共子序列的相似度比率（SequenceMatcher.ratio），衡量文本编辑距离层面的接近程度。"

    def fit(self, resume_texts: list[str]) -> None:
        self._texts = [re.sub(r"\s+", "", t) for t in resume_texts]

    def score(self, resume_idx: int, jd_idx: int) -> float:
        a = self._texts[resume_idx]
        b = re.sub(r"\s+", "", self.jds[jd_idx]["description"])
        return float(difflib.SequenceMatcher(None, a, b).ratio())


# ---------------------------------------------------------------------------
# A10. 监督分类：岗位类别一致性匹配（sklearn）
# ---------------------------------------------------------------------------
class ClassificationMatcher(BaseMatcher):
    name = "A10 监督分类岗位类别一致性"
    short = "A10"
    source = "scikit-learn 文本分类匹配（参考 tasnem-tech/AI-Resume-Screening-System 的 ML 筛选思路）"
    source_url = "https://github.com/tasnem-tech/AI-Resume-Screening-System"
    description = "用带岗位类别标签的文本训练朴素贝叶斯分类器，对简历与岗位分别预测类别概率分布，"
    "匹配分 = 两个概率分布的点积（类别一致性）+ 预测类别相同奖励。"

    def __init__(self, skill_dict, jds, labels: list[str], resume_labels: list[str]):
        super().__init__(skill_dict, jds)
        self.labels = labels
        self.resume_labels = resume_labels
        self._pipe = make_pipeline(
            TfidfVectorizer(tokenizer=tokenize, token_pattern=None), MultinomialNB()
        )

    def fit(self, resume_texts: list[str]) -> None:
        X = list(resume_texts)
        y = list(self.resume_labels)
        for jd in self.jds:
            X.append(jd["description"])
            y.append(jd["category"])
        self._pipe.fit(X, y)
        self._n_resume = len(resume_texts)

    def score(self, resume_idx: int, jd_idx: int) -> float:
        r_text = resume_texts_cache[resume_idx]
        j_text = self.jds[jd_idx]["description"]
        p_r = self._pipe.predict_proba([r_text])[0]
        p_j = self._pipe.predict_proba([j_text])[0]
        agree = float(np.dot(p_r, p_j))
        same = 1.0 if np.argmax(p_r) == np.argmax(p_j) else 0.0
        return 0.7 * agree + 0.3 * same


# ---------------------------------------------------------------------------
# A11. 同义词/本体扩展匹配（ESCO 技能分类思想）
# ---------------------------------------------------------------------------
class SynonymCoverageMatcher(BaseMatcher):
    name = "A11 同义词/本体扩展覆盖"
    short = "A11"
    source = "技能同义扩展覆盖（参考 ESCO 技能分类体系思想，及 ARTIFEX 技能别名机制）"
    source_url = "https://ec.europa.eu/esco/portal"
    description = "在 A6 技能覆盖基础上，引入技能同义词表扩展匹配范围，必备技能含同义命中按 0.9 计，相关技能按 0.4 计。"

    def fit(self, resume_texts: list[str]) -> None:
        self._rskills = [extract_skills(t, self.skill_dict) for t in resume_texts]
        self._texts = [t.lower() for t in resume_texts]

    def score(self, resume_idx: int, jd_idx: int) -> float:
        jd = self.jds[jd_idx]
        rskills = self._rskills[resume_idx]
        req_scores = []
        for s in jd.get("required_skills", []):
            if s in rskills:
                req_scores.append(1.0)
            elif any(a in self._texts[resume_idx] for a in ALIASES.get(s, [])):
                req_scores.append(0.9)  # 同义词命中
            else:
                req_scores.append(skill_related_score(rskills, s))  # 相关 0.4
        pref_scores = []
        for s in jd.get("preferred_skills", []):
            if s in rskills:
                pref_scores.append(1.0)
            elif any(a in self._texts[resume_idx] for a in ALIASES.get(s, [])):
                pref_scores.append(0.9)
            else:
                pref_scores.append(skill_related_score(rskills, s))
        if not req_scores and not pref_scores:
            return 0.0
        req_avg = sum(req_scores) / len(req_scores) if req_scores else 0.0
        pref_avg = sum(pref_scores) / len(pref_scores) if pref_scores else 0.0
        return 0.67 * req_avg + 0.33 * pref_avg


# ---------------------------------------------------------------------------
# A12. 集成融合（多算法归一化加权）
# ---------------------------------------------------------------------------
class EnsembleMatcher(BaseMatcher):
    name = "A12 集成融合（多模型加权投票）"
    short = "A12"
    source = "集成学习（参考 arXiv:1607.07657 Machine Learned Resume-Job Matching Solution 的集成思想）"
    source_url = "https://arxiv.org/abs/1607.07657"
    description = "将 A1/A2/A3/A5/A8 五路分数按简历维度 min-max 归一化后加权融合："
    "0.30*TFIDF + 0.20*BM25 + 0.25*技能加权 + 0.15*LSA + 0.10*Jaccard。"

    def __init__(self, skill_dict, jds, base_matchers: list[BaseMatcher]):
        super().__init__(skill_dict, jds)
        self.base = base_matchers
        self.weights = [0.10, 0.30, 0.20, 0.25, 0.15]

    def fit(self, resume_texts: list[str]) -> None:
        self._mats = [m.scores_matrix(resume_texts, [jd["description"] for jd in self.jds]) for m in self.base]

    def score(self, resume_idx: int, jd_idx: int) -> float:
        total = 0.0
        for w, mat in zip(self.weights, self._mats):
            col = minmax_norm(mat[:, jd_idx].tolist())
            total += w * col[resume_idx]
        return total


# 全局缓存：供 A5/A10 使用
resume_texts_cache: list[str] = []
