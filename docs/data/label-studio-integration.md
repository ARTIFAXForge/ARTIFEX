# Label Studio JD 抽取审核闭环

> 当前代码核对：2026-08-28，`origin/main@6ae554d`。

本流程使用 Label Studio 1.23.0 审核远程 LLM 的 JD 结构化抽取结果。Label
Studio 只提供人工交互层；正式结果仍使用生产
`artifex.extraction.JobExtractionResult` 1.3.0、生产 Prompt 1.3.2 和清洗后的
`segment_id` Evidence，不存在训练专用 Schema。

## 1. 原生安装与运行

Label Studio 安装在独立环境，运行数据默认保存在项目内：

```text
.venv-label-studio/
runtime/label-studio/
├── data/
├── logs/
├── backups/
└── run/
```

在仓库根目录执行：

```bash
bash scripts/install_label_studio.sh
cp .env.label-studio.example .env.label-studio
bash scripts/start_label_studio.sh
bash scripts/check_label_studio.sh
```

浏览器访问 `http://127.0.0.1:8080`，创建本地账号后在 Account & Settings
中生成 API Token，将其写入本地 `.env.label-studio`：

```dotenv
ARTIFEX_LABEL_STUDIO_API_TOKEN=在本机生成的Token
```

不要提交 Token、管理员密码、Session Cookie、`runtime/` 或
`.venv-label-studio/`。

停止和备份：

```bash
bash scripts/stop_label_studio.sh
bash scripts/backup_label_studio.sh
```

停止脚本只读取本项目 PID 文件，并校验进程命令后发送 SIGTERM；不会使用
`pkill python`。备份脚本通过 SQLite `.backup` 创建在线一致性副本，同时保存
上传文件和项目配置。

## 2. 初始化审核项目

先进入后端目录：

```bash
cd backend
uv run python tools/setup_label_studio_projects.py \
  --config ../configs/label_studio.yaml \
  --all
```

默认项目分别是：

- `JD-Gold-Review`
- `JD-Dev-Review`
- `JD-Test-Review`
- `JD-Silver-A-Review`
- `JD-Silver-B-Review`
- `JD-Hard-Cases-Review`

`silver_c` 与 `hard_cases` 是同一项目的两个别名，均指向
`JD-Hard-Cases-Review`，避免重复导入同一批困难样本。

重复运行会按唯一项目名称复用项目。使用 `--update-config` 才会更新已有项目的
Labeling Config；默认不会删除项目、任务或 Annotation。

将已有项目切换到快速审核与 Hard Cases 专用界面：

```bash
uv run python tools/setup_label_studio_projects.py \
  --config ../configs/label_studio.yaml \
  --all \
  --update-config
```

## 3. 构建和分类预标注

复用数据库中合法历史 Extraction Run；不存在有效历史结果时才调用生产
`JobPostingExtractor`：

```bash
uv run python tools/build_extraction_dataset.py \
  --source database \
  --resume \
  --concurrency 5 \
  --output ../data/dataset_build

uv run python tools/classify_extraction_dataset.py \
  --input ../data/dataset_build \
  --output ../data/dataset_build \
  --seed 42
```

候选分类仍由现有 `artifex.evaluation` 实现。未审核的
`gold_candidate`、`dev_candidate`、`test_candidate` 不会成为正式数据集；
近重复 cluster 只能进入 Train、Dev、Test 中的一个。

`silver_c` 会额外写入 Hard Case 分诊字段：

```json
{
  "hard_case_reasons": ["evidence_not_found", "context_invalid"],
  "hard_case_level": "medium",
  "recommended_action": "auto_fix"
}
```

原因枚举覆盖原始 JD 无效、抽取失败、Schema/上下文/Evidence 错误、低置信度、
多次抽取不一致、异常复杂度和近重复簇混合质量。建议动作包括 `auto_fix`、
`retry_llm`、`human_review`、`reject` 和 `defer`。分类同时生成
`hard_case_summary.json`，按原因、级别和建议动作汇总数量。

## 4. 导出和幂等推送任务

示例：推送 Gold 候选。四名审核人的默认标识和固定随机种子集中配置在
`configs/label_studio.yaml`。

```bash
uv run python tools/export_label_studio_tasks.py \
  --input ../data/dataset_build/classified_records.jsonl \
  --config ../configs/label_studio.yaml \
  --dataset-category gold_candidate \
  --project gold \
  --limit 1000 \
  --review-batch gold_batch_001 \
  --push \
  --output ../data/annotations/label_studio_tasks/gold
```

默认幂等规则：

- 已有 Annotation：跳过，不覆盖；
- 未标注且 Prediction fingerprint 相同：跳过；
- 未标注但 Prediction 已变化：默认跳过；
- 只有显式增加 `--update-unannotated-predictions` 才更新未标注 Prediction；
- 不存在：创建。

可先省略 `--push` 生成本地 Task JSON。`--dry-run` 会连接 API 并计算动作，但
不会写 Label Studio。

导出会逐条校验 Prediction 与 Evidence。可转换的记录写入
`assigned_records.jsonl` 和 `label_studio_tasks.json`；缺失 Prediction、
生产 Schema 无效或 Evidence 无法映射的记录不会拖垮整批任务，而会明确写入
`non_exportable_records.jsonl` 与 `non_exportable_report.json`。报告保留
`record_id`、Hard Case 分诊信息和转换错误，供 `retry_llm`、`auto_fix`、
`reject` 等非人工标注流程继续处理。只有 `assigned_records.jsonl` 中的记录会
推送到 Label Studio。

升级到轻量 Task 后，可对尚未标注的历史任务使用
`--update-unannotated-predictions` 重写 Task data 和 Prediction。已有 Annotation
的任务仍会跳过，避免改变已完成审核所依赖的输入快照。

## 5. 标注界面和 Evidence 映射

Label Studio Task 只保存审核交互必需的轻量字段：

- `record_id` 和候选集、审核人、批次等队列字段；
- 可做 Span 的清洗后追溯文本；
- 面向人工阅读的紧凑 Prediction 摘要；
- Hard Case 原因、级别和建议动作；
- Prediction/Task fingerprint。

Task 不再复制远程模型原始响应、完整解析 JSON、原始 JD 副本、
`cleaning_segments` 或完整质量报告。上述权威数据保存在
`assigned_records.jsonl` 的 `DatasetRecord` 中，拉取审核结果时根据
`record_id` 恢复，避免 Label Studio 成为完整训练数据的唯一存储。

普通项目采用“快速通过 + 条件编辑”：

- 审核结论固定在页面顶部，`1` 至 `4` 对应直接通过、修改后通过、无法判断和拒绝；
- 默认只展示清洗文本与紧凑结构化结果；
- 只有选择“修改后通过”才显示 Evidence 和完整编辑器；
- 核心编辑区直接展示岗位名称、领域、等级，以及名称/领域/等级/整体四个
  `0..1` 全局置信度；
- 点击彩色 Evidence 区域后显示逐项置信度；技能区域还可修改技能名称、类别、
  required/preferred、`0..1` 权重和技能置信度；
- 问题类型与备注只在非直接通过时展开；
- 技能 Span 标签仍必须与 required/preferred 一致，转换器会拒绝相互冲突的
  审核结果。

`hard_cases`/`silver_c` 使用独立 Labeling Config，在相同快速审核流程上额外
展示 Hard Case 分诊面板、原因、级别和建议动作。

生产 Evidence 是清洗后的 `segment_id`，不是任意字符区间。转换器只接受与完整
清洗片段完全一致的 Label Studio Span。局部 Span、越界、文本不匹配或找不到
segment 的结果会进入返工队列，不会伪造 start/end 或自动降级为 Silver A。

Label Studio 原生 UI 不直接编辑任意长度的深层 JSON，因此：

- Evidence 和核心字段由人工界面编辑；
- 嵌套对象通过 Region ID 和 per-region 控件重建；
- `schema_version`、warnings 等非审核字段从原始 `DatasetRecord` 沿用；
- 最终结果必须再次通过生产 Pydantic Schema 与 Evidence Validator。

## 6. 拉取、校验、合并和微调导出

```bash
uv run python tools/import_label_studio_annotations.py \
  --config ../configs/label_studio.yaml \
  --project gold \
  --dataset ../data/annotations/label_studio_tasks/gold/assigned_records.jsonl \
  --output ../data/annotations/label_studio_raw/gold

uv run python tools/validate_reviewed_annotations.py \
  --input ../data/annotations/label_studio_raw/gold \
  --dataset ../data/annotations/label_studio_tasks/gold/assigned_records.jsonl \
  --output ../data/annotations/validated/gold

uv run python tools/merge_dataset_reviews.py \
  --dataset ../data/annotations/label_studio_tasks/gold/assigned_records.jsonl \
  --reviews ../data/annotations/validated/gold/validated_reviews.jsonl \
  --output ../data/dataset_final/reviewed_records.jsonl

uv run python tools/export_finetuning_dataset.py \
  --input ../data/dataset_final/reviewed_records.jsonl \
  --output ../data/finetuning \
  --dataset-version jd-extraction-v1
```

拉取目录保留 Label Studio 原始项目导出、原始 Annotation fingerprint、转换后的
ReviewSubmission、结构化 diff 和返工队列。人工结果不会覆盖远程模型原始响应。
`approved` 直接使用原始生产 Annotation；`modified` 在原始 Annotation 上应用
人工差异。Label Studio 自带的 Export 文件不是最终微调数据，必须继续执行合并和
`export_finetuning_dataset.py`。
