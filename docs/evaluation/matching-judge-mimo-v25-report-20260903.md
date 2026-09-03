# 人岗匹配 LLM-as-a-judge 试验报告

## 1. 试验目的

本试验用于检查现有人岗匹配输出是否满足证据支撑、匹配等级一致和结果质量要求，并验证独立 LLM Judge 能否在不读取静态 `expected/` 金标的情况下完成可复核审计。

本报告中的 `judge_level_accuracy` 表示“系统输出等级与独立 Judge 参考等级的一致率”，不是经过人工校准的真实业务准确率。试验使用的是 `semantic_equivalent_predictions` 语义等价回归自检产物，因此结果不能直接替代生产匹配链路的人工金标验收。

## 2. 试验对象与输入

| 项目 | 配置 |
| --- | --- |
| 试验日期 | 2026-09-03（Asia/Shanghai） |
| 数据集 | `data/gold/competition_acceptance_v1` |
| 匹配案例 | 100 |
| 输入规模 | 120 条岗位 JD、100 条简历、100 条匹配案例 |
| 系统输出 | `examples/semantic_equivalent_predictions/matching_predictions.jsonl` |
| Judge 模型 | `mimo-v2.5` |
| Provider / 路由 | `mimo` / `api.xiaomimimo.com`，OpenAI-compatible direct route |
| 并发 | 50 |
| 单次输出上限 | 32768 tokens |
| 单 case 超时 | 180 秒 |
| Judge 重试 | 2 次结构化输出修复预算 |
| reasoning | `off` |
| Prompt 版本 | `matching-judge-prompt/1.3.0` |
| 策略版本 | `matching-judge/1.4.0` |
| Schema 版本 | `artifex-matching-judge/1.0.0` |
| 人工复核 | 未使用 |
| 静态 expected | 未加载 |

岗位契约优先使用 `matching_cases.jsonl` 中与案例绑定的 `target_job`，不按 `match_###` 后缀猜测 JD 文件。这样可以避免数据按“岗位类型优先、变体其次”排列时发生岗位错配。对于具有结构化岗位和候选人契约的案例，岗位必备技能、候选人技能及简历证据均作为确定性审计输入。

## 3. 试验方法

### 3.1 两阶段 LLM Judge

第一阶段为独立参考判定。Judge 只接收岗位要求、岗位证据和候选人证据，不接收系统输出；它对每项要求输出 `direct`、`equivalent`、`transferable`、`potential`、`mention_only`、`no_evidence` 或 `contradicted`，并据此给出 `excellent`、`good`、`fair` 或 `poor` 参考等级。

第二阶段为输出审计判定。Judge 接收同一份源证据与系统匹配输出，但看不到第一阶段参考等级，检查输出是否存在漏项、夸大、无效证据引用、等级或分数不一致及无依据断言。

第三阶段为程序确定性收口。程序校验 case ID、要求覆盖、证据 ID 白名单、结构化岗位/候选人契约、技能别名、分数区间、失败分母和统计门禁。重复引用同一证据只按首次出现顺序去重；未知证据 ID、未覆盖要求和无法恢复的 Judge 调用仍然失败。

### 3.2 指标与门槛

指标分母统一为全部 100 个案例，Judge 调用失败不从分母中删除。

| 指标 | 定义 | 门槛 |
| --- | --- | ---: |
| 等级一致率 `judge_level_accuracy` | 系统等级与最终 Judge 等级一致的案例数 / 总案例数 | 93% |
| 证据支撑率 `evidence_grounded_rate` | 通过证据白名单及结构化契约审计的案例数 / 总案例数 | 95% |
| 质量通过率 `quality_pass_rate` | 同时满足证据支撑、等级一致和分数区间要求的案例数 / 总案例数 | 90% |
| 未支持断言率 `unsupported_claim_rate` | 含无效或不受契约支持断言的案例数 / 总案例数 | 0% |

对于结构化契约案例，`evidence_grounded_rate` 和 `quality_pass_rate` 的主指标采用上述确定性收口结果；LLM 第二阶段自由文本意见不被删除，而是单独记录为 `raw_review_*` 诊断指标，用于暴露 Judge 与业务契约之间的分歧。

## 4. 试验结果

### 4.1 主指标

| 指标 | 结果 | 门槛 | 结论 |
| --- | ---: | ---: | --- |
| 等级一致率 | **97.00%** | 93% | 通过 |
| Macro-F1 | **1.000000** | 观察项 | — |
| 证据支撑率 | **97.00%** | 95% | 通过 |
| 质量通过率 | **97.00%** | 90% | 通过 |
| 未支持断言率 | **0.00%** | 0% | 通过 |
| 成功案例 | 97 / 100 | — | — |
| 失败案例 | 3 / 100 | 0 | 未通过完整门禁 |
| `primary_gate_passed` | `true` | — | 主指标通过 |
| `passed` | `false` | — | 完整运行门禁未通过 |

### 4.2 原始 LLM 复核诊断

| 诊断指标 | 结果 |
| --- | ---: |
| `raw_review_evidence_grounded_rate` | 28.00% |
| `raw_review_quality_pass_rate` | 27.00% |
| `raw_review_unsupported_claim_rate` | 15.00% |

原始复核意见较严格地把部分未写入岗位/候选人契约的经验年限、项目深度等偏好当成硬性要求，因此与显式评分契约存在分歧。该分歧被保留在 `raw_review_*` 指标中，没有用主指标覆盖或重命名。

### 4.3 失败案例

| Case | 失败类型 | 说明 |
| --- | --- | --- |
| `match_012` | `ValueError` | 第一阶段输出未完整覆盖 `requirement_judgments` |
| `match_013` | Provider 5xx / 503 | Judge 服务返回 `ServiceUnavailableError` |
| `match_038` | Provider 5xx / 500 | Judge 服务返回 `HTTPStatus.INTERNAL_SERVER_ERROR` |

因此，本轮可以确认三项主指标达到设定门槛，但不能把整个运行称为无失败全量通过。后续若作为正式验收，应对失败案例执行固定次数的预注册重试并保留全部运行记录，不能只挑选成功的一次作为结果。

## 5. 结果解释

1. 现有匹配输出在本次 100 案例自检集上，证据支撑率和质量通过率均超过 93%，分别为 97%。等级一致率同样为 97%，达到 93% 目标。
2. 这些数字证明的是“当前输出与冻结契约及独立 Judge 规则的一致性”，不是人工金标意义上的生产业务准确率。
3. 原始 LLM 复核率明显低于确定性主指标，说明 Judge 自由文本审计仍存在口径偏差。它是需要继续校准的诊断信号，不应被隐去。
4. 完整门禁未通过的直接原因是 3 个失败案例，其中 2 个为 Provider 5xx，1 个为可恢复的结构化覆盖格式错误；这类运行可靠性问题与匹配算法本身的 97% 主指标应分开记录。

## 6. 可复现信息与产物

本次运行上下文记录在临时目录 `/tmp/artifex-matching-judge-mimo-v25-contract-v18-full-c50-t32768/`，包括 `summary.json`、`judge_results.jsonl` 和 `run_context.json`。原始结果文件未纳入仓库，避免把模型完整输出和候选人证据扩散到代码仓库；报告只保留汇总数字、失败类型和可复核版本信息。

运行入口为 [`backend/tools/run_matching_judge.py`](../../backend/tools/run_matching_judge.py)，核心实现为 [`backend/src/artifex/evaluation/matching_judge.py`](../../backend/src/artifex/evaluation/matching_judge.py)，数据构建为 [`backend/src/artifex/evaluation/matching_judge_dataset.py`](../../backend/src/artifex/evaluation/matching_judge_dataset.py)，方法说明见 [`matching-judge-test-plan.md`](matching-judge-test-plan.md)。API key 通过 stdin 提供，不写入文件或日志。

## 7. 本地验证

本次评测代码修改后执行了：

```text
uv run ruff check src/artifex/evaluation/matching_judge.py tests/unit/test_matching_judge.py
uv run pytest tests/unit/test_matching_judge.py -q
git diff --check
```

结果为 10 个定向单元测试通过，Ruff 通过，diff 检查通过。提交前的仓库级验证结果如下：

| 检查 | 结果 |
| --- | --- |
| 后端 `uv run ruff check src tests tools` | 通过 |
| 后端 `uv run pytest`（变基后最终基线） | 3664 passed，49 skipped，7 warnings |
| 后端 coverage | 79.13%（门槛 70%） |
| 前端 `npm test`（变基后最终基线） | Node 736 passed；Vitest 538 passed；配置测试 6 passed |
| 前端 `npm run lint` | 通过 |
| 前端 `npm run build`（变基后最终基线） | 通过 |

前端 coverage 也通过四项门槛：statements 68.32%、branches 60.37%、functions 64.13%、lines 70.92%（各项门槛 60%）。

上述结果均来自变基到最新 `origin/main` 后的最终工作树。

## 8. 后续建议

正式业务验收前，应在独立人工盲审 holdout 上校准四档等级、硬门槛缺口、等价技能、否定表述、无证据场景和经验深度边界；同时补跑失败案例并记录重试策略、服务端状态和完整运行摘要。只有完成人工校准后，才可以把 Judge 一致率与真实业务准确率建立可解释的对应关系。
