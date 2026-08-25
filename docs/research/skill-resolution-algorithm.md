# ARTIFEX OpenFuse 技能归一融合算法技术报告

> 版本：2026-08-26
>
> 算法名称：ARTIFEX OpenFuse
>
> 中文全称：ARTIFEX 开放世界约束式技能归一融合算法
>
> 英文释义：ARTIFEX Open-World Constrained Skill Fusion
>
> 核心实现类：`JointOpenWorldSkillResolver`
>
> 适用范围：JD 首次技能提取结果的源头规范化，以及 PostgreSQL 技能本体中存量碎片的受约束融合

## 摘要

招聘 JD 中的同一技能经常以不同表面形式出现，例如“上进心强”与
“进取心”、“学习能力强”与“学习能力”，以及 `Excel`、`MS Excel` 和
`Microsoft Excel`。与此同时，名称相近并不代表用途相同，例如 `Python`
与 `Python数据分析`、“学习能力”与“强化学习”。如果只按字符串相似度或传递闭包
合并，很容易把不同应用领域粘成一个概念。

ARTIFEX 当前分支将这个问题拆成两层。第一层作用于 LLM 首次结构化提取：
Prompt 要求模型输出可跨岗位复用的最小技能概念名，输出校验器再用窄口径确定性
规则去掉特质类名称的要求语气和程度修饰，并合并同一次提取中归一后同名的
mention。这一层不查询 `skill_aliases`，也不执行数据库 Skill 合并。

第二层是存量技能的“确定性主判定 + 有界 LLM 拒判复核”保守融合器。它先用
固定窗口、固定桶窗口和固定 `top-k` 构造稀疏候选图，再结合名称规则、技能类别、
JD 领域、岗位标题、上下文 sense 和独立证据共现，将候选对判为 `EXACT`、`RELATED`、
`DIFFERENT` 或 `ABSTAIN`。只有无硬 blocker 的少量语义型 `ABSTAIN` 会送入 LLM；
高置信 `EXACT` 仍需通过 profile 指纹、complete-link 和写库前重验证。最终事务迁移别名、
岗位关系和证据。

这套双层方案正式命名为“ARTIFEX OpenFuse”。它是 ARTIFEX 的工程算法名，不是某篇
论文的题名，也不是对单篇论文算法的复现。

## 1. 问题定义

输入同时包含首次提取的技能 mention 集合 \(M=\{m_1,\ldots,m_J\}\)，以及当前有效
技能集合 \(S=\{s_1,\ldots,s_N\}\)。源头规范化函数 \(c(m)\) 只根据当前 mention 的文本形态
产生可复用概念名；同一次提取中的 \(c(m)\) 归一键相同时，合并其需求类型、分数和
证据。它不使用历史别名或其他 JD 上下文。

存量融合层中，每个技能 \(s_i\) 不是只有一个名称，而是一个 profile：

- `skill_id`、原始名称和统一规范化名称；
- 当前技能已持久化的历史别名；
- 技能类别与审核状态；
- 该技能在当前 JD 版本中的 observation，包括岗位领域、岗位标题和 Evidence ID。

候选召回同时使用 canonical `Skill.name` 和当前技能已经持久化的 `skill_aliases`：
若某个历史别名恰好是另一个有效技能的 canonical 名称，直接产生受约束候选；词面比较
也会检查双方的已有别名。正式合并时，来源技能名称和原有别名全部迁移至目标技能，
并按 Workspace 内的规范化名称去重。

存量融合层需要输出若干互不冲突的合并簇。每个簇包含一个规范目标和一个或多个
来源技能。设计目标按优先级排列如下：

1. 不自动合并不同用途或不同语义的技能；
2. 在首次提取边界阻断程度修饰造成的新碎片，不用别名表倒推模型输出；
3. 自动消除存量中有充分证据的别名和格式碎片；
4. 候选生成与簇修复相对于技能数 \(N\) 保持次二次增长；
5. LLM 调用数和单次 context 有硬上限，失败时保持 `ABSTAIN`，不得放宽硬约束；
6. 自动运行时具备重验证、互斥、回滚、审计和重试能力。

这意味着算法优化的不是“合并率最大”，而是“无人值守写库时的错误合并风险最小”。
证据不足的候选保持独立，不会为了缩减率被强制归类。

## 2. 算法命名、方法定位与文献关系

### 2.1 算法命名

当前方案的正式名称为 **ARTIFEX OpenFuse**，中文全称为“ARTIFEX 开放世界约束式
技能归一融合算法”。

- **Open** 表示开放世界边界：新概念和证据不足都是合法状态，系统可输出 `ABSTAIN`，
  不强制归入已有技能。
- **Fuse** 表示有证据的归一与融合：同一次提取内只融合规范后同名的 mention；存量层只融合
  通过全部硬约束的 `EXACT` 簇。
- **Constrained** 强调 cannot-link、complete-link、有界 LLM 和写库前重验证，而不是追求最大合并率。

`JointOpenWorldSkillResolver` 仍是存量解析核心的代码类名；本次命名是文档和算法层的
统一名称，不暗示已对公共 API 或持久化契约做破坏性重命名。

### 2.2 方法定位与文献关系

经典 record linkage 已经包含 `link / non-link / possible link` 的决策思想；其中
`possible link` 说明系统可以在证据不足时拒绝二选一，而不必强制匹配
([Fellegi & Sunter, 1969](https://doi.org/10.1080/01621459.1969.10501049))。
大规模 entity resolution 通常先做 blocking 或 filtering，减少原本可能达到
\(N(N-1)/2\) 的比较数
([Christen, 2012](https://doi.org/10.1109/TKDE.2011.127)；
[Papadakis et al., 2020](https://doi.org/10.1145/3377455))。

只做独立的 pairwise 判断仍可能产生传递错误。关系型数据中的 collective entity
resolution 强调联合使用属性和关系证据
([Bhattacharya & Getoor, 2007](https://doi.org/10.1145/1217299.1217304))；
must-link/cannot-link 约束和正负边聚类则说明，成对冲突应进入全局簇决策，而不能被
一条相似边覆盖
([Davidson & Ravi, 2005](https://doi.org/10.1137/1.9781611972757.13)；
[Bansal, Blum & Chawla, 2004](https://doi.org/10.1023/B:MACH.0000033116.57574.95))。
开放集识别进一步提供了“未知是合法输出”的原则
([Scheirer et al., 2013](https://doi.org/10.1109/TPAMI.2012.256))。

ARTIFEX 只借用这些问题分解和安全原则：它没有实现 Fellegi–Sunter 概率模型、
correlation clustering 优化器或视觉 open-set 模型，也不应把当前工程分数解释成
校准概率。OpenFuse 借鉴了 entity resolution、blocking、拒判、collective
resolution、约束聚类和 canonicalization，但阈值、规则和事务流程均是针对当前
招聘技能数据设计的。

## 3. 总体流程

```mermaid
flowchart LR
    subgraph SOURCE["第一层：首次提取规范化"]
        A["确定性清洗后的 JD 片段"] --> B["LLM 结构化首次提取"]
        B --> C["窄口径名称规范化"]
        C --> D["同结果同名 mention 融合"]
        D --> E["持久化 parsed_result；原始响应单独留存"]
    end
    subgraph STORE["第二层：存量技能受约束融合"]
        F["有效技能 + 当前 JD observations"] --> G["多路排序与有界分桶"]
        G --> H["稀疏候选图与上下文特征"]
        H --> I["EXACT / RELATED / DIFFERENT / ABSTAIN"]
        I --> J["有界 LLM 复核可复核 ABSTAIN"]
        J --> K["cannot-link 与 complete-link 簇修复"]
        K --> L["canonical target + 写库前重验证"]
        L --> M["原子迁移别名、关系、Evidence、审计与 Outbox"]
    end
    E --> F
```

图中两层的数据边界不同：第一层改写的是首次提取的解析结果，第二层才会对
PostgreSQL 中的存量 Skill 执行合并事务。

### 3.1 首次提取规范化

首次提取的 Prompt 和 extractor 版本均为 `1.3.1`，输出 Schema 仍为 `1.3.0`；本次只改变
技能名称的规范化语义，没有增删结构化字段。实现位于
[`job_posting.py`](../../backend/src/artifex/extraction/job_posting.py) 的
`canonicalize_extracted_skill_name()` 和输出校验器，Prompt 约束位于
[`job_posting_extraction.py`](../../backend/src/artifex/llm/prompts/job_posting_extraction.py)。

确定性处理顺序如下：

1. 对名称做 Unicode NFKC 与空白规范化；
2. 只当剩余短语长度充足且以“能力、意识、思维、素养、精神、态度、力、心”等特质名词结尾时，
   去掉“具备、具有、拥有”要求语气和“强、较强、良好、优秀、突出”等程度修饰；
3. 对可明确统一的软技能做窄口径语义映射，当前将“上进心、有上进心、有进取心”统一为
   “进取心”；
4. 对同一次抽取中归一键相同的技能保留首次出现顺序，`required` 优先于 `preferred`，
   `weight` 和 `confidence` 取最大值，Evidence ID 按稳定顺序去重并集；
5. 如果归一后同名技能的 category 冲突，触发模型重试，不静默合并。

安全负例被显式保留：“强化学习”不会变成“学习”，`Python数据分析` 不会变成 `Python`，
“有氧能力”不会变成“氧能力”。规范后的 parsed result 用于后续持久化和建图，模型原始
response 仍单独保留，便于审计和重放。

### 3.2 存量技能融合边界

OpenFuse 的存量融合核心实现位于
[`skill_resolver.py`](../../backend/src/artifex/ontology/skill_resolver.py)，
数据库 profile 装载位于
[`skill_resolution.py`](../../backend/src/artifex/storage/postgres/skill_resolution.py)。
这一层从已持久化的有效技能与当前 JD observations 出发；现有 `skill_aliases` 会随
profile 一起装载，参与显式 alias 候选和词面比较，并在最终
合并事务中迁移、去重。首次提取规范化仍不查询历史别名，两个层次的边界没有变化。

## 4. 稀疏候选生成

全量两两比较是 \(O(N^2)\)。当前实现先为每个技能生成 11 组廉价排序键：

- 去空格和非语义标点后的 compact key，以及其逆序；
- 去 Microsoft/MS 前缀后的 vendor key；
- 去“能力”后缀后的 ability key；
- 按技能类别限制的窄口径 semantic-alias key，例如“团队合作 / 团队协作”、
  “文案写作 / 文案撰写”和“性能调优 / 性能优化”；
- 去高语境包装词后的 contextual-wrapper key；当前仅覆盖受限的“能力”、`问题解决法`、
  `仿真分析` 和 `文件处理` 形态；
- 括号外文本与单一括号内文本；
- 英文缩写；
- 字符 bigram 摘要；
- 英文 token 无序签名。

每一路排序只比较后续固定窗口内的元素，默认窗口 \(W=48\)。对 compact、vendor、
ability、semantic-alias、contextual-wrapper、括号、缩写和 token 等精确键再分桶，每个元素也只向后比较默认
\(B=64\) 个成员。候选至少要命中一条名称规则，或达到词面候选阈值 0.52。

同一技能对可能同时出现在多条排序路径和分桶中，但只执行一次名称规则和词面分析。
规范化名称、字符 bigram、包装词和 semantic-alias key 使用最多 32,768 项的有界 LRU
缓存，避免在跨路径重复比较时不断构造同一字符串特征。

词面分数取以下三者的最大值：compact 字符串的序列相似度、字符 bigram Jaccard、
以及短字符串被长字符串包含时的长度比。最后每个节点保留默认 `top_k=24` 的优先
候选，同时保留有强别名规则的边。强边本身也只能来自前述有界窗口，因此不会重新
退化为全对扫描。

默认参数和不可绕过的硬上限如下：

| 参数 | 默认值 | 硬上限 | 作用 |
|---|---:|---:|---|
| `candidate_window` | 48 | 64 | 每一路排序的局部比较宽度 |
| `bucket_window` | 64 | 64 | 同键桶内的局部比较宽度 |
| `top_k` | 24 | 64 | 每个技能保留的普通候选数 |
| `max_senses` | 6 | 8 | 单技能最多上下文 sense 数 |
| `max_cluster_size` | 12 | 16 | 自动合并簇的成员上限 |
| `repeated_cooccurrence_threshold` | 3 | 100 | 独立证据重复共现的阻断阈值 |

## 5. 上下文建模与成对判定

### 5.1 名称规则不是最终结论

名称规则负责识别显式别名形式，包括：

- 空格、大小写或非语义标点差异，例如 `Spring Boot` / `Springboot`；
- 安全的 Microsoft 产品前缀，例如 `Excel` / `Microsoft Excel`；
- 括号内显式全称或缩写，例如 `PS (Photoshop)` / `Photoshop`；
- 括号组件集合相同但顺序不同；
- 类别内经过逐项核查的语义等价表达，例如“团队合作 / 团队协作”、“跨部门协作 /
  跨部门协同”、“文案写作 / 文案撰写”、“市场调研 / 市场研究”、“性能调优 /
  性能优化”、“达人营销 / 红人营销”，以及受限的 Agent 工具使用、开源贡献和
  光影色彩排列变体；
- “能力”后缀、连接词变体和英文缩写等需要上下文的弱规则。

规则不会无条件把所有相似名称合并。重复独立共现、语义标点、版本号、原子/复合
概念、用途修饰词和超大别名连通分量会先形成阻断或降级信号。

### 5.2 JD 上下文与 sense

对每个技能，算法从当前有效 JD 版本聚合三类上下文：

- `category_score`：技能类别是否一致；
- `field_score`：岗位领域计数向量的 cosine；
- `title_score`：岗位标题字符 bigram 计数向量的 cosine。

整体上下文分数为：

\[
context=0.50\,category+0.30\,field+0.20\,title.
\]

对容易出现用途差异的类别，observation 再按领域和标题贪心归入最多 6 个 sense；
编程语言、框架、数据库、云原生和 AI 基础实体则使用单一 sense。两个技能会得到
最佳 sense 对齐分数以及左右两侧的 sense 覆盖率。最终排序分数为：

\[
score=0.58\,name\_prior+0.27\,context+0.15\,sense.
\]

这些权重和阈值是确定性的工程参数，不是通过人工 gold 校准出的概率。

### 5.3 四类关系

| 关系 | 含义 | 后续行为 |
|---|---|---|
| `EXACT` | 同一技能的别名或等价表面形式 | 可以进入合并图 |
| `RELATED` | 有关联，但范围、版本、组合或用途不同 | 保持独立，并阻止同簇 |
| `DIFFERENT` | 类别或证据明确冲突 | 保持独立，并作为 cannot-link |
| `ABSTAIN` | 看起来相近，但证据不足或结构风险过高 | 保持独立，不自动猜测 |

非 `EXACT` 关系不会物化为本体边，也不会自动创建人工复核任务。其中 LLM
产生的合法非 `EXACT` review 会进入指纹缓存，在输入和策略未变时跨轮重放，用于
阻断同簇并避免重复 LLM 调用；它不是一条已发布的技能语义关系。

主要判定顺序如下：

1. 同一批当前 JD 版本中，如果两个技能至少 3 次以互不相同的 Evidence 同时出现，
   判为 `DIFFERENT`；这能阻止经常被招聘方并列要求的两个概念被误当别名。
2. `C` / `C++` 一类语义标点冲突，以及不同自然语言、教学学科、工程学科、短技术产品、
   数据模态或岗位角色与技能的混淆直接判为 `DIFFERENT`。例如 `MySQL / MSSQL`、
   “英语 / 日语”、“音频处理 / 视频处理”和“项目经理 / 项目管理”不会进入 LLM。
   版本号差异、原子/复合差异、额外脚本或进度范围、战略/策略差异、大模型与大语言
   模型范围，以及预训练/后训练阶段差异判为 `RELATED`。
3. 超过最大别名连通分量时判为 `ABSTAIN`，不拆出一个看似安全的小簇冒险写库。
4. 在硬阻断均未命中后，compact、白名单 vendor、组件集合、可靠括号别名和同 category
   的窄口径 curated semantic alias 可以判为 `EXACT`。语义映射不跨技能类别，也不能
   覆盖 scope、组件、重复独立共现或其他硬阻断。
5. `Python数据分析` 相对 `Python` 多出的“数据分析”属于有意义的用途残差，因此
   判为 `RELATED`，不会因为包含关系而合并。
6. 模糊 vendor、“能力”后缀、连接词和缩写各自有不同的类别、领域、sense、覆盖率
   或最小 support 门槛，并非共用一组全都必须满足的条件；不满足时按规则分别转为
   `DIFFERENT`、`RELATED` 或 `ABSTAIN`。
7. `业务建模能力/业务建模`、`8D问题解决法/8D` 一类 contextual-wrapper 候选只有在
   category 相同、field cosine 至少 0.99、整体 context 至少 0.90、sense 至少 0.85 且
   两侧 sense 覆盖均至少 0.80 时才判为 `EXACT`；名称规则本身不等于合并结论。
8. 普通词面相似只有在词面分数至少 0.95 且上下文证据密集时才能自动合并。

完整顺序及阈值见
[`_decide_pair()`](../../backend/src/artifex/ontology/skill_resolver.py)。

### 5.4 有界 LLM 拒判复核

LLM 不是第二个全量 Resolver。系统只从稀疏候选图中选择原因属于
`low_support_ability`、`wording_variant_without_context`、
`ambiguous_acronym` 或 `plausible_but_not_equivalent`，且没有任何确定性 blocker 的
`ABSTAIN`。`RELATED`、`DIFFERENT`、用途/版本/组合差异、语义标点冲突和
`overlarge_alias_component` 永远不会交给模型改判。

没有结构化名称规则、且只是 `plausible_but_not_equivalent` 的候选还需达到至少 0.65
的词面分数，避免为低相似、低收益噪声付费；强别名规则仍可保留低词面但结构明确的
候选。

默认单轮最多选择 64 对，按确定性分数和 ID 稳定排序；每次请求最多 16 对，每个
技能最多携带 5 条按出现次数聚合的岗位领域与标题和 4 个去重后的已有别名，单个 Prompt 不超过 24000 字符，
结构化输出不超过 4096 tokens。
模型严格输出 `EXACT / RELATED / DIFFERENT / ABSTAIN`、置信度、原因码和短理由。
输入会明确给出 `exact_acceptance_threshold`，提示模型只有真正可互换时才能返回达到
该门槛的 `EXACT`，否则必须输出 `RELATED`、`DIFFERENT` 或 `ABSTAIN`。只有置信度
至少 0.95、且原因码允许的 `EXACT` 才会晋升；其余结果保持或加强 cannot-link。
超时、结构错误、遗漏/重复 pair ID 或拒答使该批保持原 `ABSTAIN`，并使持久化
Outbox 请求指数退避重试，不会被当作成功消费。

每条复核记录绑定完整 profile 与确定性 PairFeatures 的 SHA-256 指纹，并记录模型名和
Prompt 版本。所有合法结果都持久化到 `skill_pair_reviews`，唯一键为输入指纹和
reviewer 策略指纹；后者覆盖模型、endpoint、Prompt、接受阈值和有界 context 配置。
每轮先用短事务批量读取缓存，然后在无 Session 状态下只复核未命中候选；合法新结果
再用独立短事务 `ON CONFLICT DO NOTHING` 保存。写库合并事务只重放已有记录，
不调用 LLM；任何名称、类别、状态、岗位语境或 Evidence 变化都会造成输入指纹不一致，
从而自动忽略过期缓存并拒绝过期计划。复核后的边会重新进入
同一个 complete-link 修复器，模型不能直接指定簇或 canonical target。

## 6. 联合簇修复与规范目标选择

若只对所有 `EXACT` 边做普通并查集，`A≈B`、`B≈C` 就会推出 `A≈C`，即使
`A` 和 `C` 没有证据或已经冲突。这是技能跨用途串联的主要风险。

当前修复器按置信度和特征分数从高到低处理 `EXACT` 边。合并两个已有分量之前，
要求：

- 合并后的成员数不超过 `max_cluster_size`；
- 两个分量之间的每一个成员对都存在显式判定；
- 每一个跨分量判定都必须是 `EXACT`；
- 任一 `RELATED`、`DIFFERENT`、`ABSTAIN` 或缺失边都会阻止传递合并。

这相当于一个保守的 complete-link 准入规则。它没有求解一般 correlation clustering
目标，而是用稀疏图上的硬约束牺牲召回率，避免桥接边放大一次误判。

簇形成后，canonical target 按固定顺序选择：

1. 状态优先级 `published > approved > needs_review > draft`；
2. 当前 JD observation support 更高；
3. 名称更短；
4. 名称和 `skill_id` 的稳定字典序。

这保证输入顺序变化不会改变结果。canonicalization 的概念可追溯到数据库记录规范化
研究，但当前选择器是 ARTIFEX 自己的确定性策略
([Culotta et al., 2007](https://doi.org/10.1145/1281192.1281217))。

## 7. 复杂度与 LLM context

实现中声明的参数化复杂度为：

\[
O(PN\log N + PN(W+B) + MD + NDC^2).
\]

其中 \(N\) 是技能数，\(P\) 是固定的排序/分桶路数，\(W/B\) 是窗口，\(K\) 是
每节点保留候选数，\(D\) 是有界候选度，\(C\) 是最大簇大小，\(M\) 表示需要参与
上下文统计的 observation/特征规模。源码和 README 没有单独形式化定义 \(M\)，
这里是根据 profile Counter、same-job Evidence 检查等循环给出的实现解释。
代码中的 metrics 字符串把候选度写成 \(D\le K+P(W+B)\)；由于无向边也可能由另一
端的 `top_k` 选择或由强规则保留，更稳妥的渐近表述是
\(D=O(K+P(W+B))\)，而不是把该不等式当作严格度数证明。\(P,W,B,K,C\) 均有代码级
硬上限，因此相对于 \(N\) 的候选和修复部分为次二次。只有在技能名长度有界且
上下文规模满足 \(M=O(N)\) 时，整体主导项才接近 \(O(N\log N)\)；若每个技能关联的
observation 持续增长，运行时间仍随 \(M\) 增长。内存也随 active profile、当前 JD
observation 和 Evidence 总量增长，不能仅根据技能数推断峰值内存。

设单轮允许复核的硬上限为 \(L=64\)，批大小为 \(Q=16\)，单个 Outbox
请求的续跑页数上限为 \(H=16\)，单 Prompt 字符上限为
\(T=24000\)。候选选择增加至多 \(O(DN\log(DN))\) 的稳定排序；由于 \(D\) 和
\(L\) 均有代码级上限，它仍落在 \(O(N\log N)\) 主项的常数倍内。模型请求数至多为
\(\lceil L/Q\rceil=4\) **每轮**，单次 context 为 \(O(T)\)，不会把 5645 个技能或全部
`ABSTAIN` 塞入一个上下文。导入抽取与技能复核共享应用级
`ARTIFEX_LLM_CONCURRENCY` semaphore，复核自身另受默认 4 的并发上限约束。

因此，引入 LLM 不改变候选图的次二次边界。它只在每轮固定预算内提高拒判召回，不能
把算法变成全对语义比较。若当前未缓存候选数为 \(U>L\)，Outbox 保持 `pending`
并延迟续跑。profile 稳定时需要 \(R=\lceil U/L\rceil\) 轮，每轮持久化成功结果，
下一轮只处理未命中页。持续导入会使 profile 指纹变化并可能破坏单调性，因此每个
请求最多执行 \(H\) 页，仍未排空则显式进入 `failed`。这使每个触发事件的正常分页
逻辑批次上限为 \(H\lceil L/Q\rceil=64\)；实际 HTTP 尝试数还受模型客户端/结构化输出
重试影响，并由 `LLM_MAX_RETRIES`、总超时以及 Outbox 最大失败重试次数共同封顶，
不应把 64 误解为最底层 provider 请求的绝对上限。
因为稀疏候选边数本身受 \(O(DN)\) 约束，完整排空 backlog 的 LLM 总复核数仍是线性于
实际候选边，但总 token 费用不再是“每个 task 固定 64 对”；上线时必须按 backlog 监控费用。

## 8. 自动触发与写库安全

当前代码路径设计为全自动运行，`EXACT` 簇不需要人工确认；这说明当前分支行为，
不等于已经部署到生产环境。流程如下：

1. ImportTask 第一次进入 `succeeded` 或 `failed` 终态时，在更新任务状态的同一
   PostgreSQL 事务中写入 `skill.resolution.requested` Outbox；
2. 应用内 SkillResolutionWorker 被本地通知唤醒，同时持续轮询持久化 Outbox；
3. Worker 用专用 connection 取得 `skill-resolution-run` PostgreSQL session advisory
   lock，立即提交以结束隐式事务；再用一个短 Session 批量 claim、校验并提交请求，
   跨 LLM 阶段只携带 event ID；
4. 多个终态事件被合并成一轮增量解析；通过
   `ImportTaskItem -> JobVersionSource -> JobVersionSkill` 找出本批 focus skill，
   仍加载 active skill 画像，但只保留至少一端属于 focus 的候选边。计划关闭 Session，
   用第二个短 Session 按当前输入与策略指纹批量读取缓存，关闭后才在事务外复核
   未命中的有界 `ABSTAIN`；合法新结果在另一短事务中幂等保存。新终态请求
   留在 Outbox，进入下一轮；
5. 若仍有 LLM 失败批次或预算分页，本轮只保存 review 缓存，不写技能合并；计划
   完整后，在同一个事务中依次锁定所有计划簇、重新装载最新 profile、重跑确定性
   Resolver，并只重放指纹匹配的 LLM review；
6. 成员集合、canonical target、review 指纹或完整 `EXACT` 关系发生变化时，拒绝过期计划；
7. 通过后复用 `SkillService.merge_skills()`：来源名称补为 target alias，已有 alias
   迁移去重；重复 JD 关系折叠时 `required` 优先于 `preferred`，weight/confidence 取
   最大值，Evidence 去重迁移；随后归档来源技能，并写审计日志与
   `skill.merged` Outbox；
8. 所有簇都通过后只执行一次 `commit()`；任一簇失败则整轮回滚。完成后用新的短
   Session 按 event ID `FOR UPDATE` 重取请求并标记处理；可恢复失败
   使用数据库中的最新 retry_count 指数退避。进程在 LLM 阶段取消时没有活动事务，
   触发事件仍为 `pending`；LLM 超时、服务错误或非法结构化输出也会使请求
   进入持久化重试，而不是被当作成功消费，也不会留下部分合并。若只是未缓存候选超过
   单轮预算，则不增加 retry_count，而是保持 `pending` 并延迟续跑下一页；单个请求
   达到默认 16 页上限后仍有 backlog，会进入 `failed` 并记录安全上限原因；

自动 Worker、HTTP 手工合并和 CLI 使用同一把全局锁。自动解析期间，HTTP 合并返回
`409 SKILL_MERGE_IN_PROGRESS`，避免手工操作插入自动轮次。CLI 的 `--apply` 默认仍
要求输入数据库名和簇数确认；等待人工输入时会释放全局锁，确认后重新取锁并
逐簇验证原计划。只有受控任务显式传入 `--yes` 才跳过确认。也就是说，
“线上自动 Worker 无人工确认”和“手工 CLI 默认确认”是两个不同入口。

相关实现见
[`import_worker.py`](../../backend/src/artifex/ingestion/import_worker.py)、
[`skill_resolution_worker.py`](../../backend/src/artifex/ontology/skill_resolution_worker.py)、
[`skill_resolution_service.py`](../../backend/src/artifex/ontology/skill_resolution_service.py)
和 [`skills.py`](../../backend/src/artifex/storage/postgres/skills.py)。

## 9. 当前实验结果

本节两组数值实验均生成于 2026-08-01，早于首次提取规范化 `1.3.1`。它们只评估
OpenFuse 的存量技能解析与事务路径，本次没有重跑 1000 JD 端到端抽取，因此不能用
下列数字声称源头规范化已带来某个实际缩减率。

### 9.1 同一批 1000 条 JD 的确定性基线结果

2026-08-01 的固定快照使用 1000 条 JD，经过 identity normalization 后得到 5645 个
技能 profile。这里评估的是 OpenFuse 存量解析核心
`JointOpenWorldSkillResolver` 的纯确定性阶段，
没有启用后来加入的 LLM `ABSTAIN` 复核，因此表中的 LLM 调用为 0；它不是此前的
研究原型，也不能代表混合流程的新合并率。
本地证据文件为 `/private/tmp/artifex-skill-resolution-eval-final.json`，未纳入版本控制。

| 指标 | 结果 |
|---|---:|
| 技能数 | 5645 |
| 全量两两组合 | 15,930,190 |
| 实际候选对 | 16,172（全对的 0.1015%） |
| 候选比较缩减 | 99.8985% |
| `EXACT` 对 | 48 |
| 进入最终簇的边 | 43 |
| 最终簇 | 40 |
| 被合并的来源技能 | 43 |
| 潜在技能数变化 | 5645 → 5602 |
| 技能缩减率 | 0.7617% |
| 约束拒绝 / 桥接拒绝 | 1 / 1 |
| 运行时间 | 43.73 秒 |
| LLM 调用 | 0 |

固定控制对中，`Excel / Microsoft Excel`、`Excel / MS Excel`、
`Word / Microsoft Word`、`SpringBoot / Spring Boot` 和
`PS (Photoshop) / Photoshop` 被合并；`C / C++`、`C / C#`、
`C++ / C#`、`Excel / Excel宏`、`Java / JavaScript`、
`销售 / 销售能力` 和 `任务拆解 / 任务拆解能力` 保持独立。

该样本没有同时包含 `Python` 与 `Python数据分析`，所以不能把它列为这次 1000 JD
实测通过项；该负例由 golden fixture 和单元测试覆盖。golden 用例见
[`skill_resolution_golden.json`](../../backend/tests/fixtures/skill_resolution_golden.json)。

结果中有 3 个跨 category 簇：`AxureRP / Axure RP`、
`Excel / MS Excel / Microsoft Excel`、`GRR / GR&R`。从名称规则看它们是别名，
category 差异可能来自上游标注；但由于这批数据没有人工 gold，不能据此宣称
“跨领域误合并率为 0”。

### 9.2 PostgreSQL 纯确定性事务 dry-run

另一轮针对当时数据库的 `--dry-run --no-llm-review` 等价路径共读取 1694 个有效技能：
本地证据文件为
`/private/tmp/artifex-live-skill-resolution-auto-final-v2.json`，未纳入版本控制。

| 指标 | 结果 |
|---|---:|
| 全量组合 / 实际候选 | 1,433,971 / 4,016 |
| 候选比较缩减 | 99.7199% |
| `EXACT` 对 | 14 |
| 最终簇 / 来源技能 | 12 / 13 |
| 潜在技能数变化 | 1694 → 1681 |
| 潜在缩减率 | 0.7674% |
| 逐簇事务验证 | 12 成功，0 失败 |
| 实际提交 | 0 |
| LLM 调用 | 0 |

候选簇包括 `AutoCAD ← Auto CAD`、
`MS Office ← Office, Microsoft Office`、
`Photoshop ← PS (Photoshop)`、`Spring Boot ← Springboot`、
`商务谈判 ← 商务谈判能力`、`数据分析 ← 数据分析能力` 和
`沟通协作 ← 沟通协作能力`。dry-run 对每个簇实际执行合并事务路径后回滚，因此能
证明事务和约束可执行，但不能写成“数据库已经合并”。PostgreSQL 自增序列在回滚后
仍可能正常前移。

### 9.3 如何解读 0.76% 的缩减率

这个数字说明当前方法比“只做字符串去重”更保守，也说明稀疏候选并没有靠大量
自动合并换取漂亮指标。对于无人值守写库，低缩减率本身不是缺陷；真正需要衡量的
是自动合并 precision、候选 recall、错误跨域合并率和长期回滚成本。

现有结果只能证明：候选图足够稀疏、固定正负控制对符合预期、事务 dry-run 成功。
它不能证明真实 precision/recall/F1，也不能证明所有应用领域都没有误合并。此前
研究原型得到的 1.7892% 缩减率来自不同实现和未人工审核的代理指标，不能作为当前
分支 Resolver 的结果。

### 9.4 首次提取规范化的当前验证

源头规范化目前有确定性单元测试，但还没有基于新鲜真实 LLM 调用的独立语料指标。

| 验证类型 | 已覆盖行为 |
|---|---|
| 正例归一 | `上进心强 → 进取心`、`有上进心 → 进取心`、`进取心很强 → 进取心`、`学习能力强 → 学习能力`、`具备较强的学习能力 → 学习能力` |
| 负例保护 | `强化学习`、`Python数据分析`、`有氧能力`、`能力强` 保持不变 |
| 同结果融合 | `required` 优先，weight/confidence 取最大值，Evidence 稳定去重并集 |
| 冲突保护 | 归一后同名但 category 不同时重试，不静默融合 |
| 版本契约 | Prompt/extractor 升至 `1.3.1`，Schema 保持 `1.3.0` |

因此，当前可以确认的是规则行为与回归保护，而不是真实语料上的精度、召回率或技能库
缩减率改善。

### 9.5 2026-08-23 真实解析结果回放

本轮直接读取开发 PostgreSQL 中的 1,054 个有效技能和已经解析、发布的真实 JD，没有重新
抽取原文。优化前纯确定性计划在 554,931 个全对中保留 1,330 个候选，但得到 0 个
`EXACT` 和 0 个合并簇。现有 LLM 分页复核完整审完 274 个可复核 `ABSTAIN`，共 5 页、
18 次请求且无失败批次；模型报告 70 个 `EXACT`，0.95 门槛实际接受 11 条边，complete-link
形成 9 个簇。这 9 个簇没有改善 29 组同文双解析 JD 的技能集合一致性，说明当时的候选召回
没有命中岗位演化中的主要包装词漂移。

加入 contextual-wrapper key 和上述高语境门槛后，纯确定性只读计划保留 1,331 个候选，
生成 11 个 `EXACT` 和 11 个互不冲突的拟合并簇，包括：

- `8D问题解决法 -> 8D`；
- `Gerber文件处理 -> Gerber文件`；
- `IRDrop仿真分析 -> IRDrop仿真`；
- `业务建模能力 -> 业务建模`；
- 客户开拓、客户服务、系统设计、细节关注、营销推广、转化分析和问题调试的受限“能力”包装对。

把计划仅在内存回放到 10 组固定真实同文 JD 后，平均/中位 Jaccard 从 39.57%/27.32%
升至 41.91%/35.22%，消除 4 组假新增和 4 组假删除；全量 29 组平均 Jaccard 从 24.93%
升至 26.40%。7/10 固定岗位仍没有改善，0/29 技能集合完全一致。因此，这轮结果证明了窄规则
有正向业务效果，但不证明技能实体稳定性已经可用，也不授权直接 `--apply` 写库。

11 个拟合并对逐一回查 Evidence：9 对的两侧来自相同 `content_hash` 且 `text_span` 一致；
`客户服务/客户服务能力`、`营销推广/营销推广能力` 两对来自银行网点同模板 JD，证据文本也
逐字一致。该检查没有发现明显错误合并，但不是独立盲审 gold。另用这 10 条银行 JD 组成 5/5
离线窗口时，拟合并计划把技能概念数从 14 降到 12，优化前后检测器均输出 0 条变化；实验顺序
由内容哈希补齐，不代表真实时间。

### 9.6 2026-08-26 真实岗位样本、共享库只读回放与隔离库真实提交

本轮首先回放仓库中的 50 条真实 JD 技能快照，其中包含 368 个技能和 501 条岗位技能
observation。优化前，同一快照生成 176 个候选、1 个合并簇、1 个来源技能和 34 个符合
LLM 复核条件的候选，纯解析耗时约 3.23 秒。加入类别受限的语义等价规则、实体/范围硬
阻断、候选对去重及有界字符串缓存后，仍保留 176 个候选，但识别出 7 个安全合并簇和
9 个来源技能；剩余候选不再需要 LLM，纯解析耗时约 0.25 秒。

随后以只读方式回放当前共享 PostgreSQL 中的 1,287 个有效技能。优化前纯解析耗时
15.585 秒，得到 1,630 个候选、0 个确定性合并簇和 389 个可复核候选；优化后耗时
约 1.38 秒，候选数保持 1,630 个，确定性识别出 11 个合并簇及 15 个来源技能，可复核
候选下降至约 107 个。只读结果包括 `Agent 开发 -> Agent构建`、
`Elasticsearch使用 -> Elasticsearch应用`、`开源项目贡献 -> 开源贡献`、
`性能调优 -> 性能优化`、`文案撰写 -> 文案写作`、`市场调研 -> 市场研究` 和
`达人营销 -> 红人营销`。
这些共享库结果只是计划，没有对共享数据库执行技能合并。

针对剩余疑难候选，额外只读抽取 32 对并调用真实模型批量复核：2 次请求耗时
21.702 秒，消耗 9,226 输入 tokens 和 2,647 输出 tokens；模型返回 23 个 `RELATED`、
5 个 `DIFFERENT` 和 4 个 `EXACT`。人工检查发现其中“高并发系统设计 / 高并发系统研发”
和“社群运营 / 社区运营”被模型错误判为 `EXACT`，因此进一步将设计/研发动作差异、
社群/社区对象差异，以及产品战略/策略、市场洞察/情报、社区文化/生态、数据仓库范围
等情况加入确定性阻断；“达人营销 / 红人营销”则只在 `sales_marketing` 类别内提升为
无需模型的显式同义规则。这批线上样本只读，不缓存复核结果、不提交合并。

为验证真实写入，在本机独立 PostgreSQL 数据库中重建上述 368 个真实技能、51 个岗位和
513 条岗位技能关系，并额外加入 12 个正负控制技能。真实 provider 模型 `qwen3.8-27b`
仅复核 1 对“代码能力 / 编码能力”，一次请求消耗 839 输入 tokens 和 103 输出 tokens，
以 0.98 置信度返回 `EXACT`。第一次 `--dry-run` 完成 10 个簇的业务事务验证并缓存该
复核结果；随后 `--apply --yes` 直接命中缓存，以新增 0 次 LLM 调用真实提交 10 个簇和
12 个来源技能，失败 0 个。

提交后的数据库逐项核对结果如下：

- 12 个被合并技能全部归档，12 个来源名称全部成为目标技能 alias，遗漏 0 个；
- “团队合作”、“团队协作精神”和“团队协作能力”均归入“团队协作”，来源原有的
  “团队合作习惯”也完整迁移为目标 alias；
- 岗位技能关系由 513 条去重为 510 条，0 条关系仍指向已归档来源；
- 生成 10 条 `skill.merge` 审计日志和 10 条 `skill.merged` Outbox 事件；
- `MySQL / MSSQL`、英语 / 日语、音频 / 视频及“沟通能力 / 沟通表达 / 沟通协调”
  仍各自保持独立；
- 再次执行完整 `--apply --yes` 时识别出 0 个合并簇、0 个可复核候选和 0 次 LLM 调用，
  审计、Outbox 与 alias 数量均未增加。

发现模型误判后，又向同一隔离库加入 7 个针对性正负控制技能和 7 条岗位关联。真实模型
用 1 次批量请求复核“代码能力 / 编程能力”及“社区电商运营 / 社区运营”，消耗
1,033 输入 tokens 和 170 输出 tokens：前者判为 `EXACT`，后者判为 `RELATED`。随后将
“电商”特化提升为确定性 scope 阻断，正式提交阶段复用前者缓存，以新增 0 次模型调用
完成 `编程能力 -> 代码能力` 和 `达人营销 -> 红人营销` 两组合并。最终累计真实提交
12 个簇、14 个来源技能，生成 12 条审计和 12 条 `skill.merged` Outbox，仍有 0 个来源
alias 缺失和 0 条指向归档技能的岗位关系；“达人营销”原有的 `KOL营销` alias 也迁移到
“红人营销”。“高并发系统设计 / 高并发系统研发”及“社群运营 / 社区运营”均保持独立。

隔离数据库重建了真实岗位关系，但没有重建原始 Evidence 链路；`skill.merged` Outbox
处于 `pending`，本轮没有启动 Neo4j 投影 Worker，也没有部署或修改共享数据库。因此，
这次验证覆盖 PostgreSQL 合并、别名继承、岗位关系迁移、审计、事件入队和幂等性，
不代表 Neo4j 最终投影、生产部署或人工盲审 precision/recall 已完成。

## 10. 验证、限制与后续工作

2026-08-26 将 PostgreSQL 显式切换至本地隔离测试库后执行 backend 全量 `uv run pytest`，
结果为 **2,396 passed、35 skipped**，耗时 69.04 秒；全量 Python 静态检查
`uv run ruff check src tests tools` 同样通过。覆盖首次提取名称归一、同结果融合与负例
保护，以及存量层的显式别名、类别受限语义等价、语言/产品/对象/动作/范围阻断、
候选去重、有界 LLM 与指纹缓存、独立证据共现、complete-link 桥接阻断、输入顺序
稳定性、自动触发、全局锁、失败重试和 CLI 路径。技能解析相关 9 个测试文件单独执行
时为 **188 passed**。

另外显式设置 `ARTIFEX_RUN_POSTGRES_INTEGRATION=1`，对上述本地隔离 PostgreSQL
执行 `tests/integration/test_postgres_worker_coordination.py` 和
`tests/integration/test_agent_control_plane.py`，**20 个真实数据库集成测试全部通过**，
覆盖跨 Session advisory lock、无活动事务时阻断手工合并、锁丢失回滚与接管、Outbox
`SKIP LOCKED` 分流以及 Agent 控制平面。全量套件中其他 opt-in 集成仍按原有开关跳过，
未计入通过数。7 条现有告警来自 Alembic `path_separator` 弃用提示和 Qdrant 服务版本
兼容性检查，不属于本轮技能合并改动。

当前仍有以下限制：

- 1000 JD 数据是未人工审核的候选集，没有足够 gold 计算 precision、recall 或 F1；
- 2026-08-01 的数值实验尚未在首次提取规范化 `1.3.1` 上重跑，当前没有源头治理的
  真实语料增量指标；
- `confidence` 是规则优先级和分数下限，不是校准概率；
- 首次提取规范化故意使用窄口径规则；目前只有“上进心 → 进取心”这类显式语义映射，
  不能当作通用软技能词典或语义本体；
- 领域词表、Microsoft 产品白名单和“能力”后缀策略需要随数据漂移维护；
- 当前 profile 不携带同文 JD 的 `content_hash`，跨模型产生的不同 JobVersion 无法利用“原文相同”
  作为候选证据；中英别名和一对多粒度差异也仍缺专门召回；
- blocking 通过固定窗口保证复杂度，但可能漏掉排序键上距离较远的罕见别名；
- 现有 `skill_aliases` 能召回与另一个 canonical 名称直接相同的碎片，并进入有限的
  词面比较和 LLM context；类别内语义映射仍故意保持窄口径，不等于通用同义词库；
- profile 快照一次装入内存，内存随 observation 和 Evidence 总量增长；
- `skill_pair_reviews` 按输入与策略指纹追加保留历史结果，当前没有 TTL 或定期清理作业；
  岗位上下文频繁变化时需监控表增长，并在保留审计需求的前提下设计归档策略；
- 当前持久层仍要求 `normalized_name` 全局唯一，真正同名多义的 sense 不能同时作为
  两个 canonical skill 落库；
- Worker 在整轮期间占用一个无事务的 PostgreSQL connection 来持有 session advisory
  lock；虽然没有长事务或行锁，仍需为连接池预留一个连接并监控整轮耗时；
  配置已要求 `pool_size + max_overflow >= 2`，这对总容量为 1 的旧部署是显式升级约束；
- 只有固定原因的 `ABSTAIN` 会进入 LLM；超出单轮 64 对预算的候选会由持久化
  缓存和 Outbox 延迟续跑分页处理，因此需监控 backlog 轮数和 token 总成本；
  默认 16 页硬上限避免持续 profile 漂移导致无限调用，但也意味着极大的最后一个静态
  backlog 可能在一个事件内未完全排空；此时会明确标记 `failed`，需调整上限或重新发起。
  系统仍没有自动创建人工复核队列。

上线后建议持续保存每轮候选、判定理由、规则、blocker 和最终事务结果；按领域分层
抽样 `EXACT` 与 `ABSTAIN`，建立人工 gold。只有在盲审 precision 达到业务阈值后，
才应扩大弱规则的自动合并范围。若要提升召回率，优先增加新的有界排序键或局部
embedding 候选，而不是降低所有 pair 的 `EXACT` 阈值。

## 11. 运行与复现

首次提取规范化已注册为 `JobPostingExtractor` 的输出校验器，使用导入 Worker 的正常
抽取路径即会自动执行，不需要额外 CLI。需要审计时，`extraction_runs.parsed_result`
保存规范后结果，`raw_response` 保存模型原始响应。

在 `backend/` 下先执行完整事务预演：

```bash
uv run python tools/resolve_skills.py --dry-run \
  --report artifacts/skill-resolution-dry-run.json
```

该命令默认使用 `.env` 的 LLM。需要复现实验表中的纯确定性基线时增加
`--no-llm-review`。JSON 报告会同时记录实际 LLM 请求数、token、失败批次和逐 pair
review；任何 API Key 都不会写入报告。合并簇的业务事务会回滚，但合法 LLM review
会幂等写入 `skill_pair_reviews` 指纹缓存；需要完全无此类写入的基线必须使用
`--no-llm-review`。
其中 `llm_eligible_pair_count` 表示全部可复核候选，`llm_cached_pair_count` 表示
当前输入与 reviewer 策略指纹下的持久化命中，`llm_selected_pair_count` 表示
单轮预算内选中候选，`llm_reviewed_pair_count` 表示成功返回合法结构化结果的数量，
`llm_budget_skipped_pair_count` 则单独记录仅因预算被跳过的数量。

人工确认目标数据库和报告后，可手工应用：

```bash
uv run python tools/resolve_skills.py --apply \
  --report artifacts/skill-resolution-applied.json
```

正常应用运行不需要调用这两个命令；ImportTask 终态事件会自动触发 Worker。CLI 使用
说明和回滚边界见 [`backend/README.md`](../../backend/README.md#自动修复碎片化技能)。

## 参考文献

1. Fellegi, I. P., & Sunter, A. B. (1969). A Theory for Record Linkage.
   *Journal of the American Statistical Association*, 64(328), 1183–1210.
   <https://doi.org/10.1080/01621459.1969.10501049>
2. Christen, P. (2012). A Survey of Indexing Techniques for Scalable Record
   Linkage and Deduplication. *IEEE Transactions on Knowledge and Data
   Engineering*, 24(9), 1537–1555.
   <https://doi.org/10.1109/TKDE.2011.127>
3. Papadakis, G., Skoutas, D., Thanos, E., & Palpanas, T. (2020). Blocking and
   Filtering Techniques for Entity Resolution: A Survey. *ACM Computing
   Surveys*, 53(2), Article 31, 1–42. <https://doi.org/10.1145/3377455>
4. Bhattacharya, I., & Getoor, L. (2007). Collective Entity Resolution in
   Relational Data. *ACM Transactions on Knowledge Discovery from Data*, 1(1),
   Article 5. <https://doi.org/10.1145/1217299.1217304>
5. Davidson, I., & Ravi, S. S. (2005). Clustering With Constraints: Feasibility
   Issues and the k-Means Algorithm. *Proceedings of the 2005 SIAM International
   Conference on Data Mining*, 138–149.
   <https://doi.org/10.1137/1.9781611972757.13>
6. Bansal, N., Blum, A., & Chawla, S. (2004). Correlation Clustering.
   *Machine Learning*, 56, 89–113.
   <https://doi.org/10.1023/B:MACH.0000033116.57574.95>
7. Scheirer, W. J., Rocha, A., Sapkota, A., & Boult, T. E. (2013). Toward Open
   Set Recognition. *IEEE Transactions on Pattern Analysis and Machine
   Intelligence*, 35(7), 1757–1772.
   <https://doi.org/10.1109/TPAMI.2012.256>
8. Culotta, A., Wick, M. L., Hall, R. J., Marzilli, M., & McCallum, A. (2007).
   Canonicalization of Database Records Using Adaptive Similarity Measures.
   *Proceedings of the 13th ACM SIGKDD International Conference on Knowledge
   Discovery and Data Mining*, 201–209.
   <https://doi.org/10.1145/1281192.1281217>
