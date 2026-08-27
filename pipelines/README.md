# Pipelines

Pipelines 保存 ARTIFEX 的离线和异步数据流。它们负责把原始岗位描述、简历和评测数据集转换为归一化契约对象、图谱记录和评测指标。

## 目录结构

```text
pipelines/
├── crawler/       # 面向具体来源的数据采集
├── cleaner/       # 文本清洗、去重和语言归一化
├── extractor/     # 技能、职责、证据和实体抽取
├── graph_loader/  # 图谱节点和边生成
└── jobs/          # 定时或临时流水线入口
```

## 数据流

1. `crawler` 采集来源数据，并记录来源元数据。
2. `cleaner` 归一化文本、去重，并保留可追溯的证据片段。
3. `extractor` 产出技能、岗位定义、简历画像和置信度。
4. `graph_loader` 将归一化对象映射为图谱节点和关系。
5. `jobs` 负责编排可重复运行的任务，并为 API 记录任务状态。

当前 `graph_loader` 的在线实现由 PostgreSQL `outbox_events`、
`artifex.graph.sync_worker.GraphSyncWorker` 和
`database/neo4j/queries/replace_job_projection.cypher` 组成，只消费已发布岗位。
离线或灾难恢复使用 `backend/tools/build_graph.py`，从 PostgreSQL 的最新已发布版本
完整生成同一套幂等投影。两条路径共享相同的 PostgreSQL 快照读取和 Neo4j
Repository，不维护第二套映射规则。

## 契约

流水线输出应能通过以下 schema 校验：

- `contracts/data/job-cleaning.schema.json`
- `contracts/data/job.schema.json`
- `contracts/data/job-extraction.schema.json`
- `contracts/data/skill.schema.json`
- `contracts/data/resume.schema.json`
- `contracts/data/graph.schema.json`

`contracts/api/openapi.yaml` 和 `contracts/api/examples/` 是对外 API 业务对象字段与枚举的规范源。`contracts/data/` 中的 Schema 镜像统一响应中 `data` 字段的对象结构，供流水线输出和 Mock 数据执行一致性校验。

`job-extraction.schema.json` 是 LLM 抽取阶段的中间契约，只包含可由源文本支持的结论和 evidence segment 引用。`job_id`、`skill_id` 和岗位版本号由下游确定性流程生成，不属于模型输出。

`job-cleaning.schema.json` 是清洗阶段的中间契约。TXT、Markdown 和 HTML 由轻量文本组件处理；DOCX、XLS/XLSX 和 PPTX 通过 MarkItDown 在本地转换为 Markdown；数字 PDF 优先由 MarkItDown 提取文本，扫描 PDF 和图片通过 RapidOCR 的 ONNX Runtime CPU pipeline 转换为 Markdown。两者都不调用远程模型。所有输入随后统一执行 Unicode、空白和列表符号归一化、重复片段移除，并为标题及正文片段生成稳定的 `seg_*` 标识。正文除物理换行外，还会识别行内章节标题、数字编号和圆点列表；没有结构标记的超长正文按句子或分句边界聚合，单个归一化正文片段不超过 500 个字符。文档转换结果会分别写入 `markitdown_conversion` 或 `rapidocr_conversion` 警告，方便下游审核和评估。

RapidOCR wheel 自带默认 ONNX 模型，运行期不下载模型，也不依赖 PyTorch。
`ARTIFEX_OCR_MAX_NUM_PAGES`、`ARTIFEX_OCR_MAX_PIXELS_PER_PAGE` 和
`ARTIFEX_OCR_DOCUMENT_TIMEOUT_SECONDS` 分别限制单文档页数、单页解码/渲染像素数
与处理时长。OCR 在隔离子进程中执行，超时或任务取消时会终止并回收该进程。

面向 API 的 mock 或 fixture 输出，也应和 `contracts/api/openapi.yaml`、`contracts/api/examples/` 保持一致。

## 开发规则

- 面向具体来源的采集逻辑应隔离在 `crawler` 下。
- 只要模型输出来自源文本，就应保留 evidence ID。
- 模型置信度只能作为数据，不能直接当作结论；下游审核流程应能查看对应证据。
- 在可行范围内让流水线任务保持幂等，方便失败导入重试。
- 新增解析器或抽取器时，应先补充聚焦的小 fixture，再接入定时任务。

## 验证

每个新的流水线步骤都应包含小规模 fixture 输入、预期归一化输出，以及能用相关 JSON Schema 校验输出的命令或测试。
