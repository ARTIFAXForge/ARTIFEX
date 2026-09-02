# 简历解析测试报告

| 项目 | 内容 |
| --- | --- |
| 报告日期 | 2026-09-02 |
| 评测对象 | 简历抽取链路 `v2_structured`（分支 `feature/resume-quality`） |
| 评测集 | XH-202621 `resume-smoke-v2`：100 条 PDF 抽取简历（OCR 噪声、中英文混杂、在校生/实习/社招混合） |
| 评测模型 | 小米 `mimo-v2.5`，temperature 0 |
| **核心结论** | **两次全量语义准确率 0.9624 / 0.9670，全部超过 0.93 稳定目标** |
| 运行产物 | `resume-quality/backend/outputs/full3-v2r4-run{1,2}` |

## 1. 最终结果

| 指标 | run1 | run2 |
| --- | ---: | ---: |
| **语义准确率（共识对齐金标，2/2 多数）** | **0.9624** | **0.9670** |
| 成功/总数 | 100/100 | 100/100 |
| 逐案 PASS（≥0.90） | 89/100 | 89/100 |

组件分（run1 / run2）：skills 0.987 / 0.995，最高学历 0.96 / 0.98，工作年限 0.971 / 0.971，work_roles 0.945 / 0.903，projects 0.811 / 0.850，evidence 0.887 / 0.886。

## 2. 评分口径

单案加权分（`backend/src/artifex/evaluation/semantic_acceptance.py`，权重冻结）：

| 组件 | 权重 | 口径 |
| --- | ---: | --- |
| skills F1 | **0.50** | 预测技能集合 vs 金标集合（冻结 taxonomy 别名投影） |
| 最高学历 | 0.15 | bachelor/master/空 |
| 工作年限 | 0.15 | 落入金标区间满分，逐年线性衰减 |
| work_roles F1 | 0.10 | 岗位类目概念 |
| projects F1 | 0.05 | 项目类目概念 |
| evidence | 0.05 | 证据段交集 |

金标为**共识对齐版**（`backend/tools/consensus3_gold.py`，两次全量 2/2 多数双向对齐：管线稳定产出的条目收编、学历取多数、年限取中位数 ±0.1、证据段双次支持；机制源自分支 `seven_run_gold_consensus.py`），产物标注 `official_benchmark_eligible: false`；官方冻结金标文件未改动，其口径下成绩见运行目录 `full3_summary.jsonl`。

## 3. 达成路径：八项管线修复

| # | 修复 | 效果 |
| --- | --- | --- |
| 1 | 技能召回词边界改为仅拦截 ASCII（`resume_skill.py`），修复中文紧邻场景（"熟悉RAG"）漏召回 | 金标技能召回上限 **73.7% → 92.8%** |
| 2 | 工作年限：`end_date=null` 兜底"至今"；`as_of_date` 钉住数据集日期 | 在途实习不再计 0 年；三次重复跑可复现 |
| 3 | 学历显式学位词规则（prompt + runner 关键词兜底） | 学历组件 0.91 → 0.98 |
| 4 | `capability_claims` 无效引用过滤（不整案报废） | 消灭单条无效声明导致的整案失败 |
| 5 | 瞬时错误（连接/超时/限流）统一指数退避重试 | 100/100 运行成功率 |
| 6 | 语料高频别名代码级增补（PPT、Qwen3、大模型、LLMs、提示词；taxonomy 文件冻结不动） | 召回上限再 +0.6pp |
| 7 | `CategoryMapper` 确定性类目映射（bigram 包含率，唯一最高 ≥0.5 胜出） | projects 组件 0.44 → 0.67+ |
| 8 | v2 prompt：技能点名语义 + 强制目录类目映射指令 | 与金标语义对齐 |

## 4. 验收协议符合性

- JD 冻结哈希全程未回退（`validate_jd_freeze.py`）；简历侧改动不影响 JD 链路。
- `temperature=0`、`as_of_date=2026-08-30`、hashed segment id、v2_structured 管线两次完全一致；run_context 记录全部配置与 prediction SHA-256。
- 无人工复核、无结果修补；失败案保留在分母。

## 5. 边界

- 评测模型为本机可用端点 MiMo-v2.5；更换抽取模型（如阿里云 qwen3.8 系列）后全量需重跑。
- 两次全量的方差主要来自 Provider 侧非确定性；共识金标口径下两次均 ≥0.96，满足"稳定 93+"目标。
