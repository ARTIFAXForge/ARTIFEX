# JD 信息抽取微调数据集

> 当前代码核对：2026-08-28，`origin/main@6ae554d`。

本流程复用生产 `JobExtractionResult 1.3.0`、segment evidence 校验、岗位抽取
Prompt `1.3.2` 和 `JobPostingExtractor`。它不会创建另一套训练 Schema，也不会把自动标注
结果称为 Gold。

## 数据边界

- 生产抽取输出当前包含岗位规范名、领域、等级、定义、职责、技能、应用场景、
  置信度、warnings 和 evidence segment 引用。
- 公司、学历和工作经验目前不属于生产 `JobExtractionResult`，因此本数据集不会
  私自增加这些字段。若业务需要这些标签，应先单独评审并升级生产契约。
- 自动候选只有 `gold_candidate`、`dev_candidate`、`test_candidate`。人工审核
  后才会升级为正式 `gold`、`dev`、`test`。
- `silver_c` 默认不导出到第一轮训练集。

## 构建

以下命令均在 `backend/` 目录执行。

先对原始 JSON 做无模型、无数据库的输入清洗检查：

```bash
uv run python tools/build_extraction_dataset.py \
  --input-json /path/to/job_training_raw_balanced.json \
  --output data/dataset_build \
  --limit 100 \
  --prepare-only
```

使用生产远程抽取器标注 JSON。已存在且 fingerprint、Schema、Prompt、模型与
抽取器版本完全一致的成功 `ExtractionRun` 会直接复用：

```bash
uv run python tools/build_extraction_dataset.py \
  --input-json /path/to/job_training_raw_balanced.json \
  --output data/dataset_build \
  --resume \
  --concurrency 5 \
  --requests-per-minute 60 \
  --consistency-runs 2
```

也可以从数据库读取 canonical 清洗记录：

```bash
uv run python tools/build_extraction_dataset.py \
  --source database \
  --output data/dataset_build \
  --limit 22846 \
  --resume \
  --concurrency 5
```

构建过程把每条完成状态追加到 `build_state.jsonl`，再次执行时跳过成功记录；
失败记录按 `--max-attempts` 重试。日志和终端只输出 ID 与计数，不输出完整 JD。
当前模型接口可记录 input/output tokens 和 latency；由于生产客户端没有返回统一
价格表，本流程不伪造成本。

`--consistency-runs 2` 默认只对首次质量检查判定为困难的样本再抽取一次，比较岗位
名、领域、等级、技能和职责；默认值 1 不会增加模型调用。只有明确希望对全部样本
复查时才使用 `--repeat-all`。

## 分类、审核和导出

```bash
uv run python tools/classify_extraction_dataset.py \
  --input data/dataset_build \
  --gold-candidates 1000 \
  --dev-candidates 400 \
  --test-candidates 600 \
  --seed 42
```

分类器重新调用生产 Pydantic Schema 和 evidence segment 上下文校验，执行轻量
MinHash/LSH 近重复聚类，并保证一个簇只属于 Train、Dev、Test 之一。固定 seed
会得到可复现结果。候选不足时不会用低质量记录强行凑数。

审核提交是 JSONL，每行示例：

```json
{"record_id":"...","review_status":"approved","reviewer":"reviewer_a","reviewed_at":"2026-07-23T12:00:00Z","review_notes":null,"reviewed_annotation":null}
```

`modified` 必须提供完整 `reviewed_annotation`；合并时会重新通过生产 Schema 和
Evidence 校验，并保留原始模型输出、原始解析标注、审核后标注及字段级差异：

```bash
uv run python tools/merge_dataset_reviews.py \
  --dataset data/dataset_build \
  --reviews data/reviews/review_results.jsonl
```

最后导出：

```bash
uv run python tools/export_finetuning_dataset.py \
  --input data/dataset_build \
  --output data/finetuning \
  --dataset-version jd-extraction-v1 \
  --seed 42
```

导出的 system/user 内容直接来自生产 Prompt 定义和 renderer，assistant 内容由
生产 Pydantic Model 稳定序列化。Dev/Test 不进入训练文件，未审核候选不会冒充
正式 Dev/Test。

## 后续接入本地模型

数据集构建器依赖的 `ExtractionModel` Protocol 与当前
`JobPostingExtractor.extract(cleaning_result, fields=...)` 完全一致。后续本地
实现只需返回同一个 `JobExtractionOutcome`，即可在不修改上层 Schema、Evidence、
Repository 和 API 的前提下替换底层模型。模型训练与生产切换不属于当前流程。
