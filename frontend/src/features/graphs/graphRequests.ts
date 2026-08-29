/**
 * 图谱端点的路径与查询串构造。
 *
 * 单独成模块是为了让「动态段有没有转义」「重复参数有没有用 append」这类问题能被
 * `node --test` 直接覆盖，而不必拖起 jsdom 或一个 fetch mock。
 */

import { maxExcludeNodeIds } from './graphNavigationTypes.ts'
import type {
  GraphFacetsParams,
  GraphFreshnessParams,
  GraphNodeNeighborsParams,
  GraphSkillHubParams,
  GraphSnapshotExport,
  GraphSnapshotExportParams,
  ListGraphSnapshotsParams,
  SearchGraphNodesParams,
} from './types'

const snapshotsPath = '/graphs/snapshots'

type QueryScalar = string | number | boolean

function setParam(
  query: URLSearchParams,
  key: string,
  value: QueryScalar | null | undefined,
): void {
  if (value === undefined || value === null) return
  // 空串在服务端会撞上 `min_length=1` 的校验；这类「用户清空了输入框」的场景
  // 应当等价于「没给这个过滤条件」，而不是发一个必然 422 的请求。
  if (typeof value === 'string' && !value.trim()) return

  query.set(key, typeof value === 'string' ? value.trim() : String(value))
}

/**
 * FastAPI 的 `list[X] = Query()` 只认重复键（`?facets=a&facets=b`），
 * 逗号拼接会被整体当成一个取值并被枚举校验拒掉，所以这里必须 append。
 */
function appendList(
  query: URLSearchParams,
  key: string,
  values: readonly string[] | undefined,
): void {
  for (const value of values ?? []) {
    const normalized = value.trim()
    if (normalized) query.append(key, normalized)
  }
}

function withQuery(path: string, query: URLSearchParams): string {
  const serialized = query.toString()
  return serialized ? `${path}?${serialized}` : path
}

function encodeRequiredSegment(
  value: string,
  fieldLabel: string,
): string {
  const normalizedValue = value.trim()

  if (!normalizedValue) {
    throw new Error(`${fieldLabel}不能为空`)
  }

  return encodeURIComponent(normalizedValue)
}

export function buildJobGraphPath(jobId: string): string {
  return `/graphs/jobs/${encodeRequiredSegment(jobId, '岗位 ID')}`
}

export function buildFieldGraphPath(field: string): string {
  return `/graphs/fields/${encodeRequiredSegment(field, '领域代码')}`
}

export function buildSnapshotExportPath(
  snapshotId: string,
  params: GraphSnapshotExportParams = {},
): string {
  const query = new URLSearchParams()

  appendList(query, 'include', params.include)
  setParam(query, 'part', params.part)
  setParam(query, 'cursor', params.cursor)
  setParam(query, 'limit', params.limit)

  return withQuery(
    `${snapshotsPath}/${encodeRequiredSegment(snapshotId, '快照 ID')}/export`,
    query,
  )
}

export function buildGraphSnapshotsPath(
  params: ListGraphSnapshotsParams = {},
): string {
  const query = new URLSearchParams()

  setParam(query, 'page', params.page ?? 1)
  setParam(query, 'page_size', params.pageSize ?? 20)
  // 服务端把这个查询参数取名 `status`，函数签名里叫 snapshot_status 只是为了
  // 避开 FastAPI 的保留名；发出去的键名必须是 `status`。
  setParam(query, 'status', params.status)
  setParam(query, 'label_contains', params.labelContains)
  setParam(query, 'created_after', params.createdAfter)
  setParam(query, 'created_before', params.createdBefore)
  setParam(query, 'order_by', params.orderBy)
  setParam(query, 'order', params.order)

  return withQuery(snapshotsPath, query)
}

export function buildGraphSnapshotPath(snapshotId: string): string {
  return `${snapshotsPath}/${encodeRequiredSegment(snapshotId, '快照 ID')}`
}

export function buildGraphFreshnessPath(
  params: GraphFreshnessParams = {},
): string {
  const query = new URLSearchParams()

  setParam(query, 'include_failures', params.includeFailures)
  setParam(query, 'failure_limit', params.failureLimit)

  return withQuery('/graphs/freshness', query)
}

export function buildGraphNodeSearchPath(
  params: SearchGraphNodesParams = {},
): string {
  const query = new URLSearchParams()

  setParam(query, 'q', params.q)
  appendList(query, 'node_kinds', params.nodeKinds)
  setParam(query, 'field', params.field)
  setParam(query, 'level', params.level)
  setParam(query, 'category', params.category)
  setParam(query, 'snapshot_id', params.snapshotId)
  setParam(query, 'page', params.page ?? 1)
  setParam(query, 'page_size', params.pageSize ?? 20)

  return withQuery('/graphs/nodes', query)
}

export function buildGraphNodeNeighborsPath(
  nodeId: string,
  params: GraphNodeNeighborsParams = {},
): string {
  const excluded = params.excludeNodeIds ?? []

  if (excluded.length > maxExcludeNodeIds) {
    // 服务端对超量的 exclude_node_ids 回 400。在这里就拦下来，调用方拿到的是
    // 一句能读懂的话，而不是一条已经发出去、白跑一趟的请求。
    throw new Error(
      `已加载节点最多 ${maxExcludeNodeIds} 个，当前 ${excluded.length} 个；` +
        '请改用快照导出而不是增量展开',
    )
  }

  const query = new URLSearchParams()

  setParam(query, 'hops', params.hops)
  setParam(query, 'limit', params.limit)
  setParam(query, 'cursor', params.cursor)
  appendList(query, 'node_kinds', params.nodeKinds)
  appendList(query, 'rel_types', params.relTypes)
  setParam(query, 'min_weight', params.minWeight)
  setParam(query, 'min_confidence', params.minConfidence)
  appendList(query, 'exclude_node_ids', excluded)
  setParam(query, 'snapshot_id', params.snapshotId)
  setParam(query, 'order_by', params.orderBy)

  return withQuery(
    `/graphs/nodes/${encodeRequiredSegment(nodeId, '节点 ID')}/neighbors`,
    query,
  )
}

export function buildGraphFacetsPath(
  params: GraphFacetsParams = {},
): string {
  const query = new URLSearchParams()

  setParam(query, 'q', params.q)
  appendList(query, 'node_kinds', params.nodeKinds)
  appendList(query, 'rel_types', params.relTypes)
  setParam(query, 'field', params.field)
  setParam(query, 'level', params.level)
  setParam(query, 'category', params.category)
  setParam(query, 'min_weight', params.minWeight)
  setParam(query, 'min_confidence', params.minConfidence)
  setParam(query, 'snapshot_id', params.snapshotId)
  appendList(query, 'facets', params.facets)

  return withQuery('/graphs/facets', query)
}

export function buildGraphSkillHubPath(
  skillId: string,
  params: GraphSkillHubParams = {},
): string {
  const query = new URLSearchParams()

  setParam(query, 'requirement', params.requirement)
  setParam(query, 'field', params.field)
  setParam(query, 'level', params.level)
  setParam(query, 'job_limit', params.jobLimit)
  setParam(query, 'co_occurrence_limit', params.coOccurrenceLimit)
  setParam(query, 'include_evidence', params.includeEvidence)

  return withQuery(
    `/graphs/skills/${encodeRequiredSegment(skillId, '技能 ID')}`,
    query,
  )
}

export function getSnapshotDownloadFileName(
  snapshotId: string,
): string {
  const safeSnapshotId = snapshotId
    .trim()
    .replace(/[^a-zA-Z0-9_-]+/g, '_')

  return `artifex-graph-snapshot-${safeSnapshotId || 'export'}.json`
}

export function serializeSnapshotExport(
  snapshot: GraphSnapshotExport,
): string {
  return JSON.stringify(snapshot, null, 2)
}
