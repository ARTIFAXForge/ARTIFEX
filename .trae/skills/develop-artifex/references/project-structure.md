# 项目结构规范

本项目采用轻量级 Monorepo 结构。前端、Python 后端、算法模块、数据处理流程、数据库脚本、测试用例和技术文档统一保存在 `ARTIFEX` 主仓库中，方便团队协作、部署复现和竞赛评审。

---

## 1. 基本原则

- 后端统一使用 Python。
- 算法能力优先放在后端 Python 包和离线流水线中复用。
- 前端只能通过后端 API 获取业务数据。
- 前端不得直接连接 PostgreSQL、Neo4j、向量库或算法内部模块。
- 接口契约、数据结构、图谱 Schema、测试数据必须有固定目录。
- 大型数据、模型权重、数据库文件、个人隐私数据、账号 Cookie 不提交到 Git。
- Python 代码遵循 Google Python Style Guide 的命名习惯。

---

## 2. 团队仓库结构

团队层面建议保留 3 个仓库。

```text
team/
├── guidelines/
├── ARTIFEX/
└── competition-materials/
```

### `guidelines`

保存团队开发规范。

主要内容包括：

- Git 使用规范
- 项目结构规范
- Python 代码风格规范
- 前端代码风格规范

### `ARTIFEX`

项目主仓库，保存可运行系统本体。

主要内容包括：

- 前端项目
- Python 后端项目
- 算法模块
- 数据处理流水线
- 数据库脚本
- 测试用例
- 部署配置
- 技术文档
- 可提交的示例数据

### `competition-materials`

竞赛材料仓库，设为私有仓库。

主要内容包括：

- 项目申报书
- 项目计划书
- 中期检查材料
- 答辩 PPT
- 演示视频脚本
- 项目总结
- 团队成员信息
- 报名表和盖章扫描件
- 比赛最终提交压缩包

竞赛材料不放入 `ARTIFEX` 主仓库，避免源码仓库混入个人信息、大体积视频和重复文件。

---

## 3. 主项目目录结构

`ARTIFEX` 主仓库建议采用如下结构。

```text
ARTIFEX/
├── README.md
├── .gitignore
├── .env.example
├── docker-compose.yml
├── Makefile
│
├── backend/
│   ├── README.md
│   ├── Dockerfile
│   ├── pyproject.toml
│   ├── src/
│   │   └── artifex/
│   │       ├── __init__.py
│   │       ├── main.py
│   │       ├── api/
│   │       ├── core/
│   │       ├── models/
│   │       ├── ingestion/
│   │       ├── cleaning/
│   │       ├── extraction/
│   │       ├── ontology/
│   │       ├── graph/
│   │       ├── evolution/
│   │       ├── matching/
│   │       ├── recommendation/
│   │       ├── llm/
│   │       ├── storage/
│   │       └── evaluation/
│   ├── tests/
│   │   ├── unit/
│   │   ├── integration/
│   │   └── fixtures/
│   └── tools/
│       ├── import_jd.py
│       ├── build_graph.py
│       ├── evaluate.py
│       └── export_demo_data.py
│
├── web/
│   ├── README.md
│   ├── package.json
│   ├── public/
│   ├── src/
│   │   ├── api/
│   │   ├── assets/
│   │   ├── components/
│   │   ├── features/
│   │   ├── layouts/
│   │   ├── pages/
│   │   ├── router/
│   │   ├── stores/
│   │   ├── styles/
│   │   └── types/
│   └── tests/
│
├── pipelines/
│   ├── README.md
│   ├── crawler/
│   ├── cleaner/
│   ├── extractor/
│   ├── graph_loader/
│   └── jobs/
│
├── database/
│   ├── neo4j/
│   │   ├── constraints/
│   │   ├── migrations/
│   │   ├── queries/
│   │   ├── seed/
│   │   └── README.md
│   └── postgres/
│       ├── migrations/
│       ├── seed/
│       └── README.md
│
├── contracts/
│   ├── api/
│   │   ├── openapi.yaml
│   │   └── examples/
│   └── data/
│       ├── job.schema.json
│       ├── skill.schema.json
│       ├── resume.schema.json
│       └── graph.schema.json
│
├── configs/
│   ├── app.yaml
│   ├── model.yaml
│   ├── graph_schema.yaml
│   └── sources.yaml
│
├── data/
│   ├── README.md
│   ├── samples/
│   ├── dictionaries/
│   └── gold/
│
├── docs/
│   ├── architecture/
│   ├── api/
│   ├── data/
│   ├── deployment/
│   ├── evaluation/
│   └── research/
│
├── tests/
│   ├── integration/
│   └── e2e/
│
├── scripts/
│   ├── init-dev.sh
│   ├── start-dev.sh
│   ├── stop-dev.sh
│   ├── import-sample-data.sh
│   └── check.sh
│
├── deployments/
│   ├── local/
│   ├── docker/
│   └── scripts/
│
├── artifacts/
│   ├── reports/
│   ├── graphs/
│   └── model_outputs/
│
└── third_party/
```

---

## 4. 后端目录规范

后端统一放在 `backend/`，使用 Python 编写。

推荐技术栈：

- API 框架：FastAPI
- 数据校验：Pydantic
- 数据库：PostgreSQL
- 图数据库：Neo4j
- 向量库：Qdrant、Milvus 或 pgvector
- 测试框架：pytest
- 代码检查：ruff
- 类型检查：mypy
- 格式化：black
- 包管理：uv 或 Poetry

### `backend/src/artifex`

`artifex` 是后端主包名。Python 包名必须使用小写，不使用 `ARTIFEX`、`Artifex` 或其他大写形式。

```text
backend/src/artifex/
├── __init__.py
├── main.py
├── api/
├── core/
├── models/
├── ingestion/
├── cleaning/
├── extraction/
├── ontology/
├── graph/
├── evolution/
├── matching/
├── recommendation/
├── llm/
├── storage/
└── evaluation/
```

### `api`

保存 API 路由和接口入口。

```text
api/
├── __init__.py
├── dependencies.py
├── errors.py
├── middleware.py
└── routers/
    ├── jobs.py
    ├── resumes.py
    ├── graph.py
    ├── matching.py
    └── evaluation.py
```

职责包括：

- 提供统一 REST API。
- 校验请求参数。
- 调用业务模块。
- 返回统一响应结构。
- 维护 OpenAPI 文档。

### `core`

保存基础设施代码。

```text
core/
├── config.py
├── logging.py
├── exceptions.py
└── security.py
```

职责包括：

- 配置读取。
- 日志初始化。
- 全局异常定义。
- 权限和安全相关基础逻辑。

### `models`

保存 Pydantic 模型和数据库模型。

```text
models/
├── job.py
├── skill.py
├── resume.py
├── graph.py
└── matching.py
```

模型文件只定义数据结构，不写复杂业务流程。

### `ingestion`

保存多源数据导入逻辑。

职责包括：

- 导入招聘 JD。
- 导入简历文件。
- 导入公开行业资料。
- 记录数据来源。
- 保留采集时间、来源可信度和原始引用。

### `cleaning`

保存数据清洗逻辑。

职责包括：

- 去除重复岗位。
- 清理 HTML 标签。
- 统一公司名称。
- 统一岗位名称。
- 统一薪资、地区、学历和经验字段。
- 识别招聘信息中的噪声、抄袭和通胀描述。

### `extraction`

保存信息抽取逻辑。

职责包括：

- JD 解析。
- 简历解析。
- 技能实体抽取。
- 岗位职责抽取。
- 学历、经验、行业、场景抽取。
- 岗位与技能关系抽取。

### `ontology`

保存岗位和技能本体相关逻辑。

职责包括：

- 技能标准化。
- 同义词归一。
- 技术栈分类。
- 岗位层级定义。
- 岗位和技能之间的类型约束。

### `graph`

保存知识图谱构建、查询和导出逻辑。

职责包括：

- 创建岗位节点。
- 创建技能节点。
- 创建岗位-技能关系。
- 查询岗位能力图谱。
- 导出图谱展示数据。
- 管理图谱版本。

复杂 Cypher 查询优先放在 `database/neo4j/queries/`，Python 代码只负责调用和传参。

### `evolution`

保存岗位能力动态演化分析逻辑。

职责包括：

- 对比不同时间窗口的岗位能力变化。
- 识别新增、删除、增强和减弱的技能项。
- 生成岗位能力更新说明。
- 标注变化来源和证据。

### `matching`

保存人岗匹配和差距分析逻辑。

职责包括：

- 计算简历与目标岗位的匹配度。
- 输出缺失技能。
- 输出优势技能。
- 输出岗位差距分析。
- 支持多维度匹配评分。

### `recommendation`

保存改进建议和学习路径推荐逻辑。

职责包括：

- 根据技能差距生成学习建议。
- 生成岗位提升路径。
- 推荐学习顺序。
- 推荐项目实践方向。

### `llm`

保存大模型、RAG 和 Prompt 管理逻辑。

```text
llm/
├── clients/
├── prompts/
├── rag/
├── guards/
└── evaluators/
```

职责包括：

- 大模型调用封装。
- Prompt 模板管理。
- RAG 检索增强。
- 幻觉防控。
- 引用证据校验。
- 模型输出评估。

Prompt 不直接写在业务代码中，应统一保存在 `llm/prompts/`。

### `storage`

保存外部存储适配。

职责包括：

- PostgreSQL 访问。
- Neo4j 访问。
- 向量库访问。
- 文件存储访问。
- Repository 层封装。

### `evaluation`

保存指标评测逻辑。

职责包括：

- JD 解析准确率评测。
- 简历提取准确率评测。
- 人岗匹配准确率评测。
- 图谱构建质量评估。
- 生成测试报告。

赛题要求 JD 解析准确率、简历提取准确率、人岗匹配准确率均达到 90% 以上，因此评测逻辑必须独立成模块。

---

## 5. 前端目录规范

前端统一放在 `web/` 目录下。项目可使用 React 或 Vue，框架确定后不得混用。推荐使用 TypeScript，并通过统一封装的 API 层与后端交互。前端职责包括页面展示、用户交互、状态管理、数据可视化和调用后端 API。前端不得直接连接 PostgreSQL、Neo4j、向量库或算法内部模块。

以下目录结构以 React + TypeScript + Vite 为参考；若项目最终选择 Vue，可将 `.tsx` 文件替换为 `.vue` 或对应 Vue 写法，但目录职责保持一致。

```text
web/
├── README.md
├── package.json
├── index.html
├── vite.config.ts
├── tsconfig.json
├── public/
│   ├── favicon.ico
│   └── mock/
├── src/
│   ├── main.tsx
│   ├── App.tsx
│   ├── api/
│   │   ├── httpClient.ts
│   │   ├── jobApi.ts
│   │   ├── resumeApi.ts
│   │   ├── graphApi.ts
│   │   ├── matchingApi.ts
│   │   └── recommendationApi.ts
│   ├── assets/
│   │   ├── images/
│   │   ├── icons/
│   │   └── fonts/
│   ├── components/
│   │   ├── common/
│   │   ├── form/
│   │   ├── chart/
│   │   └── feedback/
│   ├── features/
│   │   ├── job-search/
│   │   ├── job-detail/
│   │   ├── skill-graph/
│   │   ├── resume-analysis/
│   │   ├── matching/
│   │   └── learning-path/
│   ├── layouts/
│   │   └── MainLayout.tsx
│   ├── pages/
│   │   ├── HomePage.tsx
│   │   ├── JobSearchPage.tsx
│   │   ├── JobDetailPage.tsx
│   │   ├── ResumeUploadPage.tsx
│   │   ├── MatchingPage.tsx
│   │   └── LearningPathPage.tsx
│   ├── router/
│   │   ├── index.tsx
│   │   └── routes.ts
│   ├── stores/
│   │   ├── appStore.ts
│   │   └── userStore.ts
│   ├── styles/
│   │   ├── reset.css
│   │   ├── global.css
│   │   └── variables.css
│   ├── types/
│   │   ├── api.ts
│   │   ├── job.ts
│   │   ├── resume.ts
│   │   ├── graph.ts
│   │   └── matching.ts
│   └── utils/
│       ├── format.ts
│       ├── validators.ts
│       └── constants.ts
└── tests/
    ├── unit/
    ├── integration/
    └── e2e/
```

### `public`

保存不需要经过构建工具处理的静态资源，例如站点图标、公共示例文件和本地 mock 数据。`public/` 中不得保存密钥、Token、Cookie、真实简历、个人隐私数据或大体积数据文件。

### `src/api`

保存前端请求后端 API 的封装代码。所有业务数据必须通过后端 API 获取，不得在页面组件中直接编写请求逻辑。请求地址、超时设置、错误处理、鉴权 Header、响应拦截等公共逻辑应统一放在 `httpClient.ts` 中。`jobApi.ts` 用于岗位查询和岗位详情相关接口，`resumeApi.ts` 用于简历上传和简历解析相关接口，`graphApi.ts` 用于技能图谱和岗位能力图谱相关接口，`matchingApi.ts` 用于人岗匹配和差距分析相关接口，`recommendationApi.ts` 用于学习路径和提升建议相关接口。

### `src/assets`

保存前端静态资源。`assets/images/` 保存图片资源，`assets/icons/` 保存图标资源，`assets/fonts/` 保存字体资源。业务数据、接口示例、测试数据不应放在 `assets/` 中。

### `src/components`

保存跨页面、跨业务模块复用的通用组件。`components/common/` 保存按钮、卡片、表格、标签等通用展示组件，`components/form/` 保存输入框、上传控件、筛选器等表单组件，`components/chart/` 保存折线图、柱状图、图谱容器等图表组件，`components/feedback/` 保存加载状态、空状态、错误提示等反馈组件。通用组件不直接请求业务 API，不绑定具体业务流程。复杂业务组件应优先放入 `features/`，避免 `components/` 变成杂糅目录。

### `src/features`

按业务功能组织前端核心模块。一个 feature 可以包含自己的组件、类型、hooks、工具函数和局部样式。`features/job-search/` 用于岗位搜索与筛选，`features/job-detail/` 用于岗位详情展示，`features/skill-graph/` 用于技能图谱可视化，`features/resume-analysis/` 用于简历上传与解析结果展示，`features/matching/` 用于人岗匹配与差距分析，`features/learning-path/` 用于学习路径与提升建议。图谱可视化、人岗匹配、简历解析等复杂模块应放在独立 feature 中。页面文件只负责组合 feature，不应承载大量业务逻辑。

### `src/layouts`

保存页面布局组件，例如主布局、侧边栏布局、顶部导航布局等。布局组件负责页面框架，不负责具体业务数据处理。

### `src/pages`

保存页面级组件，与路由一一对应。页面组件负责组织布局、调用 feature、承接路由参数。页面组件不应包含复杂算法、复杂数据转换或大段业务逻辑。

### `src/router`

保存前端路由配置。`router/index.tsx` 是路由实例入口，`router/routes.ts` 是路由表配置。路由路径命名应清晰稳定。页面权限、标题、菜单展示等路由元信息应集中维护，不应在业务组件中硬编码大量路由路径。

### `src/stores`

保存全局状态管理代码。可根据框架选择 Pinia、Zustand、Redux Toolkit 或其他状态管理方案。全局 store 只保存跨页面共享状态。局部组件状态不应提升到全局 store，避免全局状态膨胀。

### `src/styles`

保存全局样式、变量和基础样式。`styles/reset.css` 用于浏览器默认样式重置，`styles/global.css` 用于全局基础样式，`styles/variables.css` 用于颜色、间距、字号等设计变量。页面或组件私有样式应与组件放在一起。全局样式只放通用规则，不写具体页面业务样式。

### `src/types`

保存前端 TypeScript 类型定义。`types/api.ts` 保存通用 API 响应类型，`types/job.ts` 保存岗位相关类型，`types/resume.ts` 保存简历相关类型，`types/graph.ts` 保存图谱相关类型，`types/matching.ts` 保存人岗匹配相关类型。类型定义应与 `contracts/api/` 中的接口契约保持一致。不同业务领域的类型应拆分文件维护，不推荐在组件文件中重复定义可复用业务类型。

### `src/utils`

保存纯工具函数和常量。`utils/format.ts` 保存格式化函数，`utils/validators.ts` 保存表单校验函数，`utils/constants.ts` 保存前端常量。工具函数应保持纯粹，不依赖页面状态。不应把复杂业务流程塞进 `utils/`，也不推荐使用 `misc.ts`、`common.ts` 等含义模糊的文件名。

### `tests`

保存前端测试代码。`tests/unit/` 保存单元测试，`tests/integration/` 保存集成测试，`tests/e2e/` 保存端到端测试。单元测试覆盖核心组件、工具函数和关键数据转换逻辑。集成测试覆盖页面与 API mock 的协作流程。E2E 测试覆盖主要用户路径，例如岗位搜索、简历上传、人岗匹配和学习路径查看。

### 前端命名规范

前端文件命名应保持清晰、稳定、可读。组件文件使用 `SkillGraphPanel.tsx` 这类大驼峰命名，页面文件使用 `JobDetailPage.tsx` 这类大驼峰命名，类型文件使用 `job.ts`，API 文件使用 `jobApi.ts`，样式文件使用 `SkillGraphPanel.module.css`，测试文件使用 `SkillGraphPanel.test.tsx`。组件和页面使用大驼峰命名。普通工具函数、API 文件和类型文件使用小驼峰命名。目录名使用小写字母，多个单词使用短横线连接。不使用 `temp/`、`new/`、`test1/`、`最终版/` 等临时或含义不清的目录名。

### 前端约束

前端只能通过后端 API 获取业务数据。前端不得直接连接 PostgreSQL、Neo4j、向量库或算法内部模块。前端不得保存密钥、Token、Cookie、真实简历或个人隐私数据。API 类型定义应与 `contracts/api/` 保持一致。图谱可视化组件应放在独立 feature 中，避免页面文件过大。可复用组件放在 `components/`，业务模块组件放在 `features/`。页面文件只负责页面组织，不承载复杂业务逻辑。

## 6. 离线流水线目录规范

`pipelines/` 保存离线批处理流程，不提供长期运行的网络服务。

```text
pipelines/
├── README.md
├── crawler/
├── cleaner/
├── extractor/
├── graph_loader/
└── jobs/
```

### `crawler`

负责从招聘网站、公开数据集或其他数据源采集岗位信息。

### `cleaner`

负责批量清洗岗位数据和简历数据。

### `extractor`

负责批量运行 JD 解析、简历解析和技能抽取。

### `graph_loader`

负责将清洗和抽取后的数据导入 Neo4j。

### `jobs`

保存可重复运行的任务编排脚本。

约束：

- `pipelines/` 可以调用 `backend/src/artifex/` 中的通用能力。
- 不应在 `pipelines/` 中复制一套算法实现。
- 批处理输入和输出路径必须在配置文件中声明。

---

## 7. 数据库目录规范

数据库相关文件统一放在 `database/`。

### `database/neo4j`

```text
database/neo4j/
├── constraints/
├── migrations/
├── queries/
├── seed/
└── README.md
```

主要保存：

- Neo4j 约束和索引。
- Cypher 查询脚本。
- 图数据库初始化脚本。
- 图谱迁移脚本。
- 演示用种子数据。
- 图谱结构说明。

### `database/postgres`

```text
database/postgres/
├── migrations/
├── seed/
└── README.md
```

主要保存：

- PostgreSQL 表结构迁移。
- 初始化数据。
- 本地开发种子数据。

---

## 8. 契约目录规范

`contracts/` 保存不同模块之间共同遵循的数据约定。

```text
contracts/
├── api/
│   ├── openapi.yaml
│   └── examples/
└── data/
    ├── job.schema.json
    ├── skill.schema.json
    ├── resume.schema.json
    └── graph.schema.json
```

### `contracts/api`

保存 API 请求和响应格式，例如：

- OpenAPI 文档。
- JSON 示例。
- 错误码说明。
- 分页格式。
- 接口版本说明。

### `contracts/data`

保存数据结构定义，例如：

- 原始岗位数据格式。
- 清洗后岗位数据格式。
- 技能实体格式。
- 简历解析结果格式。
- 图谱节点格式。
- 图谱关系格式。

示例：

```json
{
  "job_id": "job_001",
  "job_name": "后端开发工程师",
  "company": "示例公司",
  "skills": [
    "Python",
    "FastAPI",
    "PostgreSQL",
    "Neo4j"
  ]
}
```

前端、后端、算法和数据处理模块必须共同遵守这里的数据结构。

---

## 9. 数据目录规范

`data/` 只保存可以提交到 Git 的小型数据文件。

```text
data/
├── README.md
├── samples/
├── dictionaries/
└── gold/
```

### `samples`

保存少量示例数据，用于：

- 本地开发。
- 单元测试。
- 接口调试。
- 项目演示。

### `dictionaries`

保存项目词典，例如：

- 技能词典。
- 岗位名称词典。
- 行业分类词典。
- 地区词典。
- 停用词表。

### `gold`

保存人工标注测试集，用于评测：

- JD 解析准确率。
- 简历提取准确率。
- 人岗匹配准确率。

禁止提交到 Git：

- 完整爬虫数据。
- 大型数据集。
- 包含个人信息的数据。
- 网站账号或 Cookie。
- 未经授权的招聘数据。
- 模型权重。
- 向量数据库文件。

大型数据应存储在团队网盘、对象存储或专门的数据平台中，并在 `data/README.md` 中说明获取方式。

---

## 10. 文档目录规范

`docs/` 保存项目技术文档。

```text
docs/
├── architecture/
├── api/
├── data/
├── deployment/
├── evaluation/
└── research/
```

### `architecture`

保存：

- 系统架构图。
- 模块划分。
- 技术选型。
- 数据流说明。
- 服务调用关系。

### `api`

保存接口设计和调用示例。

### `data`

保存：

- 数据来源说明。
- 数据字段说明。
- 数据清洗规则。
- 图谱 Schema。
- 数据质量评估方法。

### `deployment`

保存：

- 本地运行说明。
- Docker 部署说明。
- 服务器部署说明。
- 环境变量说明。
- 常见问题。

### `evaluation`

保存：

- 测试方案。
- 测试集说明。
- 指标定义。
- 实验结果。
- 覆盖率说明。

### `research`

保存项目研究内容，例如：

- 动态演化分析方法。
- 岗位能力模型。
- NLP 方法说明。
- Prompt 设计思路。
- 幻觉防控方案。
- 模型评估指标。

竞赛申报书、个人材料、答辩 PPT 和演示视频不放在 `docs/`，应放入私有的 `competition-materials` 仓库。

---

## 11. 脚本目录规范

`scripts/` 保存团队常用辅助脚本。

```text
scripts/
├── init-dev.sh
├── start-dev.sh
├── stop-dev.sh
├── import-sample-data.sh
└── check.sh
```

脚本要求：

- 文件名必须能表达用途。
- 文件顶部应说明用途。
- 脚本应尽量可重复执行。
- 不在脚本中硬编码账号、密码、Token 或本机绝对路径。

---

## 12. 测试目录规范

后端模块内测试放在 `backend/tests/`。

```text
backend/tests/
├── unit/
├── integration/
└── fixtures/
```

前端模块内测试放在 `web/tests/`。

跨模块测试放在根目录 `tests/`。

```text
tests/
├── integration/
└── e2e/
```

测试要求：

- 单元测试覆盖核心算法、数据清洗、信息抽取、匹配评分。
- 集成测试覆盖 API、PostgreSQL、Neo4j、向量库之间的协作。
- E2E 测试覆盖从前端操作到后端返回结果的完整流程。
- 竞赛提交前后端整体测试覆盖率不低于 60%。
- 至少准备 100 条岗位 JD 及对应测试用例。

---

## 13. 命名规范

### Python

遵循 Google Python 风格。

```text
包名：artifex
模块名：skill_extractor.py
类名：SkillExtractor
函数名：extract_skills()
变量名：skill_score
常量名：MAX_RESUME_SIZE
测试文件：skill_extractor_test.py
```

要求：

- 包名和模块名使用小写。
- 多个单词用下划线连接。
- 类名使用大驼峰。
- 函数和变量使用小写加下划线。
- 常量使用全大写加下划线。
- 不使用 `utils.py`、`misc.py`、`common.py` 作为垃圾桶文件。

### 前端

```text
组件文件：SkillGraphPanel.tsx
页面文件：JobDetailPage.tsx
类型文件：job.ts
API 文件：jobApi.ts
样式文件：skillGraphPanel.module.css
```

### 目录

目录名统一使用小写。

```text
graph_loader/
model_outputs/
sample_data/
```

不要使用：

```text
GraphLoader/
modelOutputs/
最终版/
新建文件夹/
temp/
```

---

## 14. 后期拆分原则

早期不建议拆成多个独立服务。只有满足以下条件时，才考虑把算法模块拆成独立服务：

- 后端 API 和算法推理的计算资源需求明显不同。
- 算法任务耗时较长，影响 API 响应。
- 算法模块需要被多个系统复用。

拆分前，优先通过任务队列、后台 Worker 和批处理流水线解决问题。
