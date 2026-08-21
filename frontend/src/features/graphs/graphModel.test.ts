import assert from 'node:assert/strict'
import { test } from 'node:test'
import {
  applyGraphFilters,
  buildGraphModel,
  buildProgressiveGraph,
  emptyGraphFilters,
  getGraphEdgePresentation,
  getGraphNodeRadius,
  getNebulaBounds,
  layoutEgoGraph,
  layoutGraph,
  layoutLayeredGraph,
  measureGraphFootprint,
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

function fieldWithJobsSnapshot(jobCount: number): GraphSnapshotExport {
  return snapshot({
    nodes: [
      {
        element_id: 'field-root',
        labels: ['Field'],
        properties: { code: 'ai', display_name: '人工智能' },
      },
      ...Array.from({ length: jobCount }, (_, index) => ({
        element_id: `job-${String(index).padStart(2, '0')}`,
        labels: ['Job'],
        properties: {
          job_id: `job-${String(index).padStart(2, '0')}`,
          name: `岗位 ${String(index).padStart(2, '0')}`,
        },
      })),
    ],
    edges: Array.from({ length: jobCount }, (_, index) => ({
      source_element_id: `job-${String(index).padStart(2, '0')}`,
      target_element_id: 'field-root',
      relationship_id: `field-edge-${index}`,
      rel_type: 'BELONGS_TO_FIELD',
      properties: {},
    })),
  })
}

function progressiveSnapshot(): GraphSnapshotExport {
  return snapshot({
    nodes: [
      {
        element_id: 'field-root',
        labels: ['Field'],
        properties: { code: 'ai', display_name: '人工智能' },
      },
      {
        element_id: 'job-1',
        labels: ['Job'],
        properties: { job_id: 'job-1', name: 'AI 工程师' },
      },
      {
        element_id: 'skill-1',
        labels: ['Skill'],
        properties: {
          skill_id: 'skill-1',
          name: 'Python',
        },
      },
      {
        element_id: 'evidence-1',
        labels: ['Evidence'],
        properties: { evidence_id: 'evidence-1', text_span: '熟练使用 Python' },
      },
      {
        element_id: 'evidence-2',
        labels: ['Evidence'],
        properties: { evidence_id: 'evidence-2', text_span: '不属于该技能' },
      },
      {
        element_id: 'source-1',
        labels: ['Source'],
        properties: { source_id: 'source-1', name: '岗位描述' },
      },
    ],
    edges: [
      {
        source_element_id: 'job-1',
        target_element_id: 'field-root',
        relationship_id: 'edge-field',
        rel_type: 'BELONGS_TO_FIELD',
        properties: {},
      },
      {
        source_element_id: 'job-1',
        target_element_id: 'skill-1',
        relationship_id: 'edge-skill',
        rel_type: 'REQUIRES',
        properties: { evidence_ids: ['evidence-1'] },
      },
      {
        source_element_id: 'job-1',
        target_element_id: 'evidence-1',
        relationship_id: 'edge-evidence-1',
        rel_type: 'SUPPORTED_BY',
        properties: { skill_id: 'skill-1' },
      },
      {
        source_element_id: 'job-1',
        target_element_id: 'evidence-2',
        relationship_id: 'edge-evidence-2',
        rel_type: 'SUPPORTED_BY',
        properties: { skill_id: 'other-skill' },
      },
      {
        source_element_id: 'evidence-1',
        target_element_id: 'source-1',
        relationship_id: 'edge-source',
        rel_type: 'FROM_SOURCE',
        properties: {},
      },
    ],
  })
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
  const emptyModel = buildGraphModel(snapshot({ nodes: [], edges: [] }))
  const empty = buildProgressiveGraph(emptyModel, new Set())
  assert.equal(empty.nodes.length, 0)
  assert.equal(empty.rootIds.length, 0)
  assert.equal(layoutLayeredGraph(empty, { width: 400, height: 300 }).size, 0)

  const singleModel = buildGraphModel(snapshot({
    nodes: [{ element_id: 'single', labels: ['Job'], properties: { name: '独立岗位' } }],
    edges: [],
  }))
  const single = buildProgressiveGraph(singleModel, new Set())
  const positions = layoutLayeredGraph(single, { width: 400, height: 300 })
  assert.deepEqual(single.rootIds, ['single'])
  assert.deepEqual(positions.get('single'), { x: 200, y: 150 })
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

function denseNebulaModel(nodeCount: number) {
  const nodes = Array.from({ length: nodeCount }, (_, index) => ({
    element_id: `nebula-${index}`,
    labels: ['Skill'],
    properties: {
      skill_id: `skill_${index}`,
      name: `技能 ${index}`,
    },
  }))
  return buildGraphModel(snapshot({ nodes, edges: [] }))
}

function evenlyConnectedNebulaModel(nodeCount: number, edgeCount: number) {
  const nodes = Array.from({ length: nodeCount }, (_, index) => ({
    element_id: `connected-nebula-${index}`,
    labels: ['Skill'],
    properties: {
      skill_id: `connected_skill_${index}`,
      name: `均匀技能 ${index}`,
    },
  }))
  const edges = Array.from({ length: edgeCount }, (_, index) => {
    const sourceIndex = index % nodeCount
    const hop = Math.floor(index / nodeCount) + 1
    return {
      source_element_id: `connected-nebula-${sourceIndex}`,
      target_element_id: `connected-nebula-${(sourceIndex + hop) % nodeCount}`,
      relationship_id: `connected-edge-${index}`,
      rel_type: 'SIMILAR_TO',
      properties: {},
    }
  })
  return buildGraphModel(snapshot({ nodes, edges }))
}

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
  const model = buildGraphModel(snapshot({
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

test('高密度节点与连线呈现计算保持可读且随缩放调整', () => {
  const medianSkillRadius = getGraphNodeRadius({
    kind: 'Skill',
    degree: 1,
    maxDegree: 12,
    nodeCount: 764,
  })
  const hubRadius = getGraphNodeRadius({
    kind: 'Skill',
    degree: 12,
    maxDegree: 12,
    nodeCount: 764,
  })
  const defaultEdge = getGraphEdgePresentation({
    nodeCount: 764,
    zoom: 1,
    isFocused: false,
    isMuted: false,
    isSpoke: false,
  })
  const focusedEdge = getGraphEdgePresentation({
    nodeCount: 764,
    zoom: 1,
    isFocused: true,
    isMuted: false,
    isSpoke: false,
  })
  const zoomedEdge = getGraphEdgePresentation({
    nodeCount: 764,
    zoom: 2,
    isFocused: false,
    isMuted: false,
    isSpoke: false,
  })

  assert.ok(medianSkillRadius >= 3, '高密度节点中位尺寸不能退化为像素噪声')
  assert.ok(hubRadius > medianSkillRadius * 1.5, '枢纽节点应明显大于普通节点')
  assert.ok(defaultEdge.strokeOpacity >= 0.12 && defaultEdge.strokeOpacity <= 0.25)
  assert.ok(focusedEdge.strokeOpacity >= 0.9, 'hover/选中关系应显著加深')
  assert.notEqual(zoomedEdge.strokeWidth, defaultEdge.strokeWidth, '边宽必须随缩放调整')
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
