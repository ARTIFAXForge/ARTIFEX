import assert from 'node:assert/strict'
import { test } from 'node:test'

import { buildGraphModel } from './buildGraphModel.ts'
import {
  denseNebulaModel,
  evenlyConnectedNebulaModel,
  graphSnapshotFixture,
} from '../../../test/graphModelFixtures.ts'
import {
  getNebulaBounds,
  layoutGraph,
  measureGraphFootprint,
} from './layout.ts'

test('layoutGraph 结果可复现且全部落在画布内', () => {
  const model = buildGraphModel(graphSnapshotFixture())
  const first = layoutGraph(model, { width: 800, height: 600, iterations: 60 })
  const second = layoutGraph(model, { width: 800, height: 600, iterations: 60 })
  assert.equal(first.size, 4)
  for (const node of model.nodes) {
    const a = first.get(node.id)!
    const b = second.get(node.id)!
    assert.deepEqual(a, b)
    assert.ok(Number.isFinite(a.x) && Number.isFinite(a.y))
    assert.ok(a.x >= 24 && a.x <= 800 - 24)
    assert.ok(a.y >= 24 && a.y <= 600 - 24)
  }
})

test('layoutGraph 处理空图与单节点图', () => {
  const empty = buildGraphModel(graphSnapshotFixture({ nodes: [], edges: [] }))
  assert.equal(layoutGraph(empty, { width: 400, height: 300 }).size, 0)

  const single = buildGraphModel(graphSnapshotFixture({
    nodes: [{ element_id: 'n1', labels: ['Job'], properties: { name: '独立岗位' } }],
    edges: [],
  }))
  const positions = layoutGraph(single, { width: 400, height: 300 })
  assert.equal(positions.size, 1)
  assert.ok(Number.isFinite(positions.get('n1')!.x))
})

test('layoutGraph 在宽扁画布收敛为近圆星云并保持安全边界', () => {
  const model = denseNebulaModel(180)
  const positions = layoutGraph(model, { width: 1200, height: 600 })
  const bounds = getNebulaBounds({ width: 1200, height: 600 })
  const footprint = measureGraphFootprint(positions.values(), { width: 1200, height: 600 })
  let minimumDistance = Infinity
  for (const [index, left] of [...positions.values()].entries()) {
    for (const right of [...positions.values()].slice(index + 1)) {
      minimumDistance = Math.min(
        minimumDistance,
        Math.hypot(left.x - right.x, left.y - right.y),
      )
    }
  }

  assert.ok(bounds.radiusX / bounds.radiusY >= 1)
  assert.ok(bounds.radiusX / bounds.radiusY <= 1.32 + Number.EPSILON * 8)
  assert.ok(
    footprint.aspect >= 1 && footprint.aspect <= 1.4,
    `星云实际比例应保持近圆：${footprint.aspect}`,
  )
  assert.ok(footprint.heightUtilization >= 0.75, '宽画布应优先充实可用纵向空间')
  for (const point of positions.values()) {
    assert.ok(point.x >= 24 && point.x <= 1200 - 24)
    assert.ok(point.y >= 24 && point.y <= 600 - 24)
  }
  assert.ok(minimumDistance >= 9, '节点之间必须保留可辨识间距')
})

test('layoutGraph 在方形画布仍形成居中的近圆星团', () => {
  const model = denseNebulaModel(180)
  const positions = layoutGraph(model, { width: 800, height: 800 })
  const center = { x: 400, y: 400 }
  const usableRadius = getNebulaBounds({ width: 800, height: 800 }).radiusX
  const radii = [...positions.values()].map((point) => (
    Math.hypot(point.x - center.x, point.y - center.y)
  ))
  const xValues = [...positions.values()].map((point) => point.x)
  const yValues = [...positions.values()].map((point) => point.y)
  const xSpan = Math.max(...xValues) - Math.min(...xValues)
  const ySpan = Math.max(...yValues) - Math.min(...yValues)

  assert.ok(Math.max(...radii) <= usableRadius * 0.99 + Number.EPSILON * 8)
  assert.ok(radii.filter((radius) => radius < usableRadius * 0.5).length > 60)
  assert.ok(radii.filter((radius) => radius > usableRadius * 0.875).length < 30)
  assert.ok(Math.abs(xSpan - ySpan) < 80, '方形画布仍应保持近圆')
  for (const point of positions.values()) {
    assert.ok(point.x >= 24 && point.x <= 800 - 24)
    assert.ok(point.y >= 24 && point.y <= 800 - 24)
  }
})

test('layoutGraph 的 764/1485 近似均匀星云在实际画布比例下覆盖全景', () => {
  const model = evenlyConnectedNebulaModel(764, 1485)
  const positions = layoutGraph(model, { width: 833, height: 742 })
  const footprint = measureGraphFootprint(positions.values(), { width: 833, height: 742 })

  assert.equal(positions.size, 764, '所有快照节点都应进入总览布局')
  assert.equal(model.edges.length, 1485, '验收拓扑应包含真实规模的关系数量')
  assert.ok(footprint.widthUtilization >= 0.75, '高密度星云至少利用 75% 横向空间')
  assert.ok(footprint.aspect >= 1 && footprint.aspect <= 1.4, '高密度星云应保持近圆比例')
  for (const point of positions.values()) {
    assert.ok(Number.isFinite(point.x) && Number.isFinite(point.y))
    assert.ok(point.x >= 0 && point.x <= 833)
    assert.ok(point.y >= 0 && point.y <= 742)
  }
})

test('layoutGraph 将高连接度节点稳定地收进星云核心', () => {
  const leaves = Array.from({ length: 80 }, (_, index) => ({
    element_id: `leaf-${index}`,
    labels: ['Skill'],
    properties: { skill_id: `leaf-${index}`, name: `叶节点 ${index}` },
  }))
  const model = buildGraphModel(graphSnapshotFixture({
    nodes: [
      { element_id: 'hub', labels: ['Skill'], properties: { skill_id: 'hub', name: '枢纽技能' } },
      ...leaves,
    ],
    edges: leaves.map((leaf, index) => ({
      source_element_id: 'hub',
      target_element_id: leaf.element_id,
      relationship_id: `hub-edge-${index}`,
      rel_type: 'REQUIRES',
      properties: {},
    })),
  }))
  const positions = layoutGraph(model, { width: 800, height: 800 })
  const hub = positions.get('hub')!
  const centerDistance = Math.hypot(hub.x - 400, hub.y - 400)
  const leafDistances = leaves.map((leaf) => {
    const point = positions.get(leaf.element_id)!
    return Math.hypot(point.x - 400, point.y - 400)
  })

  assert.ok(centerDistance < 20, '最高连接度节点应在核心附近')
  assert.ok(
    leafDistances.filter((distance) => distance > 180).length > 30,
    '低连接度节点应向外围分散，形成肉眼可辨的密度梯度',
  )
})

test('layoutGraph 在极小尺寸仍返回有限且不越界的坐标', () => {
  const model = denseNebulaModel(12)

  for (const { width, height } of [
    { width: 32, height: 20 },
    { width: 1, height: 1 },
  ]) {
    const positions = layoutGraph(model, { width, height })
    assert.equal(positions.size, model.nodes.length)
    for (const point of positions.values()) {
      assert.ok(Number.isFinite(point.x) && Number.isFinite(point.y))
      assert.ok(point.x >= 0 && point.x <= width)
      assert.ok(point.y >= 0 && point.y <= height)
    }
  }
})
