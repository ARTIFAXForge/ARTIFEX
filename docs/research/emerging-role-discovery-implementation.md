# ARTIFEX 新兴岗位发现模块实现报告

> 更新：2026-09-04；当前分析版本：`emerging-role-discovery/1.5`
> （代码口径以 `discovery/pipeline.py` 的 `ANALYSIS_VERSION` 为准；`1.5.0` 是定向生成的
> Prompt 版本 `directed-job-generation/1.5.0`，两者不是同一个东西，不要互相套用。）
>
> 模块边界：候选分析是可离线复现的确定性规则算法；正式新岗位生成使用有界 LLM。
> 岗位技能可以来自已有岗位 Evidence，或来自已经通过生态证据门槛的 `EcosystemSkillCandidate`；
> WebSearch 仍只能作为未验证公开上下文。
>
> 核心实现路径：`backend/src/artifex/discovery/`
>
> 适用范围：仅保留定向生成链（按用户方向生成并直接发布正式岗位）。
> 历史上的"分析发现"链（`analyze`/`candidates`、四张 `emerging_role_*` 候选表、
> `EmergingRoleService`、Agent 工具 `emerging_jobs.analyze/.candidates`）已于 2026-09-04
> 整体下线（迁移 `20260904_0097` 删除候选表）；分析算法层 `pipeline.py` 由定向生成链
> 继续复用。下文中关于候选表/服务/API 的章节保留为历史记录并标注现状。
>
> 对应路线图：`docs/architecture/artifex-capability-evolution-roadmap.md`「核心功能」两项
> - [x] 实现新兴岗位发现
> - [x] 评测新兴岗位发现效果

## 摘要

当前实现区分两条相互关联但不等价的链路（分析发现链已下线，仅存历史）：

| 链路 | 输入与输出 | 当前用途 | 发布语义 |
| --- | --- | --- | --- |
| ~~分析发现~~（已下线） | 已发布岗位技能画像 → `emerging-role-discovery/1.5` → `emerging_role_candidates` | ~~研究分析、候选比较、编辑留痕~~；算法层由定向生成链复用 | 候选表已由迁移 `20260904_0097` 删除 |
| 生态候选 | 全局生态 Evidence/Topic → 多源与成熟度门槛 → `EcosystemSkillCandidate` | 把旧 JD 未出现但已有可追溯生态证据的新能力提升为可引用候选 | `observed` 不可发布；仅 `verified` 可绑定工作区 Skill |
| 定向生成 | 用户岗位方向 + 已发布岗位/技能 Evidence + 已验证生态候选 → 有界 LLM → 完整岗位版本 | 岗位库中的“生成新岗位”主流程；Agent 工作台经 `emerging_jobs.generate` 审批工具触达同一条链 | 校验成功后直接发布 `JobVersion`；新生态技能保留候选 ID、生态 Evidence 和 Topic 谱系 |

定向生成入口为 `POST /api/v1/emerging-jobs/generate`，operationId 为
`generateAndPublishEmergingRole`，Prompt 版本为 `directed-job-generation/1.5.0`。系统自动创建或复用
“AI 新岗位发现”数据源，保存参考岗位、技能 Evidence、生态 Topic、已选候选、模型/Prompt/Token/耗时和幂等身份。
WebSearch 结果只作为未验证的公开上下文；它不能创建候选、不能提供 Evidence，也不能单独触发正式岗位技能。

### 0.1 解决旧 JobVersion 阻塞新技术的问题

旧岗位版本不再是新能力的唯一入口。生态扫描将有来源链的 `EcosystemEvidence` 聚合成候选，只有同时满足
跨来源独立事件、来源角色多样性、实体多样性、实践来源、`rising` 及以上生命周期和 `0.65` 置信度门槛时，
候选才为 `verified`。弱信号保留为 `observed`，不能进入正式岗位。

定向生成的 `allowed_skills` 同时列出岗位技能来源和 `verified_ecosystem_skill_candidate` 来源。发布时，
候选先落入全局候选表，再创建/复用当前工作区的正式 `Skill`；`JobVersionSkillEcosystemEvidence` 通过
候选—证据复合外键保存精确谱系。因此新技术不需要伪造旧 JD Evidence，但正式岗位仍必须能够回读到候选、
生态 Evidence 和 Topic 来源。岗位优化使用同一门槛；新增技能若没有唯一已验证候选，会在写入前失败。

因此，候选表中的 `needs_review` 等状态只表达分析记录状态，不构成当前产品的人工作业队列，
也不是正式岗位发布的前置条件。

新兴岗位发现是"找到以前不存在、但开始出现的岗位"。这类岗位的识别与普通岗位
**聚类/离群检测**不同：一个岗位"新不新"是相对"已有、常见的岗位"而言的，必须有一
个**先验参照系**。本项目以**领域多数派技能画像**（`field signature`）作为该参照系：

- 先按技能 / 标题相似度把已发布岗位聚成主题（cluster）；
- 每个已发布领域提取"出现频次占比达阈值"的必需技能并集，作为该领域的**典型画像**；
- 某主题的必需技能被这些典型画像覆盖得越少，其**新颖度越高**；
- 新颖度超过阈值的主题即为潜在新兴岗位，生成可查询、可编辑的分析候选。

候选分析算法是确定性纯函数，结果可离线复现、可用构造数据做单测；正式岗位生成则调用受证据和
结构化输出约束的 LLM。二者不能用同一条“候选审核发布”流程概括。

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

### 1.3 保守原则（1.3 引入，1.5 延续）

**缺证据 ≠ 新颖**：当某主题**没有必需技能**、或领域**没有画像先验**（冷启动小语料）
时，新颖度按 `0.0` 处理，不报出。

早期版本（≤1.2）此处返回 `1.0`（"潜在新兴"优先报出），实际运行暴露出系统性误报：
无技能画像的岗位、冷启动语料下的全部主题都会被判新兴，人工复核队列被噪声淹没。
历史版本把候选默认状态设为 `needs_review`，多报会使候选列表失去可用性；改为保守口径后，
历史合成端到端误报率（FPR）降至 0.02 量级（见 §12）。该数值是 1.3 合成评测结果，
不是 1.5 在真实市场上的准确率。

---

## 2. 总体流程

```
已发布/已批准岗位技能画像
        │
        ▼
 ① 粗聚类                  ── 乘法门控相似度(技能Jaccard×标题增强)，完全连接贪心聚类(阈值0.35)
        │
        ▼
 ② 领域多数派画像(signature) ── 某领域频次占比≥阈值(且绝对次数≥4)的必需技能并集
        │
        ▼
 ③ 融合新颖度打分           ── max(覆盖新颖度, 组合新颖度)
        │       ├─ 覆盖新颖度：1 − 主题必需技能被领域画像覆盖的比例
        │       └─ 组合新颖度：核心技能对中未被"确立"的比例
        │           (对级多数派 + leave-one-out 外部共现 + 领域画像对先验)
        ▼
 ④ 条件粗细分层筛选         ── 母簇过线直接保留；不过线则高门槛(0.65)细化救回新兴子簇；
        │                    成员数 ∈ [2,5] 编码"市场萌芽规模"先验
        ▼
 ⑤ 候选定义                 ── 聚合名称/领域/摘要/技能画像/内聚度，保存分析状态
        │
        ▼
 持久化到 emerging_role_* 四表，供 API 查询、编辑与研究留痕
```

---

## 3. 模块结构与职责

| 模块 | 职责 | 是否含 I/O |
| --- | --- | --- |
| `discovery/schema.py` | 不可变领域对象（`JobListing`/`MemberEvidence`/`CandidateSkill`/结果等） | 否 |
| `discovery/cluster.py` | 岗位聚类（技能相似度、标题门控相似度、完全连接贪心聚类） | 否 |
| `discovery/novelty.py` | 领域画像构建、覆盖/组合新颖度计算、融合与筛选 | 否 |
| `discovery/define.py` | 候选岗位定义生成（名称/摘要/技能/内聚度） | 否 |
| `discovery/pipeline.py` | 纯编排（聚类→画像→融合筛选→候选），暴露 `run_discovery()` | 否 |
| ~~`discovery/evaluate.py`~~ | 离线评测指标（精确率/覆盖率/内聚度/稳定性）；**文件已随分析链删除** | 否 |
| ~~`discovery/service.py`~~ | 面向 API 的服务编排（读已发布岗位、调算法、持久化、查询）；**文件已随分析链删除** | 是 |
| `discovery/service_types.py` | ORM 与 API 之间的数据传输记录 | 否 |
| `storage/postgres/discovery.py` | 仓储层（读岗位画像、装配生成参考证据、幂等重放记录） | 是 |
| ~~`models/emerging_role.py`~~ | 新兴岗位候选持久化模型；**文件已随分析链删除** | — |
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

把相似岗位聚成主题，采用**确定性完全连接（complete-linkage）贪心聚类**，
不引入随机聚类库，保证可复现。

- **技能相似度**：必需技能集合的**加权 Jaccard**：

  ```
  skill_similarity(a, b) = Σ(共同必需技能的权重和) / Σ(并集必需技能的权重和)
  ```

  空集合返回 `0.0`。

- **标题相似度**：岗位名（去空格、小写）的 `SequenceMatcher` 编辑相似度。

- **综合相似度（乘法门控，1.3 版修订）**：

  ```python
  cluster_similarity(a, b) = skill_similarity(a, b) * (1.0 + title_ratio * title_similarity(a, b))
  ```

  标题相似度只能**放大**已有的技能相似度，不能在技能毫不相干时单独把两个岗位连起来。
  旧实现 `max(skill, title_ratio * title)` 的 OR 语义会让"前端/后端工程师"这类仅标题
  相近的常规岗位连边（过度合并的主要来源之一）；技能无交集时综合相似度恒为 0。
  （性能上无交集对直接短路返回 0，跳过标题编辑距离计算。）

- **聚类（完全连接，1.3 版修订）**：预计算全部岗位对的相似度，筛出达到
  `min_pair_similarity`（默认 0.35）的边，按（相似度降序, 索引升序）依次处理；
  合并两个簇要求**跨簇任意两成员**相似度都达到阈值，否则放弃该边。
  旧实现为单连接（连通分量），"A~B、B~C 相似但 A~C 不相似"的链式合并会把
  不相关的主题串成一个大簇（过度合并的另一主要来源）。终态簇内任意两成员
  相似度 ≥ 阈值，按簇内最小 `job_id` 排序保证确定性。**不在此处过滤成员数**
  （是否保留由新颖度筛选决定）。

### 4.3 领域多数派画像（`novelty.py::build_field_signatures`）

为每个已发布领域构造"典型技能集"：

```python
def build_field_signatures(listings, *, signature_share):
    # 每个领域统计必需技能出现计数
    # 某技能成为典型技能的条件：
    #   count >= max(4, ceil(signature_share * field_size))
```

- `signature_share` 默认 `0.15`：主题核心技能在真实语料中通常只占领域 20-30%，
  0.4 的旧门槛会让画像过小、常规主题的覆盖新颖度虚高；
- 绝对下限 `4`（1.3 版加入）防止小语料时占比门槛退化到 2-3，把"2-3 条成员的
  新兴主题"自身的高频技能吸进画像，造成新兴主题被画像覆盖而系统性漏检；
- 各领域画像取**并集**，作为全语料的"已知技能先验"。

配套的 `build_field_signature_map` 返回"技能 → 其入画像的领域集合"，供组合新颖
的"领域画像对先验"使用（§4.5）。

### 4.4 覆盖新颖度（`novelty.py::cluster_novelty`）

```python
def cluster_novelty(required_skills, signatures) -> float:
    if not required_skills or not signatures:
        return 0.0                       # 缺证据 ≠ 新颖（1.3 版修订）
    covered = len(required_skills & signatures) / len(required_skills)
    return 1.0 - covered
```

即：主题必需的技能**被已知领域画像覆盖的比例越低，越新颖**。两种"缺证据"情形
（主题无必需技能 / 领域画像为空）都返回 `0.0`，理由见 §1.3。

### 4.5 组合新颖度与融合（`novelty.py::cluster_pair_novelty` / `combined_novelty`）

覆盖先验的盲区是"**用常见技能重新组合**"的新兴岗位（每个技能都常见、但组合本身
新）。组合新颖度补上这一信号：

```python
def cluster_pair_novelty(members, cooccurrence, *, established_threshold=2, signature_map=None):
    """主题组合新颖度 = 核心技能对中，未被"确立"的比例。"""
```

三个关键口径（均为 1.3 版为修复误报/漏报引入）：

1. **对级多数派**：判定单元是"被超过半数成员**真实共现**的技能对"。旧实现先取
   成员技能并集再全组合，会把"成员 X 的技能 a"与"成员 Y 的技能 c"这类从未在
   任何单条岗位内共现的**虚构对**计入——簇越大越异质，虚构对越多，直接制造误报；
2. **leave-one-out 外部证据**：一个对是否"已确立"看它在**本主题之外**的语料共现
   条数（全语料共现 − 本主题成员自身贡献）。不排除内部共现时，2-3 条成员的新兴
   主题其核心新组合自身就贡献 2-3 次共现，直接撞上 `established_threshold=2` 被
   判"已确立"——真新兴被自抵消而漏检；
3. **领域画像对先验**：若对的双方技能同属某一领域的典型画像，则该组合是该领域
   内的常规组合，直接视为已确立（不依赖语料共现密度的抽样运气）；跨领域对才需要
   外部共现证据——这正是"跨领域新组合"型新兴的判别特征。

无多数派共现对（技能组合无共识）返回 `0.0`（组合证据不足不报）。

**融合（`combined_novelty`）**：两类信号天然互补——跨领域组合型只有组合信号、
新技能型主要靠覆盖信号——线性加权会让弱信号稀释强信号（combo 型新兴在线性融合
下最多 0.5×pair 被阈值卡死，系统性漏检），故取 **max**：

```python
combined_novelty = max(coverage_novelty, pair_novelty)
```

`pair_novelty_weight` 仅作退化开关：`<=0` 纯覆盖先验，`>=1` 纯组合信号。

### 4.6 新颖主题筛选（`pipeline.py::_screen_novel_clusters_fused`）

筛选采用**条件粗细分层**（1.3 版引入）：

- **母簇自身过线**（规模与融合新颖度都达标）→ 直接作为候选，**不做细化**：
  渐进演化的新兴主题成员相似度天然低于 1.0，强制细化会把它们拆散而漏检；
- **母簇不过线**（或规模超出 `[min_cluster_members, max_cluster_members]` 区间）→
  在簇内用更高门槛（`refine_similarity`，默认 0.65）细化，把被常规簇吞并、分数被
  稀释的新兴子簇重新分离出来单独评分。

保留条件：融合新颖度 ≥ `novelty_threshold`（默认 0.65）**且** 成员数 ∈
`[min_cluster_members, max_cluster_members]`（默认 `[2, 5]`）。成员数区间编码
"市场萌芽规模"先验：至少 2 家相似岗位同时在招才构成市场证据（单条岗位只是噪声），
超过 5 条的簇是已成熟常规主题（应由领域字典收录，不属于"新兴发现"范畴）。

### 4.7 候选定义（`define.py::define_candidates`）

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

### 4.8 编排（`pipeline.py::run_discovery`）

组装以上步骤，返回 `DiscoveryAnalysisResult`（含 `analysis_version`、各项阈值/计数指标与候选集）。
当前 `ANALYSIS_VERSION = "emerging-role-discovery/1.5"`。1.5 在 1.3 的完全连接、乘法门控、
组合新颖和条件细化基础上，继续加入软技能清洗、最小组合新颖度 `0.4`、最小内聚度 `0.4`、
可选语义候选对和技能动态信号；缺少动态样本时保持中性，不伪造增长。

调用方注意事项：聚类为 O(n²) CPU 密集计算，定向生成服务（`discovery/job_generator.py`）
通过 `asyncio.to_thread` 在线程池中执行 `run_discovery`，避免阻塞事件循环。

---

## 5. 持久化（数据模型与迁移）

【已下线】`models/emerging_role.py` 曾定义四张表（迁移 `20260820_0042_create_emerging_role_discovery.py`
创建、`20260824_0057` 与 `20260904_0096` 扩列、`20260904_0097_remove_emerging_role_discovery`
删除；`0097` 的 downgrade 会按扩列后的完整 DDL 重建这四张表）：

| 表 | 说明 | 关键约束 |
| --- | --- | --- |
| `emerging_role_discovery_runs` | 一次分析运行记录（版本化，供稳定性复算） | `novelty_threshold ∈ [0,1]`；`workspace_id` 索引 |
| `emerging_role_candidates` | 一个候选岗位定义 | `novelty/coherence ∈ [0,1]`、`member_count>0`、`status ∈ 枚举`；`(workspace_id, candidate_id)` 唯一 |
| `emerging_role_members` | 候选聚合到的成员岗位 | `novelty/weight ∈ [0,1]`、`sort_order>0` |
| `emerging_role_skills` | 候选聚合出的核心技能画像 | `requirement_type ∈ {required,preferred}`、`weight ∈ [0,1]`、`member_count>0` |

要点：
- 四张表连同 ORM 模型、仓储读写方法与 `EmergingRoleService` 已随分析链下线一并删除；
  `downgrade` 可复现 `0042`+`0057` 的完整 DDL；
- 历史迁移 `20260820_0042`/`20260824_0057` 文件保留在迁移链上；当前仓库单一 Alembic head
  以 `tests/unit/test_migrations.py` 的守卫为准。

---

## 6. 服务与仓储层

### 6.1 仓储（`storage/postgres/discovery.py`）

- `list_listings()`：查询**已发布**岗位的 `Job`/`JobVersion`/`JobVersionSkill`/`Skill`，
  组装成不可变 `JobListing`（仅保留 `PUBLISHED` 状态，构成"市场认可"的参照系）；
  由定向生成链复用。
- `list_generation_references()` / `find_generation_replay()`：定向生成的证据包与幂等重放读取。

历史上另有 `add_run`/`list_candidates`/`get_candidate`/`update_candidate`/
`list_skill_demand_trends` 五个候选池方法，已随分析链下线删除。

注意：技能权重读取用 `float(row.weight if row.weight is not None else 1.0)`，
避免把合法权重 `0` 误当作 `1.0`（早期版本 `or 1.0` 的缺陷已在审核中修复）。

### 6.2 逻辑与数据分离

算法层（`discovery/pipeline.py` 等）只依赖不可变 `schema` 对象，无 I/O、可离线单测；
定向生成服务（`discovery/job_generator.py`）与仓储层负责编排、ORM 与持久化。
二者通过 `service_types.py` 的数据记录解耦。

---

## 7. API

`api/routers/emerging_jobs.py` 仅保留正式生成链（遵循
`AccessControlledRoute` + `require_workspace` + `api_success/api_error` 约定，契约与
`contracts/api/openapi.yaml` 一致）：

| 方法 | 路径 | 权限 | 说明 |
| --- | --- | --- | --- |
| `POST` | `/api/v1/emerging-jobs/generate` | `CATALOG_EDIT` | 从岗位方向和真实证据生成并直接发布正式岗位；需要 `Idempotency-Key`；成功返回 201/published |

历史上有 `POST /emerging-jobs/analyze` 与 `GET/PATCH /emerging-jobs/candidates*` 四条候选链路由，已下线删除。

`EmergingRoleGenerateRequest` 继承项目统一的
`StrictRequestModel`（`extra=forbid`），并带边界校验。生成请求的岗位方向为 8—1,000 个有效字符，
可选 field、level 和 WebSearch 辅助开关；公开搜索不能替代正式技能 Evidence。

工作区隔离由 `require_workspace` 鉴权 + 会话级 Workspace 作用域共同保证；服务方法不显式接收 `workspace_id`。

---

## 8. 评测机制（历史；`discovery/evaluate.py` 已随分析链下线）

评测层曾提供四个确定性指标（历史报告见 `docs/research/新兴岗位发现*.md`）：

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
| `tests/unit/test_emerging_discovery.py` | 算法与管线单测（画像构建、新颖度、聚类、候选聚合、软技能清洗、边界条件） |
| `tests/unit/test_agent_emerging_generate_tool.py` | Agent 审批工具 `emerging_jobs.generate` 的契约、摘要、输出投影与执行端口 |
| `tests/unit/test_migrations.py` | 迁移链与单一 head 守卫，包含 `0096 → 0097` 删表迁移及历史链 |
| `tests/unit/test_main.py` / `test_contracts.py` | 路由注册与 OpenAPI 契约一致性 |
| `tests/unit/test_directed_job_generation*.py` | 定向生成 API、Evidence/方向/质量 fail-closed、幂等与直接发布契约 |

历史上的 `test_emerging_discovery_e2e.py`、`test_emerging_llm_refine.py`、
`test_emerging_eval_contract.py`、`test_agent_emerging_jobs_tool.py` 及配套
`tools/run_emerging_discovery_e2e.py`、`tools/benchmark_emerging_*.py` 已随分析链下线删除；
离线评测结论存档于 `docs/research/` 下的三份历史评测报告。

---

## 10. 独立代码审核

### 10.1 初版（1.0/1.1）审核

合并前调用独立子 agent 对全部改动做了只读审查，并修复了以下发现的问题：

| 级别 | 问题 | 修复 |
| --- | --- | --- |
| 阻塞 | 迁移原挂 `0041` 分支点 → Alembic 多 head | 改为挂接主线 head `20260822_0051` |
| 重要 | `row.weight or 1.0` 把合法权重 0 强制为 1.0 | 改为仅对 `None` 取默认值 |
| 重要 | 候选技能 majority 阈值对偶数簇不成立 | 改为严格多数 `len//2 + 1` |
| 建议 | candidates/skills 缺工作区索引 | 补 `workspace_id` / `(workspace_id,candidate_id)` 索引 |
| 建议 | E2E 工具硬编码工作区、缺表报错含糊 | 工作区改从 `settings.auth_dev_workspace_id` 读取；缺表给出明确提示 |

### 10.2 优化版（1.3）历史代码审核

针对"误报严重、聚类过度合并"的 18 轮迭代优化（详见 §12），再次调用独立子 agent
做只读审查。算法实现、评测指标数值复现、测试断言强度均通过核验；发现并修复：

| 级别 | 问题 | 修复 |
| --- | --- | --- |
| 高 | 本文档整体停留在 1.1 版描述（连通分量、OR 融合、缺证据报 1.0 等） | 全文按 1.3 行为重写 |
| 高 | 对比评测报告残留"线性 0.5/0.5 加权融合"旧描述、数值与重生成 JSON 不一致 | 同步更新 |
| 中 | 评测脚本自定义 seed 时标签仍记录默认 SEEDS 常量（留出验证标签错位） | 改用局部 seeds 变量 |
| 中 | `run_discovery` 同步执行阻塞事件循环 | 服务层与 Agent 执行层改 `asyncio.to_thread` |
| 中 | `action_runtime.py` 缺 `asyncio` 导入（NameError） | 补导入 |
| 中 | 评测 TP 判据 `max(1, n//2)` 对奇数簇宽于严格多数 | 改 `n//2 + 1` |
| 中 | 链式合并阻断、标题门控、LOO、画像对先验、细化救回等新机制无单测锁定 | 补 7 个机制回归测试 |
| 低 | 评测 docstring 声称未实现的 trap_bridge；控制台硬编码 emerging=6；死代码；测试文件 BOM | 逐一修复 |

后端单元测试全套通过（除两个与本次无关的 Windows 环境预存失败：路径分隔符、文件权限位）。

---

## 11. 默认参数

| 参数 | 默认值 | 含义 |
| --- | --- | --- |
| `DEFAULT_NOVELTY_THRESHOLD` | `0.65` | 融合新颖度门槛（max 融合后取强信号） |
| `DEFAULT_SIGNATURE_SHARE` | `0.15` | 领域多数派画像的频次占比阈值（另有绝对下限 4 次） |
| `DEFAULT_MIN_PAIR_SIMILARITY` | `0.35` | 粗聚类最小综合相似度（完全连接） |
| `DEFAULT_TITLE_RATIO` | `0.35` | 标题相似度的乘法门控系数 |
| `DEFAULT_REFINE_SIMILARITY` | `0.65` | 母簇不过线时的簇内细化门槛 |
| `DEFAULT_MIN_CLUSTER_MEMBERS` | `2` | 保留主题所需最小成员数（市场萌芽证据） |
| `DEFAULT_MAX_CLUSTER_MEMBERS` | `5` | 成熟规模上限（超过视为常规主题） |
| `DEFAULT_MIN_SKILL_MEMBERS` | `1` | 技能计入候选所需最小出现次数 |
| `DEFAULT_PAIR_NOVELTY_WEIGHT` | `0.5` | 组合新颖参与开关（<=0 纯覆盖 / >=1 纯组合 / 其间 max 融合） |
| `DEFAULT_MIN_PAIR_NOVELTY` | `0.4` | 1.5 组合新颖硬下限，防止小语料画像稀疏造成覆盖误报 |
| `DEFAULT_MIN_COHERENCE` | `0.4` | 1.5 候选内聚度下限，剔除通用技能导致的异质拼接 |

这些参数在 `run_discovery()` 中可覆盖，便于按需调节并对稳定性做敏感性分析。

---

## 12. 优化迭代记录与端到端评测（1.2 → 1.3）

### 12.1 问题与根因

初版上线后实际运行效果不佳：**误报严重**（人工复核队列大量噪声，判断不出哪些是
真正正在出现的新岗位）且**聚类过度合并**（204 条岗位聚成单一 200 成员大簇）。
根因定位为五处：

1. 单连接聚类的链式合并（A~B、B~C 相似即并簇，A~C 可以毫不相关）；
2. 标题相似度的 OR 融合让仅标题相近的常规岗位连边；
3. 技能并集全组合产生大量"虚构技能对"，组合新颖度虚高；
4. 空技能/冷启动情形按 1.0 报出，"缺证据"被当成"新颖"；
5. 线性融合把强信号稀释到阈值之下（combo 型新兴最多 0.5×pair）。

### 12.2 迭代过程（共 18 轮，每轮跑评测）

| 轮次 | 关键改动 | 端到端 F1 |
| --- | --- | --- |
| r1（基线） | 1.2 版行为复测 | 0.000（P=0.08，全误报） |
| r3 | 单连接 → 完全连接贪心聚类 | 0.31 |
| r4-r5 | LOO 外部共现 + 成员门控 | 0.45 |
| r7 | 线性融合 → max 融合 + 画像对先验 | 0.62 |
| r10-r11 | 条件粗细分层 + 参数扫描定门槛（0.65/0.35/0.65） | 0.89 |
| r13 | 评测数据注入通用技能（Git/Linux/Docker），消除评测过乐观 | 0.89（更难语料） |
| r15 | 画像占比 0.4 → 0.15 + 绝对下限 4 | 0.93 |
| r16-r18 | 默认参数冻结 + 复验 | 0.964 |

聚类质量同步改善：over_merge_rate 1.0 → 0.51，purity 0.04 → 0.65
（完全连接的剩余 0.51 来自"渐进演化主题与常规主题天然相邻"的设计权衡，
由条件细化在筛选层补偿，不再向候选层传导）。

### 12.3 最终评测（历史；脚本 `tools/benchmark_emerging_e2e.py` 已随分析链删除）

端到端评测从 `JobListing` 语料直接调用生产 `run_discovery` 全链路，合成数据含
8 类主题（5 类陷阱 + 2 类新兴 + 常规），并注入通用技能（Git/Linux/Docker）
模拟真实语料的公共技能噪声：

| 指标 | 训练 seeds ×10 | 留出 seeds ×6（未参与调参） |
| --- | --- | --- |
| 精确率 P | 0.933 | 0.917 |
| 召回率 R | 1.000 | 1.000 |
| F1 | **0.964** | **0.955** |
| 误报率 FPR（主题污染率口径） | 0.019 | 0.026 |
| TP / FP（每 seed 平均） | 5.0 / 0.4 | 5.0 / 0.5 |

误报来源（平均每 seed）：established 型 0.5（成熟主题边界案例）、个别
trap_longtail / trap_title 残留；漏报为 0。评测明细与全部历史轮次见
`backend/evaluation/emerging_e2e_benchmark.json`。

### 12.4 版本演进

| 版本 | 关键行为 | 状态 |
| --- | --- | --- |
| 1.1 | 单连接聚类、OR 融合、缺证据报 1.0、线性融合引入组合新颖 | 已被 1.3 替代 |
| 1.2 | 参数微调 | 已被 1.3 替代 |
| 1.3 | 完全连接 + 乘法门控 + 对级多数派/LOO/画像对先验 + max 融合 + 条件粗细分层 + 规模区间 [2,5] | 历史基线 |
| 1.4 | 软技能清洗、LLM 辅助评测、动态能力信号与候选编辑 | 历史真实 JD 评测版本 |
| 1.5 | 最小组合新颖度、最小内聚度、语义候选对和动态样本中性边界 | **当前分析版本** |

当前 1.5 尚未在独立大规模真实 Gold 上重新计算 Precision/Recall/F1；上文 1.3 合成结果与 1.4 的
70 JD 只读结果均保留为历史证据，不得直接改写成 1.5 当前准确率。正式岗位是否发布由
`generateAndPublishEmergingRole` 的证据和输出门禁决定，而不是候选状态。
