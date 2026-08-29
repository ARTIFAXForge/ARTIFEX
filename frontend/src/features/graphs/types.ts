/*
 * 快照传输形状与 JSON 原语已迁至 `src/components/graph/model/graphTypes.ts`：
 * 内核不能反向依赖 features/graphs，否则「抽出可复用内核」这件事只是换了个目录。
 * 这里保留 API 层专有的请求/响应形状，并原样转发迁走的那部分。
 */

export type {
  GraphSnapshotEdge,
  GraphSnapshotExport,
  GraphSnapshotNode,
  GraphSnapshotStats,
  JsonObject,
  JsonPrimitive,
  JsonValue,
} from '../../components/graph/model/index.ts'

/*
 * 快照目录与图导航这两批端点的形状按主题拆进了两个模块 —— 全塞在这里会直接撞上
 * `src/features/graphs/**` 的 400 行体量 ratchet。这里原样转发，调用点仍然只
 * import `./types`，不必知道类型住在哪个文件。
 */
export type {
  GraphFreshness,
  GraphFreshnessLevel,
  GraphFreshnessParams,
  GraphFreshnessSnapshotRef,
  GraphProjectionFailure,
  GraphSnapshotComposition,
  GraphSnapshotDetail,
  GraphSnapshotExportInclude,
  GraphSnapshotExportPage,
  GraphSnapshotExportParams,
  GraphSnapshotExportPart,
  GraphSnapshotExportResult,
  GraphSnapshotListOrderBy,
  GraphSnapshotListPage,
  GraphSnapshotNodeKindShare,
  GraphSnapshotRelTypeShare,
  GraphSnapshotStatus,
  GraphSnapshotSummary,
  ListGraphSnapshotsParams,
} from './snapshotTypes.ts'

export { maxExcludeNodeIds } from './graphNavigationTypes.ts'

export type {
  GraphEdgeTypeName,
  GraphFacetAppliedFilters,
  GraphFacetBucket,
  GraphFacetGroups,
  GraphFacetName,
  GraphFacetsParams,
  GraphFacetsResult,
  GraphMatchedOn,
  GraphNeighborCenter,
  GraphNeighborEdge,
  GraphNeighborKindShare,
  GraphNeighborNode,
  GraphNeighborOrderBy,
  GraphNeighborRelTypeShare,
  GraphNeighborTruncation,
  GraphNeighborsResult,
  GraphNodeHit,
  GraphNodeKindCount,
  GraphNodeKindName,
  GraphNodeNeighborsParams,
  GraphNodeSearchResult,
  GraphNodeTypeName,
  GraphRelTypeName,
  GraphSkillHub,
  GraphSkillHubCoOccurrence,
  GraphSkillHubDemand,
  GraphSkillHubEvidenceItem,
  GraphSkillHubFieldShare,
  GraphSkillHubJobItem,
  GraphSkillHubJobs,
  GraphSkillHubLevelShare,
  GraphSkillHubParams,
  GraphSkillHubSkill,
  GraphSkillRequirement,
  SearchGraphNodesParams,
} from './graphNavigationTypes.ts'

import type { JsonObject } from '../../components/graph/model/index.ts'

export type JobSkillGraphEdge = {
  relationship: JsonObject
  skill: JsonObject
}

export type GraphEvidenceEdge = {
  evidence: JsonObject
  source: JsonObject | null
}

export type JobGraphData = {
  job: JsonObject
  field: JsonObject | null
  skills: JobSkillGraphEdge[]
  evidences: GraphEvidenceEdge[]
}

export type FieldGraphData = {
  field: JsonObject
  jobs: JsonObject[]
  skill_edges: JobSkillGraphEdge[]
  evidences_by_job: Record<string, GraphEvidenceEdge[]>
}

export type CreateGraphSnapshotInput = {
  rebuild: boolean
  label: string | null
}

export type GraphSnapshotBuildResult = {
  snapshot_id: string
  job_count: number
  skill_count: number
  field_count: number
  evidence_count: number
  source_count: number
  created_at: string
  rebuild_performed: boolean
  edge_count: number
}
