import assert from 'node:assert/strict'
import { test } from 'node:test'

import { createSpatialNavigator } from './spatialNavigation.ts'

/** 3×3 网格，间距 100，中心是 c11。 */
function grid(): { id: string; x: number; y: number }[] {
  const nodes: { id: string; x: number; y: number }[] = []
  for (let row = 0; row < 3; row += 1) {
    for (let col = 0; col < 3; col += 1) {
      nodes.push({ id: `c${row}${col}`, x: col * 100, y: row * 100 })
    }
  }
  return nodes
}

test('方向键走的是空间相邻，不是数组顺序', () => {
  const navigator = createSpatialNavigator(grid())
  assert.equal(navigator.next('c11', 'right'), 'c12')
  assert.equal(navigator.next('c11', 'left'), 'c10')
  assert.equal(navigator.next('c11', 'up'), 'c01')
  assert.equal(navigator.next('c11', 'down'), 'c21')
})

test('边界节点在没有节点的方向上原地不动', () => {
  const navigator = createSpatialNavigator(grid())
  assert.equal(navigator.next('c00', 'up'), null)
  assert.equal(navigator.next('c00', 'left'), null)
  assert.equal(navigator.next('c22', 'down'), null)
  assert.equal(navigator.next('未知节点', 'right'), null)
})

test('锥形之外的节点不会被误认为该方向的邻居', () => {
  // 正右方为空，右上 60° 处有一个节点：超出 45° 锥，不该被「向右」选中。
  const navigator = createSpatialNavigator([
    { id: 'origin', x: 0, y: 0 },
    { id: 'steep', x: 50, y: -120 },
  ])
  assert.equal(navigator.next('origin', 'right'), null)
  assert.equal(navigator.next('origin', 'up'), 'steep')
})

test('近的优先于远的，等距时按 id 定序保证可复现', () => {
  const navigator = createSpatialNavigator([
    { id: 'origin', x: 0, y: 0 },
    { id: 'far', x: 300, y: 0 },
    { id: 'near', x: 80, y: 10 },
  ])
  assert.equal(navigator.next('origin', 'right'), 'near')

  const tied = createSpatialNavigator([
    { id: 'origin', x: 0, y: 0 },
    { id: 'b-tie', x: 100, y: 0 },
    { id: 'a-tie', x: 100, y: 0 },
  ])
  assert.equal(tied.next('origin', 'right'), 'a-tie')
})

test('nearest 给出离指定坐标最近的节点，用作首次进入画布的焦点', () => {
  const navigator = createSpatialNavigator(grid())
  assert.equal(navigator.nearest({ x: 205, y: 195 }), 'c22')
  assert.deepEqual(navigator.positionOf('c22'), { x: 200, y: 200 })
  assert.equal(navigator.positionOf('缺失'), null)
})

test('坐标非有限的节点被剔除，不会污染包围盒与查询半径', () => {
  const navigator = createSpatialNavigator([
    { id: 'origin', x: 0, y: 0 },
    { id: 'broken', x: Number.NaN, y: 10 },
    { id: 'right', x: 40, y: 0 },
  ])
  assert.equal(navigator.size, 2)
  assert.equal(navigator.next('origin', 'right'), 'right')
  assert.equal(navigator.next('broken', 'right'), null)
})

test('大图上仍能跨越稀疏区域找到同方向的下一个节点', () => {
  const nodes = Array.from({ length: 2000 }, (_, index) => ({
    id: `n${index}`,
    x: (index % 50) * 12,
    y: Math.floor(index / 50) * 12,
  }))
  // 与主体相距极远的孤立节点：需要多轮放大半径才能命中。
  nodes.push({ id: 'outlier', x: 40000, y: 0 })
  const navigator = createSpatialNavigator(nodes)
  assert.equal(navigator.next('n49', 'right'), 'outlier')
})
