import type {
  GraphNodeKind,
  GraphPoint,
  GraphViewEdge,
  GraphViewNode,
} from './graphModel.ts'

export type SimulationNode = {
  id: string
  kind: GraphNodeKind
  x: number
  y: number
  vx: number
  vy: number
  radius: number
}

export type GraphLabelBox = {
  left: number
  right: number
  top: number
  bottom: number
}

const restLengths: Record<string, number> = {
  BELONGS_TO_FIELD: 150,
  REQUIRES: 190,
  PREFERS: 210,
  SUPPORTED_BY: 135,
  FROM_SOURCE: 185,
}

const nodeRadii: Record<GraphNodeKind, number> = {
  Field: 12,
  Job: 10,
  Skill: 7,
  Evidence: 5,
  Source: 9,
  Unknown: 6,
}

const collisionPadding = 24

const initialRadii: Record<GraphNodeKind, number> = {
  Field: 100,
  Job: 300,
  Skill: 610,
  Evidence: 890,
  Source: 1080,
  Unknown: 1180,
}

// 碰撞查询只需要覆盖两个最大节点的最小间距：12 + 12 + 24 = 48。
// 原来的 135 会让每个节点扫描约 8 倍面积；高密图里一个桶塞进上百个节点，
// 2k/5k 节点拖动时单步会退化成几十到上百毫秒的长任务。48 仍能完整覆盖
// 所有可能碰撞的相邻格，同时显著缩小候选对数量。
const forceCellSize = Math.max(...Object.values(nodeRadii)) * 2 + collisionPadding

type SimulationBuckets = ReadonlyMap<string, readonly SimulationNode[]>

function finiteOr(value: number, fallback: number): number {
  return Number.isFinite(value) ? value : fallback
}

function clamp(value: number, lower: number, upper: number): number {
  return Math.max(lower, Math.min(upper, value))
}

/** FNV-1a keeps the graph's initial layout stable across refreshes. */
export function stableHash(value: string): number {
  let hash = 2166136261
  for (let index = 0; index < value.length; index += 1) {
    hash ^= value.charCodeAt(index)
    hash = Math.imul(hash, 16777619)
  }
  return hash >>> 0
}

export function graphNodeRadius(kind: GraphNodeKind): number {
  return nodeRadii[kind] ?? nodeRadii.Unknown
}

export function graphRelationRestLength(relType: string): number {
  return restLengths[relType] ?? 180
}

function fallbackPosition(
  node: GraphViewNode,
  width: number,
  height: number,
): GraphPoint {
  const safeWidth = Math.max(1, finiteOr(width, 1))
  const safeHeight = Math.max(1, finiteOr(height, 1))
  const angle = (stableHash(node.id) % 628) / 100
  const jitter = (stableHash(`${node.id}:radius`) % 90) - 45
  const radius = (initialRadii[node.kind] ?? initialRadii.Unknown) + jitter
  return {
    x: Math.cos(angle) * radius + safeWidth / 2,
    y: Math.sin(angle) * radius + safeHeight / 2,
  }
}

function centeredPoint(
  point: GraphPoint,
  width: number,
  height: number,
): GraphPoint {
  return {
    x: finiteOr(point.x, width / 2) - width / 2,
    y: finiteOr(point.y, height / 2) - height / 2,
  }
}

/**
 * Build mutable simulation state from the existing deterministic layout.
 * Existing layouts remain useful as a semantic seed for ego/layered views;
 * the force pass then gives the overview its nebula motion.
 */
export function initializeSimulationNodes(
  nodes: readonly GraphViewNode[],
  basePositions: ReadonlyMap<string, GraphPoint>,
  width: number,
  height: number,
): SimulationNode[] {
  const safeWidth = Math.max(1, finiteOr(width, 1))
  const safeHeight = Math.max(1, finiteOr(height, 1))
  return nodes.map((node) => {
    const base = basePositions.get(node.id)
    const point = base
      ? centeredPoint(base, safeWidth, safeHeight)
      : centeredPoint(fallbackPosition(node, safeWidth, safeHeight), safeWidth, safeHeight)
    return {
      id: node.id,
      kind: node.kind,
      x: point.x,
      y: point.y,
      vx: 0,
      vy: 0,
      radius: graphNodeRadius(node.kind),
    }
  })
}

function applyEdgeForces(
  nodes: SimulationNode[],
  edges: readonly GraphViewEdge[],
  alpha: number,
): void {
  const nodeById = new Map(nodes.map((node) => [node.id, node]))
  for (const edge of edges) {
    const source = nodeById.get(edge.source)
    const target = nodeById.get(edge.target)
    if (!source || !target) continue
    const dx = target.x - source.x
    const dy = target.y - source.y
    const distance = Math.max(1, Math.hypot(dx, dy))
    const force = (distance - graphRelationRestLength(edge.relType)) * 0.005 * alpha
    const fx = (dx / distance) * force
    const fy = (dy / distance) * force
    source.vx += fx
    source.vy += fy
    target.vx -= fx
    target.vy -= fy
  }
}

function simulationCellKey(node: Pick<SimulationNode, 'x' | 'y'>): string {
  return `${Math.floor(node.x / forceCellSize)}:${Math.floor(node.y / forceCellSize)}`
}

function buildSimulationBuckets(nodes: readonly SimulationNode[]): SimulationBuckets {
  const buckets = new Map<string, SimulationNode[]>()
  for (const node of nodes) {
    const key = simulationCellKey(node)
    const bucket = buckets.get(key) ?? []
    bucket.push(node)
    buckets.set(key, bucket)
  }
  return buckets
}

function separateSimulationPair(
  node: SimulationNode,
  other: SimulationNode,
  alpha: number,
): void {
  if (other.id <= node.id) return
  let dx = other.x - node.x
  let dy = other.y - node.y
  let distance = Math.hypot(dx, dy)
  if (distance < 0.01) {
    const angle = (stableHash(`${node.id}:${other.id}`) % 628) / 100
    dx = Math.cos(angle)
    dy = Math.sin(angle)
    distance = 1
  }
  const minimum = node.radius + other.radius + collisionPadding
  if (distance >= minimum) return
  const force = ((minimum - distance) / distance) * 0.045 * alpha
  const fx = dx * force
  const fy = dy * force
  node.vx -= fx
  node.vy -= fy
  other.vx += fx
  other.vy += fy
}

function applyNearbyCollisionForces(
  node: SimulationNode,
  buckets: SimulationBuckets,
  alpha: number,
): void {
  const cellX = Math.floor(node.x / forceCellSize)
  const cellY = Math.floor(node.y / forceCellSize)
  for (let offsetX = -1; offsetX <= 1; offsetX += 1) {
    for (let offsetY = -1; offsetY <= 1; offsetY += 1) {
      const candidates = buckets.get(`${cellX + offsetX}:${cellY + offsetY}`)
      if (candidates === undefined) continue
      for (const other of candidates) separateSimulationPair(node, other, alpha)
    }
  }
}

function applyCollisionForces(nodes: SimulationNode[], alpha: number): void {
  const buckets = buildSimulationBuckets(nodes)
  for (const node of nodes) applyNearbyCollisionForces(node, buckets, alpha)
}

function integrateSimulationNodes(
  nodes: SimulationNode[],
  alpha: number,
  pinnedNodeId: string | null,
): void {
  for (const node of nodes) {
    node.vx += -node.x * 0.000018 * alpha
    node.vy += -node.y * 0.000018 * alpha
    node.vx = clamp(node.vx * 0.88, -18, 18)
    node.vy = clamp(node.vy * 0.88, -18, 18)
    if (node.id === pinnedNodeId) continue
    node.x += node.vx
    node.y += node.vy
  }
}

/** Advance one force-directed simulation tick using a 3×3 spatial hash. */
export function stepGraphSimulation(
  nodes: SimulationNode[],
  edges: readonly GraphViewEdge[],
  alpha: number,
  pinnedNodeId: string | null = null,
): void {
  const safeAlpha = Math.max(0, finiteOr(alpha, 0))
  if (safeAlpha === 0 || nodes.length === 0) return
  applyEdgeForces(nodes, edges, safeAlpha)
  applyCollisionForces(nodes, safeAlpha)
  integrateSimulationNodes(nodes, safeAlpha, pinnedNodeId)
}

export function coolGraphSimulation(alpha: number): number {
  return Math.max(0, finiteOr(alpha, 0)) * 0.986
}

/** Run a bounded warm-up so the first painted frame is already clustered. */
export function warmGraphSimulation(
  nodes: SimulationNode[],
  edges: readonly GraphViewEdge[],
  iterations = 36,
): void {
  let alpha = 0.9
  const safeIterations = Math.max(0, Math.floor(finiteOr(iterations, 0)))
  for (let index = 0; index < safeIterations; index += 1) {
    stepGraphSimulation(nodes, edges, alpha)
    alpha = coolGraphSimulation(alpha)
  }
}

export function graphLabelBox(
  x: number,
  y: number,
  width: number,
  lineHeight = 16,
  padding = 3,
): GraphLabelBox {
  return {
    left: x - padding,
    right: x + width + padding,
    top: y - lineHeight + 1,
    bottom: y + padding,
  }
}

export function graphLabelBoxesOverlap(
  candidate: GraphLabelBox,
  existing: readonly GraphLabelBox[],
  gap = 2,
): boolean {
  return existing.some((box) => (
    candidate.left < box.right + gap
    && candidate.right + gap > box.left
    && candidate.top < box.bottom + gap
    && candidate.bottom + gap > box.top
  ))
}

export function graphDistanceToSegment(
  px: number,
  py: number,
  x1: number,
  y1: number,
  x2: number,
  y2: number,
): number {
  const dx = x2 - x1
  const dy = y2 - y1
  const lengthSquared = dx * dx + dy * dy
  if (lengthSquared === 0) return Math.hypot(px - x1, py - y1)
  const amount = clamp(
    ((px - x1) * dx + (py - y1) * dy) / lengthSquared,
    0,
    1,
  )
  return Math.hypot(
    px - (x1 + amount * dx),
    py - (y1 + amount * dy),
  )
}
