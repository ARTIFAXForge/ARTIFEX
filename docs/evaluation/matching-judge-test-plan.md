# 人岗匹配 LLM-as-a-judge 评测方案

## 目标

对系统实际产生的人岗匹配输出做证据级审计，并把匹配等级的一致率设为
93% 门禁。这里的 `judge_level_accuracy` 是“系统等级与独立 Judge 参考等级的一致率”，
不是在没有人工校准时就可以对外宣称的业务准确率。

方案不读取 `expected/`，也不把静态 gold 注入提示词。岗位、简历和系统输出均按不可信数据
处理；候选人证据只通过输入中存在的 `evidence_segment_id` 引用。对于 matching input，
`target_job` 中的版本化必备/加分技能与场景契约优先于按 `match_###` 后缀猜测 JD 文件，
避免岗位类型优先、变体其次的数据排列造成错误拼接；运行上下文记录实际使用的岗位来源。
Judge 调用失败、输出缺失、无效证据引用都保留在分母中。

## 两阶段判定

1. 独立参考判定：Judge 只看到岗位要求、岗位证据和候选人证据，逐项输出
   `direct / equivalent / transferable / potential / mention_only / no_evidence / contradicted`，
   再给出 `excellent / good / fair / poor`。
2. 输出审计判定：另一个独立 prompt 只审查同一份源证据和系统输出，检查漏项、夸大、无效
   引用、等级/分数一致性和无依据断言；它看不到第一阶段的参考等级。
3. 程序确定性收口：校验 case ID、要求覆盖、证据 ID 白名单、无效引用、失败分母和统计
   门禁，不把 Judge 的自由文本直接当作准确率。若 matching input 提供结构化岗位/候选人
   契约，则同时逐项校验 compact 的 matched/missing 技能是否属于岗位、是否出现在候选人
   契约及简历证据中；LLM 审计原始意见保留为 `raw_review_*` 诊断指标。Judge 重复引用
   同一证据时按首次出现顺序归一化，重复本身不改变证据集合；不存在的证据 ID 仍然失败。

`evidence_grounded_rate` 门槛为 95%，`quality_pass_rate` 门槛为 90%，无效/未支持断言率
必须为 0；结构化契约存在时这三项以确定性收口为准，同时输出
`raw_review_evidence_grounded_rate`、`raw_review_quality_pass_rate` 和
`raw_review_unsupported_claim_rate`，不能用收口指标掩盖 LLM 审计分歧。任一 Judge 调用
失败都会使 run 不通过。

## 运行

在 `backend/` 目录执行完整评测：

```bash
uv run python tools/run_matching_judge.py \
  --dataset-dir ../data/gold/competition_acceptance_v1 \
  --predictions ../data/gold/competition_acceptance_v1/examples/semantic_equivalent_predictions/matching_predictions.jsonl \
  --output-dir ../artifacts/evaluation/matching-judge/run-<id>
```

输出包括：

- `judge_results.jsonl`：每个 case 的两阶段结果、引用校验、耗时、token 用量和失败原因；
- `summary.json`：93% 主等级门禁及其他确定性指标；其中
  `primary_gate_passed` 与完整 `passed` 分开记录，后者还要求证据、质量和失败率门槛全部通过；
- `run_context.json`：输入文件 hash、subject 算法版本、Judge 模型/路由和
  `expected_gold_loaded=false`。

`--limit` 只用于开发诊断，不能作为正式 holdout 运行参数。正式运行应使用完整冻结集合，
并保存 `run_context.json` 与输出文件；调 prompt 或匹配算法时使用独立校准集，最终 holdout
只在方案锁定后运行一次。不能通过删掉困难样本、修改分母或把结果反馈给 reference pass
来提高门禁。

## 结果边界

这套实现能把“93%+”变成可执行、可复核的验收条件，但不能诚实地保证真实运行一定达到
93%。如果要把 Judge 一致率升级为正式业务准确率，还需要在冻结 holdout 上先做人工盲审
校准（至少覆盖四个匹配等级、硬门槛缺口、等价技能、否定表述和无证据场景），记录
人工-Judge 一致性，再报告人工校准后的结果。当前合成数据上的旧版显式技能覆盖产物仍是
回归/自检证据，不应被这套 LLM Judge 结果覆盖或重新命名为生产 evidence-grounded 准确率。
