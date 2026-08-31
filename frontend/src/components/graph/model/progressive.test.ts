import assert from 'node:assert/strict'
import { test } from 'node:test'

import { buildGraphModel } from './buildGraphModel.ts'
import {
  fieldWithJobsSnapshot,
  graphSnapshotFixture,
  progressiveSnapshot,
} from '../../../test/graphModelFixtures.ts'
import { layoutLayeredGraph } from './layeredLayout.ts'
import { buildProgressiveGraph } from './progressive.ts'

test('buildProgressiveGraph 默认只显示一个领域根与最多十四个岗位', () => {
  const model = buildGraphModel(fieldWithJobsSnapshot(20))
  const progressive = buildProgressiveGraph(model, new Set())

  assert.equal(progressive.nodes.length, 15)
  assert.equal(progressive.nodes.filter((node) => node.kind === 'Field').length, 1)
  assert.equal(progressive.nodes.filter((node) => node.kind === 'Job').length, 14)
  assert.deepEqual(progressive.rootIds, ['field-root'])
  assert.equal(progressive.hiddenChildCountByNodeId.get('field-root'), 6)
  assert.equal(progressive.hiddenNodeCount, 6)
  assert.equal(progressive.initialNodeLimitReached, true)

  const tighter = buildProgressiveGraph(model, new Set(), { maxInitialNodes: 5 })
  assert.equal(tighter.nodes.length, 5)
  assert.equal(tighter.nodes.filter((node) => node.kind === 'Job').length, 4)
})

test('buildProgressiveGraph 按岗位、技能、证据逐层展开并由祖先折叠派生', () => {
  const model = buildGraphModel(progressiveSnapshot())
  const initial = buildProgressiveGraph(model, new Set())
  assert.deepEqual(initial.nodes.map((node) => node.id), ['field-root', 'job-1'])

  const jobExpanded = buildProgressiveGraph(model, new Set(['job-1']))
  assert.deepEqual(
    jobExpanded.nodes.map((node) => node.id),
    ['field-root', 'job-1', 'skill-1'],
  )

  const skillExpanded = buildProgressiveGraph(
    model,
    new Set(['job-1', 'skill-1']),
  )
  assert.deepEqual(
    skillExpanded.nodes.map((node) => node.id),
    ['field-root', 'job-1', 'skill-1', 'evidence-1'],
  )

  const evidenceExpanded = buildProgressiveGraph(
    model,
    new Set(['job-1', 'skill-1', 'evidence-1']),
  )
  assert.deepEqual(
    evidenceExpanded.nodes.map((node) => node.id),
    ['field-root', 'job-1', 'skill-1', 'evidence-1', 'source-1'],
  )

  // 即使后代 id 仍留在状态中，折叠岗位后也不能越过不可见祖先单独出现。
  const jobCollapsed = buildProgressiveGraph(
    model,
    new Set(['skill-1', 'evidence-1']),
  )
  assert.deepEqual(jobCollapsed.nodes.map((node) => node.id), ['field-root', 'job-1'])
})

test('buildProgressiveGraph 只按岗位技能关系的显式 evidence_ids 匹配证据且不伪造边', () => {
  const model = buildGraphModel(progressiveSnapshot())
  const progressive = buildProgressiveGraph(
    model,
    new Set(['job-1', 'skill-1']),
  )

  assert.equal(progressive.nodes.some((node) => node.id === 'evidence-1'), true)
  assert.equal(progressive.nodes.some((node) => node.id === 'evidence-2'), false)
  assert.deepEqual(progressive.parentIdsByNodeId.get('evidence-1'), ['skill-1'])
  assert.deepEqual(
    progressive.edges.map((edge) => edge.id).sort(),
    ['edge-evidence-1', 'edge-field', 'edge-skill'],
  )
  assert.equal(
    progressive.edges.some((edge) => (
      edge.source === 'skill-1' && edge.target === 'evidence-1'
    )),
    false,
    '展示层级不能伪造成一条不存在的 Skill -> Evidence 图谱边',
  )
})

test('layoutLayeredGraph 在宽画布上同时利用横轴与纵轴并保持边界安全', () => {
  const model = buildGraphModel(fieldWithJobsSnapshot(4))
  const progressive = buildProgressiveGraph(model, new Set())
  const positions = layoutLayeredGraph(progressive, { width: 1200, height: 500 })
  const points = [...positions.values()]
  const xs = points.map((point) => point.x)
  const ys = points.map((point) => point.y)

  assert.ok((Math.max(...xs) - Math.min(...xs)) / 1200 >= 0.6)
  assert.ok((Math.max(...ys) - Math.min(...ys)) / 500 >= 0.5)
  for (const point of points) {
    assert.ok(point.x >= 0 && point.x <= 1200)
    assert.ok(point.y >= 0 && point.y <= 500)
  }
})

test('layoutLayeredGraph 两个单节点层也交错占用至少一半画布高度', () => {
  const model = buildGraphModel(progressiveSnapshot())
  const progressive = buildProgressiveGraph(model, new Set())
  const positions = layoutLayeredGraph(progressive, { width: 1000, height: 600 })
  const points = [...positions.values()]
  const ys = points.map((point) => point.y)

  assert.equal(points.length, 2)
  assert.ok((Math.max(...ys) - Math.min(...ys)) / 600 >= 0.5)
})

test('layoutLayeredGraph 对输入换序保持稳定可复现', () => {
  const model = buildGraphModel(progressiveSnapshot())
  const expanded = new Set(['job-1', 'skill-1', 'evidence-1'])
  const firstGraph = buildProgressiveGraph(model, expanded)
  const reorderedGraph = buildProgressiveGraph({
    ...model,
    nodes: [...model.nodes].reverse(),
    edges: [...model.edges].reverse(),
  }, expanded)
  const first = layoutLayeredGraph(firstGraph, { width: 1200, height: 600 })
  const second = layoutLayeredGraph(reorderedGraph, { width: 1200, height: 600 })

  for (const node of firstGraph.nodes) {
    assert.deepEqual(first.get(node.id), second.get(node.id))
  }
})

test('渐进子图与分层布局处理空图和单节点图', () => {
  const emptyModel = buildGraphModel(graphSnapshotFixture({ nodes: [], edges: [] }))
  const empty = buildProgressiveGraph(emptyModel, new Set())
  assert.equal(empty.nodes.length, 0)
  assert.equal(empty.rootIds.length, 0)
  assert.equal(layoutLayeredGraph(empty, { width: 400, height: 300 }).size, 0)

  const singleModel = buildGraphModel(graphSnapshotFixture({
    nodes: [{ element_id: 'single', labels: ['Job'], properties: { name: '独立岗位' } }],
    edges: [],
  }))
  const single = buildProgressiveGraph(singleModel, new Set())
  const positions = layoutLayeredGraph(single, { width: 400, height: 300 })
  assert.deepEqual(single.rootIds, ['single'])
  assert.deepEqual(positions.get('single'), { x: 200, y: 150 })
})
