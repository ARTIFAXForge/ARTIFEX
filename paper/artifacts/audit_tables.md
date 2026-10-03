# 专家复核审计结果表（T20）

> 由 `scripts/build_audit_tables.py` 生成，数据源：Label Studio 服务器归档 + 语料快照。

> ⚠️ **口径说明（2026-10-02）**：本表以全部 2,065 条标注为分母。其中 414 条经 API 批量提交、不是在界面里逐条提交的，
> 其 `review_status` 不可靠（105 条标为 modified 却与预测完全相同），`lead_time` 是程序写入的固定值（合计约 9.1 小时）。
> **论文主口径用界面提交的 1,651 条**（累计工时 74.1 小时）；两种口径的逐项对照见 `annotation_provenance.md` 第三节——
> 除通过率（表 3）外，所有结论不变。
> 表 4 的「系统性高估资历」需改写，见 `level_definition.md`。
> 表 6 的「技能项新增 402 / 删除 95」已被 `skill_omission.md` 的 107 / 41 取代（旧数被 35 条空预测虚高）。

## 表 1 · 标注投入

| 指标 | 值 |
|---|---|
| 标注记录数 | **2065** |
| 标注员人数 | **5** |
| 累计工时 | **83.2 小时 ≈ 10.4 人天** |
| 单条耗时 中位 / 均值 | 45 秒 / 145.0 秒 |
| 时间跨度 | 2026-07-25 ~ 2026-08-02（8 个工作日） |

## 表 2 · 覆盖率（按数据档位）

| dataset_type | 已标注 / 总数 | 覆盖率 |
|---|---|---|
| `silver_b` | 1 / 8325 | 0.0% |
| `hard_case` | 1062 / 4297 | 24.7% |
| `silver_a` | 0 / 2313 | 0.0% |
| `gold_candidate` | 1002 / 1000 | 100.2% |
| `test_candidate` | 0 / 600 | 0.0% |
| `dev_candidate` | 0 / 400 | 0.0% |

## 表 3 · 四档审核结论

| review_status | 条数 | 占比 |
|---|---:|---:|
| `modified` | 1456 | 70.5% |
| `approved` | 512 | 24.8% |
| `rejected` | 69 | 3.3% |
| `uncertain` | 28 | 1.4% |

## 表 4 · 抽取模型的资历判定偏差 ⭐

`level` 被人工修改 **313** 次（占 15.2%）。

**降级 241 次 vs 升级 34 次，比值 ≈ 7.09 : 1** —— 抽取模型系统性高估岗位资历。

| 修改方向 | 次数 |
|---|---:|
| `intermediate` → `junior` | 155 |
| `junior` → `intern` | 33 |
| `senior` → `intermediate` | 23 |
| `intermediate` → `senior` | 17 |
| `intermediate` → `intern` | 15 |
| `None` → `junior` | 14 |
| `senior` → `expert` | 12 |
| `None` → `intermediate` | 10 |
| `senior` → `junior` | 8 |
| `None` → `senior` | 7 |
| `expert` → `senior` | 5 |
| `None` → `expert` | 3 |

## 表 5 · 机器领域重标的人工认可率 ⭐

抽取模型只有 6 个领域码可选，其中 5 个不在最终 31 类目录里；随后由另一模型全量重标。人工复核对重标结果的认可情况（n = 2027）：

| | 条数 | 占比 |
|---|---:|---:|
| 保留重标结果（认可） | **1960** | **96.69%** |
| 改掉（不认可） | 67 | 3.31% |

被改掉的去向（前 10，**无集中模式**，说明不是系统性错误）：

| 重标给的 | 人工改成 | 次数 |
|---|---|---:|
| `None` | `financial_services` | 21 |
| `hardware_electronics` | `manufacturing_production` | 3 |
| `other_uncertain` | `manufacturing_production` | 3 |
| `None` | `research_consulting` | 3 |
| `sales_business_development` | `construction_real_estate` | 3 |
| `None` | `education_training` | 2 |
| `artificial_intelligence` | `data_analytics` | 2 |
| `None` | `customer_service` | 2 |
| `ecommerce_operations` | `None` | 2 |
| `content_operations` | `artificial_intelligence` | 2 |

## 表 6 · 各字段被修改的标注数

| 字段 | 被改标注数 | 占比 |
|---|---:|---:|
| `level_confidence` | 481 | 23.3% |
| `normalized_title_confidence` | 422 | 20.4% |
| `overall_confidence` | 387 | 18.7% |
| `level` | 313 | 15.2% |
| `field_confidence` | 120 | 5.8% |
| `field` | 105 | 5.1% |
| `normalized_title` | 101 | 4.9% |
| 技能集合 | 137 | 6.6% |
| 证据 | 558 | 27.0% |

技能项变化：新增 **402** 项，删除 **95** 项。

## 表 7 · 标注员标记的问题类型

| issue_type | 次数 |
|---|---:|
| `other` | 140 |
| `level` | 115 |
| `job_title` | 52 |
| `skill_false_positive` | 36 |
| `skill_missing` | 34 |
| `field` | 33 |
| `requirement_type` | 22 |
| `evidence_range` | 20 |
| `raw_jd_quality` | 7 |

---

> ⚠️ **局限**：6 个标注项目全部设 `maximum_annotations = 1`，
> 实际重叠标注仅 4 条，**无法计算标注者间一致性（Cohen's κ）**。
> 补救见任务清单 T6。