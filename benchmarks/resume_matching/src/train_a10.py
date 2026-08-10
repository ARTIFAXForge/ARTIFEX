"""A10 监督分类训练与评测流水线。
从 classified_records.jsonl 抽取 JD 训练数据，从基准简历生成评估集，
训练 LinearSVC 分类器后在 13 简历 × 10 JD 上评测。
"""
from __future__ import annotations

import json
import math
import os
import random
import statistics as st
from collections import Counter
from pathlib import Path

import jieba
import numpy as np
from sklearn.feature_extraction.text import TfidfVectorizer
from sklearn.model_selection import StratifiedKFold, cross_val_score
from sklearn.pipeline import make_pipeline
from sklearn.svm import LinearSVC

random.seed(42)
np.random.seed(42)

BASE = Path(__file__).resolve().parents[1]
# 训练数据源：classified_records.jsonl，可用环境变量 ARTIFEX_CLASSIFIED_RECORDS 覆盖
CLASSIFIED_SOURCE = Path(
    os.environ.get(
        "ARTIFEX_CLASSIFIED_RECORDS",
        # 默认从基准数据目录读取；可用环境变量指向任意位置的 classified_records.jsonl
        str(BASE / "data" / "classified_records.jsonl"),
    )
)
DATA_DIR = BASE / "data"
RESULTS_DIR = BASE / "results"

# ── 分词 ──────────────────────────────────────────────────────
def tokenize(text: str) -> list[str]:
    return [w.strip() for w in jieba.cut(text.lower()) if w.strip() and len(w.strip()) > 1]


# ════════════════════════════════════════════════════════════════
# STEP 1: 从 classified_records.jsonl 加载 JD 训练数据
# ════════════════════════════════════════════════════════════════
print("=" * 60)
print("STEP 1: 加载 classified_records.jsonl")
print("=" * 60)

jd_texts: list[str] = []
jd_labels: list[str] = []
jd_weights: list[float] = []  # 按质量加权

dataset_weights = {
    "gold_candidate": 2.0,
    "dev_candidate": 2.0,
    "test_candidate": 2.0,
    "silver_a": 1.5,
    "silver_b": 1.0,
    "silver_c": 0.3,
}

field_counts: Counter[str] = Counter()
total_read = 0

with open(CLASSIFIED_SOURCE, encoding="utf-8") as f:
    for line in f:
        total_read += 1
        r = json.loads(line)
        ann = r.get("annotation") or {}
        field = ann.get("field")
        if not field:
            continue
        cl = r.get("cleaning_result") or {}
        text = cl.get("normalized_text") or r.get("raw_text") or ""
        if len(text) < 30:
            continue

        dt = r.get("dataset_type", "silver_b")
        w = dataset_weights.get(dt, 1.0)
        q = (r.get("quality") or {}).get("score") or 0.75
        w *= max(0.5, q)

        jd_texts.append(text)
        jd_labels.append(field)
        jd_weights.append(w)
        field_counts[field] += 1

print(f"  读取: {total_read} 条, 有效: {len(jd_texts)} 条")
print(f"  类别数: {len(field_counts)}")
print(f"  Top 10 类别: {field_counts.most_common(10)}")

# ── 长尾处理：< 20 条合并为 "other" ──
min_samples = 20
long_tail = {f for f, c in field_counts.items() if c < min_samples}
if long_tail:
    print(f"  长尾归并: {len(long_tail)} 个类别 -> 'other_specialized' ({sorted(long_tail)[:8]}...)")
    for i in range(len(jd_labels)):
        if jd_labels[i] in long_tail:
            jd_labels[i] = "other_specialized"

# ── 报告最终分布 ──
final_counts = Counter(jd_labels)
print(f"  最终类别数: {len(final_counts)}")
for fld, cnt in final_counts.most_common():
    print(f"    {fld}: {cnt}")


# ════════════════════════════════════════════════════════════════
# STEP 2: 加载现有基准简历 + 生成"覆盖 31 类"的泛化简历
# ════════════════════════════════════════════════════════════════
print("\n" + "=" * 60)
print("STEP 2: 准备简历评估集")
print("=" * 60)

# 加载基准 index.json
with open(DATA_DIR / "index.json", encoding="utf-8") as f:
    idx = json.load(f)

original_resumes: dict[str, str] = {}
for rkey, rfile in idx["resumes"].items():
    fp = DATA_DIR / "resumes" / rfile if (DATA_DIR / "resumes" / rfile).exists() else DATA_DIR / rfile
    if fp.exists():
        original_resumes[rkey] = fp.read_text(encoding="utf-8")

resume_labels_raw = idx.get("resume_labels", {})
print(f"  基准简历: {len(original_resumes)} 份")

# 生成覆盖 31 类的泛化简历（每个类别 8 份）
SYNTHETIC_TEMPLATES: dict[str, list[str]] = {}

_cat_templates: dict[str, str] = {}
_cat_templates["ecommerce_operations"] = (
    "{name} {year}年电商运营经验，负责天猫/京东店铺日常运营、活动策划、流"
    "量分析和商品上架优化。精通淘宝/京东后台与生意参谋数据分析，擅长 SEO "
    "优化与直通车推广。成功打造多个爆款商品，月 GMV 提升40%以上。熟练使用 "
    "Excel 和 SQL 进行运营数据分析。"
)
_cat_templates["sales_business_development"] = (
    "{name} {year}年 B2B 销售经验，负责大客户开发与维护，年度个人销售额突破"
    "500万元。擅长客户关系管理（CRM）、商务谈判与合同签订。熟悉招投标流程，"
    "成功推动多个百万级项目签约。具备出色的沟通协调与团队管理能力。"
)
_cat_templates["marketing"] = (
    "{name} {year}年市场营销经验，负责品牌策划、新媒体运营与活动推广。擅长内"
    "容营销与社交媒体运营（微信公众号、抖音、小红书），策划多个10万+阅读量爆"
    "款内容。精通 Google Analytics 与百度统计，具备 SEM/SEO 优化经验。"
)
_cat_templates["content_operations"] = (
    "{name} {year}年内容运营经验，负责内容策略规划与执行。擅长公众号文章写作、"
    "短视频脚本创作与社区运营。策划系列内容使粉丝增长30%，单篇阅读量最高50万"
    "+。熟悉内容分发与推荐算法逻辑，有视频剪辑与PS基础技能。"
)
_cat_templates["data_analytics"] = (
    "{name} {year}年数据分析经验，熟练使用 Python（pandas/numpy/scikit-learn）"
    "、SQL、Tableau 进行数据处理与可视化。构建用户画像与 RFM 模型，通过 A/B "
    "测试优化产品功能。完成多个业务数据分析项目，直接推动营收增长15%。"
)
_cat_templates["human_resources"] = (
    "{name} {year}年人力资源经验，负责招聘、培训、绩效与员工关系管理。熟悉劳"
    "动法及相关政策，主导校园招聘项目，年招聘入职50+人。推动绩效管理体系优化，"
    "设计员工培训方案并落地执行。"
)
_cat_templates["finance_accounting"] = (
    "{name} {year}年财务工作经验，负责全盘账务处理与财务报表编制。熟练使用用"
    "友U8/金蝶财务软件，精通 Excel 函数与数据透视表。完成增值税申报、企业所得"
    "税汇算清缴及年度审计配合工作，持有中级会计职称。"
)
_cat_templates["product_management"] = (
    "{name} {year}年产品经理经验，负责产品规划、需求分析与迭代管理。熟练使用 "
    "Axure/Figma 进行原型设计，撰写 PRD 文档。主导产品从0到1上线，DAU 增长至 "
    "10 万+。擅长用户调研与竞品分析，具备数据驱动的决策能力。"
)
_cat_templates["artificial_intelligence"] = (
    "{name} 硕士学历，{year}年 AI/ML 算法经验，精通深度学习框架（PyTorch/"
    "TensorFlow），熟悉 Transformer、BERT 架构与模型微调。在自然语言处理和计算"
    "机视觉方向有工程实战经验，发表顶会论文2篇。"
)
_cat_templates["procurement_supply_chain"] = (
    "{name} {year}年采购与供应链管理经验，负责供应商寻源、评估与谈判，年采购"
    "金额超 5000 万元。熟悉 ERP/SRM 系统，推动采购流程标准化，成本降低12%。具"
    "备国际采购与物流管理经验。"
)
_cat_templates["quality_management"] = (
    "{name} {year}年质量管理经验，熟悉 ISO 9001/ISO 14001 体系建立与维护。主"
    "导内审与管理评审，推动质量改进项目，产品合格率从 93% 提升至 99.5%。熟练"
    "使用 FMEA、SPC、8D 等质量工具。"
)
_cat_templates["hardware_electronics"] = (
    "{name} {year}年硬件/电子工程经验，精通 PCB 设计（Altium Designer）、嵌入"
    "式开发（STM32/ARM）。熟悉模拟电路与数字电路设计，完成多个产品从原理图到"
    "量产的全流程。掌握 C/C++ 编程，有 EMC 设计与测试经验。"
)
_cat_templates["customer_service"] = (
    "{name} {year}年客户服务经验，负责售前咨询、售后问题处理与客户满意度提升。"
    "熟练使用 Zendesk/客服系统，处理日均 200+ 咨询量，客户满意度 95% 以上。擅"
    "长投诉处理与客户关系修复。"
)
_cat_templates["administration"] = (
    "{name} {year}年行政管理工作经验，负责办公室日常管理、会议组织、文件档案管"
    "理与企业文化建设。统筹公司年会与团建活动（500+人规模），推动行政流程数字化，"
    "采购成本降低20%。"
)
_cat_templates["financial_services"] = (
    "{name} {year}年金融服务经验，专注于投资分析/风险控制/信贷审批。持有 CFA/"
    "FRM 证书，熟练使用 Bloomberg/Wind 终端，完成多个 IPO/并购项目尽调。熟悉银"
    "行、证券、基金业务流程与监管政策。"
)
_cat_templates["manufacturing_production"] = (
    "{name} {year}年制造业生产管理经验，负责产线排程、人员调配与良率提升。熟练"
    "运用精益生产（Lean）与 6-Sigma 工具，推动产线自动化改造，产能提升 35%。熟"
    "悉 SAP/MES 系统。"
)
_cat_templates["retail_hospitality"] = (
    "{name} {year}年零售/酒店管理经验，负责门店运营、人员培训与营收管理。单店"
    "月营收从 50 万提升至 120 万，顾客满意度 4.8/5.0。熟悉库存管理与人效优化，"
    "有连锁门店管理经验。"
)
_cat_templates["healthcare_pharma"] = (
    "{name} 医学/药学背景，{year}年医疗/制药行业经验。熟悉 GCP/GMP 流程，参与"
    "临床试验项目管理。具备药品注册与医药代表工作经验，熟悉医院渠道与学术推广。"
)
_cat_templates["software_development"] = (
    "{name} {year}年软件开发经验，精通 {lang} 技术栈。熟悉微服务架构与分布式系"
    "统设计，完成从单体到微服务的架构改造。掌握 Docker/K8s 容器化部署，有 "
    "CI/CD 流水线搭建经验。"
)
_cat_templates["it_operations_support"] = (
    "{name} {year}年 IT 运维经验，负责服务器管理与运维自动化。熟练使用 Linux、"
    "Shell/Python 脚本开发，搭建 Zabbix/Grafana 监控体系。管理 500+ 台服务器集"
    "群，服务可用性 99.99%。"
)
_cat_templates["research_consulting"] = (
    "{name} 硕士及以上学历，{year}年研究/咨询经验。精通行业研究方法论，完成多"
    "个市场进入与战略咨询项目。擅长数据建模与报告撰写，服务世界500强客户。"
)
_cat_templates["project_management"] = (
    "{name} {year}年项目管理经验，持有 PMP 认证。负责多个跨部门大型项目的规划、"
    "执行与交付。熟练使用 Jira/MS Project 进行项目跟踪，项目按时交付率 95% 以上。"
)
_cat_templates["logistics_warehousing"] = (
    "{name} {year}年物流/仓储管理经验，负责仓储布局优化与物流成本管控。推动 "
    "WMS 系统上线，库存准确率从 85% 提升至 99.5%。熟悉跨境电商物流与海外仓管"
    "理。"
)
_cat_templates["general_management"] = (
    "{name} {year}年综合管理经验，负责部门预算、团队建设与战略规划。管理 50+ "
    "人团队，推动组织架构优化与绩效考核体系建设。具备跨部门协调与资源整合能力。"
)
_cat_templates["education_training"] = (
    "{name} {year}年教育培训行业经验，负责课程设计、教学管理与培训实施。开发"
    "多门专业课程，培训学员 2000+ 人次，学员满意度 4.9/5.0。熟悉线上与线下混合"
    "教学模式。"
)
_cat_templates["other_specialized"] = (
    "{name} {year}年专业领域经验，深耕特定行业，积累了丰富的项目实践与管理经验。"
    "具备良好的学习能力与适应能力，能够快速掌握新领域知识并运用于实际工作。"
)

# 名字库
NAMES = [
    "王小明", "李芳", "张伟", "刘洋", "陈静", "赵立", "周敏", "吴强",
    "孙丽", "黄明", "林红", "郑军", "马雪", "朱涛", "胡洁", "郭鹏",
    "何琳", "高翔", "罗雨", "梁健", "宋婷", "唐亮", "韩晓", "冯磊",
    "于晴", "董峰", "袁露", "邓辉", "许梅", "沈刚",
]

LANG_MAP = ["Python/Go", "Java/Kotlin", "Node.js/TypeScript", "C#/.NET", "Rust"]

synthetic_resumes: dict[str, str] = {}
synthetic_labels: dict[str, str] = {}

si = 0
for cat in sorted(final_counts.keys()):
    tmpl = _cat_templates.get(cat, _cat_templates["other_specialized"])
    for rep in range(8):
        name = NAMES[(si + rep) % len(NAMES)]
        year = random.randint(2, 8)
        text = tmpl.format(name=name, year=year, lang=random.choice(list(LANG_MAP)))
        key = f"synth_{cat}_{rep}"
        synthetic_resumes[key] = text
        synthetic_labels[key] = cat
    si += 8

print(f"  泛化简历: {len(synthetic_resumes)} 份（{len(final_counts)} 类 × 8）")

# ── 合并：基准简历 + 泛化简历 ──
all_resume_texts: list[str] = []
all_resume_keys: list[str] = []
all_resume_labels: list[str] = []

for key, text in original_resumes.items():
    all_resume_texts.append(text)
    all_resume_keys.append(key)
    all_resume_labels.append(resume_labels_raw.get(key, "unknown"))

for key, text in synthetic_resumes.items():
    all_resume_texts.append(text)
    all_resume_keys.append(key)
    all_resume_labels.append(synthetic_labels[key])

print(f"  评估集简历总数: {len(all_resume_texts)}")


# ════════════════════════════════════════════════════════════════
# STEP 3: 训练 A10 分类器（JD + 少量简历混合）
# ════════════════════════════════════════════════════════════════
print("\n" + "=" * 60)
print("STEP 3: 训练分类器")
print("=" * 60)

# ── 简历样本混入训练（防领域偏移）—— 每类 2 份 ──
resume_train_texts: list[str] = []
resume_train_labels: list[str] = []

for cat in final_counts:
    cat_synth = sorted([k for k, v in synthetic_labels.items() if v == cat])[:2]
    for k in cat_synth:
        resume_train_texts.append(synthetic_resumes[k])
        resume_train_labels.append(synthetic_labels[k])

# ── 合并训练集 ──
X_jd = jd_texts
y_jd = jd_labels
X_resume = resume_train_texts
y_resume = resume_train_labels

# 简历样本权重（少量但权重高）
resume_weight = 3.0
resume_sample_weights = [resume_weight] * len(X_resume)

X_train = X_jd + X_resume
y_train = y_jd + y_resume
sample_weights = jd_weights + resume_sample_weights

print(f"  训练样本: JD {len(X_jd)} + 简历 {len(X_resume)} = {len(X_train)}")

# ── 训练 ──
vectorizer = TfidfVectorizer(
    tokenizer=tokenize, token_pattern=None,
    ngram_range=(1, 2), max_features=8000,
    sublinear_tf=True,
)
clf = LinearSVC(class_weight="balanced", max_iter=2000)

X_vec = vectorizer.fit_transform(X_train)

# 加权训练：转换为整数加权采样近似
int_weights = [max(1, int(w * 10)) for w in sample_weights]
X_weighted = X_vec[np.repeat(range(X_vec.shape[0]), int_weights)]
y_weighted = np.repeat(y_train, int_weights)

clf.fit(X_weighted, y_weighted)
print(f"  分类器训练完成: {len(clf.classes_)} 类")

# ── 交叉验证分数 ──
# 用未加权的原始数据做快速 CV
cv = StratifiedKFold(n_splits=5, shuffle=True, random_state=42)
try:
    pipe_cv = make_pipeline(
        TfidfVectorizer(tokenizer=tokenize, token_pattern=None, ngram_range=(1, 1), max_features=5000),
        LinearSVC(class_weight="balanced", max_iter=2000),
    )
    scores = cross_val_score(pipe_cv, X_train, y_train, cv=cv, scoring="accuracy")
    print(f"  5-fold CV 准确率: {scores.mean():.4f} (+/- {scores.std() * 2:.4f})")
except ValueError as e:
    print(f"  CV 跳过 (类别不均): {e}")

# ════════════════════════════════════════════════════════════════
# STEP 4: 在 13 简历 × 10 JD 上评测
# ════════════════════════════════════════════════════════════════
print("\n" + "=" * 60)
print("STEP 4: 基准评测")
print("=" * 60)

# 加载 JD - 直接从 index.json
with open(DATA_DIR / "index.json", encoding="utf-8") as f:
    idx_raw = json.load(f)

jds = idx_raw["jds"]

# 加载简历 - 从 data/ 目录读取文本文件
resume_texts_input: list[str] = []
resume_keys_list: list[str] = []

for rkey, rfile in idx_raw["resumes"].items():
    fp = DATA_DIR / "resumes" / rfile
    if not fp.exists():
        fp = DATA_DIR / rfile
    if fp.exists():
        txt = fp.read_text(encoding="utf-8")
        resume_texts_input.append(txt)
        resume_keys_list.append(rkey)

extreme_labels = {
    "chenming_exaggerated_dev": "开发",
    "zhangli_vague_ds": "数据分析",
    "liuxia_sales_tech": "销售",
    "huangjie_missing_critical": "财务",
    "zhaowei_fresh_grad": "财务",
}

n_resumes = len(resume_texts_input)
n_jds = len(jds)

print(f"  评测矩阵: {n_resumes} 简历 × {n_jds} JD")

# ── 预测 ──
all_texts = resume_texts_input + [jd["description"] for jd in jds]
all_vec = vectorizer.transform(all_texts)

def _pseudo_proba(clf, x):
    dec = clf.decision_function(x).ravel()
    lo, hi = dec.min(), dec.max()
    if hi - lo < 1e-9:
        return np.full(len(clf.classes_), 1.0 / len(clf.classes_))
    soft = (dec - lo) / (hi - lo)
    return soft / soft.sum()

# 简历类别预测
resume_probs = np.array([_pseudo_proba(clf, all_vec[i]) for i in range(n_resumes)])
# JD 类别预测
jd_probs = np.array([_pseudo_proba(clf, all_vec[i]) for i in range(n_resumes, len(all_texts))])

classes = clf.classes_

# field 到 benchmark label 的映射
FIELD_TO_BM_LABEL: dict[str, str] = {
    "finance_accounting": "财务",
    "data_analytics": "数据分析",
    "software_development": "开发",
    "marketing": "市场",
    "human_resources": "人力资源",
    "sales_business_development": "销售",
}

def field_to_bm_label(field: str) -> str:
    """将 classified_records 的 field 映射到 benchmark 标签。"""
    return FIELD_TO_BM_LABEL.get(field, field)

def compute_score(p_r, p_j, r_idx, j_idx):
    """与原 A10 一致的打分：0.7×点积 + 0.3×相同类别奖励。"""
    agree = float(np.dot(p_r, p_j))
    same = 1.0 if np.argmax(p_r) == np.argmax(p_j) else 0.0
    return 0.7 * agree + 0.3 * same

score_matrix: list[list[float]] = []

# ── 加载 gold 映射（gold 格式: {"简历key": [最佳JD ID列表]}）──
GOLD_MAP: dict[str, list[str]] = {
    "baseline": ["JD01"],
    "zhangmin_finance": ["JD01"],
    "chendong_ds": ["JD02"],
    "liwei_dev": ["JD03"],
    "wangfang_mkt": ["JD04"],
    "zhaoxin_finance_ds": ["JD05"],
    "sunhao_dev_ds": ["JD06"],
    "liuna_hr": ["JD06"],
    "chenming_exaggerated_dev": ["JD09"],
    "zhangli_vague_ds": ["JD10"],
    "liuxia_sales_tech": ["JD04"],
    "huangjie_missing_critical": ["JD01"],
    "zhaowei_fresh_grad": ["JD01"],
}

for i in range(n_resumes):
    row: list[float] = []
    for j in range(n_jds):
        s = compute_score(resume_probs[i], jd_probs[j], i, j)
        row.append(s)
    score_matrix.append(row)

# ── 评测指标 ──
def compute_rank_metrics(scores: list[float], gold_idxs: list[int]):
    """计算 Top1、MRR、nDCG@3。"""
    if not gold_idxs:
        return 0.0, 0.0, 0.0
    ranked = sorted(enumerate(scores), key=lambda x: x[1], reverse=True)
    ranked_idxs = [r[0] for r in ranked]

    # Top1
    top1 = 1.0 if ranked_idxs[0] in gold_idxs else 0.0

    # MRR
    for rank, idx in enumerate(ranked_idxs, 1):
        if idx in gold_idxs:
            mrr = 1.0 / rank
            break
    else:
        mrr = 0.0

    # nDCG@3
    dcg = 0.0
    idcg = 0.0
    for rank, idx in enumerate(ranked_idxs[:3], 1):
        rel = 1.0 if idx in gold_idxs else 0.0
        dcg += rel / math.log2(rank + 1)
        idcg += 1.0 / math.log2(rank + 1)
    ndcg = dcg / idcg if idcg > 0 else 0.0

    return top1, mrr, ndcg


jd_id_to_idx = {jd["id"]: ji for ji, jd in enumerate(jds)}

regular_results: list[dict] = []
extreme_results: list[dict] = []

extreme_keys = {"chenming_exaggerated_dev", "zhangli_vague_ds",
                "liuxia_sales_tech", "huangjie_missing_critical", "zhaowei_fresh_grad"}
extreme_jd_ids = {"JD09", "JD10"}

for i, rkey in enumerate(resume_keys_list):
    gold_ids = GOLD_MAP.get(rkey, [])
    gold_idxs = [jd_id_to_idx[gid] for gid in gold_ids if gid in jd_id_to_idx]
    top1, mrr, ndcg = compute_rank_metrics(score_matrix[i], gold_idxs)
    row_res = {
        "resume": rkey,
        "gold_score": max(score_matrix[i][gi] for gi in gold_idxs) if gold_idxs else 0.0,
        "top1": top1,
        "mrr": mrr,
        "ndcg@3": ndcg,
        "best_pred_jd": [jd["id"] for jd in jds][np.argmax(score_matrix[i])],
        "best_pred_score": float(max(score_matrix[i])),
    }
    if rkey in extreme_keys:
        extreme_results.append(row_res)
    else:
        regular_results.append(row_res)

print("\n  --- 常规简历评测 ---")
r_top1 = [r["top1"] for r in regular_results]
r_mrr = [r["mrr"] for r in regular_results]
r_ndcg = [r["ndcg@3"] for r in regular_results]
for r in regular_results:
    icon = "OK" if r["top1"] == 1.0 else "XX"
    print(f"  {icon} {r['resume']:25s} Top1={r['top1']} MRR={r['mrr']:.3f} nDCG@3={r['ndcg@3']:.3f}  best→{r['best_pred_jd']}")
print(f"  常规 Top1: {sum(r_top1)/max(len(r_top1),1):.3f} | MRR: {st.mean(r_mrr):.3f} | nDCG@3: {st.mean(r_ndcg):.3f}")

print("\n  --- 极限难例评测 ---")
e_top1 = [r["top1"] for r in extreme_results]
e_mrr = [r["mrr"] for r in extreme_results]
e_ndcg = [r["ndcg@3"] for r in extreme_results]
for r in extreme_results:
    icon = "OK" if r["top1"] == 1.0 else "XX"
    print(f"  {icon} {r['resume']:25s} Top1={r['top1']} MRR={r['mrr']:.3f} nDCG@3={r['ndcg@3']:.3f}  best→{r['best_pred_jd']}")
print(f"  极限 Top1: {sum(e_top1)/max(len(e_top1),1):.3f} | MRR: {st.mean(e_mrr):.3f} | nDCG@3: {st.mean(e_ndcg):.3f}")

# ── 区分度 margin* ──
def compute_margin(scores: list[float], gold_idxs: list[int]):
    if not gold_idxs:
        return 0.0
    ranked = sorted(enumerate(scores), key=lambda x: x[1], reverse=True)
    gold_score = scores[gold_idxs[0]]
    if ranked[0][0] == gold_idxs[0] and len(ranked) > 1:
        next_best = ranked[1][1]
        denom = gold_score if gold_score > 0 else 1.0
        return (gold_score - next_best) / denom
    return 0.0

margins = []
for i, rkey in enumerate(resume_keys_list):
    gold_ids = GOLD_MAP.get(rkey, [])
    gold_idxs = [jd_id_to_idx[gid] for gid in gold_ids if gid in jd_id_to_idx]
    margins.append(compute_margin(score_matrix[i], gold_idxs))

margin_star = st.mean(margins)
print(f"\n  margin*（归一化区分度）: {margin_star:.4f}")

overall_top1 = (sum(r_top1) + sum(e_top1)) / len(resume_keys_list)
overall_mrr = (st.mean(r_mrr) * len(r_mrr) + st.mean(e_mrr) * len(e_mrr)) / len(resume_keys_list)
print(f"  总体 Top1: {overall_top1:.3f} | 总体 MRR: {overall_mrr:.3f}")

# ── 简历类别预测准确率（对照声明标签）──
print("\n  --- 简历类别预测 ---")
for i, rkey in enumerate(resume_keys_list):
    pred_class = classes[np.argmax(resume_probs[i])]
    pred_conf = float(np.max(resume_probs[i]))
    # 将分类器输出的英文 field 映射为基准中文标签后再比较
    pred_label = field_to_bm_label(pred_class)
    label = resume_labels_raw.get(rkey, extreme_labels.get(rkey, "?"))
    m = "✓" if pred_label == label else "✗"
    print(f"  {m} {rkey:25s} 声明={label:8s} 预测={pred_label:20s} ({pred_class}) conf={pred_conf:.3f}")


# ════════════════════════════════════════════════════════════════
# STEP 5: 输出结果
# ════════════════════════════════════════════════════════════════

# ── 集成评测：A10 类别门控 + A5 精排（读取原基准 A5 分数矩阵）──
def _evaluate_matrix(matrix: list[list[float]]) -> dict:
    reg = {"t1": [], "mrr": []}
    ext = {"t1": [], "mrr": []}
    for i, rkey in enumerate(resume_keys_list):
        gold_idxs = [jd_id_to_idx[g] for g in GOLD_MAP.get(rkey, []) if g in jd_id_to_idx]
        scores = matrix[i]
        ranked = sorted(enumerate(scores), key=lambda x: x[1], reverse=True)
        ridx = [r[0] for r in ranked]
        t1 = 1.0 if ridx[0] in gold_idxs else 0.0
        mrr = 0.0
        for rank, gi in enumerate(ridx, 1):
            if gi in gold_idxs:
                mrr = 1.0 / rank
                break
        target = ext if rkey in extreme_keys else reg
        target["t1"].append(t1)
        target["mrr"].append(mrr)
    return {
        "regular_top1": round(sum(reg["t1"]) / max(len(reg["t1"]), 1), 4),
        "extreme_top1": round(sum(ext["t1"]) / max(len(ext["t1"]), 1), 4),
        "overall_top1": round((sum(reg["t1"]) + sum(ext["t1"])) / len(resume_keys_list), 4),
        "overall_mrr": round((sum(reg["mrr"]) + sum(ext["mrr"])) / len(resume_keys_list), 4),
    }

# A5 分数矩阵（来自原 benchmark results.json，resume/jd 顺序与当前一致）
_old_results_path = BASE / "results" / "results.json"
if _old_results_path.exists():
    with open(_old_results_path, encoding="utf-8") as _f:
        _old = json.load(_f)
    a5_matrix = np.array(_old["algorithms"]["A5"]["score_matrix"], dtype=float)
    a10_matrix = np.array(score_matrix, dtype=float)
    # 门控：A10 分数低于阈值的候选降权
    GATE = 0.15
    gate_matrix = a5_matrix.copy()
    for _i in range(gate_matrix.shape[0]):
        for _j in range(gate_matrix.shape[1]):
            if a10_matrix[_i][_j] < GATE:
                gate_matrix[_i][_j] *= 0.3
    ensemble_metrics = {
        "pure_a5": _evaluate_matrix(a5_matrix.tolist()),
        "pure_a10": _evaluate_matrix(a10_matrix.tolist()),
        "a10_gate_a5": _evaluate_matrix(gate_matrix.tolist()),
    }
    print()
    print("--- 集成评测 ---")
    for _k, _v in ensemble_metrics.items():
        print(f"  {_k:14s} {_v}")
else:
    ensemble_metrics = None
    print("  跳过集成评测：未找到 results/results.json")


output = {
    "algorithm": "A10-Production",
    "description": "基于 classified_records.jsonl 16,935 条真实 JD 训练的 LinearSVC 多类别分类器",
    "training": {
        "jd_samples": len(jd_texts),
        "resume_augment_samples": len(resume_train_texts),
        "total_samples": len(X_train),
        "num_classes": len(classes),
        "classes": sorted(classes),
        "class_distribution": dict(final_counts.most_common()),
        "cv_accuracy": float(scores.mean()) if "scores" in dir() else None,
    },
    "evaluation": {
        "n_resumes": n_resumes,
        "n_jds": n_jds,
        "regular": {
            "top1": float(sum(r_top1) / max(len(r_top1), 1)),
            "mrr": float(st.mean(r_mrr)),
            "ndcg@3": float(st.mean(r_ndcg)),
            "details": [{"resume": r["resume"], "top1": int(r["top1"]), "mrr": round(r["mrr"], 4), "ndcg@3": round(r["ndcg@3"], 4), "best": r["best_pred_jd"]} for r in regular_results],
        },
        "extreme": {
            "top1": float(sum(e_top1) / max(len(e_top1), 1)),
            "mrr": float(st.mean(e_mrr)),
            "ndcg@3": float(st.mean(e_ndcg)),
            "details": [{"resume": r["resume"], "top1": int(r["top1"]), "mrr": round(r["mrr"], 4), "ndcg@3": round(r["ndcg@3"], 4), "best": r["best_pred_jd"]} for r in extreme_results],
        },
        "overall": {
            "top1": round(overall_top1, 4),
            "mrr": round(overall_mrr, 4),
            "margin_star": round(margin_star, 4),
        },
        "score_matrix": [[round(s, 6) for s in row] for row in score_matrix],
        "score_matrix_keys": resume_keys_list,
        "score_matrix_jds": [jd["id"] for jd in jds],
    },
    "ensemble": ensemble_metrics,
    "resume_category_prediction": [
        {
            "resume": rkey,
            "declared_label": extreme_labels.get(rkey, resume_labels_raw.get(rkey, "?")),
            "predicted_class": str(classes[np.argmax(resume_probs[i])]),
            "predicted_label": field_to_bm_label(str(classes[np.argmax(resume_probs[i])])),
            "is_correct": field_to_bm_label(str(classes[np.argmax(resume_probs[i])]))
            == extreme_labels.get(rkey, resume_labels_raw.get(rkey, "?")),
            "confidence": round(float(np.max(resume_probs[i])), 4),
        }
        for i, rkey in enumerate(resume_keys_list)
    ],
}

RESULTS_DIR.mkdir(exist_ok=True)
with open(RESULTS_DIR / "results_a10_production.json", "w", encoding="utf-8") as f:
    json.dump(output, f, ensure_ascii=False, indent=2)
print(f"\n结果已写入: {RESULTS_DIR / 'results_a10_production.json'}")

print("\n" + "=" * 60)
print("训练评测完成 - 准备生成报告")
print("=" * 60)
