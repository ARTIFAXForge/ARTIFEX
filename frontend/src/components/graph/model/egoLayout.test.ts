import assert from 'node:assert/strict'
import { test } from 'node:test'

import { buildGraphModel } from './buildGraphModel.ts'
import { layoutEgoGraph } from './egoLayout.ts'
import { graphSnapshotFixture } from '../../../test/graphModelFixtures.ts'

test('layoutEgoGraph 支点居中，邻居按跳数分环', () => {
  const model = buildGraphModel(graphSnapshotFixture())
  const pivot = model.nodes.find((node) => node.kind === 'Job')!
  const ego = layoutEgoGraph(model, {
    pivotId: pivot.id,
    width: 800,
    height: 800,
  })

  assert.deepEqual(ego.positions.get(pivot.id), { x: 400, y: 400 })
  assert.equal(ego.hops.get(pivot.id), 0)
  // 岗位直连 Python / RAG / 人工智能三个节点，都是一跳。
  for (const node of model.nodes) {
    if (node.id === pivot.id) continue
    assert.equal(ego.hops.get(node.id), 1, `${node.label} 应为一跳`)
  }
  assert.equal(ego.maxHop, 1)
  assert.equal(ego.unreachableCount, 0)
})

test('layoutEgoGraph 同一环内节点到中心的距离一致且互不重叠', () => {
  const model = buildGraphModel(graphSnapshotFixture())
  const pivot = model.nodes.find((node) => node.kind === 'Job')!
  const ego = layoutEgoGraph(model, { pivotId: pivot.id, width: 800, height: 800 })

  const radii = model.nodes
    .filter((node) => node.id !== pivot.id)
    .map((node) => {
      const point = ego.positions.get(node.id)!
      return Math.round(Math.hypot(point.x - 400, point.y - 400))
    })
  assert.equal(new Set(radii).size, 1, '同一跳数的节点必须落在同一个环上')

  const seen = new Set(
    model.nodes.map((node) => {
      const point = ego.positions.get(node.id)!
      return `${Math.round(point.x)},${Math.round(point.y)}`
    }),
  )
  assert.equal(seen.size, model.nodes.length, '不允许两个节点落在同一坐标')
})

test('layoutEgoGraph 结果可复现', () => {
  const model = buildGraphModel(graphSnapshotFixture())
  const pivot = model.nodes[0]
  const a = layoutEgoGraph(model, { pivotId: pivot.id, width: 600, height: 600 })
  const b = layoutEgoGraph(model, { pivotId: pivot.id, width: 600, height: 600 })
  for (const node of model.nodes) {
    assert.deepEqual(a.positions.get(node.id), b.positions.get(node.id))
  }
})

test('layoutEgoGraph 按 maxHops 截断，未纳入的节点如实计数', () => {
  const model = buildGraphModel(graphSnapshotFixture())
  const python = model.nodes.find((node) => node.label === 'Python')!
  // 从 Python 出发：岗位是一跳，RAG 与领域要经过岗位，是两跳。
  const oneHop = layoutEgoGraph(model, {
    pivotId: python.id,
    width: 800,
    height: 800,
    maxHops: 1,
  })
  assert.equal(oneHop.positions.size, 2)
  assert.equal(oneHop.unreachableCount, 2)

  const twoHops = layoutEgoGraph(model, {
    pivotId: python.id,
    width: 800,
    height: 800,
    maxHops: 2,
  })
  assert.equal(twoHops.positions.size, 4)
  assert.equal(twoHops.unreachableCount, 0)
  assert.equal(twoHops.hops.get(python.id), 0)
  assert.equal(twoHops.maxHop, 2)
})

test('layoutEgoGraph 支点不存在时不产出任何坐标', () => {
  const model = buildGraphModel(graphSnapshotFixture())
  const ego = layoutEgoGraph(model, { pivotId: '不存在', width: 400, height: 400 })
  assert.equal(ego.positions.size, 0)
  assert.equal(ego.unreachableCount, model.nodes.length)
})
