# ARTIFEX 新兴岗位发现模块实现报告

> 版本：2026-08-22
>
> 算法类型：数据驱动的确定性规则算法（无 LLM、可离线复现）
>
> 核心实现路径：`backend/src/artifex/discovery/`
>
> 适用范围：识别市场上正在萌芽、尚未标准化或逐渐兴起的新岗位，并生成可人工复核的候选岗位定义
>
> 对应路线图：`docs/architecture/artifex-capability-evolution-roadmap.md`「核心功能」两项
> - [x] 实现新兴岗位发现
> - [x] 评测新兴岗位发现效果

## 摘要

新兴岗位发现是"找到以前不存在、但开始出现的岗位"。这类岗位的识别与普通岗位
**聚类/离群检测**不同：一个岗位"新不新"是相对"已有、常见的岗位"而言的，必须有一
个**先验参照系**。本项目以**领域多数派技能画像**（`field signature`）作为该参照系：

- 先按技能 / 标题相似度把已发布岗位聚成主题（cluster）；
- 每个已发布领域提取"出现频次占比达阈值"的必需技能并集，作为该领域的**典型画像**；
- 某主题的必需技能被这些典型画像覆盖得越少，其**新颖度越高**；
- 新颖度超过阈值的主题即为潜在新兴岗位，生成候选定义，进入人工复核队列。

整个算法是确定性纯函数，结果可离线复现、可用构造数据做单测，不依赖任何 AI/LLM。

---

## 1. 设计动机与核心难点

### 1.1 为什么要独立的"先进先验"

如果用"与主流岗位的相似度"直接做离群检测，会落入**对称陷阱**：

> 假设语料只含两类岗位——`RAG 工程师` 和 `Java 开发工程师`，二者互不相似。
> 若把其中一个移除，另一个就会因"孤立"而被误判为新颖。

这显然不正确，因为 `Java 开发` 是非常常见的岗位。因此，"新颖"必须有**参照系**，
而这个参照系不能来自语料内部的相对位置，必须是"领域内被大量岗位共同使用的那些技能"。

### 1.2 选择领域多数派画像作为参照系的原因

- **可解释**：一个技能是否"常见"，取决于它在某领域岗位中出现的**频次占比**，规则简单透明；
- **数据自给**：只依赖已发布/已批准岗位，不需要外部行业知识库；
- **可复现**：频次统计是确定性的，同一份数据总是得到同一份画像。

### 1.3 保守原则

当某主题**没有必需技能**、或领域**没有画像先验**时，算法按新颖度 `1.0`（潜在新兴）
报出，而不是漏报。因为生成候选的默认状态是 `needs_review`（待人工复核），
"多报"可以通过人工筛选纠正，而"漏报"无法自动找回。

---

## 2. 总体流程

```
已发布/已批准岗位技能画像
        │
        ▼
 ① 聚类主题(聚类)          ── 必需技能加权Jaccard + 岗位名编辑相似度，连通分量
        │
        ▼
 ② 领域多数派画像(signature) ── 某领域频次占比≥阈值的必需技能并集
        │
        ▼
 ③ 新颖度打分               ── 1 − 主题必需技能被领域画像覆盖的比例
        │
        ▼
 ④ 阈值筛选                 ── 新颖度≥0.5 且 成员数≥1 才保留
        │
        ▼
 ⑤ 候选定义                 ── 聚合名称/领域/摘要/技能画像/内聚度，状态=needs_review
        │
        ▼
 持久化到 emerging_role_* 四表，供 API 查询与人工复核
```

---

## 3. 模块结构与职责

| 模块 | 职责 | 是否含 I/O |
| --- | --- | --- |
| `discovery/schema.py` | 不可变领域对象（`JobListing`/`MemberEvidence`/`CandidateSkill`/结果等） | 否 |
| `discovery/cluster.py` | 岗位聚类（技能相似度、标题相似度、连通分量） | 否 |
| `discovery/novelty.py` | 领域画像构建、新颖度计算、新颖主题筛选 | 否 |
| `discovery/define.py` | 候选岗位定义生成（名称/摘要/技能/内聚度） | 否 |
| `discovery/pipeline.py` | 纯编排（聚类→画像→筛选→候选），暴露 `run_discovery()` | 否 |
| `discovery/evaluate.py` | 离线评测指标（精确率/覆盖率/内聚度/稳定性） | 否 |
| `discovery/service.py` | 面向 API 的服务编排（读已发布岗位、调算法、持久化、查询） | 是 |
| `discovery/service_types.py` | ORM 与 API 之间的数据传输记录 | 否 |
| `storage/postgres/discovery.py` | 仓储层（读岗位画像、写/读分析与候选） | 是 |
| `models/emerging_role.py` | 新兴岗位持久化模型 | — |
| `api/routers/emerging_jobs.py` | HTTP 路由 | 是 |

---

## 4. 算法细节

### 4.1 领域对象层（`schema.py`）

核心输入对象 `JobListing` 表示一个已发布岗位概念：

```python
@dataclass(frozen=True, slots=True)
class JobListing:
    job_id: str
    job_version_id: str
    name: str
    field: str
    skills: tuple[ListingSkill, ...] = ()

    def required_skill_ids(self) -> frozenset[str]:   # 仅必需技能
    def all_skill_ids(self) -> frozenset[str]:
    def required_weight(self, skill_id: str) -> float:
```

### 4.2 岗位聚类（`cluster.py`）

把相似岗位聚成主题，采用**确定性连通分量（union-find）**，不引入随机聚类库，保证可复现。

- **技能相似度**：必需技能集合的**加权 Jaccard**：

  ```
  skill_similarity(a, b) = Σ(共同必需技能的权重和) / Σ(并集必需技能的权重和)
  ```

  空集合返回 `0.0`。

- **标题相似度**：岗位名（去空格、小写）的 `SequenceMatcher` 编辑相似度。

- **综合相似度**：取两者较大值，避免"技能近似但标题不像"或相反情况被漏连：

  ```python
  cluster_similarity(a, b) = max(skill_similarity(a, b), title_ratio * title_similarity(a, b))
  ```

- **聚类**：相似度 ≥ `min_pair_similarity`（默认 0.2）即连边，再做连通分量，按簇内最小 `job_id` 排序保证确定性。**不在此处过滤成员数**（是否保留由新颖度筛选决定）。

### 4.3 领域多数派画像（`novelty.py::build_field_signatures`）

为每个已发布领域构造"典型技能集"：

```python
def build_field_signatures(listings, *, signature_share):
    # 每个领域统计必需技能出现计数
    # 某技能成为典型技能的条件：
    #   count >= max(2, ceil(signature_share * field_size))
```

- `signature_share` 默认 `0.4`：某技能在领域内出现频次占比达到 40% 才视为"典型"；
- 用 `max(2, …)` 兜底，避免某技能仅出现 1 次就被误当"常见"；
- 各领域画像取**并集**，作为全语料的"已知技能先验"。

### 4.4 新颖度计算（`novelty.py::cluster_novelty`）

```python
def cluster_novelty(required_skills, signatures) -> float:
    if not required_skills:
        return 1.0                       # 无必需技能 → 保守报告潜在新兴
    covered = len(required_skills & signatures) / len(required_skills)
    return 1.0 - covered
```

即：主题必需的技能**被已知领域画像覆盖的比例越低，越新颖**。

### 4.5 新颖主题筛选（`novelty.py::screen_novel_clusters`）

仅保留同时满足以下条件的分簇：

- `成员数 >= min_cluster_members`（默认 1）；
- `新颖度 >= novelty_threshold`（默认 0.5）。

### 4.6 候选定义（`define.py::define_candidates`）

为每个新颖主题生成一个候选岗位：

- **名称** `_top_member_name`：取簇内出现最频繁的岗位名；平局取更长/更具体的；
- **领域提示** `_field_hint`：取出现最多的领域；
- **技能画像** `_aggregate_skills`：按技能聚合权重与覆盖成员数，
  - 出现次数达到**严格多数** `len(members)//2 + 1` 的技能标为 `required`，其余为 `preferred`，
  - `weight = 技能权重和 / 出现次数`，`member_count` 记录覆盖成员数；
- **内聚度** `coherence`：簇内两两 `skill_similarity` 的均值（单成员簇取 `1.0`）；
- **摘要** `_summarize`：中文自然语言说明，附候选成员数、新颖度、内聚度与核心技能；
- **成员证据**：每个成员记录 `job_id`、名称、领域、新颖度、权重、排序。

最终按新颖度降序排序。

### 4.7 编排（`pipeline.py::run_discovery`）

组装以上步骤，返回 `DiscoveryAnalysisResult`（含 `analysis_version`、各项阈值/计数指标与候选集）。`ANALYSIS_VERSION = "emerging-role-discovery/1.1"`。

---

## 5. 持久化（数据模型与迁移）

`models/emerging_role.py` 定义四张表（迁移 `20260820_0042_create_emerging_role_discovery.py`）：

| 表 | 说明 | 关键约束 |
| --- | --- | --- |
| `emerging_role_discovery_runs` | 一次分析运行记录（版本化，供稳定性复算） | `novelty_threshold ∈ [0,1]`；`workspace_id` 索引 |
| `emerging_role_candidates` | 一个候选岗位定义 | `novelty/coherence ∈ [0,1]`、`member_count>0`、`status ∈ 枚举`；`(workspace_id, candidate_id)` 唯一 |
| `emerging_role_members` | 候选聚合到的成员岗位 | `novelty/weight ∈ [0,1]`、`sort_order>0` |
| `emerging_role_skills` | 候选聚合出的核心技能画像 | `requirement_type ∈ {required,preferred}`、`weight ∈ [0,1]`、`member_count>0` |

要点：
- 全部模型继承 `WorkspaceScoped`（多租户隔离）+ `Base`；
- 迁移挂接主线迁移 `20260822_0051` 末尾，维持**单一 Alembic head**（避免多 head 破坏 `alembic upgrade head`）；
- 四张表均带 `workspace_id` 外键与工作区索引，供工作区作用域查询使用。

---

## 6. 服务与仓储层

### 6.1 仓储（`storage/postgres/discovery.py`）

- `list_listings()`：查询**已发布/已批准**岗位的 `Job`/`JobVersion`/`JobVersionSkill`/`Skill`，
  组装成不可变 `JobListing`（仅保留 `PUBLISHED`/`APPROVED` 状态，构成"市场认可"的参照系）。
- `add_run(record)`：级联落库一次运行 + 候选 + 成员 + 技能画像。
- `list_candidates()` / `get_candidate()`：工作区作用域分页查询候选，详情用 `selectinload` 预取成员与技能。

注意：技能权重读取用 `float(row.weight if row.weight is not None else 1.0)`，
避免把合法权重 `0` 误当作 `1.0`（早期版本 `or 1.0` 的缺陷已在审核中修复）。

### 6.2 服务（`discovery/service.py::EmergingRoleService`）

- `analyze()`：取当前工作区作用域 → 读已发布岗位 → 跑 `run_discovery` → 落库 → 返回 `RunView`；
  事务提交由 Dishka 请求作用域承担，服务不主动 commit。
- `list_candidates()` / `get_candidate()`：分页查询候选列表与详情。

### 6.3 逻辑与数据分离

算法层（`discovery/*`）只依赖不可变 `schema` 对象，无 I/O、可离线单测；
仓储/服务层负责 ORM 与持久化。二者通过 `service_types.py` 的数据记录解耦。

---

## 7. API

`api/routers/emerging_jobs.py` 提供三个端点（遵循 `AccessControlledRoute` + `require_workspace` + `api_success/api_error` 约定，契约与 `contracts/api/openapi.yaml` 一致）：

| 方法 | 路径 | 权限 | 说明 |
| --- | --- | --- | --- |
| `POST` | `/api/v1/emerging-jobs/analyze` | `CATALOG_EDIT` | 触发一轮分析，返回运行摘要（`novelty_threshold`、`min_cluster_members` 可选） |
| `GET` | `/api/v1/emerging-jobs/candidates` | `CATALOG_READ` | 分页查询候选（`page`/`page_size`） |
| `GET` | `/api/v1/emerging-jobs/candidates/{candidate_id}` | `CATALOG_READ` | 查询候选详情（成员 + 技能画像），不存在返回 404 |

请求体模型 `EmergingRoleAnalyzeRequest` 继承项目统一的 `StrictRequestModel`（`extra=forbid`），并带边界校验。

工作区隔离由 `require_workspace` 鉴权 + 会话级 Workspace 作用域共同保证；服务方法不显式接收 `workspace_id`。

---

## 8. 评测机制（`discovery/evaluate.py`）

针对路线图"评测新兴岗位发现效果"，提供四个确定性指标：

| 指标 | 定义 | 用途 |
| --- | --- | --- |
| `member_precision`（精确率） | 候选全部成员中 golden 判为"新兴"的占比 | 衡量误报率 |
| `coverage`（覆盖率/召回） | golden 中"新兴"成员被候选簇覆盖的占比 | 衡量漏报率 |
| `mean_intra_coherence`（内聚度） | 候选簇内聚度均值 | 衡量是否过度切分 |
| `stability`（稳定性） | 两次分析覆盖成员集合的 Jaccard 重叠 | 衡量对阈值/输入鲁棒性 |

Golden 约定：`mapping[job_id] -> True/False`（该岗位是否被人工判定为新兴/尚未标准化）。指标全部为纯函数，便于离线评测与单测。

---

## 9. 测试

| 测试文件 | 覆盖 |
| --- | --- |
| `tests/unit/test_emerging_discovery.py` | 算法与管线单测（画像构建、新颖度、聚类、候选聚合、评测指标、边界条件） |
| `tests/unit/test_emerging_discovery_e2e.py` | E2E 工具脚本的确定性纯逻辑（安全守卫、解析、报告结构、HTTP 调用分发） |
| `tests/unit/test_migrations.py` | 迁移链单一 head 守卫（已更新为 `20260820_0042`） |
| `tests/unit/test_main.py` / `test_contracts.py` | 路由注册与 OpenAPI 契约一致性 |

配套工具脚本 `tools/run_emerging_discovery_e2e.py`：面向本地开发库的 HTTP 冒烟验证，验证 `analyze` / `candidates` / `candidates/{id}` 三端点契约与工作区作用域，并在 `finally` 中按本次 `discovery_run_id` 精确清理并验证零残留。

---

## 10. 独立代码审核

合并前调用独立子 agent 对全部改动做了只读审查，并修复了以下发现的问题：

| 级别 | 问题 | 修复 |
| --- | --- | --- |
| 阻塞 | 迁移原挂 `0041` 分支点 → Alembic 多 head | 改为挂接主线 head `20260822_0051` |
| 重要 | `row.weight or 1.0` 把合法权重 0 强制为 1.0 | 改为仅对 `None` 取默认值 |
| 重要 | 候选技能 majority 阈值对偶数簇不成立 | 改为严格多数 `len//2 + 1` |
| 建议 | candidates/skills 缺工作区索引 | 补 `workspace_id` / `(workspace_id,candidate_id)` 索引 |
| 建议 | E2E 工具硬编码工作区、缺表报错含糊 | 工作区改从 `settings.auth_dev_workspace_id` 读取；缺表给出明确提示 |

后端单元测试全套通过（除两个与本次无关的 Windows 环境预存失败：路径分隔符、文件权限位）。

---

## 11. 默认参数

| 参数 | 默认值 | 含义 |
| --- | --- | --- |
| `DEFAULT_NOVELTY_THRESHOLD` | `0.5` | 新颖度门槛 |
| `DEFAULT_SIGNATURE_SHARE` | `0.4` | 领域多数派画像的频次占比阈值 |
| `DEFAULT_MIN_PAIR_SIMILARITY` | `0.2` | 聚类最小综合相似度 |
| `DEFAULT_TITLE_RATIO` | `0.35` | 标题相似度在综合相似度中的权重 |
| `DEFAULT_MIN_CLUSTER_MEMBERS` | `1` | 保留主题所需最小成员数 |
| `DEFAULT_MIN_SKILL_MEMBERS` | `1` | 技能计入候选所需最小出现次数 |

这些参数在 `run_discovery()` 中可覆盖，便于按需调节并对稳定性做敏感性分析。