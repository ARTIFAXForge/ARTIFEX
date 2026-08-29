# 新一代信息技术岗位全景图谱 · 实现说明

> 当前实现核对：2026-08-28，主线 `origin/main@6ae554d`。本模块仍提供三条只读 Panorama API；
> 它展示已发布/已批准岗位及技能的聚合视图，不替代 JD 质量门禁，也不把归档岗位计入当前图谱。

> 对应路线图「一、核心功能 · 实现新一代信息技术岗位全景图谱」([artifex-capability-evolution-roadmap.md](../architecture/artifex-capability-evolution-roadmap.md))。
> 本模块把已发布的岗位能力**细化到技能点级别**，并支持按**领域(行业)**、**技术栈(技能分类)**、**岗位级别**
> 三个维度聚合查看，输出三类只读视图：总览、岗位列表、技能点需求。

## 一、目标与契约

按静态契约 [`contracts/api/openapi.yaml`](../../contracts/api/openapi.yaml) 提供三个只读端点（`panorama` 标签）：

| 端点 | 语义 | 成功码 | operationId |
| --- | --- | --- | --- |
| `GET /panorama/overview` | 全景总览：领域/级别/技术栈分布 + 热度最高技能点 | `200` | `getPanoramaOverview` |
| `GET /panorama/jobs` | 岗位列表：按岗位聚合技能点，过滤 + 分页 | `200` | `listPanoramaJobs` |
| `GET /panorama/skills` | 技能点需求：跨岗位/领域覆盖、平均权重、代表岗位 | `200` | `listPanoramaSkills` |

三个端点均支持 `field` / `level` / `category` 过滤参数，`overview` 支持 `top_n`（1–50，默认 10），
`jobs` / `skills` 支持 `page` / `page_size` 分页。响应模型（`PanoramaOverview*` / `PanoramaJob*` /
`PanoramaSkill*` 系列）与契约逐字段对齐，路由与响应均带 `AccessControlledRoute` + `CATALOG_READ` 权限，
`test_main.py` 路由白名单已同步登记三条 `/api/v1/panorama/*`。

## 二、口径约定

> 全景图谱基于「有**至少一个已发布技能点**的**已发布/已批准**岗位」做能力分解。

- 已发布判定：`Job.status` 与 `latest` 版本 `review_status` 均为 `PUBLISHED | APPROVED`；技能 `Skill.status` 同样
  限定在 currated 状态，避免把被归档/草稿化的过时技能计入图谱。
- 版本判定：`scan` 用「该岗位已发布/已批准版本中版本号最大者」的 `job_version_skills`，而非聚到某些状态下所有版本。
- 岗位数 = **去重**岗位数：同一岗位挂多个技能点时只计一次；领域/级别分布由**同一次扫描**在 Python 侧去重派生，
  与总岗位数口径一致，且避免多次重型聚合查询（单次 `overview` 仅 `1` 次 scan + `1` 次领域名查询）。

## 三、算法：纯函数多维聚合

聚合全部为确定性纯函数（`backend/src/artifex/panorama/schema.py`），可离线复算、可构造数据单测：

- **总览**：按领域 / 级别 / 技术栈(技能分类) 统计去重岗位分布；`top_skills` 按「需求岗位数降序、平均权重降序、
  `skill_id` 作并列决胜键」取前 `top_n`。
- **岗位列表**：按岗位聚合技能点，`top_skills` 取「必选优先 + 权重降序」的前 `max_skills`（默认 12），
  并给出全量去重技能数 `skill_count`。
- **技能点需求**：按技能聚合跨岗位/领域的覆盖（`demand_jobs` / `demand_fields`）与平均权重，`min_demand`
  过滤低频技能，`top_jobs` 取代表性岗位。

确定性说明：所有排序在并列时都追加稳定次级键（`skill_id` / `job_id`），不依赖字典插入序，保证跨请求结果稳定。

## 四、实现结构

| 层 | 文件 | 职责 |
| --- | --- | --- |
| 领域/聚合 | `backend/src/artifex/panorama/schema.py` | `ScanRow` 数据类 + `build_overview` / `build_job_items` / `build_skill_items` 纯函数 |
| 仓储 | `backend/src/artifex/storage/postgres/panorama.py` | `PanoramaRepository.scan` / `field_names`；latest-version 子查询显式 `correlate` 父表 |
| 服务 | `backend/src/artifex/panorama/service.py` | `PanoramaService`：单次 scan，Python 侧派生领域/级别计数 |
| 路由 | `backend/src/artifex/api/routers/panorama.py` | 三个只读端点，`AccessControlledRoute` + `CATALOG_READ` |
| 响应模型 | `backend/src/artifex/api/schemas/panorama.py` | `PanoramaOverview/Job/Skill*` 系列 |
| DI 注册 | `backend/src/artifex/ioc/provider.py` | `provide_panorama_repository` / `provide_panorama_service` |
| 契约 | `contracts/api/openapi.yaml` | `panorama` 标签 3 端点 + 14 个 component schema |
| 单测 | `backend/tests/unit/test_panorama.py` | 聚合算法 / 服务编排 / 查询编译回归 |

当前边界：本模块只读既有 `jobs` / `job_versions` / `skills` / `occupation_fields` 事实表，不做写操作；
GraphRAG 和动态图谱另有投影/查询链路，不能把 Panorama 聚合成功等同于 Neo4j/Qdrant 投影已经完成。

## 五、独立审查与修复要点

- **查询编译回归**：最新版本子查询依赖 `aliased(JobVersion)`，须显式 `.correlate(Job)` 顶层父表，否则
  SQLAlchemy 会自动关联外层 `FROM` 抛 `InvalidRequestError`；以编译测试固化。
- **口径/性能（D1+D4）**：总览原实现重复执行 4 条重型查询且 `total_jobs` 与扫描行可能不一致。重构为**单次 scan**，
  领域/级别计数由扫描行去重派生，从根上保证一致性并消除重复查询。
- **契约漂移（C1）**：路由曾对 `field`/`level`/`category` 加 `min_length=1`，但静态契约未声明 `minLength`；
  已对齐契约（去除），避免 `/openapi.json` 与静态契约静默漂移。
- **技能状态过滤（D2）**：`scan` 增加 `Skill.status` 过滤，与 `Job`/`JobVersion` 的 currated 口径统一。
- **确定性排序（A3）**：`top_skills` / 岗位列表 / 技能列表排序均补稳定次级键。
- **死依赖清理（S1）**：服务层冗余 `session` 注入（仓储已持会话）已移除。

## 六、参考资料（已核验官方来源，非幻觉）

- ESCO（欧洲技能、能力、资格与职业分类）：欧盟委员会就业总局维护，多语言分类，覆盖 3039 个职业与 13939 个技能：
  - 官方门户：[https://esco.ec.europa.eu/](https://esco.ec.europa.eu/)
  - ESCO 说明（What is ESCO，ESCO v1.2）：[https://esco.ec.europa.eu/de/about-esco/what-esco](https://esco.ec.europa.eu/de/about-esco/what-esco)
- O\*NET（美国职业信息网络）：美国劳工部/就业与培训管理局资助，Content Model 以「知识、技能、能力、工作活动、任务」描述职业，
  提供 900+ 职业画像与 277 个描述符，并含软件技能热榜（Employer-Based Hot Technologies）：
  - O\*NET OnLine：[https://www.onetonline.org/](https://www.onetonline.org/)
  - O\*NET 资源中心 / O\*NET 30.3 数据库：[https://www.onetcenter.org/](https://www.onetcenter.org/) · [https://www.onetcenter.org/database.html](https://www.onetcenter.org/database.html)
  - O\*NET Content Model：[https://www.onetcenter.org/content.html](https://www.onetcenter.org/content.html)
  - DOL/ETA O\*NET 概览：[https://www.dol.gov/agencies/eta/onet](https://www.dol.gov/agencies/eta/onet)
- ISCO（国际标准职业分类，ILO）：作为 ESCO/O\*NET-SOC 上层职业结构的基础：[https://isco.ilo.org/en/](https://isco.ilo.org/en/)
- O\*NET-SOC 职业分类（2019 年对标 2018 SOC，1016 个职业标题）：[https://www.onetcenter.org/taxonomy.html](https://www.onetcenter.org/taxonomy.html)

> 说明：本模块借鉴 ESCO「技能 + 职业双支柱 / 等级化技能体系」与 O\*NET「按技能维度(含软件技能)描述职业」的**分类视角**，
> 并将之落为「岗位 × 技能点 × 技术栈 × 级别 × 领域」的多维只读聚合。实现本身为确定性规则、读侧纯函数，不引入外部数据，不依赖 LLM。
