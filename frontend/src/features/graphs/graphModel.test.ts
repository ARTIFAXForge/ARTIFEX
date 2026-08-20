import assert from 'node:assert/strict'
import { test } from 'node:test'
import {
  applyGraphFilters,
  buildGraphModel,
  emptyGraphFilters,
  layoutEgoGraph,
  layoutGraph,
  summariseGraph,
} from './graphModel.ts'
import type { GraphSnapshotExport } from './types.ts'

function snapshot(
  overrides: Partial<GraphSnapshotExport> = {},
): GraphSnapshotExport {
  return {
    snapshot_id: 'snapshot_test',
    label: null,
    created_at: '2026-08-15T00:00:00Z',
    nodes: [
      {
        element_id: 'n1',
        labels: ['Job'],
        properties: { job_id: 'job_ai', name: 'AI 应用工程师', level: 'junior' },
      },
      {
        element_id: 'n2',
        labels: ['Skill'],
        properties: { skill_id: 'skill_python', name: 'Python', category: 'software_development' },
      },
      {
        element_id: 'n3',
        labels: ['Skill'],
        properties: { skill_id: 'skill_rag', name: 'RAG', category: 'data_ai' },
      },
      {
        element_id: 'n4',
        labels: ['Field'],
        properties: { code: 'artificial_intelligence', display_name: '人工智能' },
      },
    ],
    edges: [
      { source_element_id: 'n1', target_element_id: 'n2', relationship_id: 'r1', rel_type: 'REQUIRES', properties: { weight: 0.9 } },
      { source_element_id: 'n1', target_element_id: 'n3', relationship_id: 'r2', rel_type: 'PREFERS', properties: { weight: 0.6 } },
      { source_element_id: 'n1', target_element_id: 'n4', relationship_id: 'r3', rel_type: 'BELONGS_TO_FIELD', properties: {} },
    ],
    stats: {
      job_count: 1, skill_count: 2, field_count: 1,
      evidence_count: 0, source_count: 0, edge_count: 3,
    },
    ...overrides,
  }
}

test('buildGraphModel 按标签分类并取每类节点的展示名', () => {
  const model = buildGraphModel(snapshot())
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
  const model = buildGraphModel(snapshot())
  const job = model.nodes.find((node) => node.kind === 'Job')
  const python = model.nodes.find((node) => node.label === 'Python')
  assert.equal(job?.jobLevel, 'junior')
  assert.equal(job?.skillCategory, null)
  assert.equal(python?.skillCategory, 'software_development')
  assert.equal(python?.jobLevel, null)
})

test('节点缺少 element_id 时边无法关联，必须计入 danglingEdgeCount 而不是静默丢弃', () => {
  const broken = snapshot({
    nodes: snapshot().nodes.map(({ labels, properties }) => ({ labels, properties })),
  })
  const model = buildGraphModel(broken)
  assert.equal(model.nodes.length, 4)
  assert.equal(model.edges.length, 0)
  assert.equal(model.danglingEdgeCount, 3)
})

test('applyGraphFilters 按技术栈筛选只影响技能，不连带隐藏岗位与领域', () => {
  const model = buildGraphModel(snapshot())
  const filters = emptyGraphFilters(model)
  filters.skillCategories = new Set(['data_ai'])
  const filtered = applyGraphFilters(model, filters)
  assert.deepEqual(
    filtered.nodes.map((node) => node.label).sort(),
    ['AI 应用工程师', 'RAG', '人工智能'],
  )
  // Python 被筛掉后，指向它的 REQUIRES 边也必须一起消失。
  assert.deepEqual(filtered.edges.map((edge) => edge.relType).sort(), ['BELONGS_TO_FIELD', 'PREFERS'])
})

test('applyGraphFilters 按级别筛选只影响岗位', () => {
  const model = buildGraphModel(snapshot())
  const filters = emptyGraphFilters(model)
  filters.jobLevels = new Set(['senior'])
  const filtered = applyGraphFilters(model, filters)
  assert.equal(filtered.nodes.some((node) => node.kind === 'Job'), false)
  assert.equal(filtered.nodes.filter((node) => node.kind === 'Skill').length, 2)
  // 岗位没了，所有以岗位为端点的边都不该保留。
  assert.equal(filtered.edges.length, 0)
})

test('applyGraphFilters 取消勾选关系类型只隐藏边，不隐藏节点', () => {
  const model = buildGraphModel(snapshot())
  const filters = emptyGraphFilters(model)
  filters.relTypes = new Set(['REQUIRES'])
  const filtered = applyGraphFilters(model, filters)
  assert.equal(filtered.nodes.length, 4)
  assert.deepEqual(filtered.edges.map((edge) => edge.relType), ['REQUIRES'])
})

test('applyGraphFilters 搜索匹配展示名与属性值', () => {
  const model = buildGraphModel(snapshot())
  const filters = emptyGraphFilters(model)
  filters.search = 'rag'
  assert.deepEqual(
    applyGraphFilters(model, filters).nodes.map((node) => node.label),
    ['RAG'],
  )
  filters.search = 'artificial_intelligence'
  assert.deepEqual(
    applyGraphFilters(model, filters).nodes.map((node) => node.label),
    ['人工智能'],
  )
})

test('layoutGraph 结果可复现且全部落在画布内', () => {
  const model = buildGraphModel(snapshot())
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
  const empty = buildGraphModel(snapshot({ nodes: [], edges: [] }))
  assert.equal(layoutGraph(empty, { width: 400, height: 300 }).size, 0)

  const single = buildGraphModel(snapshot({
    nodes: [{ element_id: 'n1', labels: ['Job'], properties: { name: '独立岗位' } }],
    edges: [],
  }))
  const positions = layoutGraph(single, { width: 400, height: 300 })
  assert.equal(positions.size, 1)
  assert.ok(Number.isFinite(positions.get('n1')!.x))
})

test('layoutGraph 形成居中的圆形星团，不把节点排成外围椭圆', () => {
  const nodes = Array.from({ length: 180 }, (_, index) => ({
    element_id: `nebula-${index}`,
    labels: ['Skill'],
    properties: {
      skill_id: `skill_${index}`,
      name: `技能 ${index}`,
    },
  }))
  const model = buildGraphModel(snapshot({ nodes, edges: [] }))
  const positions = layoutGraph(model, { width: 1200, height: 600 })
  const center = { x: 600, y: 300 }
  const radii = [...positions.values()].map((point) => (
    Math.hypot(point.x - center.x, point.y - center.y)
  ))
  const xValues = [...positions.values()].map((point) => point.x)
  const yValues = [...positions.values()].map((point) => point.y)
  const xSpan = Math.max(...xValues) - Math.min(...xValues)
  const ySpan = Math.max(...yValues) - Math.min(...yValues)
  let minimumDistance = Infinity
  for (const [index, left] of [...positions.values()].entries()) {
    for (const right of [...positions.values()].slice(index + 1)) {
      minimumDistance = Math.min(
        minimumDistance,
        Math.hypot(left.x - right.x, left.y - right.y),
      )
    }
  }

  assert.ok(Math.max(...radii) <= 240, '节点必须落在短边定义的圆形安全区内')
  assert.ok(radii.filter((radius) => radius < 120).length > 60, '核心区域应保持高密度')
  assert.ok(radii.filter((radius) => radius > 210).length < 30, '外圈不能形成连续环')
  assert.ok(Math.abs(xSpan - ySpan) < 80, '总览应保持接近正圆，而不是横向椭圆')
  assert.ok(minimumDistance >= 11, '节点之间必须保留可辨识间距')
})

test('summariseGraph 按数量倒序统计节点类型与关系类型', () => {
  const model = buildGraphModel(snapshot())
  const summary = summariseGraph(model)
  assert.deepEqual(summary.kinds[0], { kind: 'Skill', count: 2 })
  assert.equal(summary.relTypes.length, 3)
  assert.equal(
    summary.relTypes.reduce((total, item) => total + item.count, 0),
    3,
  )
})

test('layoutEgoGraph 支点居中，邻居按跳数分环', () => {
  const model = buildGraphModel(snapshot())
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
  const model = buildGraphModel(snapshot())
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
  const model = buildGraphModel(snapshot())
  const pivot = model.nodes[0]
  const a = layoutEgoGraph(model, { pivotId: pivot.id, width: 600, height: 600 })
  const b = layoutEgoGraph(model, { pivotId: pivot.id, width: 600, height: 600 })
  for (const node of model.nodes) {
    assert.deepEqual(a.positions.get(node.id), b.positions.get(node.id))
  }
})

test('layoutEgoGraph 按 maxHops 截断，未纳入的节点如实计数', () => {
  const model = buildGraphModel(snapshot())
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
  const model = buildGraphModel(snapshot())
  const ego = layoutEgoGraph(model, { pivotId: '不存在', width: 400, height: 400 })
  assert.equal(ego.positions.size, 0)
  assert.equal(ego.unreachableCount, model.nodes.length)
})
