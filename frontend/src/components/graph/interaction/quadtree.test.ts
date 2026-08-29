import assert from 'node:assert/strict'
import { test } from 'node:test'

import { createQuadtree, type QuadtreePoint } from './quadtree.ts'

function grid(cols: number, rows: number, step = 10): QuadtreePoint[] {
  const points: QuadtreePoint[] = []
  for (let row = 0; row < rows; row += 1) {
    for (let col = 0; col < cols; col += 1) {
      points.push({ id: `${col}:${row}`, x: col * step, y: row * step })
    }
  }
  return points
}

function naiveQuery(
  points: readonly QuadtreePoint[],
  center: { x: number; y: number },
  radius: number,
): string[] {
  return points
    .filter((point) => Math.hypot(point.x - center.x, point.y - center.y) <= radius)
    .map((point) => point.id)
    .sort()
}

test('圆形查询结果与线性扫描逐点一致', () => {
  const points = grid(40, 40)
  const tree = createQuadtree(points)

  for (const probe of [
    { center: { x: 0, y: 0 }, radius: 25 },
    { center: { x: 195, y: 195 }, radius: 31 },
    { center: { x: 390, y: 390 }, radius: 15 },
    { center: { x: -100, y: -100 }, radius: 5 },
    { center: { x: 200, y: 200 }, radius: 0 },
  ]) {
    const actual = tree.query(probe.center, probe.radius).map((p) => p.id).sort()
    assert.deepEqual(actual, naiveQuery(points, probe.center, probe.radius))
  }
})

test('细分后没有点被丢失', () => {
  const points = grid(30, 30)
  const tree = createQuadtree(points)
  assert.equal(tree.size, 900)

  const everything = tree.query({ x: 145, y: 145 }, 10_000)
  assert.equal(everything.length, 900)
  assert.equal(new Set(everything.map((point) => point.id)).size, 900)
})

test('全部点重合时不会因为零跨度而无限细分', () => {
  const points: QuadtreePoint[] = Array.from({ length: 200 }, (_, index) => ({
    id: `p${index}`,
    x: 42,
    y: -7,
  }))
  const tree = createQuadtree(points)

  assert.equal(tree.size, 200)
  assert.equal(tree.query({ x: 42, y: -7 }, 0.5).length, 200)
  assert.equal(tree.query({ x: 100, y: 0 }, 1).length, 0)
})

test('共线的点也能建树并正确查询', () => {
  const points: QuadtreePoint[] = Array.from({ length: 500 }, (_, index) => ({
    id: `p${index}`,
    x: index,
    y: 0,
  }))
  const tree = createQuadtree(points)

  assert.equal(tree.query({ x: 250, y: 0 }, 3).length, 7)
})

test('非法坐标被剔除而不是污染包围盒', () => {
  const tree = createQuadtree([
    { id: 'ok', x: 5, y: 5 },
    { id: 'nan', x: Number.NaN, y: 0 },
    { id: 'inf', x: 0, y: Number.POSITIVE_INFINITY },
  ])

  assert.equal(tree.size, 1)
  assert.deepEqual(tree.query({ x: 5, y: 5 }, 1).map((point) => point.id), ['ok'])
})

test('空树可以安全查询', () => {
  const tree = createQuadtree([])
  assert.equal(tree.size, 0)
  assert.deepEqual(tree.query({ x: 0, y: 0 }, 100), [])
})
