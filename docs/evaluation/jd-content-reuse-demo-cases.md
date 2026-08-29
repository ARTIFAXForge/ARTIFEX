# JD 跨源内容复用演示案例

> 验证日期：2026-08-28
> 运行环境：开发库 `ws_default`
> 当前版本：`jd-overall-policy-v4` / `jd-provenance-detector-v4`

## 1. 判定边界

- 只比较不同数据源的 JD。同一数据源内的重复、重发、转载或版本更新只进入确定性去重与版本治理，不生成跨源内容复用关系，不扣内容独立性分。
- `auto_supported` 表示指标和时间顺序达到确定性规则门槛，不是对市场事实、企业行为或法律意义“抄袭”的结论。
- 词法检索和 embedding 只用于候选召回；最终关系由匹配片段占比、5-gram 重合、模板占比、时间方向等可复算指标决定。

## 2. 三个可演示案例

### 案例 A：明显跨源复用（受控正向样本）

- 当前 JD：“创作者策划运营”，来源为“JD 跨源内容复用验证集-20260828”，标注发布时间为 `2026-08-28T11:30:00Z`。
- 对照 JD：“创作者策划运营”，来源为“bilibili-应届生招聘”，发布时间为 `2026-07-24T19:37:42Z`。
- 规则结果：`CONTENT_DERIVED_FROM_CANDIDATE` / `auto_supported` / `current_is_derived`。
- 量化指标：匹配片段占比 `92.48%`，5-gram 重合 `78.57%`，语义相似度 `100%`，模板占比 `0%`，时间方向置信度 `100%`，方向性复用风险分 `89.4`。
- 当前 JD 内容独立性分为 `10.6`；服务层返回双方来源、发布/采集时间、解释以及双方匹配原文。
- 演示入口：`/app/resources/jobs/job_17726897ed4d90c9a9f43bd3a8f5e721/evidence-quality`。

该样本通过正式 `ImportService -> ImportWorker -> PostgreSQL/Qdrant -> quality-reasons` 链路导入，数据源名称、低信任等级和描述均明确标记为“受控验证”。它只证明正向检测链路，不冒充真实市场观测。

### 案例 B：模板噪声抬高（真实库内样本）

- JD：“设施设备管理”，来源为“腾讯招聘-岗位库-远程 20260824”。
- 内容质量分 `64.0`；信息密度子项 `40.0`。
- 可解释问题：“文本中包含大量非 JD 核心内容的导航链接、版权信息及公司宣传语，降低了有效信息密度”，机器原因码为 `HIGH_TEMPLATE_NOISE`。
- 该样本内容独立性分为 `100.0`，跨源关系为 `0` 组。“模板噪声”与“跨源复用”分开表达，不互相替代。
- 演示入口：`/app/resources/jobs/job_8791821c23dae96d9bbab1a282c3b8af/evidence-quality`。

### 案例 C：未见跨源复用（真实库内对照）

- JD：“资深策略产品（社区治理/内容安全）”，来源为“bilibili-应届生招聘”，发布时间为 `2026-08-06T11:55:21Z`。
- 候选召回模式为 `lexical_and_embedding`，embedding 模型为 `BAAI/bge-m3`，向量维度 `1024`。
- 内容独立性分 `100.0`，跨源关系 `0` 组，未生成内容复用问题项。
- 演示入口：`/app/resources/jobs/job_bdb1e4e074da9ab0d9aff3e788b838ef/evidence-quality`。

## 3. 同源硬边界验证

1. 纯逻辑回归：`test_same_source_duplicate_is_excluded_from_cross_source_reuse_risk` 构造两条同源且文本完全一致的 JD，结果必须为 `UNIQUE_WITHIN_CORPUS`、内容独立性 `100.0`、关系列表为空。
2. 召回层：PostgreSQL trigram 和 Qdrant 都以 `source_id != target.source_id` 过滤候选。
3. 持久化层：迁移 `20260828_0080` 清理了原有 18 条同源派生关系，并建立 PostgreSQL 触发器。开发库中以事务方式尝试将一条关系改为同源，数据库以 SQLSTATE `23514` 拒绝，回滚后关系数仍为 1。
4. 查询层：关系列表再次 join 双方数据源并排除同源行，防止历史脏数据进入页面。

## 4. 本次运行证据

- Alembic 当前版本：`20260828_0082`。`0082` 对账了线上旧有效期约束，使不可变评分可以合法保留 `expired` 快照。
- 原始 JD / 清洗 JD：迁移前后均为 `684 / 684`；受控导入成功后为 `685 / 685`。
- v4 评分快照：`134` 条，候选召回均为 `lexical_and_embedding`；全量回填复用已持久化且重新通过契约验证的 LLM 评估，新增 LLM input/output token 均为 `0`。
- embedding 投影状态：PostgreSQL 中 `134` 条均为 `indexed`，对应 Qdrant collection 精确 point 数为 `134`且状态为 `green`；模型 `BAAI/bge-m3`，维度 `1024`。
- 另有 `4` 条 v2 历史快照的抽取证据列表为旧契约的空值，不伪造证据升级；它们的内容独立性分均为 `100.0`、关系均为 `0`，不存在遗留的同源扣分。
- 当前关系：`1` 条，即上述受控正向样本；没有同源关系。

## 5. 可复算入口

```bash
cd backend
uv run pytest -q \
  tests/unit/test_job_comprehensive_quality.py \
  tests/unit/test_job_content_embedding.py \
  tests/unit/test_job_service.py \
  tests/unit/test_contracts.py \
  tests/unit/test_migrations.py
```

页面展示的是关系类型、方向、双方来源、发布/采集时间、六项量化指标和匹配原文；不展示 raw posting ID、evaluation ID 或 Qdrant point ID。
