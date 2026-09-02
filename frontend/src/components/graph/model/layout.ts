/**
 * 总览星云布局与共享的画布几何原语。
 */

import type {
  GraphFootprint,
  GraphLayoutOptions,
  GraphModel,
  GraphPoint,
  NebulaBounds,
} from './graphTypes.ts'

const graphLayoutPadding = 24
const maxNebulaAspect = 1.32

export function clamp(value: number, lower: number, upper: number): number {
  return Math.max(lower, Math.min(upper, value))
}

export function getGraphLayoutPadding(width: number, height: number): number {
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

/** 把节点 id 稳定地映射到 [0, 1)，不依赖数组顺序，也不引入随机抖动。 */
export function stableUnit(value: string): number {
  let hash = 2166136261
  for (let index = 0; index < value.length; index += 1) {
    hash ^= value.charCodeAt(index)
    hash = Math.imul(hash, 16777619)
  }
  return (hash >>> 0) / 4294967296
}

type NebulaPoint = GraphPoint & { id: string }

function keepNebulaPointInside(
  point: NebulaPoint,
  centerX: number,
  centerY: number,
  radiusX: number,
  radiusY: number,
): void {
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

function nebulaCellKey(point: GraphPoint, cellSize: number): string {
  return `${Math.floor(point.x / cellSize)}:${Math.floor(point.y / cellSize)}`
}

function buildNebulaBuckets(
  points: readonly NebulaPoint[],
  cellSize: number,
): Map<string, number[]> {
  const buckets = new Map<string, number[]>()
  for (let index = 0; index < points.length; index += 1) {
    const key = nebulaCellKey(points[index]!, cellSize)
    const bucket = buckets.get(key) ?? []
    bucket.push(index)
    buckets.set(key, bucket)
  }
  return buckets
}

function nearbyNebulaIndices(
  point: NebulaPoint,
  buckets: ReadonlyMap<string, readonly number[]>,
  cellSize: number,
): number[] {
  const cellX = Math.floor(point.x / cellSize)
  const cellY = Math.floor(point.y / cellSize)
  const nearby: number[] = []
  for (let offsetX = -1; offsetX <= 1; offsetX += 1) {
    for (let offsetY = -1; offsetY <= 1; offsetY += 1) {
      nearby.push(...(buckets.get(`${cellX + offsetX}:${cellY + offsetY}`) ?? []))
    }
  }
  return nearby
}

function separateNebulaPair(
  left: NebulaPoint,
  right: NebulaPoint,
  minDistance: number,
  radiusX: number,
  radiusY: number,
): boolean {
  let dx = right.x - left.x
  let dy = right.y - left.y
  let distance = Math.hypot(dx, dy)
  if (distance >= minDistance) return false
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
  return true
}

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

  const keepInside = (point: NebulaPoint) => keepNebulaPointInside(
    point, centerX, centerY, radiusX, radiusY,
  )
  for (const point of points) keepInside(point)

  // 小图多轮消除碰撞；高密度星云的节点本身会缩小，减少迭代可把 764 节点
  // 的同步布局控制在单帧附近。次数只由节点数决定，因此结果仍然可复现。
  const maxIterations = points.length >= 500
    ? 4
    : points.length >= 260 ? 12 : 40
  for (let iteration = 0; iteration < maxIterations; iteration += 1) {
    let moved = false
    const buckets = buildNebulaBuckets(points, minDistance)
    for (let first = 0; first < points.length; first += 1) {
      const left = points[first]!
      for (const second of nearbyNebulaIndices(left, buckets, minDistance)) {
        if (second <= first) continue
        const right = points[second]!
        if (!separateNebulaPair(left, right, minDistance, radiusX, radiusY)) continue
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
    positions.set(model.nodes[0]!.id, { x: centerX, y: centerY })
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
