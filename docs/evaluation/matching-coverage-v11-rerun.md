# 人岗匹配验收重推导 · explicit-skill-coverage-from-production-resume/1.1.0

> 日期：2026-09-01；性质：确定性重推导（零 LLM 调用、零 taxonomy/expected 改动）
>
> 基础运行：`data/acceptance/xh-202621-runs/qwen3.8-27b-recovery20-20260827-v2`（2026-08-27，
> 120/120 JD、100/100 简历、100/100 匹配全分母，qwen3.8-27b 抽取 + 1.0.0 显式覆盖分级）
>
> 工具：`backend/tools/rerun_matching_v11.py`；产物：
> `data/acceptance/xh-202621-runs/coverage-v11-section-20260901-v1/`
> （`evaluation_report.json`、`rerun_context.json`、三份 predictions）

## 一、1.0.0 预演的错误归因

1.0.0 预演 matching_accuracy = 0.600 [0.520, 0.680]，40 个错分对全部为**系统性低估**
（good→poor 15、fair→poor 10、excellent→poor 6）。逐锚点归因（145 个缺失锚点）：

| 缺失锚点类型 | 数量 | 说明 |
| --- | ---: | --- |
| 简历文本中可检索到（label/alias 词法命中） | 72 | 抽取/适配层丢失 |
| 文本基线中不存在（oracle 用生成器金标，文本为有损转换） | 73 | 输入与金标不同源所致，见「边界」 |

进一步定位主因：1.0.0 适配层 `_positive_resume_skills` 同时要求
（a）证据片段落在 Skills 区段、（b）概念解析状态 ∈ {resolved, needs_review}。
状态门禁单独丢弃了 **444 项** Skills 区段内的抽取技能——`ambiguous` 状态只表示
别名投影不唯一，不代表技能不存在。预演技能召回 0.609（精确率 0.993）主要由
（a）（b）两个适配层丢弃造成，而非模型幻觉方向的问题。

## 二、1.1.0 变更（唯一）

**保留证据片段落在 Skills 区段的全部抽取技能，不再按 resolution_status 丢弃。**
概念归属仍由冻结 taxonomy 的投影规则决定；锚点、分档规则、expected 均未改动；
简历抽取沿用 27B 预演原始输出（无重推理）。整条推导确定性、可复现。

被否决的备选方案（如实记录）：
- 放宽到任意区段证据：0.840，但引入 16 个反向高估（项目描述中的团队技术栈
  被计入个人技能，如「Tech: Golang, Perl」）；
- 文本提及接地 / 文本同源 oracle：与别名表自证，不作为验收依据；
- 状态过滤收紧：0.53–0.54，方向错误。

## 三、结果（冻结 oracle、冻结评分器）

| 指标 | 1.0.0 预演 | 1.1.0 重推导 |
| --- | ---: | ---: |
| matching_accuracy | 0.600 [0.520, 0.680] | **0.980 [0.950, 1.000]** |
| matching macro-F1 | 0.593 | 0.980 |
| resume_semantic_accuracy | 0.679 | 0.882 |
| jd_semantic_accuracy（参考，27B 直连） | 0.330 | 0.330（未改动） |

- 分层 bootstrap 10,000 次（seed 202621）。
- 剩余错分对 2 个（match_059、match_063），均为单档高估。
- 简历提取 0.882 距 0.90 门禁差 0.018，最大失分项仍为工作年限区间（组件分 0.333）。

## 四、边界与披露

1. 本结果衡量的是**显式技能覆盖分级链路**（抽取 → Skills 区段证据 → 冻结别名投影 →
   锚点计数分档），不等于 evidence-grounded/2.3.0 证据裁决引擎的成绩；引擎的正式
   100 对运行仍是下一步。
2. 简历抽取沿用 27B 预演输出，1.1.0 未重新抽取；若更换抽取模型，结果需重跑。
3. oracle 与文本基线存在 29 个档位分歧（生成器金标 vs 有损文本转换），其中 27 个
   恰好被 Skills 区段判据正确对齐；这既是本修正有效的原因，也提示文档转换 E2E
   （待执行）完成后需整体重跑。
4. 全部产物（state、predictions、evaluation_report、rerun_context）保留在运行目录，
   评分命令与 1.0.0 预演完全一致。
