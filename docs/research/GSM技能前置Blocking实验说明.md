# GSM 技能前置 Blocking 实验说明

## 一、实验目的

本实验比较两条候选技能对生成链路：

```text
Baseline A：全量技能 pair
Experiment：全量技能 pair → GSM 风格 supervised meta-blocking → 过滤后 pair
```

实验只评估候选生成，不调用 DeepSeek，不写 PostgreSQL，不执行技能合并。目标是量化候选数量、候选压缩率、真实可合并 pair 的保留率，以及本地计算耗时和内存。

本文将论文中的 Generalized Supervised Meta-blocking 落地为一个可复现的轻量实现：先建立名称 block，计算 pair 在 block 中的共现特征，再用带 gold 标签的概率分类器给 pair 打分，最后按每个技能的 Top-N 或概率阈值剪枝。它不是正式 Worker 的替换实现，属于离线实验脚本。

## 二、数据和实验流程

推荐使用 `dev` 训练、`test` 评估，避免把同一批 gold 同时用于训练和测试：

```text
测试集/dev_input.jsonl + dev_gold.jsonl
        ↓
训练 GSM pair 概率模型
        ↓
测试集/test_input.jsonl
        ↓
生成测试技能全集的全量 pair
        ↓
GSM 特征计算和 pair 打分
        ↓
Top-N / threshold 剪枝
        ↓
与 test_gold.jsonl 对齐计算 blocking 指标
```

Baseline A 保留全部 `N*(N-1)/2` 个 pair。Experiment 只从这组完整 pair 中删减候选，因此两条链路的输入空间一致。

## 三、终端执行命令

在 `backend` 目录执行：

```powershell
uv run python tools/benchmark_gsm_skill_blocking.py `
  --input ..\测试集\test_input.jsonl `
  --gold ..\测试集\test_gold.jsonl `
  --train-input ..\测试集\dev_input.jsonl `
  --train-gold ..\测试集\dev_gold.jsonl `
  --pruning topn `
  --top-n 20 `
  --output evaluation\gsm_blocking_test.json `
  --report evaluation\gsm_blocking_test.md
```

测试不同剪枝策略：

```powershell
uv run python tools/benchmark_gsm_skill_blocking.py --input ..\测试集\test_input.jsonl --gold ..\测试集\test_gold.jsonl --train-input ..\测试集\dev_input.jsonl --train-gold ..\测试集\dev_gold.jsonl --pruning topn --top-n 5
uv run python tools/benchmark_gsm_skill_blocking.py --input ..\测试集\test_input.jsonl --gold ..\测试集\test_gold.jsonl --train-input ..\测试集\dev_input.jsonl --train-gold ..\测试集\dev_gold.jsonl --pruning topn --top-n 10
uv run python tools/benchmark_gsm_skill_blocking.py --input ..\测试集\test_input.jsonl --gold ..\测试集\test_gold.jsonl --train-input ..\测试集\dev_input.jsonl --train-gold ..\测试集\dev_gold.jsonl --pruning topn --top-n 20
uv run python tools/benchmark_gsm_skill_blocking.py --input ..\测试集\test_input.jsonl --gold ..\测试集\test_gold.jsonl --train-input ..\测试集\dev_input.jsonl --train-gold ..\测试集\dev_gold.jsonl --pruning threshold --threshold 0.50
```

脚本会实时显示：

- 全量 pair 特征计算进度；
- GSM Top-N 剪枝进度；
- 输入读取、全量 pair 生成和模型训练阶段；
- 最终报告输出位置。

## 四、实现详情

### 4.1 GSM pair 特征

当前实现使用无额外机器学习依赖的 block 共现特征：

- 归一化名称 exact block；
- 字符 3-gram block；
- 空格分词 block；
- pair 共享 block 数；
- 按 block 频率反加权的共享分数；
- block Jaccard；
- block cosine；
- 字符集合 Jaccard；
- 名称长度比例。

这些特征对应论文中“先从 block 共现提取 pair weighting features，再进行 supervised meta-blocking”的核心思路。概率模型使用 NumPy 实现的二分类 Logistic 模型，避免为实验额外引入 sklearn 依赖。

### 4.2 剪枝策略

- `topn`：每个技能保留概率最高的 N 个 pair，取所有技能保留边的并集；这是 RCNP-like 的 cardinality pruning。
- `threshold`：保留概率不低于阈值的 pair；这是 BLAST-like 的 weight pruning。
- `both`：同时满足 Top-N 或 threshold 的 pair 保留。

### 4.3 指标定义

```text
reduction_ratio = 1 - filtered_pair_count / full_pair_count

blocking_recall =
    被保留的 gold 正样本数 / gold 正样本总数

blocking_precision =
    被保留的 gold 正样本数 /
    被保留的 gold 正样本数和 gold 负样本数之和
```

`blocking_recall` 是硬指标。若真实应合并 pair 在 blocking 阶段被删除，后续 LLM 无法恢复。Baseline A 的 blocking recall 应为 1.0；它的作用是提供候选数量和指标上限基线。

### 4.4 性能指标

输出 JSON 同时记录：

- 全量 pair 数；
- 过滤后 pair 数；
- 总耗时；
- Python 分配峰值内存；
- blocking recall、precision、F1；
- gold 正负样本保留数。

性能实验应至少改变 `--top-n` 为 5、10、20、40，并记录候选数量和 blocking recall 曲线。不能只以候选减少率作为结论。

## 五、补充说明

### 5.5 真实 input_jobs.jsonl 端到端实验

如果要让脚本先调用 ARTIFEX 生产 JD 抽取器，再对抽取出来的技能执行 GSM，可运行：

```powershell
uv run python tools/benchmark_gsm_job_pipeline.py `
  --input-jobs input_jobs.jsonl `
  --train-input ..\测试集\dev_input.jsonl `
  --train-gold ..\测试集\dev_gold.jsonl `
  --extract-concurrency 5 `
  --pruning topn `
  --top-n 20 `
  --extraction-output evaluation\gsm_job_extraction `
  --output evaluation\gsm_job_pipeline.json `
  --report evaluation\gsm_job_pipeline.md `
  --candidates-output evaluation\gsm_job_candidates.jsonl
```

该脚本调用项目现有 `JobPostingExtractor` 和 `DatasetBuilder`，默认不复用历史抽取结果，直接执行本次 LLM 抽取；抽取结果写入 `evaluation/gsm_job_extraction/records.jsonl`。之后读取每个 JD 的 `annotation.skills`，汇总唯一技能，计算 Baseline A 全量 pair，再执行 GSM 剪枝。

真实 `input_jobs.jsonl` 没有 pair-level merge gold，因此该链路能量化：

- JD 抽取成功率和抽取耗时；
- 唯一技能数和技能引用数；
- Baseline A 全量 pair 数；
- GSM 过滤后 pair 数；
- 候选减少率；
- GSM 本地耗时和峰值内存。

它不能仅凭 `input_jobs.jsonl` 计算 blocking recall。要计算 recall，需要另外提供人工标注的技能 pair gold，并与抽取出的技能名称或规范化 ID 对齐。

### 5.1 当前实现与正式 GSM 的边界

脚本实现了论文的 supervised meta-blocking 主流程和两类 pruning 思路，但没有复现论文的全部 weighting scheme、全部分类器组合和论文专用 benchmark。结果应称为“GSM 风格实验实现”，不能直接宣称是论文结果复现。

### 5.2 训练和测试必须分离

如果不传 `--train-input` 和 `--train-gold`，脚本会使用评估数据训练并写入 warning。这只能用于 smoke test，不能用于判断泛化效果。

### 5.3 与后续 E5/LLM 的衔接

本实验确认 blocking 有效后，再把过滤后的 pair 输出接入 E5/ESCO 和 LLM。推荐保留一小组 exact/alias 兜底 pair，防止 blocking 误删明显的缩写、全称、中英文同义 pair。

### 5.4 不应直接修改生产规则 Worker

本脚本是离线候选实验。只有在 test blocking recall 达到业务阈值、候选压缩率满足性能目标后，才考虑将 `prune()` 的逻辑下沉到 `skill_resolver.py` 的 `_generate_candidates()`。
