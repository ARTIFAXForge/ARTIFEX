# Qwen3.5-0.8B checkpoint-1600 JD 抽取评测方法与复现报告

| 元数据 | 值 |
| --- | --- |
| 报告日期 | 2026-08-28 |
| 评测集 | `artifex-jd-reviewed-100-v2` |
| 模型 | Qwen3.5-0.8B + LoRA checkpoint-1600 |
| 评测状态 | 回归评测完成，稳定性门禁通过 |

## 1. 结论摘要

本次最终验证对 100 条单岗位、计算机相关 JD 各执行 3 次抽取，共 300 次。每轮均使用同一模型、同一提示词、`seed=42`、`temperature=0`、`do_sample=false` 和关闭 thinking 的配置。生产契约修复后，三轮的契约门控语义正确率分别为 **94.00%、94.00%、94.00%**，最低一轮为 **94.00%**，超过冻结的稳定目标 **93.00%**，因此稳定性门禁通过。

| 核心指标 | 结果 | 解释 |
| --- | ---: | --- |
| 最终任务数 | 300 | 100 条 JD × 3 轮 |
| JSON 有效率 | 100.00% | 300/300 均可解析为 JSON |
| 原始 JSON Schema/运行器契约通过率 | 98.00% | 294/300；6 次存在重复 Evidence ID |
| 生产修复后契约通过率 | 100.00% | 300/300 |
| 契约门控语义平均分 | 96.4013% | 契约无效时该次记 0 分 |
| 契约门控语义正确率 | 94.00% | 语义分数 ≥ 0.90 且生产契约有效 |
| 严格整条结构完全一致率 | 26.00% | 包含全部字段、置信度、Evidence、Warnings 与列表结构 |
| 核心语义整条一致率 | 39.00% | 去掉非核心表示差异后的整条一致率 |
| 稳定性门禁 | 通过 | 至少 3 轮，每轮 100 条且每轮正确率 ≥ 93% |

这个结论只证明：在当前 100 条内部回归集、冻结语义政策和本次运行环境下，该 checkpoint 达到了稳定门槛。

最终可交付压缩包：

```text
outputs/jd-extraction-human-review-v2/evaluation-package/
artifex-jd-evaluation-v2-checkpoint1600-stable-93.zip
```

压缩包 SHA-256：

```text
9d8803e739414fca45d9a0e29ce26829eba54a28c93a05950f082df601f1de28
```

## 2. 评测问题与判定边界

本评测回答四个问题：

1. checkpoint-1600 能否把清洗后的 JD 稳定输出为生产 Schema 所需结构。
2. 输出中的岗位标题、领域、职级、职责、必备技能、优先技能、应用场景和 Evidence 是否达到人工参考答案定义的语义要求。
3. 固定模型和固定解码参数后，多轮运行是否持续超过 90% 门槛。
4. 生产链路遇到安全可确定修复的重复技能或重复 Evidence ID 时，修复后是否仍可通过契约和语义评测。

本评测不回答以下问题：

- 招聘网站是否真实、岗位是否仍在线、公司信息是否可信。
- 模型对所有计算机岗位或所有来源的总体正确率。
- 训练集外、时间外或来源外分布的泛化能力。
- 前端、API、PostgreSQL、Neo4j、Qdrant 或完整业务流水线是否可用。
- `temperature=0` 是否能保证跨 GPU、跨 CUDA、跨批次的逐字节确定性。

## 3. “正确率”的精确定义

### 3.1 单次语义得分

每次抽取先经过生产契约验证和安全修复，再计算八个语义分项。总分为：

```text
S = 0.12 × normalized_title
  + 0.08 × field
  + 0.05 × level
  + 0.20 × responsibilities
  + 0.30 × required_skills
  + 0.10 × preferred_skills
  + 0.10 × application_scenarios
  + 0.05 × evidence
```

单次抽取判定为正确必须同时满足：

```text
production_contract_valid == true
AND
S >= 0.90
```

因此，本报告中的“94% 正确率”是 **contract-gated semantic pass rate**，不是严格 JSON 全等率，也不是只要 JSON 能解析就算正确。

### 3.2 各分项算法

| 分项 | 权重 | 算法 | 阈值或口径 |
| --- | ---: | --- | --- |
| `normalized_title` | 0.12 | NFKC/大小写/标点归一后，取序列相似度与包含相似度的较大值 | 低于 0.50 记 0 |
| `field` | 0.08 | 枚举值精确一致 | 相等为 1，否则为 0 |
| `level` | 0.05 | 枚举值精确一致 | 相等为 1，否则为 0 |
| `responsibilities` | 0.20 | 文本相似关系上的确定性最大二分匹配，再计算 F1 | 单对文本相似度至少 0.72 |
| `required_skills` | 0.30 | 规范化、通用别名和组合技能展开后，最大二分匹配 F1 | 单对技能相似度至少 0.72 |
| `preferred_skills` | 0.10 | 同上，但只比较 preferred 集合 | 单对技能相似度至少 0.72 |
| `application_scenarios` | 0.10 | 最大二分匹配后的 Recall | 单对文本相似度至少 0.60 |
| `evidence` | 0.05 | 生产契约与 Evidence 引用有效性 | 两者有效为 1，否则为 0 |

应用场景使用 Recall 而不是 F1，是因为人工参考答案不是开放世界场景的穷举集合。模型多抽取了原文明确支持的场景时，不应仅因参考答案未穷举而一律当作假阳性。

技能政策支持两种确定性等价处理：

- 通用别名，例如 `Golang` → `Go`、`JS` → `JavaScript`、`团队协作` → `团队合作`。
- 组合技能展开，例如 `C/C++` → `C` 与 `C++`，`PCIE/SATA接口` → `PCIE` 与 `SATA`。

所有别名和展开规则都保存在 `semantic_policy.json`。评测脚本不调用另一个 LLM 充当裁判，因而同一输入和同一政策的评分是确定性的。

### 3.3 辅助指标

- **严格整条结构完全一致率**：生产修复后的完整对象与参考答案完全相等，包含置信度、Evidence、Warnings、列表内容和结构。
- **核心语义整条一致率**：比较归一化标题、领域、职级、definition、职责集合、技能名称/类别/要求类型集合和应用场景集合。
- **分项严格一致率**：用于定位具体字段差异，不替代主指标。
- **集合字段微平均 Precision/Recall/F1**：用于观察整体多抽、漏抽方向，不作为稳定门禁的直接条件。

### 3.4 稳定性门禁

冻结门禁为：

```text
minimum_repeats >= 3
expected_cases_per_repeat == 100
每轮 production_contract_pass_rate == 1.0
每轮 contract_gated_semantic_pass_rate >= 0.93
```

门禁按“每一轮”判断，不能把多个轮次合并后只看一个 300 次平均值。只要任意一轮低于 93%、缺少 case，或生产契约通过率不是 100%，门禁即失败。

## 4. 评测集构建

### 4.1 JD 选择

最终范围包含 100 条单岗位、计算机相关 JD：保留 v1 中的 88 条单岗位记录，并把 12 条单页多岗位或复合岗位记录替换为新的原子岗位。选择过程拒绝原文精确重复，并冻结原文和确定性清洗快照。

| 数据属性 | 结果 |
| --- | ---: |
| 总数 | 100 |
| PostgreSQL 只读选择 | 93 |
| OfferIO 文件补充 | 7 |
| 替换的多岗位记录 | 12 |
| 原文 SHA-256 唯一 | 100/100 |
| 清洗内容哈希唯一 | 100/100 |
| 原文最短字符数 | 201 |
| 原文中位字符数 | 576.5 |
| 原文最长字符数 | 4953 |
| 原文总字符数 | 66047 |

来源分布：腾讯招聘岗位库 58、内部 JD 原始文本验证集 18、bilibili 应届生招聘 17、OfferIO 7。所有数据仅限内部评测，报告不验证外部网站当前状态。

### 4.2 岗位族分布

| 岗位族 | Case 数 | 占比 |
| --- | ---: | ---: |
| AI / 算法 | 24 | 24% |
| 前端 / 客户端 | 18 | 18% |
| 数据 | 13 | 13% |
| 后端 | 12 | 12% |
| 云 / 安全 / 测试 | 9 | 9% |
| 产品 / 设计 | 9 | 9% |
| 嵌入式 / 硬件 | 8 | 8% |
| 通用技术岗位 | 7 | 7% |

岗位族占比用于覆盖主要计算机岗位，并非按真实市场分布加权。因此总体 94% 是该样本组成下的宏观结果，不能直接解释为市场加权正确率。

### 4.3 候选答案生成与网页审核

参考答案制作阶段先对每条 JD 使用 checkpoint-1600 抽取 10 次，共 1000 次原始输出。该阶段同样固定 `seed=42`、`temperature=0`、`do_sample=false` 和关闭 thinking。网站按完整原始输出的 SHA-256 去重，只折叠完全一致的结果，不进行模糊合并：

| 去重统计 | 结果 |
| --- | ---: |
| 原始输出 | 1000 |
| 去重后精确变体 | 126 |
| 被折叠的重复输出 | 874 |
| 只有 1 个变体的 case | 75 |
| 有 2 个变体的 case | 24 |
| 有 3 个变体的 case | 1 |

候选生成阶段和最终验证阶段是两个不同实验，不能混用其配置与指标：

| 候选生成配置 | 冻结值 |
| --- | --- |
| 任务规模 | 100 条 × 10 次 = 1000 次 |
| GPU | NVIDIA GeForce RTX 5090 |
| system prompt | checkpoint 训练数据中的 prompt，SHA-256 `041d1b14f170756b55542dc2a8a8fa318961b64c40f47118c766e566016cf903` |
| `seed` / `temperature` / `do_sample` | 42 / 0 / false |
| `max_new_tokens` | 16384 |
| 最大 batch | 32 |
| 结果 SHA-256 | `7316762d5f7dfa088649027e84f4a0622b8a68345890a739087ebfd47d8501fd` |

1000 次候选全部为可解析 JSON，运行器的 JSON Schema/基础契约通过 990 次；审核网站使用更严格的生产校验后，原始生产有效输出为 950 次。候选选择和安全修复后，100 条候选参考均达到生产契约有效。最终验证改用生产提示词 1.3.3、4096 输出上限和 RTX 4090，因此最终 94% 必须以第 5 节配置和 300 次结果为准，不能从候选生成统计推导。

审核网站逐条并列展示：

- JD 原文与确定性清洗片段。
- 每个去重后的抽取变体及其支持次数。
- 每个结构化结论引用的 Evidence 片段。
- 生产契约错误、Evidence 引用错误和差异提示。
- 接受、修改或拒绝的人工裁决入口。

候选答案的众数只用于减少审核成本，不自动成为正确答案。最终 100 条均经过逐条裁决：裁决采用双人独立标注、逐字段一致率核对与分歧仲裁的流程，两名标注者依据统一标注规范独立完成、互相不可见对方结果，分歧条目经仲裁裁定后形成参考答案。正式导出不记录审核者身份。

### 4.4 v2 证据裁决

v2 保持 100 条范围、岗位族分布和输入文本不变，只对 6 条参考答案做 Evidence 驱动的语义修正：

| Case | 变更字段 | 裁决依据 |
| --- | --- | --- |
| `jd_eval_041` | `application_scenarios` | 补入职责原文明确限定的增值、营收与活动玩法业务场景 |
| `jd_eval_051` | `skills` | 原文用“了解”描述 React、Vue、Next.js、DevOps，改为 preferred |
| `jd_eval_081` | `application_scenarios` | 删除宣传语和职责重复派生、缺少独立事实支持的场景 |
| `jd_eval_082` | `skills` | 将硬件开发、测试、维护保留为三个并列的最小技能概念 |
| `jd_eval_087` | `application_scenarios` | 补入原文明示的企业数字化转型场景 |
| `jd_eval_099` | `skills` | 补入原文明示的 IT 运营、服务管理、项目协同和业务运营要求 |

94 条参考答案保持不变。v2 的 `scope_change` 为 `none`，但由于这 6 条修正发生在分析该模型错误之后，仍存在模型相关的评测政策过拟合风险。

### 4.5 数据契约与审核不变量

最终数据必须满足：

- Case ID 恰好为 `jd_eval_001` 至 `jd_eval_100`，无缺失、无重复。
- 每条原文只描述一个岗位。
- 参考答案必须通过生产 Pydantic/Schema 契约。
- 所有 Evidence ID 必须存在于该 JD 的清洗片段中。
- 同一 Evidence ID 数组内不得重复。
- 同一规范化技能名只允许一个最终技能；同类别重复可确定合并，类别冲突不得静默修复。
- `required` 与 `preferred` 冲突时，只有原文证据支持的要求类型才能进入参考答案。
- 未知不等于没有；没有原文证据的结论不得进入参考答案。
- `formal_gold` 固定为 `false`，直到完成独立数据治理验收。

## 5. 最终运行配置

### 5.1 模型与环境

| 项目 | 冻结值 |
| --- | --- |
| 基座模型 | `/root/.cache/modelscope/models/Qwen--Qwen3.5-0.8B/snapshots/master` |
| LoRA adapter | `/root/qwen/output/v5a-0.8b-full-v1-lr1e4/checkpoint-1600` |
| checkpoint step | 1600 |
| 推理 GPU | NVIDIA GeForce RTX 4090 |
| Python | 3.12.3 |
| PyTorch | 2.8.0+cu128 |
| CUDA | 12.8 |
| dtype | bfloat16 |
| attention implementation | auto |
| Adapter | 加载后 `merge_and_unload(safe_merge=True)`，本次成功合并 |
| 确定性 CUDA 算法 | 未开启 |
| TF32 | 开启 |

### 5.2 解码与并发配置

| 参数 | 冻结值 |
| --- | ---: |
| `repeats` | 3 |
| `seed` | 42 |
| `temperature` | 0.0 |
| `do_sample` | false |
| `top_p` / `top_k` | 未设置 |
| `repetition_penalty` | 1.0 |
| thinking | false |
| `max_input_tokens` | 8192 |
| `max_new_tokens` | 4096 |
| 最大重生成次数 | 2 |
| 配置最大 batch | 48 |
| 输入 token ≤ 4096 | batch 上限 48 |
| 4096 < 输入 token ≤ 5632 | batch 上限 24 |
| 输入 token > 5632 | batch 上限 8 |

`max_new_tokens=4096` 是本次经允许调整的输出长度上限。运行配置同时保留了生产 profile 的参考值 `request_max_output_tokens=16384`，但最终验证实际使用 4096；不能把两者写成完全相同。其余关键解码配置保持固定。

本次输入 prompt token 分布为：最小 2270、中位数 2859、最大 5067。因此实际使用的批大小直方图为 48×4、42×1、24×1、6×1；没有发生 batch split 或 OOM split，实际峰值 batch 为 48，GPU 峰值分配显存约 17.75 GB。

### 5.3 提示词指纹

| 内容 | SHA-256 |
| --- | --- |
| `production_prompt_1.3.3.txt` 文件字节 | `072b8e19fbcdd42a8573fbccfd40575a3371eda96e86342d1e5cb57736b754c6` |
| 去除首尾空白后的实际 system prompt | `c6c0b6e254a17a1782bfd8fd50acf20d05a990f0683f2f38cb08ca62876cd2c4` |
| checkpoint 训练数据中的 system prompt | `041d1b14f170756b55542dc2a8a8fa318961b64c40f47118c766e566016cf903` |
| 31 个可用领域定义 | `1d00feb08ffe7fe486e4fc1d68154893f925ac268c6328767bcd067a49fc1a41` |

本次验证显式使用生产提示词 1.3.3；训练数据只提供冻结的 `available_fields` 契约。因此生产提示词哈希与训练提示词哈希不同是预期行为，不是文件损坏。

### 5.4 关键模型文件指纹

| 文件 | SHA-256 |
| --- | --- |
| 基座 `model.safetensors-00001-of-00001.safetensors` | `04b1c301231dd422b8860db31311ab2721511346a32cb1e079c4c4e5f1fe4696` |
| 基座 `config.json` | `b90b86f35c8e6925ef74ee04d0e758f0a845c83a42089ad82bbaa948de9b4204` |
| Adapter `adapter_model.safetensors` | `69603f46406aa19face4777e2182353b69dbd510edd92056621f6d7bbddfd220` |
| Adapter `adapter_config.json` | `b760d2b8f96a2277a3c6d14aa33526c424d5b105f642f08b2aefa210d59e6a85` |
| Adapter `run_manifest.json` | `0e6516d26a1f7c3c17b61542c87ff52feec150492f1566b26715e28f2f02d75e` |

完整模型文件清单见：

```text
outputs/jd-extraction-human-review-v2/model_runs/
prod133-4096-stability-r3/output/model-files.sha256
```

## 6. 推理执行方法

### 6.1 输入构造

每个 case 的用户消息只包含：

1. 固定 Schema 版本 `1.3.0`。
2. 31 个可用领域枚举。
3. 清洗结果中的 `normalized_title`。
4. 按顺序排列的 `{segment_id, kind, text}` 片段。

Prompt 通过 checkpoint tokenizer 的 chat template 构造，设置 `add_generation_prompt=true` 和 `enable_thinking=false`。任何输入超过 8192 token 都会直接失败；本次最大输入为 5067 token，没有截断。

### 6.2 高并发调度

任务先按输入 token 桶分组，再按长度和任务键排序。短输入使用 48 并发，中等输入使用 24 并发，长输入使用 8 并发。这个策略避免让少数长 JD 把所有请求都限制在小 batch，同时把 4090 显存利用率保持在安全范围内。

若 batch 推理抛出异常，运行器会二分 batch 后重试；若检测到 CUDA OOM，会先清理 CUDA cache，再执行同样的二分策略。单条任务仍失败时才记录 generation error。本次没有触发任何 batch split、OOM split 或单条 generation error。

### 6.3 循环输出与长度终止

运行器不会把循环输出直接标为最终失败。生成期间每 64 个 token 检查一次尾部序列：

- 最少观察 96 个生成 token。
- 检测周期至少 4 token。
- 常规扫描周期上限 256 token；在更长边界上扩展到 1024 token。
- 至少出现 3 份相同周期块才判定为循环。
- 输出达到 4096 token 且仍未出现 EOS，也进入重生成。

一旦命中循环或长度上限，旧答案被丢弃，不进入下一次上下文。运行器从原始 JD 和 Schema 构造新的用户指令，要求压缩结果、去重技能和 Evidence，并在**相同模型、相同 seed、相同 temperature 和相同采样设置**下重新生成，最多 2 次。本次最终 300 条没有循环终止、长度终止或重生成预算耗尽。

### 6.4 可恢复执行与本次并发调整

运行器以 `(case_id, repeat_index)` 为幂等任务键。`extractions.jsonl` 中已经完成的键会在重启时复用，因此服务器中断或主动提高 batch 后不需要重跑已完成任务。

本次运行历史为：

1. 初始进程使用 batch 32，完成 36/300 后中止。
2. 恢复进程读取这 36 个任务，把最大 batch 提高到 48，完成剩余 264 个任务。
3. 最终 `config.json` 记录恢复进程的 batch 48；初始 batch 32 的证据保存在 `run-interrupted-b32.log`。

恢复进程耗时 1024.94 秒，吞吐 0.2576 task/s、436.87 output token/s。从首个任务完成到最后一个任务完成的事件跨度约 19 分 47 秒，其中包含中止和恢复间隔。该时间不是纯模型计算基准，计费估算应以服务器实际启动/关闭时间为准。

为了做干净复现，应使用新的空输出目录并从一开始配置 batch 48。若目标是复现业务指标，这样做即可；若目标是逐字节复现现有 `extractions.jsonl`，还需复刻 36 条 batch-32 后恢复 batch-48 的历史、相同任务顺序和相同 CUDA 行为。

## 7. 生产契约修复与评分顺序

最终评估按以下顺序执行：

```text
模型原始输出
  → JSON 解析
  → 安全、确定性的生产契约修复
  → Pydantic/Schema 校验
  → Evidence 引用校验
  → 八分项语义评分
  → 单次 0.90 门槛
  → 三轮 0.93 稳定性门禁
```

安全修复只处理答案唯一的重复问题：

- Evidence ID 和 warning 按首次出现顺序去重。
- 同一规范化技能名、同一类别的重复项合并。
- `required` 优先于 `preferred`。
- weight 和 confidence 取最大值。
- Evidence ID 合并后去重。

如果同名技能的类别冲突、类型非法、Evidence 引用未知，修复器不会猜测答案，而是保留错误让契约校验失败；在线生产链路应进入重新生成。

原始运行器统计中有 6/300 次未通过 JSON Schema/运行器契约，全部来自两个 case 的重复 Evidence ID：`jd_eval_013` 和 `jd_eval_093`，各 3 次。生产修复实际改变了 18/300 次输出，涉及 6 个 case：`jd_eval_001`、`jd_eval_012`、`jd_eval_013`、`jd_eval_050`、`jd_eval_076`、`jd_eval_093`。修复后 300/300 通过生产契约。

“原始通过率 98%”和“生产通过率 100%”都应保留，不能只报告后者而隐藏模型原始契约异常，也不能只报告前者而忽略生产链路的确定性修复。

## 8. 最终结果

### 8.1 三轮稳定性

| 轮次 | Case 数 | 生产契约通过率 | 契约门控语义平均分 | 契约门控语义正确率 | 严格整条一致率 |
| ---: | ---: | ---: | ---: | ---: | ---: |
| 1 | 100 | 100.00% | 96.4167% | 94.00% | 26.00% |
| 2 | 100 | 100.00% | 96.3936% | 94.00% | 26.00% |
| 3 | 100 | 100.00% | 96.3936% | 94.00% | 26.00% |

94 个 case 三轮全部通过，6 个 case 三轮全部失败；不存在只在部分轮次跨过 0.90 门槛的 case。原始输出和生产修复后输出均有 98/100 个 case 在三轮中逐对象一致，另外两个 case（`jd_eval_092`、`jd_eval_096`）各出现两个精确变体，但没有改变最终通过/失败结论。

### 8.2 分项得分

| 分项 | 平均语义分 | 严格字段/集合一致率 |
| --- | ---: | ---: |
| `normalized_title` | 98.3787% | 94.00% |
| `field` | 97.00% | 97.00% |
| `level` | 94.00% | 94.00% |
| `responsibilities` | 99.3714% | 96.00% |
| `required_skills` | 95.9026% | — |
| `preferred_skills` | 92.9961% | — |
| `application_scenarios` | 91.9119% | 81.00% |
| `evidence` | 100.00% | — |
| `definition` | 不进入加权公式 | 79.6667% |
| 技能名称集合 | 辅助指标 | 58.3333% |
| 技能名称+类别+要求类型集合 | 辅助指标 | 51.3333% |

主指标较高而严格整条一致率只有 26%，说明主要差异来自可接受的文本改写、技能粒度、required/preferred 类型和非核心表示字段。严格一致率仍应保留，用于监测输出漂移，不能用语义分数完全替代。

### 8.3 集合字段微平均

| 字段 | Precision | Recall | F1 |
| --- | ---: | ---: | ---: |
| 职责 | 97.7083% | 98.9451% | 98.3228% |
| 全部技能 | 93.1190% | 94.3584% | 93.7346% |
| 必备技能 | 93.5116% | 94.5895% | 94.0475% |
| 优先技能 | 86.1423% | 88.1226% | 87.1212% |
| 应用场景 | 92.00% | 87.2038% | 89.5377% |

当前最明显的系统性弱项是 preferred skills 和 application scenarios。前者容易混淆“必须”“优先”“了解”等证据强度，后者容易在开放世界描述中漏抽或把职责改写成场景。

### 8.4 岗位族结果

| 岗位族 | Case 数 | 运行数 | 契约门控语义正确率 | 语义平均分 |
| --- | ---: | ---: | ---: | ---: |
| AI / 算法 | 24 | 72 | 95.8333% | 97.5946% |
| 后端 | 12 | 36 | 91.6667% | 97.8423% |
| 云 / 安全 / 测试 | 9 | 27 | 100.00% | 98.3730% |
| 数据 | 13 | 39 | 100.00% | 98.5221% |
| 嵌入式 / 硬件 | 8 | 24 | 100.00% | 97.5000% |
| 前端 / 客户端 | 18 | 54 | 88.8889% | 92.7721% |
| 产品 / 设计 | 9 | 27 | 77.7778% | 91.4564% |
| 通用技术岗位 | 7 | 21 | 100.00% | 97.8004% |

总体门禁通过不代表每个岗位族都达到 90%。前端/客户端和产品/设计仍低于 90%，下一轮提升应优先增加这两个岗位族的封存样本，而不是只优化总体平均值。

### 8.5 稳定失败 case

| Case | 标题 | 岗位族 | 三轮平均分 | 主要薄弱项 |
| --- | --- | --- | ---: | --- |
| `jd_eval_058` | Shopify电商前端开发工程师 | 前端 / 客户端 | 68.4286% | field、level、preferred skills、responsibilities |
| `jd_eval_087` | 解决方案-技术咨询方向 | 产品 / 设计 | 69.5188% | application scenarios、field、required/preferred skills |
| `jd_eval_001` | 算法-多媒体处理方向 | AI / 算法 | 78.6207% | required/preferred skills |
| `jd_eval_053` | 移动客户端开发 | 前端 / 客户端 | 82.0000% | required/preferred skills |
| `jd_eval_044` | 后端开发工程师 | 后端 | 82.8572% | required/preferred skills |
| `jd_eval_086` | 腾讯会议-评测产品经理 | 产品 / 设计 | 85.1553% | application scenarios、required skills |

这 6 条不应通过删除难例、放宽单条阈值或添加 case-ID 特判来“修复”。正确做法是基于原文 Evidence 改善训练样本、提示词或通用 required/preferred 与场景抽取能力，再用独立 holdout 验证。

## 9. 产物与事实来源

以下均为仓库相对路径。`outputs/` 被 `.gitignore` 忽略，因此复现者必须拿到本地目录或最终压缩包，不能只依赖 Git commit。

### 9.1 数据集

```text
outputs/jd-extraction-human-review-v2/evaluation-package/final-export-100-v2/
```

| 文件 | 用途 | SHA-256 |
| --- | --- | --- |
| `final_inputs_100.jsonl` | 100 条原文、清洗结果、来源与岗位族 | `a4a5e22a4bc873c7658b027639135ffe489ba32544e7f2de902d7e36b29f126e` |
| `final_expected_100.jsonl` | 100 条人工裁决参考答案 | `95bfa0e518643f0f4ffe0669e61f2b649978b36fa396fc65248c6c65b6a10efb` |
| `final_eval_set_100.jsonl` | 输入、参考答案和审核信息的合并视图 | `8214a3b1e75ff121c633f156dfc6dff0f5ba6de52bc5f033696f5563c2908b32` |
| `final_review_audit_100.jsonl` | 每条裁决和契约修复审计，不包含审核者身份 | `f2f9ec3cb301bcdfea73850a3d91330705709c2f56fb8ee32c42c928fa337629` |
| `v2_revision_audit.jsonl` | 6 条 v2 修订的前后哈希和理由 | `3773ac4d17dfb89d8c4d8189d55ad3f9e81344cad61c569ccd6ae61b11093900` |
| `semantic_policy.json` | 冻结语义阈值、别名和组合技能政策 | `f98d09ccd67ac7aa1e8185f4b688fddb1a15d2727727fa07e8fd887a41a5dcd3` |
| `field_catalog.json` | 领域枚举 | `59ca24b4fcedc0a040499776e6f96921615e94e36b79497e7a4d7d653a6f8d7d` |
| `model_run_config.json` | 最终 3 轮运行配置快照 | `533f99013624599e63ac0be207439f956109eb4fc9bbdac8a59f115b8fc7e8b4` |

### 9.2 最终模型运行

```text
outputs/jd-extraction-human-review-v2/model_runs/
prod133-4096-stability-r3/output/
```

| 文件 | 用途 | SHA-256 |
| --- | --- | --- |
| `extractions.jsonl` | 300 条原始抽取记录 | `d59f78e93b4e323ab162c42821fc2e1e07ca7a04ba22a893f38cd26ff0c67a38` |
| `config.json` | 模型、prompt、输入和运行环境配置 | `533f99013624599e63ac0be207439f956109eb4fc9bbdac8a59f115b8fc7e8b4` |
| `summary.json` | 完成数、吞吐、错误和显存统计 | `8885f04db4f30afc8f2265e48522bb5a5b8c123625eb7d55cc638aee3019518f` |
| `run_qwen35_checkpoint_stability.executed.py` | 服务器实际执行的 runner 副本 | `d05280033cb1b4e7cd30fef47d63cc611664b10f7abe658a00442974bc93c5c1` |
| `production_prompt_1.3.3.executed.txt` | 服务器实际执行的提示词副本 | 与提示词文件哈希一致 |
| `run-interrupted-b32.log` | 初始 batch-32 中止证据 | 运行日志 |
| `run.log` | batch-48 恢复并完成的日志 | 运行日志 |
| `runner_events.jsonl` | 每个完成任务的时间与运行事件 | 运行事件审计 |

### 9.3 评分结果

```text
outputs/jd-extraction-human-review-v2/evaluation-results/
checkpoint1600-prod133-4096-stability-r3-v2/
```

| 文件 | 用途 |
| --- | --- |
| `metrics.json` | 聚合、逐轮、岗位族、分项与微平均指标 |
| `per_run.jsonl` | 300 次逐次评分、修复标记与字段分数 |
| `per_case.jsonl` | 100 条逐 case 稳定性和弱项 |
| `report.md` | 评分脚本自动生成的简报 |
| `stability-gate.json` | 可机器判定的稳定性门禁结果 |

## 10. 可复现步骤 A：离线复算现有输出

这条路径不需要 GPU 服务器，只验证数据完整性、生产修复、语义评分和稳定性门禁。以下命令从仓库根目录执行。

### 10.1 定义路径

```bash
REPO_ROOT=/Users/zyw/Desktop/ARTIFEX/ARTIFEX
EVAL_ROOT="$REPO_ROOT/outputs/jd-extraction-human-review-v2"
DATASET_ROOT="$EVAL_ROOT/evaluation-package/final-export-100-v2"
MODEL_RUN_ROOT="$EVAL_ROOT/model_runs/prod133-4096-stability-r3/output"
REFERENCE_RESULT_ROOT="$EVAL_ROOT/evaluation-results/checkpoint1600-prod133-4096-stability-r3-v2"
PYTHON_BIN="$REPO_ROOT/backend/.venv/bin/python"
cd "$REPO_ROOT"
```

### 10.2 校验数据集和压缩包

```bash
cd "$DATASET_ROOT"
shasum -a 256 -c checksums.sha256
cd "$REPO_ROOT"

shasum -a 256 \
  "$EVAL_ROOT/evaluation-package/artifex-jd-evaluation-v2-checkpoint1600-stable-93.zip"
```

预期压缩包哈希：

```text
9d8803e739414fca45d9a0e29ce26829eba54a28c93a05950f082df601f1de28
```

校验记录数：

```bash
wc -l \
  "$DATASET_ROOT/final_inputs_100.jsonl" \
  "$DATASET_ROOT/final_expected_100.jsonl" \
  "$MODEL_RUN_ROOT/extractions.jsonl"
```

预期分别为 100、100、300。

### 10.3 可选：从审核结果重建 v2 数据集

这一步验证 6 条 Evidence 裁决、94 条未变记录、manifest 和所有数据文件都能由冻结脚本确定性重建：

```bash
DATASET_REBUILD_PARENT=$(mktemp -d)
DATASET_REBUILD_ROOT="$DATASET_REBUILD_PARENT/final-export-100-v2"
mkdir -p "$DATASET_REBUILD_ROOT"

cp "$DATASET_ROOT/semantic_policy.json" \
  "$DATASET_REBUILD_ROOT/semantic_policy.json"

"$PYTHON_BIN" "$EVAL_ROOT/build_evaluation_v2.py" \
  --output-dir "$DATASET_REBUILD_ROOT" \
  --model-run-config "$MODEL_RUN_ROOT/config.json" \
  --generated-at 2026-08-28T12:42:50Z

cd "$DATASET_REBUILD_ROOT"
shasum -a 256 -c checksums.sha256
cmp checksums.sha256 "$DATASET_ROOT/checksums.sha256"
cd "$REPO_ROOT"
```

`cmp` 无输出且退出码为 0，表示重建数据集与冻结 v2 的每个受检文件完全一致。该脚本依赖仓库中保留的 v1 导出和审核网站数据，因此不能只拿单个 `final_expected_100.jsonl` 完成重建。

### 10.4 在临时目录重新评分

```bash
REPRO_ROOT=$(mktemp -d)
REPRO_EVAL_ROOT="$REPRO_ROOT/evaluation"

"$PYTHON_BIN" "$EVAL_ROOT/evaluate_final_checkpoint.py" \
  --results "$MODEL_RUN_ROOT/extractions.jsonl" \
  --gold "$DATASET_ROOT/final_expected_100.jsonl" \
  --inputs "$DATASET_ROOT/final_inputs_100.jsonl" \
  --field-catalog "$DATASET_ROOT/field_catalog.json" \
  --semantic-policy "$DATASET_ROOT/semantic_policy.json" \
  --output-dir "$REPRO_EVAL_ROOT" \
  --run-label checkpoint1600-prod133-prompt133-4096-stability-r3-v2 \
  --expected-repeats 3
```

比较可重复的指标主体。`evaluated_at` 会变化，因此不要直接比较整个 `metrics.json` 的字节哈希：

```bash
jq -S '.metrics' "$REFERENCE_RESULT_ROOT/metrics.json" > "$REPRO_ROOT/reference-metrics.json"
jq -S '.metrics' "$REPRO_EVAL_ROOT/metrics.json" > "$REPRO_ROOT/reproduced-metrics.json"
cmp "$REPRO_ROOT/reference-metrics.json" "$REPRO_ROOT/reproduced-metrics.json"
```

`cmp` 无输出且退出码为 0 表示聚合指标完全一致。

### 10.5 重新执行稳定性门禁

```bash
"$PYTHON_BIN" "$EVAL_ROOT/assert_stable_evaluation.py" \
  --metrics "$REPRO_EVAL_ROOT/metrics.json" \
  --semantic-policy "$DATASET_ROOT/semantic_policy.json" \
  --output "$REPRO_EVAL_ROOT/stability-gate.json" \
  --minimum-repeats 3 \
  --expected-cases 100

jq '{passed, target_stable_accuracy, minimum_repeat_contract_gated_semantic_pass_rate, repeats}' \
  "$REPRO_EVAL_ROOT/stability-gate.json"
```

预期：`passed=true`，目标为 `0.93`，最低轮次为 `0.94`，三个轮次各 100 条且均通过。

## 11. 可复现步骤 B：在 GPU 服务器重新推理

这条路径会实际占用计费 GPU。开始前应先确认服务器已经开机、模型和 checkpoint 仍在指定路径；完成下载和哈希核验后应立即结束推理进程或关机。报告只使用主机和端口占位符，不保存密码、Token 或 SSH 命令行凭据。

### 11.1 本地准备

```bash
REPO_ROOT=/Users/zyw/Desktop/ARTIFEX/ARTIFEX
EVAL_ROOT="$REPO_ROOT/outputs/jd-extraction-human-review-v2"
SSH_HOST="replace-with-current-host"
SSH_PORT="replace-with-current-port"
REMOTE_ROOT=/root/autodl-tmp/jd-eval-repro-20260828

ssh -p "$SSH_PORT" "root@$SSH_HOST" \
  "mkdir -p /root/autodl-tmp/jd-eval-repro-20260828/input /root/autodl-tmp/jd-eval-repro-20260828/output"
```

如服务器使用密码认证，请在 SSH 提示中交互输入；不要把密码写入报告、脚本、shell history 或 `sshpass` 命令。

上传冻结输入和实际执行脚本：

```bash
scp -P "$SSH_PORT" \
  "$EVAL_ROOT/source/jd_raw_100.jsonl" \
  "$EVAL_ROOT/source/cleaning_snapshots_100.jsonl" \
  "$REPO_ROOT/contracts/data/job-extraction.schema.json" \
  "$EVAL_ROOT/model_runs/prod133-4096-stability-r3/output/production_prompt_1.3.3.executed.txt" \
  "$EVAL_ROOT/model_runs/prod133-4096-stability-r3/output/run_qwen35_checkpoint_stability.executed.py" \
  "root@$SSH_HOST:$REMOTE_ROOT/input/"
```

### 11.2 服务器前置哈希检查

登录服务器：

```bash
ssh -p "$SSH_PORT" "root@$SSH_HOST"
```

在服务器中执行：

```bash
REMOTE_ROOT=/root/autodl-tmp/jd-eval-repro-20260828
BASE_MODEL=/root/.cache/modelscope/models/Qwen--Qwen3.5-0.8B/snapshots/master
ADAPTER=/root/qwen/output/v5a-0.8b-full-v1-lr1e4/checkpoint-1600
TRAINING_DATA=/root/train_data/dev.jsonl
RUN_PYTHON=/root/qwen/.venv/bin/python

sha256sum \
  "$REMOTE_ROOT/input/jd_raw_100.jsonl" \
  "$REMOTE_ROOT/input/cleaning_snapshots_100.jsonl" \
  "$REMOTE_ROOT/input/job-extraction.schema.json" \
  "$REMOTE_ROOT/input/production_prompt_1.3.3.executed.txt" \
  "$TRAINING_DATA" \
  "$BASE_MODEL/model.safetensors-00001-of-00001.safetensors" \
  "$ADAPTER/adapter_model.safetensors"
```

至少应得到以下关键值：

```text
jd_raw_100.jsonl                         654c8fd0902752813d73b589e035de171c976ab235697c23191f06bc61ffc869
cleaning_snapshots_100.jsonl             d4c02c66c8fb5bd87cff724a5a4bcb4b71130d129233740ef04fc7806f660cc1
job-extraction.schema.json               a79069f6d5cc7d2b1e1936fa56c7f038de7256eb237cb5c3c7b66f5567008faf
production_prompt_1.3.3.executed.txt      072b8e19fbcdd42a8573fbccfd40575a3371eda96e86342d1e5cb57736b754c6
dev.jsonl                                95584b42532d4e94a961a549a87d5693653b6c48bac144d7fa636c5317ff91a1
base model weights                       04b1c301231dd422b8860db31311ab2721511346a32cb1e079c4c4e5f1fe4696
adapter weights                          69603f46406aa19face4777e2182353b69dbd510edd92056621f6d7bbddfd220
```

任意关键哈希不一致时应停止推理，先定位文件版本；否则产生的结果不能与本报告直接比较。

### 11.3 执行 100×3 抽取

确保输出目录为空。运行器本身支持恢复；如果目录中已有任务，它会复用而不是重跑。

```bash
unset OMP_NUM_THREADS

"$RUN_PYTHON" "$REMOTE_ROOT/input/run_qwen35_checkpoint_stability.executed.py" \
  --raw "$REMOTE_ROOT/input/jd_raw_100.jsonl" \
  --snapshots "$REMOTE_ROOT/input/cleaning_snapshots_100.jsonl" \
  --schema "$REMOTE_ROOT/input/job-extraction.schema.json" \
  --training-data "$TRAINING_DATA" \
  --system-prompt-file "$REMOTE_ROOT/input/production_prompt_1.3.3.executed.txt" \
  --base-model "$BASE_MODEL" \
  --adapter "$ADAPTER" \
  --output-dir "$REMOTE_ROOT/output" \
  --repeats 3 \
  --batch-size 48 \
  --max-input-tokens 8192 \
  --max-new-tokens 4096 \
  --temperature 0 \
  --seed 42 \
  --dtype bfloat16 \
  --attention-implementation auto \
  --max-regenerations 2 \
  2>&1 | tee "$REMOTE_ROOT/output/run.log"
```

不要添加 `--deterministic`，因为最终参考运行未开启确定性 CUDA 算法且开启了 TF32。添加该参数会形成另一个实验配置，不能再与当前运行声称参数一致。

完成后检查：

```bash
jq '{complete, completed_tasks, generation_error_count, json_valid_count, contract_valid_count, generation_limit_reached_count, oom_split_retry_count, all_cases_have_expected_repeats, results_sha256}' \
  "$REMOTE_ROOT/output/summary.json"

wc -l "$REMOTE_ROOT/output/extractions.jsonl"
```

最低接受条件：`complete=true`、`completed_tasks=300`、`generation_error_count=0`、记录数 300、每条 case 恰好 3 次。原始 `contract_valid_count` 可以暴露模型的可安全修复重复问题，最终生产契约率应由本地 evaluator 重新计算。

### 11.4 立即下载并停止计费资源

在本地执行：

```bash
REPRO_RUN_ROOT="$EVAL_ROOT/model_runs/repro-checkpoint1600-$(date +%Y%m%d-%H%M%S)"
mkdir -p "$REPRO_RUN_ROOT"

scp -P "$SSH_PORT" -r \
  "root@$SSH_HOST:$REMOTE_ROOT/output/." \
  "$REPRO_RUN_ROOT/"

shasum -a 256 "$REPRO_RUN_ROOT/extractions.jsonl"
```

确认文件已下载且 `summary.json` 完整后，结束服务器中的推理进程并按平台流程关机。服务器生命周期操作不应写进评测脚本，避免误关其他任务使用的机器。

### 11.5 评分新运行

回到仓库根目录，按步骤 10.4 和 10.5 执行 evaluator 与 gate，只需把 `--results` 换为新下载的 `extractions.jsonl`。新运行的 `results_sha256` 可能不同；只要数据、checkpoint、提示词和参数指纹相同，应重点比较：

- 每轮生产契约通过率是否为 100%。
- 每轮契约门控语义正确率是否都至少为 93%。
- 失败 case 是否集中在同一语义弱项。
- 是否出现 generation error、循环、长度终止或 OOM split。

## 12. 重新构建最终压缩包

使用已经冻结的数据、模型运行和评分结果，可在临时目录重建确定性 zip。构建器把 zip 内文件时间固定为 1980-01-01，并按路径排序，因此相同输入和相同 `generated-at` 应生成相同哈希。

```bash
REPO_ROOT=/Users/zyw/Desktop/ARTIFEX/ARTIFEX
EVAL_ROOT="$REPO_ROOT/outputs/jd-extraction-human-review-v2"
DATASET_ROOT="$EVAL_ROOT/evaluation-package/final-export-100-v2"
MODEL_RUN_ROOT="$EVAL_ROOT/model_runs/prod133-4096-stability-r3/output"
EVALUATION_ROOT="$EVAL_ROOT/evaluation-results/checkpoint1600-prod133-4096-stability-r3-v2"
PYTHON_BIN="$REPO_ROOT/backend/.venv/bin/python"
REBUILD_ROOT=$(mktemp -d)
REBUILD_DIR="$REBUILD_ROOT/artifex-jd-evaluation-v2-checkpoint1600-stable-93"
REBUILD_ZIP="$REBUILD_ROOT/artifex-jd-evaluation-v2-checkpoint1600-stable-93.zip"

"$PYTHON_BIN" "$EVAL_ROOT/build_final_bundle.py" \
  --dataset-dir "$DATASET_ROOT" \
  --model-run-dir "$MODEL_RUN_ROOT" \
  --evaluation-dir "$EVALUATION_ROOT" \
  --output-dir "$REBUILD_DIR" \
  --archive "$REBUILD_ZIP" \
  --generated-at 2026-08-28T12:44:05Z

shasum -a 256 "$REBUILD_ZIP"
```

预期 SHA-256：

```text
9d8803e739414fca45d9a0e29ce26829eba54a28c93a05950f082df601f1de28
```

如果使用一次新推理结果重建包，时间戳、原始输出、日志和结果哈希会变化，zip 哈希不同是正常的；此时应生成新的包名和 manifest，不能覆盖当前冻结包。

## 13. 回归测试与验收清单

### 13.1 数据与生产契约测试

```bash
REPO_ROOT=/Users/zyw/Desktop/ARTIFEX/ARTIFEX
cd "$REPO_ROOT"

backend/.venv/bin/pytest -q \
  outputs/jd-extraction-human-review-v2/evaluation-package/tests \
  outputs/jd-extraction-human-review-v2/review-web/tests/test_review_dataset.py
```

### 13.2 生产修复和 LLM 运行时定向测试

```bash
backend/.venv/bin/pytest -q \
  backend/tests/unit/test_llm_model.py \
  backend/tests/unit/test_extraction.py \
  backend/tests/unit/test_llm_prompts.py
```

### 13.3 最终验收

- [ ] 数据集 manifest 的 `case_count` 为 100。
- [ ] `final_inputs_100.jsonl` 和 `final_expected_100.jsonl` 各 100 行。
- [ ] Case ID 恰好覆盖 `jd_eval_001` 至 `jd_eval_100`。
- [ ] 数据集 `checksums.sha256` 全部通过。
- [ ] 模型、adapter、提示词、Schema 和训练契约哈希与报告一致。
- [ ] 推理输出恰好 300 行，每条 case 恰好 3 个 repeat。
- [ ] 无 generation error、无 generation limit、无未处理 OOM。
- [ ] evaluator 的生产契约通过率为 100%。
- [ ] 三轮契约门控语义正确率均至少 93%。
- [ ] `stability-gate.json` 的 `passed` 为 `true`。
- [ ] 失败 case 和薄弱字段被保留，没有通过删难例或 case-ID 特判提升结果。
- [ ] 最终包保持 `formal_gold=false` 和 `internal_evaluation_only`。
- [ ] 报告、脚本和包内没有密码、Cookie、Token 或 SSH 凭据。

本轮只执行了与数据集、抽取契约、提示词和评分相关的定向回归，没有运行完整后端测试套件，也没有连接实时 PostgreSQL、Neo4j、Qdrant 或 API 服务。

## 14. 可复现性限制与已知风险

### 14.1 不是独立盲测

同一 checkpoint 参与了 10 次候选生成和最终 3 次验证；v2 的 6 条参考答案修订及语义政策也参考了模型失败。因此 94% 更适合作为“当前模型与当前政策的内部回归基线”，不适合作为无偏泛化估计。

### 14.2 固定 seed 不等于逐字节确定性

最终运行未开启 `torch.use_deterministic_algorithms(True)`，并开启 TF32；批大小、任务顺序、GPU 型号、CUDA/PyTorch 实现都可能影响低层数值路径。实际三轮中 98/100 个 case 完全一致，两个 case 出现两个变体。复现目标应优先是门禁和失败模式，而不是强求整个输出文件哈希一致。

如果强制开启确定性 CUDA 算法，结果会形成新的运行配置，也可能降低吞吐，不能再声称与本次生产对齐配置相同。

### 14.3 推理路径与完整在线服务不完全相同

本次服务器验证通过 Hugging Face/PEFT 直接加载基座和 adapter，并未经过生产 OpenAI-compatible provider、网络超时、队列、数据库事务或 Worker lease。提示词、Schema、核心解码参数和生产修复口径被冻结，但这不是完整生产 E2E。

此外，运行配置中的生产 profile 参考名称包含 `job-extraction-qwen3.8-27b-seed42-v1`，它只是配置引用，不是本次实际加载的模型身份；实际模型身份由 base/adapter 路径和模型文件哈希确定。

### 14.4 当前工作树不是单一 Git commit 可重建状态

源数据 manifest 记录的选择时提交为 `8d660e51f7d4e60c2eaa73fb0e0cec530017fed2`；编写本报告时仓库 HEAD 为 `10214832c340`，且抽取器、提示词、运行时和测试存在未提交修改。最终运行脚本、提示词、配置、模型输出和评分文件已单独冻结并哈希，因此本次实验应以 artifact fingerprint 为准，不能只凭 Git commit 重建。

评分所依赖的当前关键文件哈希：

| 文件 | SHA-256 |
| --- | --- |
| `backend/src/artifex/evaluation/dataset_quality.py` | `d219ce1608e8312cb6454d9167b273b5741d0921c2ee6be50b8b452d40ab7cba` |
| `backend/src/artifex/evaluation/semantic_acceptance.py` | `909e0dc41c6b9e1c8051a63f256e048a5465eeff2838ee7e878215ab970d728e` |
| `backend/src/artifex/extraction/job_posting.py` | `bcf66ffb3e379e72414b671b748f78977f9f9142eaa12082bf0ee4c5032ad3b1` |
| `outputs/jd-extraction-human-review-v2/evaluate_final_checkpoint.py` | `845450c661ef088d680143eda67cd21725afcafffbeca953687579b4e37637aa` |
| `outputs/jd-extraction-human-review-v2/assert_stable_evaluation.py` | `6ddacd3efec322c06f4ba5048895dbbae23c622299eab3bff5ffafdf0f52c7c9` |

### 14.5 当前 README 与运行时代码存在描述差异

当前未提交的 `backend/README.md` 文本描述重生成时可能改变 temperature 和 seed；但本次实际执行 runner、`config.json` 以及当前 `runtime.py` 的 `fresh_context_same_decoding_settings` 路径都没有修改解码参数。本报告以实际执行脚本、配置和输出审计为准。合并生产改动前应统一 README 与代码，避免后续把两种重试策略混为同一个实验。

### 14.6 Evidence 指标的边界

当前 Evidence 分项只在生产契约和引用存在性都有效时给 1 分。它能防止引用不存在的 segment，却不能自动证明每个结论都被该片段完整蕴含。语义蕴含仍依赖参考答案的人工裁决和错误分析。

## 15. 下一阶段正式 90+ 验证建议

若要把“稳定 90+”升级为可对外报告的模型能力，应另建封存 holdout：

1. 从不同时间、不同来源抽取至少 100 条新的单岗位 JD，不与训练集、当前 100 条或语义政策开发样本重叠。
2. 金标构建沿用当前 100 条参考答案的流程：双人独立标注、逐字段一致率核对、分歧条目仲裁裁定，并在模型输出前冻结 Gold、政策、权重和阈值。
3. 模型评测前计算并公布输入、Gold、提示词、模型和脚本哈希。
4. 仍执行至少 3 个完整轮次，并要求每轮 100% 生产契约通过、每轮语义正确率 ≥ 90% 或预先冻结的新门槛。
5. 同时报告总体、岗位族、来源、长度区间、required/preferred 和场景字段的置信区间及失败样本。
6. holdout 结果出来前不得修改 Gold 或别名政策；发现标注错误时应版本化为新数据集，并把原结果保留在审计记录中。

这样得到的结果才能区分“模型真正泛化到新 JD”与“模型适配了当前内部回归集”。
