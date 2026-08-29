# 简历-岗位匹配算法 A10 历史实验：基于岗位数据训练的监督分类模型

> 历史基准说明：A10/A5 已不再是当前生产匹配架构。2026-08-28 主线使用
> `evidence-grounded/2.2.0`，按岗位使命、职责、场景、技能和硬资格逐项裁决候选人真实经历证据；
> A10 的 0.7630 CV、0.846 Top1 等结果只属于本报告的数据和旧标签体系，不能写成当前人岗匹配
> 准确率，更不能替代比赛 100 个人岗对正式验收。现行语义见
> `docs/evaluation/resume-evidence-matching.md`。

## 一、总体结论（TL;DR）

基于 ARTIFEX 已标注的 **16,935 条真实岗位数据（31 类）**，训练了一个 **LinearSVC 多类别分类器**（升级自第一版朴素贝叶斯）作为简历-岗位匹配的类别识别引擎。

**关键评测结果（v3，含代码审查修复）：**

1. **模型质量**：5 折交叉验证准确率 **0.7630**（朴素贝叶斯版仅 0.7040）
2. **简历类别识别**：13 份基准简历 **11/13 正确**（另有 2 份复合背景简历识别结果合理）
3. **历史集成结果**：**A10 类别门控 + A5 技能精排** 达到 **总体 Top1 = 0.846、极限 Top1 = 0.800、MRR = 0.893**，在当时比较的旧算法中优于单独使用 A5；它不再是当前落地架构。

> **诚实说明**：A10 单独作为完整匹配器时（总体 Top1 = 0.692）不如 A5（0.769）。
> 在该次历史实验中，A10 适合作为"类别初筛层"，与 A5 组合后是当时被测方案中的最优组合；
> 这不是当前生产选型结论。
>
> **v3 更新**：修复了类别预测比较时"英文 field vs 中文 label"直接比较导致准确率恒为 0 的 bug；同步修复了分类器描述错误（朴素贝叶斯 → LinearSVC）、硬编码路径可移植性、合成简历语言选择的随机性（set → list）导致的评测结果不稳定的问题。

## 二、算法原理

### 2.1 核心思路

| 项目 | 说明 |
|---|---|
| **分类器** | LinearSVC（class_weight=balanced，max_iter=2000） |
| **特征提取** | TF-IDF 向量化（jieba 分词，1-2 gram，8000 维，sublinear TF） |
| **类别数** | 31 个真实岗位类别（来自 classified_records.jsonl 的 annotation.field） |
| **打分公式** | score = 0.7 × 类别概率分布点积 + 0.3 × 相同预测类别奖励 |

### 2.2 工作流程

```
JD文本 → TF-IDF → LinearSVC → P(类别|JD)     ┐
                                             ├→ 0.7×点积 + 0.3×同类别 → 匹配分数
简历文本 → TF-IDF → LinearSVC → P(类别|简历) ┘
```

**直觉**：一份"数据分析师"简历和一份"数据分析师"JD，在 31 个类别上的预测概率分布高度相似（点积高）；若两者都被判定为 `data_analytics`（同类别奖励），匹配分更高。

**为什么 LinearSVC 优于朴素贝叶斯**：NB 假设特征独立，真实文本中"开发+后端+Java"强相关，独立性假设被破坏；LinearSVC（线性最大间隔）不依赖该假设，CV 从 0.704 提升到 0.763。

### 2.3 最优架构：A10 类别门控 + A5 技能精排

| 层 | 算法 | 作用 |
|---|---|---|
| 初筛 | **A10（本模型）** | 判断"简历属于哪类岗位"（31 类），A10 分数 < 0.15 的 JD 候选降权 70% |
| 精排 | **A5 技能加权** | 对候选 JD 做精细技能对比（精确/等价/相关映射，45/25/15/15 权重） |

**集成优势**：A10 负责拦截类别错配（如：开发简历 vs 财务 JD），A5 负责在同类别内精细排序。两者信息互补，缺一不可。

## 三、训练数据

### 3.1 数据来源

| 来源 | 数量 | 权重 |
|---|---|---|
| classified_records.jsonl（gold_candidate） | 1,000 条 | 2.0 |
| classified_records.jsonl（silver_a） | 2,313 条 | 1.5 |
| classified_records.jsonl（silver_b） | 8,325 条 | 1.0 |
| classified_records.jsonl（silver_c） | 4,297 条 | 0.3 |
| classified_records.jsonl（dev/test_candidate） | 1,000 条 | 2.0 |
| 合成简历（防领域偏移） | 62 条 | 3.0 |
| **总训练样本** | **16,997 条** | |

质量权重 = 来源基础权重 × 提取质量分（≥0.5），防止低质量数据污染模型。

### 3.2 类别分布（31 类）

| 类别 | 样本数 | 类别 | 样本数 |
|---|---|---|---|
| ecommerce_operations | 2,572 | sales_business_development | 1,683 |
| marketing | 1,425 | content_operations | 1,288 |
| data_analytics | 1,126 | human_resources | 813 |
| finance_accounting | 719 | product_management | 713 |
| artificial_intelligence | 619 | procurement_supply_chain | 540 |
| quality_management | 516 | hardware_electronics | 456 |
| customer_service | 375 | administration | 355 |
| financial_services | 349 | manufacturing_production | 347 |
| retail_hospitality | 341 | healthcare_pharma | 332 |
| software_development | 316 | it_operations_support | 264 |
| research_consulting | 225 | project_management | 222 |
| logistics_warehousing | 221 | general_management | 185 |
| construction_real_estate | 175 | education_training | 175 |
| design_creative | 161 | mechanical_electrical_engineering | 145 |
| other_uncertain | 127 | software_testing | 76 |
| legal_compliance | 74 | — | — |

## 四、评测结果

### 4.1 交叉验证（模型质量）

| 指标 | 朴素贝叶斯版 | **LinearSVC 版** |
|---|---|---|
| 5-fold CV 准确率 | 0.7040 (±0.0102) | **0.7630 (±0.0156)** |
| 类别数 | 31 | 31 |
| 训练样本数 | 16,997 | 16,997 |

### 4.2 简历类别识别（13 份基准简历，修复比较 bug 后的真实结果）

| 简历 | 声明标签 | 预测类别 | 结果 |
|---|---|---|---|
| baseline | 财务 | finance_accounting | ✅ |
| zhangmin_finance | 财务 | finance_accounting | ✅ |
| chendong_ds | 数据分析 | data_analytics | ✅ |
| liwei_dev | 开发 | software_development | ✅ |
| wangfang_mkt | 市场 | marketing | ✅ |
| zhaoxin_finance_ds | 财务数据分析 | data_analytics | ⚠️ 合理（复合背景） |
| sunhao_dev_ds | 开发 | data_analytics | ⚠️ 合理（复合背景） |
| liuna_hr | 人力资源 | human_resources | ✅ |
| chenming_exaggerated_dev | 开发 | software_development | ✅ |
| zhangli_vague_ds | 数据分析 | data_analytics | ✅ |
| liuxia_sales_tech | 销售 | sales_business_development | ✅ |
| huangjie_missing_critical | 财务 | finance_accounting | ✅ |
| zhaowei_fresh_grad | 财务 | finance_accounting | ✅ |

**11/13 直接命中**，另有 2 份属**复合背景**（"财务数据分析"被识别为 data_analytics、"开发+数据分析"被识别为 data_analytics），识别结果在语义上合理。

### 4.3 集成评测（关键结论，已固化进 train_a10.py）

| 方案 | 常规Top1 | 极限Top1 | 总体Top1 | MRR |
|---|---|---|---|---|
| 纯 A5（ARTIFEX 现用） | 0.875 | 0.600 | 0.769 | 0.855 |
| 纯 A10 (LinearSVC) | 0.750 | 0.600 | 0.692 | 0.789 |
| **A10 类别门控 + A5 精排** | **0.875** | **0.800** | **0.846** | **0.893** |

**结论**：

1. **A10+A5 集成全面超越纯 A5**：总体 Top1 +0.077、极限 Top1 +0.200、MRR +0.038
2. **极限场景提升最显著**：纯 A5 在 5 份极限简历上命中 3 份，集成后命中 4 份（+20 个百分点）——A10 的类别识别拦截了技能堆砌/跨域简历的干扰
3. 门控方式最可解释（规则简单、可调阈值）

### 4.4 版本迭代记录（诚实记录）

| 指标 | v1（朴素贝叶斯） | v2（LinearSVC） | **v3（修复后）** |
|---|---|---|---|
| CV 准确率 | 0.7040 | 0.7631 | **0.7630** |
| 基准极限 Top1 | 0.400 | 0.600 | **0.600** |
| 基准总体 Top1 | 0.615 | 0.692 | **0.692** |
| 简历类别识别 | 12/13（含 bug） | 13/13（含 bug） | **11/13（真实）** |
| 集成 A10+A5 总体 | — | 0.846 | **0.846** |

> v1/v2 的类别识别数字来自未修复的比较逻辑（英文 field 与中文 label 直接比较），实际恒为 ✗。v3 修复后得到真实数字 11/13。

## 五、为什么用 31 类而不是 4 类

1. **覆盖全面**：从电商运营到法务合规，覆盖真实世界所有岗位类型
2. **跨标签鲁棒**："财务数据分析师"在 4 类系统被迫归为"财务"或"数据分析"，在 31 类中自然落入 data_analytics
3. **可扩展**：新增类别只需追加训练数据，无需重新设计规则

## 六、历史落地建议

### 6.1 当时推荐架构（历史评测）

```
简历入库 → A10 类别识别（LinearSVC，31 类概率）
               ↓
         类别门控（A10 分数 < 0.15 的 JD 候选降权 70%）
               ↓
         A5 技能加权精排（对候选 JD 精细技能对比）
               ↓
         信度评分（credibility_score + 红牌检测）
               ↓
         面试问题生成（信息缺口驱动）
```

### 6.2 待优化方向

| 方向 | 说明 | 优先级 |
|---|---|---|
| 增加真实简历训练样本 | 目前仅 62 条合成简历，增至 500+ 条真实简历可进一步压缩领域偏移 | 高 |
| 门控阈值调参 | 在更大验证集上搜索最优 gate 阈值（当前 0.15） | 中 |
| 微调信度/面试模块 | 契约已就位，落地 credibility_score 与 interview_questions | 中 |
| 冻结人工 gold | 将 gold_candidate 的 1000 条经 review 确认后作为真值 | 中 |

## 七、复现方法

```bash
cd ARTIFEX/benchmarks/resume_matching
# 确保 classified_records.jsonl 在桌面（或用环境变量 ARTIFEX_CLASSIFIED_RECORDS 指定路径）
.venv/Scripts/python.exe src/train_a10.py
# 输出：results/results_a10_production.json
```

## 八、文件清单

| 文件 | 说明 |
|---|---|
| `src/train_a10.py` | 训练与评测流水线（LinearSVC，31 类模板生成，含集成评测） |
| `results/results_a10_production.json` | 完整评测结果（分数矩阵、类别预测、CV 指标、集成评测） |
| `docs/research/a10-production-model-report.md` | 本报告（即本文档） |

---

*报告版本：v3（修复类别比较 bug + LinearSVC + A10+A5 集成确认）*
*报告生成时间：2026-08-10*
*数据来源：classified_records.jsonl（16,935 条真实 JD 提取结果）*
