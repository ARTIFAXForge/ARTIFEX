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

export type NebulaBounds = {
  centerX: number
  centerY: number
  radiusX: number
  radiusY: number
}

export type GraphFootprint = {
  width: number
  height: number
  aspect: number
  widthUtilization: number
  heightUtilization: number
}

export type GraphEdgePresentation = {
  strokeWidth: number
  strokeOpacity: number
}

const graphLayoutPadding = 24
const maxNebulaAspect = 1.32

function clamp(value: number, lower: number, upper: number): number {
  return Math.max(lower, Math.min(upper, value))
}

function getGraphLayoutPadding(width: number, height: number): number {
  return Math.max(
    graphLayoutPadding,
    Math.min(width, height) * 0.06,
  )
}

/**
 * 为总览星云计算近圆的安全边界。
 *
 * 宽画布仍先以较大的可用半径为基准，再按 1.32:1 的上限等比收回；这样不会
 * 重回短边决定的一小团，也不会把节点拉满为随画布比例变化的扁椭圆。
 */
export function getNebulaBounds(
  { width, height }: GraphLayoutOptions,
): NebulaBounds {
  const safeWidth = Number.isFinite(width) ? Math.max(0, width) : 0
  const safeHeight = Number.isFinite(height) ? Math.max(0, height) : 0
  const centerX = safeWidth / 2
  const centerY = safeHeight / 2
  const padding = getGraphLayoutPadding(safeWidth, safeHeight)
  const availableX = Math.max(0, safeWidth / 2 - padding)
  const availableY = Math.max(0, safeHeight / 2 - padding)

  if (availableX === 0 || availableY === 0) {
    return { centerX, centerY, radiusX: availableX, radiusY: availableY }
  }

  const canvasAspect = availableX / availableY
  const targetAspect = clamp(canvasAspect, 1, maxNebulaAspect)
  // 以较大轴为起点并留出一点呼吸空间，随后统一缩放以落回安全边界。
  const majorRadius = Math.max(availableX, availableY) * 0.985
  const candidateX = majorRadius
  const candidateY = majorRadius / targetAspect
  const fit = Math.min(
    1,
    availableX / candidateX,
    availableY / candidateY,
  )

  return {
    centerX,
    centerY,
    radiusX: candidateX * fit,
    radiusY: candidateY * fit,
  }
}

/** 量化布局覆盖范围，供纯函数测试和高密度验收共用。 */
export function measureGraphFootprint(
  positions: Iterable<GraphPoint>,
  { width, height }: Pick<GraphLayoutOptions, 'width' | 'height'>,
): GraphFootprint {
  const points = [...positions]
  if (points.length === 0) {
    return {
      width: 0,
      height: 0,
      aspect: 1,
      widthUtilization: 0,
      heightUtilization: 0,
    }
  }

  const xValues = points.map((point) => point.x)
  const yValues = points.map((point) => point.y)
  const spanWidth = Math.max(...xValues) - Math.min(...xValues)
  const spanHeight = Math.max(...yValues) - Math.min(...yValues)
  const safeWidth = Number.isFinite(width) ? Math.max(0, width) : 0
  const safeHeight = Number.isFinite(height) ? Math.max(0, height) : 0

  return {
    width: spanWidth,
    height: spanHeight,
    aspect: spanHeight > 0 ? spanWidth / spanHeight : 1,
    widthUtilization: safeWidth > 0 ? spanWidth / safeWidth : 0,
    heightUtilization: safeHeight > 0 ? spanHeight / safeHeight : 0,
  }
}

/**
 * 节点半径只与可解释的节点类型、连接度和当前密度有关。
 * 高连接度节点获得明显的尺寸增益；高密度总览仍保持至少 3px 的可辨识半径。
 */
export function getGraphNodeRadius({
  kind,
  degree,
  maxDegree,
  nodeCount,
}: {
  kind: GraphNodeKind
  degree: number
  maxDegree: number
  nodeCount: number
}): number {
  const baseRadius: Record<GraphNodeKind, number> = {
    Job: 5.4,
    Field: 5.8,
    Skill: 4.1,
    Evidence: 3.35,
    Source: 4.4,
    Unknown: 3.7,
  }
  const safeDegree = Math.max(0, degree)
  const safeMaxDegree = Math.max(1, maxDegree)
  const prominence = 1 + Math.sqrt(safeDegree / safeMaxDegree) * 0.92
  const densityScale = nodeCount > 180
    ? Math.max(0.92, Math.sqrt(180 / Math.max(1, nodeCount)))
    : 1
  const radius = baseRadius[kind] * densityScale * prominence
  return nodeCount > 180 ? Math.max(3, radius) : radius
}

/**
 * 连线默认退后，只有悬停、选中或支点关系才承担结构解释职责。宽度以当前缩放
 * 参与计算，即使 SVG 使用 non-scaling-stroke 也不会固定为同一像素宽度。
 */
export function getGraphEdgePresentation({
  nodeCount,
  zoom,
  isFocused,
  isMuted,
  isSpoke,
}: {
  nodeCount: number
  zoom: number
  isFocused: boolean
  isMuted: boolean
  isSpoke: boolean
}): GraphEdgePresentation {
  const safeZoom = Math.max(0.01, zoom)
  const zoomWidthScale = clamp(Math.pow(safeZoom, -0.22), 0.62, 1.28)
  const densityOpacity = nodeCount > 180
    ? Math.max(0.12, 0.2 * Math.sqrt(180 / Math.max(1, nodeCount)))
    : 0.22
  const baseStrokeWidth = isFocused ? 1.85 : isSpoke ? 1.35 : isMuted ? 0.6 : 0.72
  const strokeOpacity = isFocused ? 0.94 : isSpoke ? 0.76 : isMuted ? 0.055 : densityOpacity

  return {
    strokeWidth: baseStrokeWidth * zoomWidthScale,
    strokeOpacity,
  }
}

export type ProgressiveGraphOptions = {
  /**
   * 初始视图包含根节点在内的节点上限。用户明确展开某个节点后可以超过此上限，
   * 因为此限制只负责避免首次进入领域图时重新形成 hairball。
   */
  maxInitialNodes?: number
}

/**
 * 渐进披露得到的可绘制子图。
 *
 * `edges` 永远只是原始 GraphModel 边的子集。`parentIdsByNodeId` 是用于分层排布的
 * 展示层级，其中 Skill -> Evidence 可以由 Job -> Skill 原始关系上的
 * properties.evidence_ids 与 Evidence.properties.evidence_id 显式匹配得到；
 * 它不会被伪造成一条图谱边。
 */
export type ProgressiveGraph = GraphModel & {
  rootIds: string[]
  depthByNodeId: Map<string, number>
  parentIdsByNodeId: Map<string, string[]>
  hiddenChildCountByNodeId: Map<string, number>
  hiddenNodeCount: number
  hiddenEdgeCount: number
  initialNodeLimitReached: boolean
}

const progressiveDepthByKind: Record<GraphNodeKind, number> = {
  Field: 0,
  Job: 1,
  Skill: 2,
  Evidence: 3,
  Source: 4,
  Unknown: 5,
}

function compareGraphNodes(left: GraphViewNode, right: GraphViewNode): number {
  const byLabel = left.label.localeCompare(right.label, 'zh-CN')
  return byLabel || left.id.localeCompare(right.id)
}

function readStringList(properties: JsonObject, key: string): string[] {
  const value = properties[key]
  if (!Array.isArray(value)) return []
  return [...new Set(value.flatMap((item) => (
    typeof item === 'string' && item.trim() ? [item.trim()] : []
  )))].sort()
}

type ProgressiveHierarchy = {
  childrenByNodeId: Map<string, Set<string>>
  parentIdsByNodeId: Map<string, Set<string>>
}

function buildProgressiveHierarchy(model: GraphModel): ProgressiveHierarchy {
  const nodeById = new Map(model.nodes.map((node) => [node.id, node]))
  const childrenByNodeId = new Map<string, Set<string>>()
  const parentIdsByNodeId = new Map<string, Set<string>>()
  const evidenceIdsBySkillId = new Map<string, Set<string>>()
  for (const node of model.nodes) {
    childrenByNodeId.set(node.id, new Set())
    parentIdsByNodeId.set(node.id, new Set())
  }

  function connect(parent: GraphViewNode, child: GraphViewNode) {
    if (parent.id === child.id) return
    childrenByNodeId.get(parent.id)?.add(child.id)
    parentIdsByNodeId.get(child.id)?.add(parent.id)
  }

  function connectKinds(
    left: GraphViewNode,
    right: GraphViewNode,
    parentKind: GraphNodeKind,
    childKind: GraphNodeKind,
  ) {
    if (left.kind === parentKind && right.kind === childKind) {
      connect(left, right)
    } else if (right.kind === parentKind && left.kind === childKind) {
      connect(right, left)
    }
  }

  for (const edge of model.edges) {
    const source = nodeById.get(edge.source)
    const target = nodeById.get(edge.target)
    if (!source || !target) continue

    if (edge.relType === 'BELONGS_TO_FIELD') {
      connectKinds(source, target, 'Field', 'Job')
    } else if (edge.relType === 'REQUIRES' || edge.relType === 'PREFERS') {
      connectKinds(source, target, 'Job', 'Skill')
      const skill = source.kind === 'Skill' && target.kind === 'Job'
        ? source
        : target.kind === 'Skill' && source.kind === 'Job'
          ? target
          : null
      if (skill) {
        const evidenceIds = evidenceIdsBySkillId.get(skill.id) ?? new Set<string>()
        for (const evidenceId of readStringList(edge.properties, 'evidence_ids')) {
          evidenceIds.add(evidenceId)
        }
        evidenceIdsBySkillId.set(skill.id, evidenceIds)
      }
    } else if (edge.relType === 'FROM_SOURCE') {
      connectKinds(source, target, 'Evidence', 'Source')
    }
  }

  // 实时领域/岗位查询把 evidence_ids 放在 Job -> Skill 的关系属性上。兼容已有
  // Skill 展示属性中的同名字段，但只按显式业务 ID 相等建立排布父子关系；实际
  // 绘制边仍使用服务端返回的 SUPPORTED_BY 原始端点。
  const evidenceByBusinessId = new Map<string, GraphViewNode[]>()
  for (const evidence of model.nodes.filter((node) => node.kind === 'Evidence')) {
    const evidenceId = readString(evidence.properties, 'evidence_id')
    if (!evidenceId) continue
    const matches = evidenceByBusinessId.get(evidenceId) ?? []
    matches.push(evidence)
    evidenceByBusinessId.set(evidenceId, matches)
  }
  for (const skill of model.nodes.filter((node) => node.kind === 'Skill')) {
    const evidenceIds = new Set([
      ...(evidenceIdsBySkillId.get(skill.id) ?? []),
      ...readStringList(skill.properties, 'evidence_ids'),
    ])
    for (const evidenceId of evidenceIds) {
      for (const evidence of evidenceByBusinessId.get(evidenceId) ?? []) {
        connect(skill, evidence)
      }
    }
  }

  return { childrenByNodeId, parentIdsByNodeId }
}

/**
 * 从完整模型派生一个可逐层展开的子图。
 *
 * 默认领域视图只显示一个 Field 根及其直接 Job 子节点，并把初始节点数限制为
 * 15。把 Field 放入 expandedNodeIds 会显示其余岗位；展开 Job、Skill、Evidence
 * 则依次显示 Skill、Evidence、Source。只有祖先已经可见且展开时，后代才会出现，
 * 因此从 expandedNodeIds 移除一个岗位即可折叠整条派生分支。
 */
export function buildProgressiveGraph(
  model: GraphModel,
  expandedNodeIds: ReadonlySet<string>,
  { maxInitialNodes = 15 }: ProgressiveGraphOptions = {},
): ProgressiveGraph {
  const emptyMetadata = {
    rootIds: [] as string[],
    depthByNodeId: new Map<string, number>(),
    parentIdsByNodeId: new Map<string, string[]>(),
    hiddenChildCountByNodeId: new Map<string, number>(),
    hiddenNodeCount: 0,
    hiddenEdgeCount: 0,
    initialNodeLimitReached: false,
  }
  if (model.nodes.length === 0) {
    return { ...model, ...emptyMetadata }
  }

  const hierarchy = buildProgressiveHierarchy(model)
  const nodeById = new Map(model.nodes.map((node) => [node.id, node]))
  const orderedChildren = (nodeId: string): string[] => (
    [...(hierarchy.childrenByNodeId.get(nodeId) ?? [])]
      .sort((leftId, rightId) => compareGraphNodes(
        nodeById.get(leftId)!,
        nodeById.get(rightId)!,
      ))
  )
  const orderedFields = model.nodes
    .filter((node) => node.kind === 'Field')
    .sort((left, right) => {
      const childDifference = orderedChildren(right.id).length
        - orderedChildren(left.id).length
      return childDifference || compareGraphNodes(left, right)
    })
  const orderedJobs = model.nodes
    .filter((node) => node.kind === 'Job')
    .sort(compareGraphNodes)
  const orderedNodes = [...model.nodes].sort((left, right) => (
    progressiveDepthByKind[left.kind] - progressiveDepthByKind[right.kind]
    || compareGraphNodes(left, right)
  ))
  const root = orderedFields[0] ?? orderedJobs[0] ?? orderedNodes[0]

  const normalizedInitialLimit = Number.isFinite(maxInitialNodes)
    ? Math.max(1, Math.floor(maxInitialNodes))
    : 15
  const rootChildren = root.kind === 'Field' ? orderedChildren(root.id) : []
  const initialChildren = rootChildren.slice(0, normalizedInitialLimit - 1)
  const visibleIds = new Set<string>([root.id, ...initialChildren])

  // 显式展开了一个被初始上限截断的岗位时，仍让它进入视图；这是用户动作，
  // 因而可以有意识地突破仅约束首次进入的 maxInitialNodes。
  for (const childId of rootChildren) {
    if (expandedNodeIds.has(childId)) visibleIds.add(childId)
  }

  const revealing = new Set<string>()
  function revealExpandedChildren(nodeId: string) {
    if (!visibleIds.has(nodeId) || !expandedNodeIds.has(nodeId)) return
    if (revealing.has(nodeId)) return
    revealing.add(nodeId)
    for (const childId of orderedChildren(nodeId)) {
      visibleIds.add(childId)
      revealExpandedChildren(childId)
    }
    revealing.delete(nodeId)
  }
  for (const nodeId of [...visibleIds]) revealExpandedChildren(nodeId)

  const depthByNodeId = new Map<string, number>()
  const visibleNodes = orderedNodes.filter((node) => {
    if (!visibleIds.has(node.id)) return false
    depthByNodeId.set(node.id, progressiveDepthByKind[node.kind])
    return true
  })
  const visibleEdges = model.edges.filter((edge) => (
    visibleIds.has(edge.source) && visibleIds.has(edge.target)
  ))
  const visibleParentIds = new Map<string, string[]>()
  const hiddenChildCountByNodeId = new Map<string, number>()
  for (const node of visibleNodes) {
    visibleParentIds.set(
      node.id,
      [...(hierarchy.parentIdsByNodeId.get(node.id) ?? [])]
        .filter((parentId) => visibleIds.has(parentId))
        .sort(),
    )
    hiddenChildCountByNodeId.set(
      node.id,
      orderedChildren(node.id).filter((childId) => !visibleIds.has(childId)).length,
    )
  }

  return {
    nodes: visibleNodes,
    edges: visibleEdges,
    danglingEdgeCount: model.danglingEdgeCount,
    rootIds: [root.id],
    depthByNodeId,
    parentIdsByNodeId: visibleParentIds,
    hiddenChildCountByNodeId,
    hiddenNodeCount: model.nodes.length - visibleNodes.length,
    hiddenEdgeCount: model.edges.length - visibleEdges.length,
    initialNodeLimitReached: rootChildren.length > initialChildren.length,
  }
}

/**
 * 将渐进子图按 Field -> Job -> Skill -> Evidence -> Source 横向分层。
 * 可见层会均匀占满横轴；同层节点在安全上下边距之间均匀铺开。排序只依赖
 * 父层位置、标签和稳定 id，所以数据数组换序或画布 Resize 后仍可复现。
 */
export function layoutLayeredGraph(
  graph: ProgressiveGraph,
  { width, height }: GraphLayoutOptions,
): Map<string, GraphPoint> {
  const positions = new Map<string, GraphPoint>()
  if (graph.nodes.length === 0) return positions

  const safeWidth = Number.isFinite(width) ? Math.max(1, width) : 1
  const safeHeight = Number.isFinite(height) ? Math.max(1, height) : 1
  const horizontalPadding = Math.min(
    safeWidth / 2,
    Math.max(24, safeWidth * 0.06),
  )
  const verticalPadding = Math.min(
    safeHeight / 2,
    Math.max(24, safeHeight * 0.06),
  )
  const usableWidth = Math.max(0, safeWidth - horizontalPadding * 2)
  const usableHeight = Math.max(0, safeHeight - verticalPadding * 2)

  const nodesByDepth = new Map<number, GraphViewNode[]>()
  for (const node of graph.nodes) {
    const depth = graph.depthByNodeId.get(node.id)
      ?? progressiveDepthByKind[node.kind]
    const layer = nodesByDepth.get(depth) ?? []
    layer.push(node)
    nodesByDepth.set(depth, layer)
  }
  const depths = [...nodesByDepth.keys()].sort((left, right) => left - right)
  const allLayersAreSingletons = depths.length > 1
    && depths.every((depth) => nodesByDepth.get(depth)?.length === 1)

  function parentCenterY(nodeId: string): number | null {
    const parentPositions = (graph.parentIdsByNodeId.get(nodeId) ?? [])
      .flatMap((parentId) => {
        const point = positions.get(parentId)
        return point ? [point.y] : []
      })
    if (parentPositions.length === 0) return null
    return parentPositions.reduce((total, value) => total + value, 0)
      / parentPositions.length
  }

  depths.forEach((depth, layerIndex) => {
    const layer = [...(nodesByDepth.get(depth) ?? [])]
    layer.sort((left, right) => {
      const leftParentY = parentCenterY(left.id)
      const rightParentY = parentCenterY(right.id)
      if (leftParentY !== null && rightParentY !== null && leftParentY !== rightParentY) {
        return leftParentY - rightParentY
      }
      if (leftParentY !== null && rightParentY === null) return -1
      if (leftParentY === null && rightParentY !== null) return 1
      return compareGraphNodes(left, right)
    })

    const x = depths.length === 1
      ? safeWidth / 2
      : horizontalPadding + usableWidth * layerIndex / (depths.length - 1)
    layer.forEach((node, nodeIndex) => {
      const y = layer.length === 1
        ? allLayersAreSingletons
          // 1 Field + 1 Job 也是常见的真实结果；交错单节点列，避免整张图退化成
          // 一条横线，并保证两个轴都能表达关系方向。
          ? safeHeight * (layerIndex % 2 === 0 ? 0.25 : 0.75)
          : safeHeight / 2
        : verticalPadding + usableHeight * nodeIndex / (layer.length - 1)
      positions.set(node.id, { x, y })
    })
  })

  return positions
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
 * 点并把点留在近圆星云边界里，因此不会形成外围环。
 */
function separateNebulaPoints(
  points: NebulaPoint[],
  centerX: number,
  centerY: number,
  radiusX: number,
  radiusY: number,
): void {
  if (points.length < 2) return
  const minDistance = Math.max(
    9,
    Math.min(
      14,
      Math.max(Math.sqrt(points.length) * 0.32, Math.min(radiusX, radiusY) * 0.055),
    ),
  )

  function keepInside(point: NebulaPoint) {
    const dx = point.x - centerX
    const dy = point.y - centerY
    if (radiusX <= 0 || radiusY <= 0) {
      point.x = radiusX > 0
        ? Math.max(centerX - radiusX, Math.min(centerX + radiusX, point.x))
        : centerX
      point.y = radiusY > 0
        ? Math.max(centerY - radiusY, Math.min(centerY + radiusY, point.y))
        : centerY
      return
    }
    const normalizedDistance = Math.hypot(dx / radiusX, dy / radiusY)
    if (normalizedDistance <= 1 || normalizedDistance === 0) return
    const factor = 0.999999 / normalizedDistance
    point.x = centerX + dx * factor
    point.y = centerY + dy * factor
  }

  for (const point of points) keepInside(point)

  // 小图多轮消除碰撞；高密度星云的节点本身会缩小，减少迭代可把 764 节点
  // 的同步布局控制在单帧附近。次数只由节点数决定，因此结果仍然可复现。
  const maxIterations = points.length >= 500
    ? 4
    : points.length >= 260 ? 12 : 40
  for (let iteration = 0; iteration < maxIterations; iteration += 1) {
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
          const ellipseX = Math.cos(angle) * radiusX
          const ellipseY = Math.sin(angle) * radiusY
          const ellipseDistance = Math.hypot(ellipseX, ellipseY) || 1
          dx = ellipseX / ellipseDistance
          dy = ellipseY / ellipseDistance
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
 * 总览使用近圆密度场，而不是黄金角螺旋或强制拉伸的力导向图。
 *
 * 这组规则对应星团的三个视觉事实：中心密度高、外层密度逐渐降低、边界是
 * 柔和的近圆而不是一圈被 clamp 出来的节点。布局先以可用空间较大轴估计星团
 * 半径，再限制横纵比，避免宽画布把分布直接拉成和画布一样扁的椭圆。节点 id
 * 作为种子，因此同一个快照在刷新、筛选和浏览器重开后仍能得到稳定位置；高
 * 连接度节点显著靠近核心，让真实关系在总览中形成可读的中心结构。
 */
export function layoutGraph(
  model: GraphModel,
  { width, height }: GraphLayoutOptions,
): Map<string, GraphPoint> {
  const positions = new Map<string, GraphPoint>()
  const count = model.nodes.length
  if (count === 0) return positions

  const { centerX, centerY, radiusX, radiusY } = getNebulaBounds({ width, height })
  const degrees = new Map<string, number>(model.nodes.map((node) => [node.id, 0]))
  for (const edge of model.edges) {
    degrees.set(edge.source, (degrees.get(edge.source) ?? 0) + 1)
    degrees.set(edge.target, (degrees.get(edge.target) ?? 0) + 1)
  }
  const maxDegree = Math.max(1, ...degrees.values())
  const degreeValues = [...degrees.values()].sort((left, right) => left - right)
  const medianDegree = degreeValues[Math.floor(degreeValues.length / 2)] ?? 0
  const highDegreeRange = Math.max(1, maxDegree - medianDegree)
  const hubId = [...degrees.entries()].sort((a, b) => b[1] - a[1])[0]?.[0]

  if (count === 1) {
    positions.set(model.nodes[0].id, { x: centerX, y: centerY })
    return positions
  }

  for (const node of model.nodes) {
    const degree = degrees.get(node.id) ?? 0
    // 只有显著高于该快照中位数的节点向核心收拢。按 maxDegree 直接归一化会
    // 让近似均匀的 764/1485 图把所有节点一并压向中心，牺牲全景覆盖率。
    const relativeCoreDegree = Math.max(0, degree - medianDegree) / highDegreeRange
    const angle = stableUnit(`${node.id}:angle`) * Math.PI * 2
      + (stableUnit(`${node.id}:phase`) - 0.5) * 0.12
    // 中心密、边缘疏；连接度高的节点获得额外核心偏置。
    const radialSeed = stableUnit(`${node.id}:radius`)
    const baseRadial = 0.045 + 0.93 * Math.pow(radialSeed, 1.28)
    const coreBias = 1.03 - Math.pow(relativeCoreDegree, 0.65) * 0.46
    const radial = node.id === hubId
      ? 0.025
      : Math.min(0.985, baseRadial * coreBias + stableUnit(`${node.id}:jitter`) * 0.016)

    positions.set(node.id, {
      x: centerX + radiusX * radial * Math.cos(angle),
      y: centerY + radiusY * radial * Math.sin(angle),
    })
  }

  const points = model.nodes.map((node) => ({
    id: node.id,
    ...positions.get(node.id)!,
  }))
  separateNebulaPoints(
    points,
    centerX,
    centerY,
    radiusX * 0.95,
    radiusY * 0.95,
  )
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
