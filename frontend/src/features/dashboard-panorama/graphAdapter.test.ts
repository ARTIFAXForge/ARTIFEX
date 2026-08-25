import assert from 'node:assert/strict'
import { test } from 'node:test'
import {
  DASHBOARD_GRAPH_SNAPSHOT_ID,
  adaptDashboardGraph,
} from './graphAdapter.ts'
import type { DashboardGraphData } from './types.ts'

function buildGraph(
  overrides: Partial<DashboardGraphData> = {},
): DashboardGraphData {
  return {
    as_of: '2026-08-25T05:00:00Z',
    field: null,
    level: null,
    category: null,
    job_limit: 80,
    edge_limit: 400,
    truncated: false,
    nodes: [
      {
        node_id: 'field:artificial_intelligence',
        node_type: 'field',
        label: '人工智能',
        field: 'artificial_intelligence',
        level: null,
        category: null,
        properties: { code: 'artificial_intelligence' },
      },
      {
        node_id: 'job:job_1',
        node_type: 'job',
        label: '算法工程师',
        field: 'artificial_intelligence',
        level: 'senior',
        category: null,
        properties: { job_id: 'job_1', status: 'published' },
      },
      {
        node_id: 'skill:skill_1',
        node_type: 'skill',
        label: '强化学习',
        field: null,
        level: null,
        category: 'data_ai',
        properties: { skill_id: 'skill_1' },
      },
    ],
    edges: [
      {
        edge_id: 'belongs:job_1',
        source_node_id: 'job:job_1',
        target_node_id: 'field:artificial_intelligence',
        edge_type: 'belongs_to_field',
        weight: null,
        confidence: null,
        properties: { job_version_id: 'jobv_1' },
      },
      {
        edge_id: 'jobvs_1',
        source_node_id: 'job:job_1',
        target_node_id: 'skill:skill_1',
        edge_type: 'requires',
        weight: 0.8,
        confidence: 0.9,
        properties: { job_version_id: 'jobv_1' },
      },
      {
        edge_id: 'jobvs_2',
        source_node_id: 'job:job_1',
        target_node_id: 'skill:skill_1',
        edge_type: 'prefers',
        weight: 0.4,
        confidence: null,
        properties: {},
      },
    ],
    stats: {
      returned_job_count: 1,
      returned_field_count: 1,
      returned_skill_count: 1,
      returned_edge_count: 3,
      total_job_count: 255,
      total_skill_count: 1938,
      total_edge_count: 3635,
    },
    ...overrides,
  }
}

test('节点按类型映射到快照标签并保留 node_id 作为 element_id', () => {
  const snapshot = adaptDashboardGraph(buildGraph())

  assert.deepEqual(
    snapshot.nodes.map((node) => node.element_id),
    ['field:artificial_intelligence', 'job:job_1', 'skill:skill_1'],
  )
  assert.deepEqual(
    snapshot.nodes.map((node) => node.labels),
    [['Field'], ['Job'], ['Skill']],
  )
})

test('三类节点补齐图模型需要的命名属性且透传服务端属性', () => {
  const snapshot = adaptDashboardGraph(buildGraph())
  const [field, job, skill] = snapshot.nodes

  assert.equal(field.properties.display_name, '人工智能')
  assert.equal(field.properties.code, 'artificial_intelligence')

  assert.equal(job.properties.name, '算法工程师')
  assert.equal(job.properties.field, 'artificial_intelligence')
  assert.equal(job.properties.level, 'senior')
  // 服务端原有属性不能在补字段时被丢掉。
  assert.equal(job.properties.status, 'published')

  assert.equal(skill.properties.name, '强化学习')
  assert.equal(skill.properties.category, 'data_ai')
  assert.equal(skill.properties.skill_id, 'skill_1')
})

test('边映射到大写关系类型并保留两端 element_id', () => {
  const snapshot = adaptDashboardGraph(buildGraph())

  assert.deepEqual(
    snapshot.edges.map((edge) => edge.rel_type),
    ['BELONGS_TO_FIELD', 'REQUIRES', 'PREFERS'],
  )
  assert.deepEqual(
    snapshot.edges.map((edge) => edge.relationship_id),
    ['belongs:job_1', 'jobvs_1', 'jobvs_2'],
  )
  assert.equal(snapshot.edges[1].source_element_id, 'job:job_1')
  assert.equal(snapshot.edges[1].target_element_id, 'skill:skill_1')
})

test('权重与置信度只在服务端返回时透传，null 不补默认值', () => {
  const snapshot = adaptDashboardGraph(buildGraph())
  const [belongs, requires, prefers] = snapshot.edges

  assert.equal('weight' in belongs.properties, false)
  assert.equal('confidence' in belongs.properties, false)
  assert.equal(requires.properties.weight, 0.8)
  assert.equal(requires.properties.confidence, 0.9)
  assert.equal(prefers.properties.weight, 0.4)
  assert.equal('confidence' in prefers.properties, false)
})

test('快照统计只记本次 returned 规模，不混入全量 total', () => {
  const snapshot = adaptDashboardGraph(buildGraph())

  assert.deepEqual(snapshot.stats, {
    job_count: 1,
    skill_count: 1,
    field_count: 1,
    evidence_count: 0,
    source_count: 0,
    edge_count: 3,
  })
})

test('快照时间取服务端 as_of，标识不冒充后端快照编号', () => {
  const snapshot = adaptDashboardGraph(
    buildGraph({ as_of: '2026-08-20T01:02:03Z' }),
  )

  assert.equal(snapshot.created_at, '2026-08-20T01:02:03Z')
  assert.equal(snapshot.snapshot_id, DASHBOARD_GRAPH_SNAPSHOT_ID)
  assert.equal(snapshot.label, null)
})

test('空图谱转成空快照，不虚构节点或关系', () => {
  const snapshot = adaptDashboardGraph(
    buildGraph({
      nodes: [],
      edges: [],
      stats: {
        returned_job_count: 0,
        returned_field_count: 0,
        returned_skill_count: 0,
        returned_edge_count: 0,
        total_job_count: 255,
        total_skill_count: 1938,
        total_edge_count: 3635,
      },
    }),
  )

  assert.deepEqual(snapshot.nodes, [])
  assert.deepEqual(snapshot.edges, [])
  assert.equal(snapshot.stats.edge_count, 0)
})

test('不引入 Evidence 与 Source 节点', () => {
  const snapshot = adaptDashboardGraph(buildGraph())
  const labels = snapshot.nodes.flatMap((node) => node.labels)

  assert.equal(labels.includes('Evidence'), false)
  assert.equal(labels.includes('Source'), false)
  assert.equal(snapshot.stats.evidence_count, 0)
  assert.equal(snapshot.stats.source_count, 0)
})
