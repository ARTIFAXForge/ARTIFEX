/**
 * 快照目录 / 详情 / 导出 / 新鲜度的传输形状。
 *
 * 逐字对齐 `backend/src/artifex/api/schemas/graph.py` 里的
 * `SnapshotSummary` / `SnapshotListData` / `SnapshotDetailData` /
 * `SnapshotExportData` / `GraphFreshnessData`。这批端点在服务端是强类型的，
 * 所以这里也不留 `JsonObject` 兜底：一旦某个字段用 JsonObject 糊过去，
 * 前端就再也无法在编译期发现服务端契约的漂移。
 *
 * 单独成文件是因为 `types.ts` 挂着 400 行的体量 ratchet；`types.ts` 原样转发
 * 本模块，调用点仍然只需要 import 一处。
 */

import type {
  GraphSnapshotExport,
  GraphSnapshotStats,
} from '../../components/graph/model/index.ts'

export type GraphSnapshotStatus = 'ready' | 'building' | 'failed'

/**
 * 快照元数据摘要，**任何情况下都不含 payload**：目录页一次列 20 份快照，
 * 带上 payload 就是把整张图谱拉 20 遍。
 */
export type GraphSnapshotSummary = {
  snapshot_id: string
  label: string | null
  status: GraphSnapshotStatus
  created_at: string
  rebuild_started_at: string | null
  rebuild_completed_at: string | null
  /** 由两个重建时间戳派生；null 表示该快照未执行重建。 */
  rebuild_duration_ms: number | null
  rebuild_performed: boolean
  /** 与 `SnapshotStats` 对齐：`edge_count` 在旧快照上可能缺失，因此可为 null。 */
  stats: GraphSnapshotStats
  created_by: string | null
}

export type GraphSnapshotListPage = {
  items: GraphSnapshotSummary[]
  page: number
  page_size: number
  total: number
  has_more: boolean
}

export type GraphSnapshotNodeKindShare = {
  kind: string
  count: number
  share: number
}

export type GraphSnapshotRelTypeShare = {
  rel_type: string
  count: number
  share: number
}

export type GraphSnapshotComposition = {
  by_node_kind: GraphSnapshotNodeKindShare[]
  by_rel_type: GraphSnapshotRelTypeShare[]
}

export type GraphSnapshotDetail = GraphSnapshotSummary & {
  /** 脱敏后的失败原因，不含文件路径、SQL 与堆栈。 */
  failure_reason: string | null
  composition: GraphSnapshotComposition
  payload_bytes: number
  export_href: string
}

export type GraphSnapshotListOrderBy =
  | 'created_at'
  | 'job_count'
  | 'edge_count'

export type ListGraphSnapshotsParams = {
  page?: number
  pageSize?: number
  status?: GraphSnapshotStatus
  labelContains?: string
  /** ISO-8601 时间串，服务端按 `datetime` 解析。 */
  createdAfter?: string
  createdBefore?: string
  orderBy?: GraphSnapshotListOrderBy
  order?: 'asc' | 'desc'
}

/* ------------------------------------------------------------------ *
 * 导出
 * ------------------------------------------------------------------ */

/** 快照里默认全不含的三个敏感字段。 */
export type GraphSnapshotExportInclude =
  | 'evidence_text'
  | 'source_url'
  | 'job_definition'

export type GraphSnapshotExportPart = 'all' | 'nodes' | 'edges' | 'stats'

export type GraphSnapshotExportPage = {
  returned_node_count: number
  returned_edge_count: number
  total_node_count: number
  total_edge_count: number
  next_cursor: string | null
  has_more: boolean
}

/**
 * 导出回执。三个敏感字段清单互斥、并集恰好覆盖全部敏感字段：
 * - `included`：请求了且有权限，**本次真的带出了原文**
 * - `omitted`：**没请求**，补上 `include` 就能拿到，不需要更高角色
 * - `redacted_fields`：请求了但**权限不足**（需 data.manage），补 include 无用
 *
 * 前端必须把后两者分开呈现：只看 `redacted_fields` 的话，默认调用会拿到空数组，
 * 「有但看不到」会被误判成「本来就没有」，敏感内容就此静默消失。
 */
export type GraphSnapshotExportResult = GraphSnapshotExport & {
  part: GraphSnapshotExportPart
  included: GraphSnapshotExportInclude[]
  omitted: GraphSnapshotExportInclude[]
  redacted_fields: GraphSnapshotExportInclude[]
  page: GraphSnapshotExportPage
}

export type GraphSnapshotExportParams = {
  include?: readonly GraphSnapshotExportInclude[]
  part?: GraphSnapshotExportPart
  cursor?: string
  limit?: number
}

/* ------------------------------------------------------------------ *
 * 新鲜度
 * ------------------------------------------------------------------ */

export type GraphFreshnessLevel = 'fresh' | 'lagging' | 'degraded'

export type GraphProjectionFailure = {
  resource_id: string
  desired_revision_no: number
  synced_revision_no: number
  retry_count: number
  next_retry_at: string | null
  updated_at: string
  last_error: string | null
}

export type GraphFreshnessSnapshotRef = {
  snapshot_id: string
  created_at: string
  status: GraphSnapshotStatus
}

export type GraphFreshness = {
  as_of: string
  overall: GraphFreshnessLevel
  synced_count: number
  pending_count: number
  failed_count: number
  /** 落后事实源最多多少个版本；0 表示图与 PostgreSQL 同版本。 */
  max_revision_lag: number
  oldest_pending_since: string | null
  last_synced_at: string | null
  /** 只有 `includeFailures=true` 时才非空。 */
  failures: GraphProjectionFailure[]
  latest_snapshot: GraphFreshnessSnapshotRef | null
}

export type GraphFreshnessParams = {
  includeFailures?: boolean
  failureLimit?: number
}
