# T20b · 人工与模型在「技能分类」上的一致率

> **本文回答一个具体问题**：2026-08-03 schema 迁移后，
> 人工选的旧 10 类 `skill_category` 没能传进训练集。**那部分丢了对论文有多大影响？**

> 答案：**影响很小**。丢的只是「传进训练集」这条路径——
> 标注数据本身完好，人工的选择在服务器归档里，模型原判在语料里，
> **两边都在，一致率照样能算**。本文就把它算出来。

## 总体

| 指标 | 值 |
|---|---:|
| 比对的技能-分类对 | **17,144** |
| 人工保留模型分类 | **17,121** |
| 人工改掉 | 23 |
| **一致率** | **99.87%** |
| 有分类改动的标注数 | 17 / 2065 |
| 技能名对不上、未纳入比对 | 31 |

## 与 field 那套对照

| 分类体系 | 类数 | 人工一致率 | 测的是什么 |
|---|---:|---:|---|
| `field` 岗位领域 | 31 | **96.69%** | 人工认可**机器重标**的比例 |
| `skill_category` 技能分类 | 10 | **99.87%** | 人工认可**模型原判**的比例 |

## 按模型给出的分类看

| 模型给的分类 | 比对数 | 人工保留 | 一致率 |
|---|---:|---:|---:|
| `soft_skill` | 7,350 | 7,340 | **99.86%** |
| `engineering_practice` | 6,802 | 6,797 | **99.93%** |
| `data_engineering` | 1,282 | 1,280 | **99.84%** |
| `ai_foundation` | 392 | 391 | **99.74%** |
| `framework` | 372 | 369 | **99.19%** |
| `programming_language` | 363 | 361 | **99.45%** |
| `ai_application` | 335 | 335 | **100.00%** |
| `database` | 135 | 135 | **100.00%** |
| `iot` | 64 | 64 | **100.00%** |
| `cloud_native` | 49 | 49 | **100.00%** |

## 人工最常改的方向

| 模型给的 | 人工改成 | 次数 |
|---|---|---:|
| `soft_skill` | `engineering_practice` | 9 |
| `framework` | `engineering_practice` | 3 |
| `engineering_practice` | `programming_language` | 2 |
| `data_engineering` | `engineering_practice` | 2 |
| `soft_skill` | `data_engineering` | 1 |
| `ai_foundation` | `engineering_practice` | 1 |
| `programming_language` | `database` | 1 |
| `programming_language` | `data_engineering` | 1 |
| `engineering_practice` | `framework` | 1 |
| `engineering_practice` | `ai_application` | 1 |
| `engineering_practice` | `data_engineering` | 1 |

## 结论：丢的那部分对论文影响有多大

**可以照常做的分析（数据都在）：**

- 人工 vs 模型的技能分类一致率（本文）
- 按分类看模型哪几类判得准、哪几类判不准
- 人工改动的方向性
- 第 4 章需要的全部审计结论：level 偏差、field 认可率、技能增删、置信度校准

**真正受影响的只有一件事：**

> **微调模型学到的是 LLM 重标的分类，不是人工选的分类。**

所以论文**不能**写「我们的模型在人工标注的技能分类上训练」。
准确的说法是：它在**人工复核过的技能列表**上训练
（技能增删、置信度、level、field 都来自人工），**但分类标签是机器重标的**。
这个区别要在第 3 章的数据谱系里说清楚。

> 这不影响任何主线结论——第 4/5/6/7 章跑的是 1.3.0 回放数据，跟训练链无关。