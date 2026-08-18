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

/**
 * 力导向迭代只负责把节点推开；最后统一缩放到安全区，避免把节点逐轮
 * clamp 到同一条边上。这样极值节点仍在画布内，但不会形成连续的边缘队列。
 */
function fitPositionsToSafeBounds(
  positions: Map<string, GraphPoint>,
  width: number,
  height: number,
  padding: number,
): void {
  const points = [...positions.values()]
  if (points.length < 2) return

  const minX = Math.min(...points.map((point) => point.x))
  const maxX = Math.max(...points.map((point) => point.x))
  const minY = Math.min(...points.map((point) => point.y))
  const maxY = Math.max(...points.map((point) => point.y))
  const rangeX = Math.max(0.01, maxX - minX)
  const rangeY = Math.max(0.01, maxY - minY)
  const availableWidth = Math.max(1, width - padding * 2)
  const availableHeight = Math.max(1, height - padding * 2)
  const fitScale = Math.min(1, availableWidth / rangeX, availableHeight / rangeY)
  // 大弹框通常是横向画布。只在横向明显更宽时做有限的 x 轴舒展，
  // 让星云利用可用空间，同时不把节点推回边缘或拉成横向长条。
  const widthStretch = width > height * 1.35
    ? Math.min(1.8, width / (height * 1.35))
    : 1
  const scaleX = Math.min(fitScale * widthStretch, availableWidth / rangeX)
  const scaleY = fitScale
  const offsetX = (width - (minX + maxX) * scaleX) / 2
  const offsetY = (height - (minY + maxY) * scaleY) / 2

  for (const [id, point] of positions) {
    positions.set(id, {
      x: point.x * scaleX + offsetX,
      y: point.y * scaleY + offsetY,
    })
  }
}

/**
 * Fruchterman-Reingold 力导向布局。初始位置用确定性的黄金角螺旋铺在安全区内，
 * 让大图先形成一团分布均匀的“星云”，再交给力导向调整关系；同一份输入仍然
 * 永远得到同一张图，测试和演示截图才稳定。
 */
export function layoutGraph(
  model: GraphModel,
  { width, height, iterations }: GraphLayoutOptions,
): Map<string, GraphPoint> {
  const positions = new Map<string, GraphPoint>()
  const count = model.nodes.length
  if (count === 0) return positions

  const centerX = width / 2
  const centerY = height / 2
  const padding = getGraphLayoutPadding(width, height)
  const usableWidth = Math.max(1, width - padding * 2)
  const usableHeight = Math.max(1, height - padding * 2)
  const radiusX = usableWidth * 0.42
  const radiusY = usableHeight * 0.42
  const goldenAngle = Math.PI * (3 - Math.sqrt(5))

  model.nodes.forEach((node, index) => {
    const angle = index * goldenAngle - Math.PI / 2
    const radialProgress = Math.sqrt((index + 0.5) / count)
    const radialScale = 0.18 + radialProgress * 0.82
    positions.set(node.id, {
      x: centerX + radiusX * radialScale * Math.cos(angle),
      y: centerY + radiusY * radialScale * Math.sin(angle),
    })
  })

  if (count === 1) return positions

  const area = width * height
  const k = Math.sqrt(area / count)
  const neighbours = model.edges.map((edge) => [edge.source, edge.target] as const)
  // 斥力计算是 O(n²)。小图保留 300 轮收敛质量，大图按节点量降低默认轮数，
  // 避免百岗快照首次打开时长时间占用主线程；固定输入与轮数仍保证结果可复现。
  const iterationCount = iterations
    ?? Math.max(80, Math.min(300, Math.round(24_000 / count)))
  let temperature = Math.min(width, height) / 8

  for (let step = 0; step < iterationCount; step += 1) {
    const displacement = new Map<string, GraphPoint>(
      model.nodes.map((node) => [node.id, { x: 0, y: 0 }]),
    )

    for (let i = 0; i < count; i += 1) {
      for (let j = i + 1; j < count; j += 1) {
        const a = model.nodes[i]
        const b = model.nodes[j]
        const pa = positions.get(a.id)!
        const pb = positions.get(b.id)!
        let dx = pa.x - pb.x
        let dy = pa.y - pb.y
        let distance = Math.hypot(dx, dy)
        if (distance < 0.01) {
          // 完全重合会让斥力除零，用下标偏一点点把它们分开。
          dx = (i - j) * 0.01 || 0.01
          dy = 0.01
          distance = Math.hypot(dx, dy)
        }
        const repulsion = (k * k) / distance
        const ux = (dx / distance) * repulsion
        const uy = (dy / distance) * repulsion
        const da = displacement.get(a.id)!
        const db = displacement.get(b.id)!
        da.x += ux
        da.y += uy
        db.x -= ux
        db.y -= uy
      }
    }

    for (const [sourceId, targetId] of neighbours) {
      const ps = positions.get(sourceId)
      const pt = positions.get(targetId)
      if (!ps || !pt) continue
      const dx = ps.x - pt.x
      const dy = ps.y - pt.y
      const distance = Math.max(0.01, Math.hypot(dx, dy))
      // 大图的边很多，降低单条关系的拉力，避免所有节点被高连接度节点
      // 吸到一条中心辐条上；节点仍由真实关系决定相对位置。
      const attraction = ((distance * distance) / k) * 0.55
      const ux = (dx / distance) * attraction
      const uy = (dy / distance) * attraction
      const ds = displacement.get(sourceId)!
      const dt = displacement.get(targetId)!
      ds.x -= ux
      ds.y -= uy
      dt.x += ux
      dt.y += uy
    }

    for (const node of model.nodes) {
      const point = positions.get(node.id)!
      const delta = displacement.get(node.id)!
      // 轻微向心，避免孤立节点被斥力推到画布外。
      delta.x += (centerX - point.x) * 0.01
      delta.y += (centerY - point.y) * 0.01
      // 软边界只在节点接近安全区时施加回拉力，不在每轮把多个节点
      // 硬性钳到同一个 x/y 值；最终再统一拟合到安全区。
      if (point.x < padding) delta.x += (padding - point.x) * 0.12
      if (point.x > width - padding) delta.x -= (point.x - (width - padding)) * 0.12
      if (point.y < padding) delta.y += (padding - point.y) * 0.12
      if (point.y > height - padding) delta.y -= (point.y - (height - padding)) * 0.12
      const distance = Math.max(0.01, Math.hypot(delta.x, delta.y))
      const limited = Math.min(distance, temperature)
      point.x += (delta.x / distance) * limited
      point.y += (delta.y / distance) * limited
    }

    temperature = Math.max(0.5, temperature * 0.95)
  }

  fitPositionsToSafeBounds(positions, width, height, padding)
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
