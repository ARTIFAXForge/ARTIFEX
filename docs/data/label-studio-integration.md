# Label Studio JD 抽取审核闭环

本流程使用 Label Studio 1.23.0 审核远程 LLM 的 JD 结构化抽取结果。Label
Studio 只提供人工交互层；正式结果仍使用生产
`artifex.extraction.JobExtractionResult` 1.2.0、生产 Prompt 1.2.0 和清洗后的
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

## 5. 标注界面和 Evidence 映射

界面同时展示：

- 可做 Span 的清洗后追溯文本；
- 只读原始 JD；
- 只读远程模型原始响应；
- 只读解析后 Prediction；
- 生产枚举约束的岗位领域、等级、技能类别和 required/preferred；
- 每个 Region 的技能名称、权重和置信度；
- 审核状态、问题类型和备注。

生产 Evidence 是清洗后的 `segment_id`，不是任意字符区间。转换器只接受与完整
清洗片段完全一致的 Label Studio Span。局部 Span、越界、文本不匹配或找不到
segment 的结果会进入返工队列，不会伪造 start/end 或自动降级为 Silver A。

Label Studio 原生 UI 不适合可靠编辑任意长度的深层 JSON，因此：

- Evidence 和核心字段由人工界面编辑；
- 嵌套对象通过 Region ID 和 per-region 控件重建；
- `schema_version`、warnings 等非审核字段沿用只读 Prediction；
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

## 7. 四人协作限制

Community Edition 没有完整的付费 Reviewer 工作流。本实现使用任务字段
`assigned_reviewer`、`secondary_reviewer` 和 `review_batch` 做可复现分配：

- Gold 默认 10% 双人复核；
- Dev 默认 15%；
- Test 默认 20%；
- 同一输入、审核人列表和 seed 得到同一分配。

发生双人冲突时应进入独立争议批次，由 adjudicator 处理；当前实现不会自动选择
其中一个结果。SQLite 适合开发和小团队低并发审核；出现锁竞争、备份窗口过长或
多人同时操作不稳定时，再迁移到独立 PostgreSQL 数据库，不与 ARTIFEX 业务表混用。
