# ARTIFEX 招聘来源优先级与技能新增推导工作说明

日期：2026-08-23
分支：`feature/rag-new`

> 历史分支快照：本文保留当时来源优先级和 `ADDED_SKILL` 推导的改动边界。
> 当前是否启用、数据是否就绪和来源是否可达，需以主线配置、运行时和新扫描为准。

## 任务目标

针对真实 E2E 暴露的两个问题做最小修正：

1. 招聘/岗位技能任务中，企业招聘官网和正式招聘平台优先占用 Fetch Budget；博客、教程和社区只作为不足时的 fallback。
2. `ADDED_SKILL` 不再由单篇文档 Extraction 直接生成，只允许由具备明确历史窗口来源计数的时间层推导。

本轮没有新增数据库表、复杂 AuthorityScore、Intent Classifier、Search Agent 或新的 Claim/Knowledge Gate。

## 实现内容

### 1. 招聘来源优先级

在 `backend/src/artifex/rag/websearch/relevance.py` 增加运行时来源分类：

```text
company_career       4
recruitment_platform 3
professional_content 2
general_content      1
```

当前规则示例：

- `jobs.*`、`careers.*`、`jobs.bytedance.com`：`company_career`
- `ncss.cn`、`nowcoder.com`、`zhipin.com`、`liepin.com`、`lagou.com`：`recruitment_platform`
- `maimai.cn`：`professional_content`
- `csdn.net`、`toutiao.com`、`sohu.com`、普通博客：`general_content`

Embedding relevance 仍然保留。招聘任务的 Fetch 选择顺序变为：

```text
source priority DESC
local relevance DESC
provider rank
```

先从 `company_career` 和 `recruitment_platform` 选择，未填满 `WEB_SEARCH_FETCH_TOP_K` 时再使用其他来源。非招聘任务继续保持原有 Embedding 排序行为。

### 2. `ADDED_SKILL` 时间推导

`DynamicKnowledgeLLMExtractor` 现在只接收以下事实关系：

```text
REQUIRES
PREFERS
MENTIONS
USES
```

`ADDED_SKILL`、`MODIFIED_SKILL` 不再作为文档 Extraction 的允许关系；招聘任务的服务层也会拒绝这类直接 Claim。

新增 `backend/src/artifex/rag/trend.py`，使用明确的历史来源计数进行 V1 推导：

```text
baseline_sources <= 1
current_sources >= 3
=> ADDED_SKILL
```

没有历史数据时返回 `TREND_REVIEW_REQUIRED` 语义，不生成 `ADDED_SKILL`。历史输入约定为任务 metadata 中的：

```python
{
    "historical_skill_source_counts": {
        "MCP": {"current": 4, "baseline": 0}
    }
}
```

推导后的 Claim 会记录 `temporal_derived=true` 和当前/基线来源计数，保留原有 Evidence IDs。

## 变更文件

- `backend/src/artifex/rag/websearch/relevance.py`
- `backend/src/artifex/rag/websearch/core.py`
- `backend/src/artifex/rag/discovery.py`
- `backend/src/artifex/rag/production.py`
- `backend/src/artifex/rag/contracts.py`
- `backend/src/artifex/rag/normalization.py`
- `backend/src/artifex/rag/trend.py`
- `backend/tests/unit/test_search_precision_gate.py`
- `backend/tests/unit/test_skill_emergence.py`

## 验证

- Ruff：PASS。
- 聚焦测试：30 passed，PASS。
- 覆盖内容：招聘来源排序、Fetch Budget、Embedding 排序兼容、低相关正文拒绝、Extractor 禁止 `ADDED_SKILL`、历史窗口不足、真正新增技能和已有技能不误判。
- 本轮未重新执行真实 IQS E2E；真实线上 Precision@5 仍需要人工标注原始 Top5 与新 Fetch Top5 后比较。

## 结论与限制

这轮修正将“语义相关性”和“招聘来源资格”拆开处理，并把 `ADDED_SKILL` 从文档事实改为有历史证据时才能成立的时间推导。当前不具备历史窗口数据的任务不会再直接声称技能新增，而是保留当前 `REQUIRES/PREFERS/MENTIONS/USES` 事实供 Review。

## 真实 IQS E2E 验证

使用当前 Workspace Embedding 配置执行 `backend/tools/real_websearch_dynamic_knowledge_e2e.py`：

- IQS：3 次调用，10 个原始结果，去重后 5 个。
- Rerank：8 个候选通过阈值，最终 Fetch 5 个。
- Fetch URL 顺序包含：字节招聘官网、NCSS、牛客、其他招聘来源，CSDN 仅作为第 5 个 fallback。
- Fetch：5 个成功。
- Document Gate：3 个通过、1 个明确拒绝；另有 1 个文档 Gate EmbeddingError。
- Extraction：PASS。
- Validation：PASS。
- 抽取关系中未发现 `ADDED_SKILL`；当前输出为 `REQUIRES/PREFERS`。

这次 E2E 证明来源优先级和 Fetch Budget 已在真实搜索链路生效；但它不是人工标注的 Precision@5 对比，仍不能据此给出数值化 Precision 提升结论。
