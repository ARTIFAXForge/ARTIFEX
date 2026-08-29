import assert from 'node:assert/strict'
import { test } from 'node:test'

import {
  clampZoom,
  computeBounds,
  distanceToSegment,
  fitToBounds,
  maxZoom,
  minZoom,
  panBy,
  segmentIntersectsRect,
  toScreen,
  toWorld,
  viewportRect,
  zoomAt,
  zoomAtCenter,
  zoomByStep,
  zoomFactor,
  type Viewport,
} from './viewport.ts'

const size = { width: 1000, height: 600 }

test('世界坐标与屏幕坐标的换算互为逆运算', () => {
  const viewport: Viewport = { scale: 2.5, x: -80, y: 40 }
  const world = { x: 137.25, y: -64.5 }

  const screen = toScreen(world, viewport, size)
  const roundTrip = toWorld(screen, viewport, size)

  assert.ok(Math.abs(roundTrip.x - world.x) < 1e-9)
  assert.ok(Math.abs(roundTrip.y - world.y) < 1e-9)
  // 原点在画布中心加平移量处，而不是左上角。
  assert.deepEqual(toScreen({ x: 0, y: 0 }, viewport, size), { x: 420, y: 340 })
})

test('zoomAt 保持指针下的世界坐标不动', () => {
  const viewport: Viewport = { scale: 1, x: 0, y: 0 }
  const pointer = { x: 820, y: 130 }
  const anchorBefore = toWorld(pointer, viewport, size)

  const zoomed = zoomAt(viewport, pointer, 2, size)
  const anchorAfter = toWorld(pointer, zoomed, size)

  assert.equal(zoomed.scale, 2)
  assert.ok(Math.abs(anchorAfter.x - anchorBefore.x) < 1e-9)
  assert.ok(Math.abs(anchorAfter.y - anchorBefore.y) < 1e-9)
  // 锚点是指针而不是画布中心：平移量必须真的变了。
  assert.notEqual(zoomed.x, viewport.x)
})

test('缩放按乘法步进，十步以内即可从最小倍率到达上限', () => {
  let viewport: Viewport = { scale: minZoom, x: 0, y: 0 }
  const pointer = { x: size.width / 2, y: size.height / 2 }
  let steps = 0

  while (viewport.scale < maxZoom && steps < 100) {
    const next = zoomByStep(viewport, pointer, 1, size)
    if (next === viewport) break
    viewport = next
    steps += 1
  }

  assert.equal(viewport.scale, maxZoom)
  // 线性步进 0.15 需要 49 步；乘法步进必须显著更少。
  assert.ok(steps <= 12, `期望不超过 12 步，实际 ${steps} 步`)

  const oneStep = zoomByStep({ scale: 1, x: 0, y: 0 }, pointer, 1, size)
  assert.equal(oneStep.scale, zoomFactor)
  const backDown = zoomByStep(oneStep, pointer, -1, size)
  assert.ok(Math.abs(backDown.scale - 1) < 1e-12)
})

test('缩放被夹在允许区间内，且到达边界后返回同一个视口对象', () => {
  assert.equal(clampZoom(0.01), minZoom)
  assert.equal(clampZoom(9999), maxZoom)
  assert.equal(clampZoom(Number.NaN), 1)

  const atMax: Viewport = { scale: maxZoom, x: 5, y: 5 }
  assert.equal(zoomAtCenter(atMax, 1, size), atMax)
})

test('fitToBounds 用 reduce 求包围盒，六万五千个点也不会抛 RangeError', () => {
  const points = Array.from({ length: 65000 }, (_, index) => ({
    x: (index % 500) - 250,
    y: Math.floor(index / 500) - 65,
  }))

  const bounds = computeBounds(points)
  assert.deepEqual(bounds, { minX: -250, minY: -65, maxX: 249, maxY: 64 })

  const viewport = fitToBounds(points, size)
  assert.ok(Number.isFinite(viewport.scale))
  assert.ok(viewport.scale >= minZoom && viewport.scale <= maxZoom)

  // 内容中心必须落回画布中心。
  const center = toScreen(
    { x: (-250 + 249) / 2, y: (-65 + 64) / 2 },
    viewport,
    size,
  )
  assert.ok(Math.abs(center.x - size.width / 2) < 1e-9)
  assert.ok(Math.abs(center.y - size.height / 2) < 1e-9)
})

test('fitToBounds 对空输入与非法坐标降级为单位视口', () => {
  assert.deepEqual(fitToBounds([], size), { scale: 1, x: 0, y: 0 })
  assert.equal(computeBounds([{ x: Number.NaN, y: 0 }]), null)
})

test('panBy 累加平移量并对零位移返回原对象', () => {
  const viewport: Viewport = { scale: 1.5, x: 10, y: -4 }
  assert.equal(panBy(viewport, 0, 0), viewport)
  assert.deepEqual(panBy(viewport, 6, 9), { scale: 1.5, x: 16, y: 5 })
})

test('线段与视口矩形的相交判定覆盖穿越、包含与完全在外三种情形', () => {
  const rect = viewportRect(size, 0)

  // 完全在视口外的一条边。
  assert.equal(
    segmentIntersectsRect({ x: -400, y: -400 }, { x: -300, y: -350 }, rect),
    false,
  )
  // 两端都在外但横穿视口。
  assert.equal(
    segmentIntersectsRect({ x: -500, y: 300 }, { x: 1500, y: 300 }, rect),
    true,
  )
  // 一端在内。
  assert.equal(
    segmentIntersectsRect({ x: 500, y: 300 }, { x: 5000, y: 300 }, rect),
    true,
  )
  // 平行于坐标轴且贴着边界外侧。
  assert.equal(
    segmentIntersectsRect({ x: -10, y: -10 }, { x: 1200, y: -10 }, rect),
    false,
  )
})

test('点到线段的距离在端点外侧退化为到端点的距离', () => {
  const start = { x: 0, y: 0 }
  const end = { x: 10, y: 0 }
  assert.equal(distanceToSegment({ x: 5, y: 3 }, start, end), 3)
  assert.equal(distanceToSegment({ x: -4, y: 0 }, start, end), 4)
  assert.equal(distanceToSegment({ x: 0, y: 0 }, start, start), 0)
})
