/**
 * 图导航四件套的传输形状：节点搜索、邻域增量展开、分面计数、技能中心视图。
 *
 * 逐字对齐 `backend/src/artifex/api/schemas/graph.py` 的 `GraphNodeSearchData` /
 * `GraphNeighborsData` / `GraphFacetsData` / `SkillHubData`。
 *
 * 两套大小写是服务端的既有口径，不是笔误：`node_kinds` / `rel_types` 用 Neo4j
 * 标签与关系类型的原样大小写（`Job` / `REQUIRES`），而响应里的 `node_type` /
 * `edge_type` 沿用 Dashboard 图既有的小写形态（`job` / `requires`）。
 */

import type { JsonObject } from '../../components/graph/model/index.ts'
import type { JobLevel } from '../jobs/api.ts'
import type { SkillCategory } from '../skills/types.ts'

export type GraphNodeKindName = 'Job' | 'Field' | 'Skill' | 'Evidence' | 'Source'

export type GraphNodeTypeName =
  | 'job'
  | 'field'
  | 'skill'
  | 'evidence'
  | 'source'

export type GraphRelTypeName =
  | 'REQUIRES'
  | 'PREFERS'
  | 'BELONGS_TO_FIELD'
  | 'SUPPORTED_BY'
  | 'FROM_SOURCE'

export type GraphEdgeTypeName =
  | 'requires'
  | 'prefers'
  | 'belongs_to_field'
  | 'supported_by'
  | 'from_source'

export type GraphMatchedOn = 'name' | 'alias' | 'code' | 'text'

export type GraphNeighborOrderBy = 'weight' | 'confidence' | 'degree'

/* ------------------------------------------------------------------ *
 * GET /graphs/nodes
 * ------------------------------------------------------------------ */

export type GraphNodeHit = {
  node_id: string
  node_type: GraphNodeTypeName
  label: string
  sublabel: string | null
  field: string | null
  /** 领域展示名，来自 PostgreSQL；图上没有则为 null，不要拿 field 代替它显示。 */
  field_name: string | null
  level: string | null
  category: string | null
  degree: number
  matched_on: GraphMatchedOn
  business_id: string
  drilldown_href: string
}

export type GraphNodeKindCount = {
  kind: GraphNodeKindName
  count: number
}

export type GraphNodeSearchResult = {
  items: GraphNodeHit[]
  page: number
  page_size: number
  total: number
  has_more: boolean
  by_kind: GraphNodeKindCount[]
}

export type SearchGraphNodesParams = {
  q?: string
  nodeKinds?: readonly GraphNodeKindName[]
  field?: string
  level?: JobLevel
  category?: SkillCategory
  snapshotId?: string
  page?: number
  pageSize?: number
}

/* ------------------------------------------------------------------ *
 * GET /graphs/nodes/{node_id}/neighbors
 * ------------------------------------------------------------------ */

export type GraphNeighborCenter = {
  node_id: string
  node_type: GraphNodeTypeName
  label: string
  degree: number
}

export type GraphNeighborNode = {
  node_id: string
  node_type: GraphNodeTypeName
  label: string
  sublabel: string | null
  field: string | null
  level: string | null
  category: string | null
  degree: number
  /** 度数大于本次返回的相连边数，前端据此画虚线外环。 */
  has_more_neighbors: boolean
  business_id: string
  /** 白名单属性，不含 definition / source_text 等长正文。 */
  properties: JsonObject
}

export type GraphNeighborEdge = {
  edge_id: string
  source_node_id: string
  target_node_id: string
  edge_type: GraphEdgeTypeName
  weight: number | null
  confidence: number | null
  /** 只给计数：证据正文与 evidence_ids 全量数组不出这个接口。 */
  evidence_count: number
}

export type GraphNeighborKindShare = {
  kind: GraphNodeKindName
  returned: number
  total: number
}

export type GraphNeighborRelTypeShare = {
  rel_type: GraphRelTypeName
  returned: number
  total: number
}

export type GraphNeighborTruncation = {
  returned_node_count: number
  total_neighbor_count: number
  truncated: boolean
  next_cursor: string | null
  by_kind: GraphNeighborKindShare[]
  by_rel_type: GraphNeighborRelTypeShare[]
}

export type GraphNeighborsResult = {
  center: GraphNeighborCenter
  nodes: GraphNeighborNode[]
  edges: GraphNeighborEdge[]
  truncation: GraphNeighborTruncation
}

export type GraphNodeNeighborsParams = {
  hops?: number
  limit?: number
  cursor?: string
  nodeKinds?: readonly GraphNodeKindName[]
  relTypes?: readonly GraphRelTypeName[]
  minWeight?: number
  minConfidence?: number
  /** 前端已加载的节点；服务端最多接受 500 个，超出直接 400。 */
  excludeNodeIds?: readonly string[]
  snapshotId?: string
  orderBy?: GraphNeighborOrderBy
}

/** 与服务端 `MAX_EXCLUDE_NODE_IDS` 同值：再多就该走快照导出而不是增量展开。 */
export const maxExcludeNodeIds = 500

/* ------------------------------------------------------------------ *
 * GET /graphs/facets
 * ------------------------------------------------------------------ */

export type GraphFacetName =
  | 'node_kind'
  | 'rel_type'
  | 'field'
  | 'level'
  | 'skill_category'
  | 'confidence_bucket'

export type GraphFacetBucket = {
  value: string
  label: string
  count: number
  /** 该桶在本分面内的占比，分母是同一分面各桶计数之和。 */
  share: number
  selected: boolean
}

export type GraphFacetGroups = {
  node_kind: GraphFacetBucket[]
  rel_type: GraphFacetBucket[]
  field: GraphFacetBucket[]
  level: GraphFacetBucket[]
  skill_category: GraphFacetBucket[]
  confidence_bucket: GraphFacetBucket[]
}

/** 服务端补齐默认值之后**实际生效**的过滤条件，用于排查前后端口径漂移。 */
export type GraphFacetAppliedFilters = {
  snapshot_id: string | null
  q: string | null
  field: string | null
  level: string | null
  category: string | null
  node_kinds: GraphNodeKindName[]
  rel_types: GraphRelTypeName[]
  min_weight: number | null
  min_confidence: number | null
  facets: GraphFacetName[]
}

export type GraphFacetsResult = {
  as_of: string
  applied_filters: GraphFacetAppliedFilters
  total_node_count: number
  total_edge_count: number
  facets: GraphFacetGroups
}

export type GraphFacetsParams = {
  q?: string
  nodeKinds?: readonly GraphNodeKindName[]
  relTypes?: readonly GraphRelTypeName[]
  field?: string
  level?: JobLevel
  category?: SkillCategory
  minWeight?: number
  minConfidence?: number
  snapshotId?: string
  facets?: readonly GraphFacetName[]
}

/* ------------------------------------------------------------------ *
 * GET /graphs/skills/{skill_id}
 * ------------------------------------------------------------------ */

export type GraphSkillRequirement = 'required' | 'preferred'

export type GraphSkillHubSkill = {
  skill_id: string
  name: string
  normalized_name: string
  category: string
  category_label: string
  description: string | null
  status: string
  /** 同义技能在图上散成多点时，靠别名把它们认回同一个技能。 */
  aliases: string[]
  /** 非空表示图上的这一点是历史别名，真身在目标技能那边。 */
  merged_into_skill_id: string | null
}

export type GraphSkillHubDemand = {
  demand_job_count: number
  demand_field_count: number
  required_job_count: number
  preferred_job_count: number
  avg_weight: number | null
  avg_confidence: number | null
  coverage_rate: number
  /** coverage_rate 的分母，必须和比率一起显示，否则 100% 可能只是 1/1。 */
  total_job_count: number
}

export type GraphSkillHubFieldShare = {
  field: string
  field_name: string
  job_count: number
  share: number
}

export type GraphSkillHubLevelShare = {
  level: string
  level_label: string
  job_count: number
  share: number
}

export type GraphSkillHubJobItem = {
  job_id: string
  job_name: string
  field: string | null
  field_name: string | null
  level: string | null
  requirement: GraphSkillRequirement
  weight: number
  confidence: number
  evidence_count: number
}

export type GraphSkillHubJobs = {
  items: GraphSkillHubJobItem[]
  returned: number
  total: number
  truncated: boolean
}

export type GraphSkillHubCoOccurrence = {
  skill_id: string
  name: string
  category: string
  /** 共现岗位数；只共现一次的长尾在服务端的 HAVING 里就被掐掉了。 */
  co_occurrence_count: number
  jaccard: number
  lift: number
}

export type GraphSkillHubEvidenceItem = {
  evidence_id: string
  job_id: string
  job_name: string
  /** 证据短片段；source_text 原文不出这个接口。 */
  text_span: string
  confidence: number
}

export type GraphSkillHub = {
  skill: GraphSkillHubSkill
  demand: GraphSkillHubDemand
  by_field: GraphSkillHubFieldShare[]
  by_level: GraphSkillHubLevelShare[]
  jobs: GraphSkillHubJobs
  co_occurring_skills: GraphSkillHubCoOccurrence[]
  /** 仅 `includeEvidence=true` 时返回，最多 5 条；否则为 null。 */
  evidence_preview: GraphSkillHubEvidenceItem[] | null
}

export type GraphSkillHubParams = {
  requirement?: 'any' | GraphSkillRequirement
  field?: string
  level?: JobLevel
  jobLimit?: number
  coOccurrenceLimit?: number
  includeEvidence?: boolean
}
