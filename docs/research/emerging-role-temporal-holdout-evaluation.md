# 新兴岗位发现 · 真实历史时间留出评测

> [!NOTE]
> 链路状态更新：该报告针对的「分析发现」链（含 evaluate.py、llm_refine.py 与 benchmark 脚本）已于 2026-09-04 下线删除；其中的算法评测结论对定向生成链复用的分析算法（pipeline.py）仍有历史参考价值。

> 评测日期：2026-09-01；分析版本 `emerging-role-discovery/1.5`（生产纯函数管线）
>
> 抽取：生产 job-extraction profile（`configs/llm.json`：mimo-v2.5，temperature=0，Prompt 1.3.3 / Schema 1.3.0）
>
> 脚本：`backend/tools/benchmark_emerging_temporal_holdout.py`（prepare / extract / evaluate 三阶段）
>
> 原始产物：`outputs/emerging-temporal-holdout/`（`temporal_report.json|md`、`records_w1.jsonl`、`records_w2.jsonl`、`build_state.jsonl`）

## 一、动机

合成留出集 F1=0.955 的说服力依赖合成假设；70 条真实 JD 评审式 golden 的正例只有 3 条。
本评测补第三类证据：**按真实发布日期划分历史窗与留出窗**，检验「历史窗中通过新颖度门禁的
组合，是否在未来的真实市场里持续出现」。

## 二、数据与协议

- 语料：OfferIO `offerio_work.json`（5,523 条真实招聘记录，含平台 `publishDate`）。
  取技术类（技术 / 研发>算法 / 算法>技术类 / 研发技术类 / 量产技术类）、正文 ≥240 字符、
  去重后按发布月分窗。
- 历史窗 W1：2025-07、2026-03、2026-04 发布，全量 **90** 条（该时段技术类去重全量）。
- 留出窗 W2：2026-06 发布，**142** 条 = 「算法>技术类 63 + 研发>算法 9 + 技术 10」全量
  + 「研发技术类」分层抽样 60。
- 两窗共 232 条 JD 全部经生产抽取链路成功抽取（W1 90/90，W2 142/142，temperature=0）。
- 仅用 W1 画像运行 `run_discovery`（clean_soft_skills=True，默认阈值），得到候选；
  W2 作为「未来市场」只用于检验。
- **第一版设计缺陷（已修正并记录）**：初版 W2 按总量随机抽样 120 条，领域构成与 W1 错位
  （W1 76% 为 AI 类，W2 56% 为硬件/制造类），实体化对比无效。修正为 W2 按类别分层抽样，
  且实体化只在**同领域**内计算。

## 三、实体化口径

对候选 c（核心技能 = 候选聚合的 required 技能集，≥2 个），统计留出窗中

- 同领域岗位 d（`field` 与候选 field_hint 相同），
- 其 required 技能集覆盖 c 核心技能的比例 ≥ 1/3（宽松档）与 ≥ 1/2（严格档）

的岗位数。**实体化率按候选计**（簇级均值）：获得至少 1 个同领域覆盖岗位的候选占该组候选
总数之比。

对照组：

1. **未通过门控的多成员簇**：对 W1 直接 `cluster_listings`（0.35 / title 0.35），规模 2–5、
   过半成员 required 的技能 ≥2，且不属于候选的簇；核心技能取「过半成员 required」。
2. **同领域随机岗位组**：与每个候选同领域、同规模，从 W1 同领域池随机抽取（seed 202621，
   每候选 200 轮），核心技能聚合规则同上。

## 四、结果（2026-09-01 快照）

| 组 | 簇数 | 实体化率（≥1/3） | 实体化率（≥1/2） | 平均最大覆盖率 |
| --- | ---: | ---: | ---: | ---: |
| 新颖候选（通过门控） | 3 | **0.2385** | 0.0064 | 0.296 |
| 未通过门控的多成员簇 | 17 | 0.0265 | 0.0094 | 0.355 |
| 同领域随机岗位组（200 轮/候选） | – | 0.4071 | 0.3746 | – |

候选明细（同领域岗位数 / ≥1/3 覆盖岗位数 / ≥1/2 覆盖岗位数 / 最大覆盖率）：

| 候选（field） | 新颖度 | 同领域 | ≥1/3 | ≥1/2 | 最佳覆盖 |
| --- | ---: | ---: | ---: | ---: | ---: |
| 深圳-大模型算法工程师（文心一言）(artificial_intelligence) | 0.722 | 78 | 6 | 1 | 0.556 |
| 上海-Java 研发工程师 (software_development) | 1.000 | 5 | 2 | 0 | 0.333 |
| 北京-网络系统工程师 (it_operations_support) | 1.000 | 0 | 0 | 0 | 0.000 |

W1 聚类：17 个非候选多成员簇 + 3 个候选；无链式过度合并。

## 五、解读与边界

1. **门禁的相对价值**：通过新颖度门禁的候选，其在两个月后真实市场中的同领域存续
   （0.239）显著高于未通过门控的多成员簇（0.027）。「大模型算法工程师」组合在 78 个
   同领域未来岗位中获得 6 个 ≥1/3 覆盖、1 个过半覆盖。
2. **随机组不是「及格线」**：随机组以主流泛化组合为主（Python/机器学习等），其高存续
   （0.407）是主流技能天然持续出现的平凡结果；该对照只说明「泛化组合易存续」，
   不构成对候选的否定，也不应作为绝对水平排名依据。
3. **规模局限**：历史窗 90 条、候选仅 3 个、单一来源（OfferIO）、留出窗仅一个月。
   「网络系统工程师」候选在留出窗同领域岗位为 0，无法检验。因此本实验用于
   **门禁相对价值的方向性验证**，不外推为市场发现率。
4. **诚实记录**：初版设计（W2 随机抽样、跨领域比较）的实体化率为 0.0，属于构成错位
   导致的无效对比，不是方法失败的证据；修正后重跑。两次运行的产物均保留在
   `outputs/emerging-temporal-holdout/`。

## 六、复现

```bash
cd backend
uv run python tools/benchmark_emerging_temporal_holdout.py --phase prepare --secondary-sample 60
uv run python tools/benchmark_emerging_temporal_holdout.py --phase extract --concurrency 30
uv run python tools/benchmark_emerging_temporal_holdout.py --phase evaluate --null-rounds 200
```

抽取阶段需要 `.env` 的 LLM 配置可解析；若 `.env` 中的 `ARTIFEX_LLM_*_PROFILE` 与
`configs/llm.json` 不一致，可用同名环境变量覆盖（如 `ARTIFEX_LLM_JOB_EXTRACTION_PROFILE=job-extraction`）。
