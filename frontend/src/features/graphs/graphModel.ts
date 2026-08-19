import type { GraphSnapshotExport, JsonObject, JsonValue } from './types'

/**
 * 快照里出现的五类节点，与 database/neo4j/queries/read_all_nodes.cypher 的
 * MATCH 条件一一对应。出现未知标签时降级为 unknown，不静默丢弃。
 */
export const graphNodeKinds = [
  'Job',
  'Field',
  'Skill',
  'Evidence',
  'Source',
] as const

export type GraphNodeKind = (typeof graphNodeKinds)[number] | 'Unknown'

export const graphNodeKindLabels: Record<GraphNodeKind, string> = {
  Job: '岗位',
  Field: '领域',
  Skill: '技能',
  Evidence: '证据',
  Source: '来源',
  Unknown: '未知',
}

/** 与 replace_job_projection.cypher 写入的关系类型一致。 */
export const graphRelationLabels: Record<string, string> = {
  BELONGS_TO_FIELD: '属于领域',
  REQUIRES: '必备技能',
  PREFERS: '加分技能',
  SUPPORTED_BY: '证据支撑',
  FROM_SOURCE: '来自来源',
}

export type GraphViewNode = {
  id: string
  kind: GraphNodeKind
  label: string
  properties: JsonObject
  /** 仅 Skill 节点有值，用于「按技术栈切换视图」。 */
  skillCategory: string | null
  /** 仅 Job 节点有值，用于「按级别切换视图」。 */
  jobLevel: string | null
  searchText: string
}

export type GraphViewEdge = {
  id: string
  source: string
  target: string
  relType: string
  properties: JsonObject
}

export type GraphModel = {
  nodes: GraphViewNode[]
  edges: GraphViewEdge[]
  /**
   * 无法关联到节点的边。服务端若没有给节点发 element_id，这里会全量落进来；
   * 界面必须显示这个事实，不能画一张看起来正常但缺关系的图。
   */
  danglingEdgeCount: number
}

function readString(properties: JsonObject, key: string): string | null {
  const value: JsonValue | undefined = properties[key]
  return typeof value === 'string' && value.trim() ? value : null
}

function nodeKindOf(labels: string[]): GraphNodeKind {
  for (const kind of graphNodeKinds) {
    if (labels.includes(kind)) return kind
  }
  return 'Unknown'
}

/** 每类节点的展示名取自不同属性；取不到就退回标识，绝不编造名称。 */
function nodeLabelOf(kind: GraphNodeKind, properties: JsonObject): string {
  switch (kind) {
    case 'Job':
      return readString(properties, 'name')
        ?? readString(properties, 'job_id')
        ?? '未命名岗位'
    case 'Field':
      return readString(properties, 'display_name')
        ?? readString(properties, 'code')
        ?? '未命名领域'
    case 'Skill':
      return readString(properties, 'name')
        ?? readString(properties, 'skill_id')
        ?? '未命名技能'
    case 'Evidence':
      return readString(properties, 'text_span')
        ?? readString(properties, 'evidence_id')
        ?? '未命名证据'
    case 'Source':
      return readString(properties, 'name')
        ?? readString(properties, 'source_id')
        ?? '未命名来源'
    default:
      return '未标注节点'
  }
}

function stableNodeId(
  elementId: string | undefined,
  kind: GraphNodeKind,
  properties: JsonObject,
  index: number,
): string {
  if (typeof elementId === 'string' && elementId) return elementId
  const fallbackKey = readString(properties, 'job_id')
    ?? readString(properties, 'skill_id')
    ?? readString(properties, 'code')
    ?? readString(properties, 'evidence_id')
    ?? readString(properties, 'source_id')
  return fallbackKey ? `${kind}:${fallbackKey}` : `${kind}:#${index}`
}

export function buildGraphModel(snapshot: GraphSnapshotExport): GraphModel {
  const nodes: GraphViewNode[] = snapshot.nodes.map((node, index) => {
    const kind = nodeKindOf(node.labels)
    const properties = node.properties ?? {}
    const label = nodeLabelOf(kind, properties)
    const skillCategory = kind === 'Skill' ? readString(properties, 'category') : null
    const jobLevel = kind === 'Job' ? readString(properties, 'level') : null
    return {
      id: stableNodeId(
        (node as { element_id?: string }).element_id,
        kind,
        properties,
        index,
      ),
      kind,
      label,
      properties,
      skillCategory,
      jobLevel,
      searchText: [label, ...Object.values(properties)
        .filter((value): value is string => typeof value === 'string')]
        .join(' ')
        .toLowerCase(),
    }
  })

  const byId = new Set(nodes.map((node) => node.id))
  const edges: GraphViewEdge[] = []
  let danglingEdgeCount = 0
  for (const edge of snapshot.edges) {
    if (!byId.has(edge.source_element_id) || !byId.has(edge.target_element_id)) {
      danglingEdgeCount += 1
      continue
    }
    edges.push({
      id: edge.relationship_id,
      source: edge.source_element_id,
      target: edge.target_element_id,
      relType: edge.rel_type,
      properties: edge.properties ?? {},
    })
  }

  return { nodes, edges, danglingEdgeCount }
}

export type GraphFilters = {
  kinds: Set<GraphNodeKind>
  relTypes: Set<string>
  /** 空集合表示不按技术栈过滤。 */
  skillCategories: Set<string>
  /** 空集合表示不按级别过滤。 */
  jobLevels: Set<string>
  search: string
}

export function emptyGraphFilters(model: GraphModel): GraphFilters {
  return {
    kinds: new Set(model.nodes.map((node) => node.kind)),
    relTypes: new Set(model.edges.map((edge) => edge.relType)),
    skillCategories: new Set(),
    jobLevels: new Set(),
    search: '',
  }
}

/**
 * 过滤按「先筛节点、再保留两端都在的边」执行。技术栈与级别是各自类型内的
 * 附加约束：勾选技术栈只影响 Skill，勾选级别只影响 Job，不会连带隐藏其他类型。
 */
export function applyGraphFilters(
  model: GraphModel,
  filters: GraphFilters,
): GraphModel {
  const search = filters.search.trim().toLowerCase()
  const nodes = model.nodes.filter((node) => {
    if (!filters.kinds.has(node.kind)) return false
    if (
      node.kind === 'Skill'
      && filters.skillCategories.size > 0
      && !(node.skillCategory && filters.skillCategories.has(node.skillCategory))
    ) return false
    if (
      node.kind === 'Job'
      && filters.jobLevels.size > 0
      && !(node.jobLevel && filters.jobLevels.has(node.jobLevel))
    ) return false
    if (search && !node.searchText.includes(search)) return false
    return true
  })

  const visible = new Set(nodes.map((node) => node.id))
  const edges = model.edges.filter((edge) => (
    filters.relTypes.has(edge.relType)
    && visible.has(edge.source)
    && visible.has(edge.target)
  ))

  return { nodes, edges, danglingEdgeCount: model.danglingEdgeCount }
}

export type GraphPoint = { x: number; y: number }

export type GraphLayoutOptions = {
  width: number
  height: number
  iterations?: number
}

const graphLayoutPadding = 48

function getGraphLayoutPadding(width: number, height: number): number {
  return Math.max(
    graphLayoutPadding,
    Math.min(width, height) * 0.1,
  )
}

/** 把节点 id 稳定地映射到 [0, 1)，不依赖数组顺序，也不引入随机抖动。 */
function stableUnit(value: string): number {
  let hash = 2166136261
  for (let index = 0; index < value.length; index += 1) {
    hash ^= value.charCodeAt(index)
    hash = Math.imul(hash, 16777619)
  }
  return (hash >>> 0) / 4294967296
}

type NebulaPoint = GraphPoint & { id: string }

/**
 * 给总览节点留出最小可辨识间距。它不是力导向布局：只处理相互碰撞的
 * 点并把点留在同一个圆盘里，因此不会把星团重新拉成长椭圆或外围环。
 */
function separateNebulaPoints(
  points: NebulaPoint[],
  centerX: number,
  centerY: number,
  radius: number,
): void {
  if (points.length < 2) return
  const minDistance = Math.max(8, Math.min(14, radius * 0.05))

  function keepInside(point: NebulaPoint) {
    const dx = point.x - centerX
    const dy = point.y - centerY
    const distance = Math.hypot(dx, dy)
    if (distance <= radius || distance === 0) return
    const factor = radius / distance
    point.x = centerX + dx * factor
    point.y = centerY + dy * factor
  }

  // 764 个节点时约 7M 次轻量距离比较，仍远小于一次浏览器布局帧；
  // 迭代次数固定，保证同一快照在刷新后仍能得到同样的图。
  for (let iteration = 0; iteration < 40; iteration += 1) {
    let moved = false
    for (let first = 0; first < points.length; first += 1) {
      const left = points[first]
      for (let second = first + 1; second < points.length; second += 1) {
        const right = points[second]
        let dx = right.x - left.x
        let dy = right.y - left.y
        let distance = Math.hypot(dx, dy)
        if (distance >= minDistance) continue
        if (distance < 0.001) {
          const angle = stableUnit(`${left.id}:${right.id}:collision`) * Math.PI * 2
          dx = Math.cos(angle)
          dy = Math.sin(angle)
          distance = 1
        }
        const push = (minDistance - distance) * 0.6
        const unitX = dx / distance
        const unitY = dy / distance
        left.x -= unitX * push
        left.y -= unitY * push
        right.x += unitX * push
        right.y += unitY * push
        keepInside(left)
        keepInside(right)
        moved = true
      }
    }
    if (!moved) break
  }
}

/**
 * 总览使用圆盘密度场，而不是黄金角螺旋或强制拉伸的力导向图。
 *
 * 这组规则对应星团的三个视觉事实：中心密度高、外层密度逐渐降低、边界是
 * 柔和的圆而不是一圈被 clamp 出来的节点。节点 id 作为种子，因此同一个快照
 * 在刷新、筛选和浏览器重开后仍能得到稳定位置；高连接度节点略靠近核心，
 * 让真实关系在总览中更容易形成可读的中心结构。
 */
export function layoutGraph(
  model: GraphModel,
  { width, height }: GraphLayoutOptions,
): Map<string, GraphPoint> {
  const positions = new Map<string, GraphPoint>()
  const count = model.nodes.length
  if (count === 0) return positions

  const centerX = width / 2
  const centerY = height / 2
  const padding = getGraphLayoutPadding(width, height)
  const usableRadius = Math.max(1, Math.min(width, height) / 2 - padding)
  const degrees = new Map<string, number>(model.nodes.map((node) => [node.id, 0]))
  for (const edge of model.edges) {
    degrees.set(edge.source, (degrees.get(edge.source) ?? 0) + 1)
    degrees.set(edge.target, (degrees.get(edge.target) ?? 0) + 1)
  }
  const maxDegree = Math.max(1, ...degrees.values())
  const hubId = [...degrees.entries()].sort((a, b) => b[1] - a[1])[0]?.[0]

  if (count === 1) {
    positions.set(model.nodes[0].id, { x: centerX, y: centerY })
    return positions
  }

  for (const node of model.nodes) {
    const degree = degrees.get(node.id) ?? 0
    const degreeRatio = Math.sqrt(degree / maxDegree)
    const angle = stableUnit(`${node.id}:angle`) * Math.PI * 2
      + (stableUnit(`${node.id}:phase`) - 0.5) * 0.12
    // 适度偏向核心，但不把节点全部挤成一个不可分辨的中心团。
    const radialSeed = stableUnit(`${node.id}:radius`)
    const baseRadial = 0.07 + 0.83 * Math.pow(radialSeed, 1.1)
    const coreBias = 0.84 + (1 - degreeRatio) * 0.12
    const radial = node.id === hubId
      ? 0.025
      : Math.min(0.95, baseRadial * coreBias + stableUnit(`${node.id}:jitter`) * 0.018)

    positions.set(node.id, {
      x: centerX + usableRadius * radial * Math.cos(angle),
      y: centerY + usableRadius * radial * Math.sin(angle),
    })
  }

  const points = model.nodes.map((node) => ({
    id: node.id,
    ...positions.get(node.id)!,
  }))
  separateNebulaPoints(points, centerX, centerY, usableRadius * 0.95)
  for (const point of points) {
    positions.set(point.id, { x: point.x, y: point.y })
  }

  return positions
}

export type EgoLayout = {
  positions: Map<string, GraphPoint>
  /** 每个节点到支点的跳数；支点为 0。 */
  hops: Map<string, number>
  /** 超出 maxHops 或与支点不连通、因此没有参与布局的节点数。 */
  unreachableCount: number
  maxHop: number
}

/**
 * 星状（ego）布局：支点居中，其余节点按跳数分环。
 *
 * 依据 ego-network 可视化的通行做法：中心是 ego，alters 按与中心的距离分层，
 * 距离同时映射到半径与视觉强度。环内角度按「父节点角度」排序后均匀分配，
 * 这是径向树减少连线交叉的标准手法（PLANET 一类算法的核心规则）。
 *
 * 与力导向不同，这里的结果完全由 BFS 顺序决定，因此同一支点必得同一张图。
 */
export function layoutEgoGraph(
  model: GraphModel,
  {
    pivotId,
    width,
    height,
    maxHops = 2,
  }: { pivotId: string; width: number; height: number; maxHops?: number },
): EgoLayout {
  const positions = new Map<string, GraphPoint>()
  const hops = new Map<string, number>()
  const empty: EgoLayout = {
    positions,
    hops,
    unreachableCount: model.nodes.length,
    maxHop: 0,
  }
  if (!model.nodes.some((node) => node.id === pivotId)) return empty

  const adjacency = new Map<string, Set<string>>()
  for (const node of model.nodes) adjacency.set(node.id, new Set())
  for (const edge of model.edges) {
    adjacency.get(edge.source)?.add(edge.target)
    adjacency.get(edge.target)?.add(edge.source)
  }

  // BFS 同时记录跳数和「第一个发现者」，后者决定环内排序的父角度。
  const parent = new Map<string, string>()
  const order: string[][] = [[pivotId]]
  hops.set(pivotId, 0)
  let frontier = [pivotId]
  for (let hop = 1; hop <= maxHops; hop += 1) {
    const next: string[] = []
    for (const current of frontier) {
      for (const neighbour of adjacency.get(current) ?? []) {
        if (hops.has(neighbour)) continue
        hops.set(neighbour, hop)
        parent.set(neighbour, current)
        next.push(neighbour)
      }
    }
    if (next.length === 0) break
    order.push(next)
    frontier = next
  }

  const centerX = width / 2
  const centerY = height / 2
  positions.set(pivotId, { x: centerX, y: centerY })

  const maxHop = order.length - 1
  const padding = getGraphLayoutPadding(width, height)
  const safeRadius = Math.max(1, Math.min(width, height) / 2 - padding)
  const ringGap = safeRadius / (maxHop + 0.65)
  const angles = new Map<string, number>([[pivotId, -Math.PI / 2]])

  for (let hop = 1; hop <= maxHop; hop += 1) {
    const ring = order[hop]
    const byId = new Map(model.nodes.map((node) => [node.id, node]))
    // 先按父角度排，父节点相邻的子节点在环上也相邻，连线因此不易交叉。
    const sorted = [...ring].sort((a, b) => {
      const pa = angles.get(parent.get(a) ?? '') ?? 0
      const pb = angles.get(parent.get(b) ?? '') ?? 0
      if (pa !== pb) return pa - pb
      const na = byId.get(a)
      const nb = byId.get(b)
      if (na && nb && na.kind !== nb.kind) return na.kind.localeCompare(nb.kind)
      return a.localeCompare(b)
    })

    const radius = ringGap * hop
    sorted.forEach((id, index) => {
      // 从正上方起算，顺时针铺开；外环整体偏半格，避免与内环节点共线。
      const angle = -Math.PI / 2
        + (2 * Math.PI * index) / sorted.length
        + (hop % 2 === 0 ? Math.PI / sorted.length : 0)
      angles.set(id, angle)
      positions.set(id, {
        x: centerX + radius * Math.cos(angle),
        y: centerY + radius * Math.sin(angle),
      })
    })
  }

  return {
    positions,
    hops,
    unreachableCount: model.nodes.length - positions.size,
    maxHop,
  }
}

/** 图谱概览统计，用于在画布旁给出可核对的数量。 */
export function summariseGraph(model: GraphModel): {
  kinds: { kind: GraphNodeKind; count: number }[]
  relTypes: { relType: string; count: number }[]
} {
  const kindCounts = new Map<GraphNodeKind, number>()
  for (const node of model.nodes) {
    kindCounts.set(node.kind, (kindCounts.get(node.kind) ?? 0) + 1)
  }
  const relCounts = new Map<string, number>()
  for (const edge of model.edges) {
    relCounts.set(edge.relType, (relCounts.get(edge.relType) ?? 0) + 1)
  }
  return {
    kinds: [...kindCounts.entries()]
      .map(([kind, count]) => ({ kind, count }))
      .sort((a, b) => b.count - a.count),
    relTypes: [...relCounts.entries()]
      .map(([relType, count]) => ({ relType, count }))
      .sort((a, b) => b.count - a.count),
  }
}
