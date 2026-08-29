/**
 * 视口几何：世界坐标 ↔ 屏幕坐标的唯一换算来源。
 *
 * 绘制、命中检测、缩放按钮、滚轮缩放都必须走这里，否则「看到的」与「点到的」
 * 会像旧 GraphCanvas 那样各算各的。本文件零 DOM、零副作用，可完整单测。
 */

import type { GraphPoint } from '../model/graphTypes.ts'

export type Viewport = {
  /** 世界单位到屏幕像素的倍率。 */
  scale: number
  /** 画布中心之外的平移量，单位为屏幕像素。 */
  x: number
  y: number
}

export type ViewportSize = {
  width: number
  height: number
}

export type ViewportBounds = {
  minX: number
  minY: number
  maxX: number
  maxY: number
}

export type ViewportRect = {
  left: number
  top: number
  right: number
  bottom: number
}

export const minZoom = 0.65
export const maxZoom = 8
/**
 * 缩放按**乘法**步进：每一步固定放大 1.25 倍。
 * 线性步进（旧实现 +0.15）从 100% 到 800% 需要 47 次点击，而乘法步进只需 10 次，
 * 且在低倍率端的手感与高倍率端一致。
 */
export const zoomFactor = 1.25

export const identityViewport: Viewport = { scale: 1, x: 0, y: 0 }

export function clampZoom(scale: number): number {
  if (!Number.isFinite(scale)) return 1
  return Math.max(minZoom, Math.min(maxZoom, scale))
}

/** 保护除法：视口倍率永远不会退化成 0 或 NaN。 */
export function safeScale(scale: number): number {
  return Number.isFinite(scale) && scale > 0 ? scale : 0.01
}

export function toScreen(
  world: GraphPoint,
  viewport: Viewport,
  size: ViewportSize,
): GraphPoint {
  const scale = safeScale(viewport.scale)
  return {
    x: size.width / 2 + viewport.x + world.x * scale,
    y: size.height / 2 + viewport.y + world.y * scale,
  }
}

export function toWorld(
  screen: GraphPoint,
  viewport: Viewport,
  size: ViewportSize,
): GraphPoint {
  const scale = safeScale(viewport.scale)
  return {
    x: (screen.x - size.width / 2 - viewport.x) / scale,
    y: (screen.y - size.height / 2 - viewport.y) / scale,
  }
}

/**
 * 以 `pointer`（屏幕坐标）为锚点缩放：该点下的世界坐标在缩放前后保持不动。
 *
 * 旧实现锚定画布中心，于是「对着某个节点滚轮放大」会把它推出视野，
 * 用户只能放大后再手动平移找回来。
 */
export function zoomAt(
  viewport: Viewport,
  pointer: GraphPoint,
  factor: number,
  size: ViewportSize,
): Viewport {
  const nextScale = clampZoom(safeScale(viewport.scale) * (factor > 0 ? factor : 1))
  if (nextScale === viewport.scale) return viewport

  const anchor = toWorld(pointer, viewport, size)
  return {
    scale: nextScale,
    x: pointer.x - size.width / 2 - anchor.x * nextScale,
    y: pointer.y - size.height / 2 - anchor.y * nextScale,
  }
}

/** `direction > 0` 放大一档，`direction < 0` 缩小一档。 */
export function zoomByStep(
  viewport: Viewport,
  pointer: GraphPoint,
  direction: number,
  size: ViewportSize,
): Viewport {
  if (direction === 0) return viewport
  return zoomAt(
    viewport,
    pointer,
    direction > 0 ? zoomFactor : 1 / zoomFactor,
    size,
  )
}

/** 视口中心作为锚点，供没有指针位置的键盘 `+` / `-` 使用。 */
export function zoomAtCenter(
  viewport: Viewport,
  direction: number,
  size: ViewportSize,
): Viewport {
  return zoomByStep(
    viewport,
    { x: size.width / 2, y: size.height / 2 },
    direction,
    size,
  )
}

export function panBy(viewport: Viewport, dx: number, dy: number): Viewport {
  if (dx === 0 && dy === 0) return viewport
  return { scale: viewport.scale, x: viewport.x + dx, y: viewport.y + dy }
}

/**
 * 用 reduce 求包围盒。
 *
 * 不用 `Math.min(...xs)`：展开运算符把每个坐标变成一个函数参数，节点数上万时
 * 会直接抛 RangeError（旧实现把这个地雷绑在「适应画布」按钮上）。
 */
export function computeBounds(
  points: Iterable<GraphPoint>,
): ViewportBounds | null {
  let bounds: ViewportBounds | null = null
  for (const point of points) {
    if (!Number.isFinite(point.x) || !Number.isFinite(point.y)) continue
    if (bounds === null) {
      bounds = { minX: point.x, minY: point.y, maxX: point.x, maxY: point.y }
      continue
    }
    if (point.x < bounds.minX) bounds.minX = point.x
    if (point.x > bounds.maxX) bounds.maxX = point.x
    if (point.y < bounds.minY) bounds.minY = point.y
    if (point.y > bounds.maxY) bounds.maxY = point.y
  }
  return bounds
}

export type FitToBoundsOptions = {
  /** 世界单位的四周留白。 */
  padding?: number
  /** 内容极小时的最小可视跨度，避免把一个点放大到上限。 */
  minSpan?: number
}

/**
 * 把给定内容装进画布：返回让包围盒居中且完整可见的视口。
 * 内容为空时返回单位视口，而不是抛错或返回 NaN。
 */
export function fitToBounds(
  points: Iterable<GraphPoint>,
  size: ViewportSize,
  options: FitToBoundsOptions = {},
): Viewport {
  const bounds = computeBounds(points)
  if (bounds === null) return identityViewport

  const padding = options.padding ?? 60
  const minSpan = options.minSpan ?? 180
  const spanX = Math.max(minSpan, bounds.maxX - bounds.minX + padding * 2)
  const spanY = Math.max(minSpan, bounds.maxY - bounds.minY + padding * 2)
  const width = Math.max(1, size.width)
  const height = Math.max(1, size.height)
  const scale = clampZoom(Math.min(width / spanX, height / spanY))
  const centerX = (bounds.minX + bounds.maxX) / 2
  const centerY = (bounds.minY + bounds.maxY) / 2

  return { scale, x: -centerX * scale, y: -centerY * scale }
}

export function viewportRect(
  size: ViewportSize,
  margin = 0,
): ViewportRect {
  return {
    left: -margin,
    top: -margin,
    right: size.width + margin,
    bottom: size.height + margin,
  }
}

export function pointInRect(point: GraphPoint, rect: ViewportRect): boolean {
  return point.x >= rect.left
    && point.x <= rect.right
    && point.y >= rect.top
    && point.y <= rect.bottom
}

/**
 * 线段与矩形是否相交（Liang–Barsky 裁剪的布尔化版本）。
 * 边的视口裁剪靠它：旧实现对每条边无条件调用 moveTo/lineTo/stroke，
 * 放大到 800% 时仍在为画面外几千条边发绘制指令。
 */
export function segmentIntersectsRect(
  start: GraphPoint,
  end: GraphPoint,
  rect: ViewportRect,
): boolean {
  if (pointInRect(start, rect) || pointInRect(end, rect)) return true

  const dx = end.x - start.x
  const dy = end.y - start.y
  let enter = 0
  let exit = 1

  const edges: Array<[number, number]> = [
    [-dx, start.x - rect.left],
    [dx, rect.right - start.x],
    [-dy, start.y - rect.top],
    [dy, rect.bottom - start.y],
  ]

  for (const edge of edges) {
    const p = edge[0]
    const q = edge[1]
    if (p === 0) {
      if (q < 0) return false
      continue
    }
    const t = q / p
    if (p < 0) {
      if (t > exit) return false
      if (t > enter) enter = t
    } else {
      if (t < enter) return false
      if (t < exit) exit = t
    }
  }

  return enter <= exit
}

/** 点到线段的距离，用于边的命中检测。 */
export function distanceToSegment(
  point: GraphPoint,
  start: GraphPoint,
  end: GraphPoint,
): number {
  const dx = end.x - start.x
  const dy = end.y - start.y
  const lengthSquared = dx * dx + dy * dy
  if (lengthSquared === 0) return Math.hypot(point.x - start.x, point.y - start.y)
  const amount = Math.max(0, Math.min(1, (
    (point.x - start.x) * dx + (point.y - start.y) * dy
  ) / lengthSquared))
  return Math.hypot(
    point.x - (start.x + amount * dx),
    point.y - (start.y + amount * dy),
  )
}
