import assert from 'node:assert/strict'
import { test } from 'node:test'

import { buildGraphModel, summariseGraph } from './buildGraphModel.ts'
import { graphSnapshotFixture } from '../../../test/graphModelFixtures.ts'

test('buildGraphModel 按标签分类并取每类节点的展示名', () => {
  const model = buildGraphModel(graphSnapshotFixture())
  assert.equal(model.nodes.length, 4)
  assert.deepEqual(
    model.nodes.map((node) => [node.kind, node.label]),
    [
      ['Job', 'AI 应用工程师'],
      ['Skill', 'Python'],
      ['Skill', 'RAG'],
      ['Field', '人工智能'],
    ],
  )
  assert.equal(model.edges.length, 3)
  assert.equal(model.danglingEdgeCount, 0)
})

test('buildGraphModel 把技术栈与级别提到节点上供切换视图使用', () => {
  const model = buildGraphModel(graphSnapshotFixture())
  const job = model.nodes.find((node) => node.kind === 'Job')
  const python = model.nodes.find((node) => node.label === 'Python')
  assert.equal(job?.jobLevel, 'junior')
  assert.equal(job?.skillCategory, null)
  assert.equal(python?.skillCategory, 'software_development')
  assert.equal(python?.jobLevel, null)
})

test('节点缺少 element_id 时边无法关联，必须计入 danglingEdgeCount 而不是静默丢弃', () => {
  const broken = graphSnapshotFixture({
    nodes: graphSnapshotFixture().nodes.map(({ labels, properties }) => ({ labels, properties })),
  })
  const model = buildGraphModel(broken)
  assert.equal(model.nodes.length, 4)
  assert.equal(model.edges.length, 0)
  assert.equal(model.danglingEdgeCount, 3)
})

test('summariseGraph 按数量倒序统计节点类型与关系类型', () => {
  const model = buildGraphModel(graphSnapshotFixture())
  const summary = summariseGraph(model)
  assert.deepEqual(summary.kinds[0], { kind: 'Skill', count: 2 })
  assert.equal(summary.relTypes.length, 3)
  assert.equal(
    summary.relTypes.reduce((total, item) => total + item.count, 0),
    3,
  )
})
