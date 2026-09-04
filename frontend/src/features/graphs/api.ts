import { apiRequest } from '../../api/client'
import {
  buildFieldGraphPath,
  buildGraphFacetsPath,
  buildGraphFreshnessPath,
  buildGraphNodeNeighborsPath,
  buildGraphNodeSearchPath,
  buildGraphSkillHubPath,
  buildGraphSnapshotPath,
  buildGraphSnapshotsPath,
  buildJobGraphPath,
  buildSnapshotExportPath,
} from './graphRequests'
import type {
  CreateGraphSnapshotInput,
  FieldGraphData,
  GraphFacetsParams,
  GraphFacetsResult,
  GraphFreshness,
  GraphFreshnessParams,
  GraphNeighborsResult,
  GraphNodeNeighborsParams,
  GraphNodeSearchResult,
  GraphSkillHub,
  GraphSkillHubParams,
  GraphSnapshotBuildResult,
  GraphSnapshotDetail,
  GraphSnapshotExportParams,
  GraphSnapshotExportResult,
  GraphSnapshotListPage,
  JobGraphData,
  ListGraphSnapshotsParams,
  SearchGraphNodesParams,
} from './types'

export function getJobGraph(
  jobId: string,
  signal?: AbortSignal,
): Promise<JobGraphData> {
  return apiRequest<JobGraphData>(buildJobGraphPath(jobId), {
    signal,
  })
}

export function getFieldGraph(
  field: string,
  signal?: AbortSignal,
): Promise<FieldGraphData> {
  return apiRequest<FieldGraphData>(buildFieldGraphPath(field), {
    signal,
  })
}

export function createGraphSnapshot(
  input: CreateGraphSnapshotInput,
  signal?: AbortSignal,
): Promise<GraphSnapshotBuildResult> {
  return apiRequest<GraphSnapshotBuildResult>('/graphs/snapshots', {
    method: 'POST',
    body: JSON.stringify(input),
    signal,
  })
}

/**
 * 快照目录。响应体不含 payload，所以列 20 份快照不会把 20 张图拉下来。
 */
export function listGraphSnapshots(
  params: ListGraphSnapshotsParams = {},
  signal?: AbortSignal,
): Promise<GraphSnapshotListPage> {
  return apiRequest<GraphSnapshotListPage>(
    buildGraphSnapshotsPath(params),
    { signal },
  )
}

/** 单份快照的元数据与构成分布；同样不含 payload。 */
export function getGraphSnapshot(
  snapshotId: string,
  signal?: AbortSignal,
): Promise<GraphSnapshotDetail> {
  return apiRequest<GraphSnapshotDetail>(
    buildGraphSnapshotPath(snapshotId),
    { signal },
  )
}

/** 删除快照（需 knowledge.rebuild）。服务端回 204，没有响应体。 */
export function deleteGraphSnapshot(
  snapshotId: string,
  signal?: AbortSignal,
): Promise<void> {
  return apiRequest(buildGraphSnapshotPath(snapshotId), {
    method: 'DELETE',
    responseType: 'empty',
    signal,
  })
}

/** 岗位图投影相对 PostgreSQL 的新鲜度，外加最近一份快照。 */
export function getGraphFreshness(
  params: GraphFreshnessParams = {},
  signal?: AbortSignal,
): Promise<GraphFreshness> {
  return apiRequest<GraphFreshness>(buildGraphFreshnessPath(params), {
    signal,
  })
}

/** 跨 Job / Field / Skill 的服务端搜索。 */
export function searchGraphNodes(
  params: SearchGraphNodesParams = {},
  signal?: AbortSignal,
): Promise<GraphNodeSearchResult> {
  return apiRequest<GraphNodeSearchResult>(
    buildGraphNodeSearchPath(params),
    { signal },
  )
}

/** 以某个节点为中心增量展开邻域。 */
export function getGraphNodeNeighbors(
  nodeId: string,
  params: GraphNodeNeighborsParams = {},
  signal?: AbortSignal,
): Promise<GraphNeighborsResult> {
  return apiRequest<GraphNeighborsResult>(
    buildGraphNodeNeighborsPath(nodeId, params),
    { signal },
  )
}

/** 图导航的分面计数，过滤参数与 searchGraphNodes 共用同一套口径。 */
export function getGraphFacets(
  params: GraphFacetsParams = {},
  signal?: AbortSignal,
): Promise<GraphFacetsResult> {
  return apiRequest<GraphFacetsResult>(buildGraphFacetsPath(params), {
    signal,
  })
}

/** 单个技能点的中心视图：需求强度、分布、代表岗位与共现技能。 */
export function getGraphSkillHub(
  skillId: string,
  params: GraphSkillHubParams = {},
  signal?: AbortSignal,
): Promise<GraphSkillHub> {
  return apiRequest<GraphSkillHub>(
    buildGraphSkillHubPath(skillId, params),
    { signal },
  )
}

function isAbortSignal(value: unknown): value is AbortSignal {
  return typeof AbortSignal !== 'undefined' && value instanceof AbortSignal
}

/**
 * 快照导出。
 *
 * 第二个形参吃两种实参：既有调用点传的是 `AbortSignal`，新的分页 / 敏感字段
 * 调用点传的是参数对象。把 signal 挪到第三位、让老调用点跟着改，只会让一次
 * 客户端补齐扩散成一堆与它无关的改动，所以这里在运行期分辨两者。
 */
export function getGraphSnapshotExport(
  snapshotId: string,
  paramsOrSignal?: GraphSnapshotExportParams | AbortSignal,
  maybeSignal?: AbortSignal,
): Promise<GraphSnapshotExportResult> {
  const signalGiven = isAbortSignal(paramsOrSignal)
  const params = signalGiven ? {} : paramsOrSignal ?? {}
  const signal = signalGiven ? paramsOrSignal : maybeSignal

  return apiRequest<GraphSnapshotExportResult>(
    buildSnapshotExportPath(snapshotId, params),
    { signal },
  )
}

/**
 * 读取完整快照。导出端点按游标分页返回节点和关系；调用方若只取首包，
 * 大快照会被静默截断。这里集中消费后续页，保持页面和下载共用同一口径。
 */
export async function getCompleteGraphSnapshotExport(
  snapshotId: string,
  signal?: AbortSignal,
  fetchPage: typeof getGraphSnapshotExport = getGraphSnapshotExport,
): Promise<GraphSnapshotExportResult> {
  const first = signal === undefined
    ? await fetchPage(snapshotId)
    : await fetchPage(snapshotId, signal)
  if (!first.page.has_more) return first
  if (!first.page.next_cursor) {
    throw new Error('快照导出仍有后续数据，但服务端未返回分页游标')
  }

  const nodes = [...first.nodes]
  const edges = [...first.edges]
  let current = first
  let cursor: string | null = first.page.next_cursor
  const seenCursors = new Set<string>()

  while (current.page.has_more && cursor) {
    if (seenCursors.has(cursor)) {
      throw new Error('快照导出分页游标重复，无法安全拼接完整数据')
    }
    seenCursors.add(cursor)

    current = signal === undefined
      ? await fetchPage(snapshotId, { cursor, limit: 5000 })
      : await fetchPage(snapshotId, { cursor, limit: 5000 }, signal)
    nodes.push(...current.nodes)
    edges.push(...current.edges)
    if (current.page.has_more && !current.page.next_cursor) {
      throw new Error('快照导出仍有后续数据，但服务端未返回分页游标')
    }
    cursor = current.page.next_cursor
  }

  return {
    ...first,
    nodes,
    edges,
    page: {
      ...first.page,
      returned_node_count: nodes.length,
      returned_edge_count: edges.length,
      next_cursor: null,
      has_more: false,
    },
  }
}

export type {
  CreateGraphSnapshotInput,
  FieldGraphData,
  GraphSnapshotBuildResult,
  GraphSnapshotExport,
  JobGraphData,
} from './types'
