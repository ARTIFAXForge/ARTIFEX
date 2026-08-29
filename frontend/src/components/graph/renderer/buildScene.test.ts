import assert from 'node:assert/strict'
import { test } from 'node:test'

import {
  buildScene,
  emptySceneEmphasis,
  emptySceneFilters,
  type BuildSceneInput,
  type SceneEdgeInput,
  type ScenePositionedNode,
} from './buildScene.ts'
import { defaultGraphPalette } from './palette.ts'
import { resolveLodPlan } from './lod.ts'
import { getNodeScreenRadius } from './nodeRadius.ts'
import { flattenScene } from './types.ts'
import type { EdgeDrawCommand, NodeDrawCommand } from './types.ts'
import type { GraphNodeKind } from '../model/graphTypes.ts'

const size = { width: 1000, height: 600, devicePixelRatio: 2 }

function node(
  id: string,
  overrides: Partial<ScenePositionedNode> = {},
): ScenePositionedNode {
  return {
    id,
    kind: 'Skill' as GraphNodeKind,
    x: 0,
    y: 0,
    label: `节点 ${id}`,
    degree: 1,
    axisTokenIndex: 0,
    ...overrides,
  }
}

function sceneInput(
  nodes: ScenePositionedNode[],
  edges: SceneEdgeInput[] = [],
  overrides: Partial<BuildSceneInput> = {},
): BuildSceneInput {
  return {
    nodes,
    edges,
    viewport: { scale: 1, x: 0, y: 0 },
    size,
    selection: { nodeId: null, edgeId: null },
    hoverNodeId: null,
    keyboardFocusId: null,
    emphasis: emptySceneEmphasis(),
    filters: emptySceneFilters(),
    palette: defaultGraphPalette(),
    ...overrides,
  }
}

function nodeCommand(
  scene: ReturnType<typeof buildScene>,
  id: string,
): NodeDrawCommand {
  const command = scene.nodes.find((item) => item.id === id)
  if (command === undefined) throw new Error(`场景里没有节点 ${id}`)
  return command
}

function edgeCommand(
  scene: ReturnType<typeof buildScene>,
  id: string,
): EdgeDrawCommand {
  const command = scene.edges.find((item) => item.id === id)
  if (command === undefined) throw new Error(`场景里没有边 ${id}`)
  return command
}

test('节点半径编码度中心度，而不是只编码类型', () => {
  const scene = buildScene(sceneInput([
    node('leaf', { x: -200, y: 0, degree: 1 }),
    node('middle', { x: 0, y: 0, degree: 8 }),
    node('hub', { x: 200, y: 0, degree: 24 }),
  ]))

  const leaf = nodeCommand(scene, 'leaf').radius
  const middle = nodeCommand(scene, 'middle').radius
  const hub = nodeCommand(scene, 'hub').radius

  assert.ok(leaf < middle && middle < hub, `${leaf} / ${middle} / ${hub}`)
  // 旧 Canvas 分支的半径与度数无关（kind 固定半径 × sqrt(scale)），
  // 因此三个同类型节点会画成同样大。这条断言就是那套实现的反证。
  assert.notEqual(leaf, hub)
  assert.ok(hub / leaf > 1.4)
})

test('同一枢纽换个类型仍然比叶子大：颜色编码类型，尺寸编码重要度', () => {
  const scene = buildScene(sceneInput([
    node('leafJob', { x: -200, y: 0, kind: 'Job', degree: 1 }),
    node('hubEvidence', { x: 200, y: 0, kind: 'Evidence', degree: 30 }),
  ]))

  assert.ok(
    nodeCommand(scene, 'hubEvidence').radius
      > nodeCommand(scene, 'leafJob').radius,
  )
  // 颜色仍然按类型区分，两个通道各司其职。
  assert.notEqual(
    nodeCommand(scene, 'hubEvidence').fill,
    nodeCommand(scene, 'leafJob').fill,
  )
})

test('着色轴序号覆盖类型色，序号为 0 时退回类型色', () => {
  const palette = defaultGraphPalette()
  const scene = buildScene(sceneInput([
    node('axis', { x: -100, y: 0, axisTokenIndex: 3 }),
    node('plain', { x: 100, y: 0, axisTokenIndex: 0 }),
  ]))

  assert.equal(nodeCommand(scene, 'axis').fill, palette.axis[2])
  assert.equal(nodeCommand(scene, 'plain').fill, palette.nodeByKind.Skill)
})

test('画面外的边被视口裁剪掉，且计入统计', () => {
  const nodes = [
    node('a', { x: -100, y: 0 }),
    node('b', { x: 100, y: 0 }),
    node('far1', { x: 50_000, y: 50_000 }),
    node('far2', { x: 60_000, y: 50_000 }),
  ]
  const edges: SceneEdgeInput[] = [
    { id: 'visible', source: 'a', target: 'b', relType: 'REQUIRES' },
    { id: 'offscreen', source: 'far1', target: 'far2', relType: 'REQUIRES' },
  ]

  const scene = buildScene(sceneInput(nodes, edges))

  assert.deepEqual(scene.edges.map((edge) => edge.id), ['visible'])
  assert.equal(scene.stats.culledEdgeCount, 1)
  assert.equal(scene.stats.culledNodeCount, 2)
})

test('横穿视口但两端都在画面外的边必须保留', () => {
  const nodes = [
    node('left', { x: -40_000, y: 0 }),
    node('right', { x: 40_000, y: 0 }),
  ]
  const scene = buildScene(sceneInput(nodes, [
    { id: 'crossing', source: 'left', target: 'right', relType: 'REQUIRES' },
  ]))

  assert.equal(scene.edges.length, 1)
  assert.equal(scene.stats.culledEdgeCount, 0)
  // 两个端点自身仍被剔除，但边不能跟着消失，否则画面中央会缺一条线。
  assert.equal(scene.stats.culledNodeCount, 2)
  assert.equal(scene.nodes.length, 0)
})

function cluster(count: number): ScenePositionedNode[] {
  return Array.from({ length: count }, (_, index) => node(`n${index}`, {
    x: ((index % 40) - 20) * 12,
    y: (Math.floor(index / 40) - 5) * 12,
    degree: (index % 7) + 1,
  }))
}

test('低倍率下 M/L 档把节点合并成聚合点并隐藏非强调边', () => {
  const nodes = cluster(400)
  const edges: SceneEdgeInput[] = nodes.slice(1).map((item, index) => ({
    id: `e${index}`,
    source: 'n0',
    target: item.id,
    relType: 'REQUIRES',
  }))

  const scene = buildScene(sceneInput(nodes, edges, {
    viewport: { scale: 0.3, x: 0, y: 0 },
  }))

  assert.equal(scene.stats.tier, 'M')
  assert.equal(scene.stats.aggregated, true)
  assert.ok(scene.nodes.length < nodes.length, '聚合后节点数必须减少')
  assert.ok(
    scene.nodes.some((command) => command.aggregateCount > 1),
    '至少要有一个真正的聚合点',
  )
  assert.equal(scene.edges.length, 0, '没有选中项时非强调边全部隐藏')
  assert.equal(scene.labels.length, 0)
})

test('标签策略随倍率切换：全隐藏 → 只画强调 → 按预算', () => {
  const nodes = cluster(400)
  const hidden = buildScene(sceneInput(nodes, [], {
    viewport: { scale: 0.7, x: 0, y: 0 },
  }))
  assert.equal(hidden.stats.labelPolicy, 'none')
  assert.equal(hidden.labels.length, 0)

  const emphasisOnly = buildScene(sceneInput(nodes, [], {
    viewport: { scale: 1, x: 0, y: 0 },
    hoverNodeId: 'n5',
  }))
  assert.equal(emphasisOnly.stats.labelPolicy, 'emphasis')
  assert.deepEqual(emphasisOnly.labels.map((label) => label.id), ['n5'])

  const budgeted = buildScene(sceneInput(nodes, [], {
    viewport: { scale: 2, x: 0, y: 0 },
  }))
  assert.equal(budgeted.stats.labelPolicy, 'budget')
  assert.ok(budgeted.labels.length > 0)
  assert.ok(
    budgeted.labels.length <= resolveLodPlan({ nodeCount: 400, scale: 2 }).labelBudget,
    `标签数 ${budgeted.labels.length} 超出预算`,
  )
})

test('标签避让不会让两个标签重叠，被挤掉的计入统计', () => {
  const stacked = Array.from({ length: 12 }, (_, index) => node(`s${index}`, {
    x: 0,
    y: index * 2,
    label: `很长的技能名称${index}`,
  }))
  const scene = buildScene(sceneInput(stacked, [], {
    viewport: { scale: 1.5, x: 0, y: 0 },
  }))

  assert.ok(scene.labels.length < stacked.length)
  assert.ok(scene.stats.droppedLabelCount > 0)
  assert.equal(
    scene.labels.length + scene.stats.droppedLabelCount,
    stacked.length,
  )
})

test('选中节点会点亮相邻节点与相连边，其余压暗', () => {
  const nodes = [
    node('center', { x: 0, y: 0, degree: 2 }),
    node('near', { x: 120, y: 0 }),
    node('far', { x: -300, y: 100 }),
  ]
  const edges: SceneEdgeInput[] = [
    { id: 'linked', source: 'center', target: 'near', relType: 'REQUIRES' },
    { id: 'other', source: 'far', target: 'far', relType: 'REQUIRES' },
  ]
  const palette = defaultGraphPalette()
  const scene = buildScene(sceneInput(nodes, edges, {
    selection: { nodeId: 'center', edgeId: null },
  }))

  assert.equal(nodeCommand(scene, 'center').fill, palette.selected)
  assert.equal(nodeCommand(scene, 'near').opacity, 1)
  assert.equal(nodeCommand(scene, 'far').opacity, 0.22)
  assert.equal(nodeCommand(scene, 'far').fill, palette.muted)

  const linked = edgeCommand(scene, 'linked')
  const other = edgeCommand(scene, 'other')
  assert.equal(linked.color, palette.edgeFocus)
  assert.ok(linked.strokeOpacity > other.strokeOpacity)
})

test('可展开节点画外圈环，键盘焦点单独画焦点环', () => {
  const scene = buildScene(sceneInput([node('a', { x: 0, y: 0 })], [], {
    keyboardFocusId: 'a',
    emphasis: {
      pivotId: null,
      expandableNodeIds: new Set(['a']),
      expandedNodeIds: new Set<string>(),
      hubNodeIds: new Set<string>(),
    },
  }))

  assert.equal(scene.rings.length, 1)
  assert.equal(scene.rings[0]?.dashed, true)
  assert.equal(scene.focus.length, 1)
  assert.ok((scene.focus[0]?.radius ?? 0) > (scene.rings[0]?.radius ?? 0))
})

test('buildScene 是纯函数：同样的输入产出同样的场景', () => {
  const nodes = cluster(60)
  const edges: SceneEdgeInput[] = [
    { id: 'e', source: 'n0', target: 'n1', relType: 'REQUIRES' },
  ]
  const first = buildScene(sceneInput(nodes, edges))
  const second = buildScene(sceneInput(nodes, edges))

  assert.deepEqual(first, second)
  // 输入没有被就地修改。
  assert.equal(nodes[0]?.degree, 1)
})

test('场景摊平后的绘制顺序是 边 → 环 → 节点 → 焦点 → 标签', () => {
  const scene = buildScene(sceneInput([
    node('a', { x: -60, y: 0 }),
    node('b', { x: 60, y: 0 }),
  ], [{ id: 'e', source: 'a', target: 'b', relType: 'REQUIRES' }], {
    keyboardFocusId: 'a',
    emphasis: {
      pivotId: null,
      expandableNodeIds: new Set(['a']),
      expandedNodeIds: new Set(['a']),
      hubNodeIds: new Set<string>(),
    },
  }))

  const kinds = flattenScene(scene).map((command) => command.kind)
  assert.equal(kinds[0], 'edge')
  assert.ok(kinds.indexOf('ring') < kinds.indexOf('node'))
  assert.ok(kinds.indexOf('node') < kinds.indexOf('focus'))
  assert.ok(kinds.indexOf('focus') < kinds.indexOf('label'))
})

test('场景尺寸与背景直接来自输入与调色板', () => {
  const palette = defaultGraphPalette()
  const scene = buildScene(sceneInput([node('a')]))

  assert.equal(scene.width, size.width)
  assert.equal(scene.height, size.height)
  assert.equal(scene.devicePixelRatio, 2)
  assert.equal(scene.background, palette.surfaceCanvas)
})

test('绘制半径与 nodeRadius 内核完全一致，没有第二套公式', () => {
  const scene = buildScene(sceneInput([
    node('a', { x: 0, y: 0, degree: 5 }),
    node('b', { x: 100, y: 0, degree: 9 }),
  ], [], { viewport: { scale: 2.5, x: 0, y: 0 } }))

  assert.equal(
    nodeCommand(scene, 'a').radius,
    getNodeScreenRadius({
      kind: 'Skill',
      degree: 5,
      maxDegree: 9,
      nodeCount: 2,
      scale: 2.5,
    }),
  )
})

test('选中节点时只有直连边被高亮，邻居之间的边不参与', () => {
  // 回归：曾经的判定是「任一端点属于 选中节点∪邻居」，于是邻居彼此之间的边
  // 也被点亮。中心节点邻居一多，整个 1 跳子图的边一起变粗变蓝，
  // 真正想看的那几条关系反而被淹没在放射状线团里。
  const nodes = [
    node('hub', { x: 0, y: 0, degree: 3 }),
    node('a', { x: 120, y: 0 }),
    node('b', { x: 0, y: 120 }),
    node('c', { x: -120, y: 0 }),
  ]
  const edges: SceneEdgeInput[] = [
    { id: 'hub-a', source: 'hub', target: 'a', relType: 'REQUIRES' },
    { id: 'hub-b', source: 'hub', target: 'b', relType: 'REQUIRES' },
    { id: 'hub-c', source: 'hub', target: 'c', relType: 'PREFERS' },
    // 两条邻居之间的边：它们不碰 hub，不该被点亮。
    { id: 'a-b', source: 'a', target: 'b', relType: 'REQUIRES' },
    { id: 'b-c', source: 'b', target: 'c', relType: 'REQUIRES' },
  ]
  const scene = buildScene(sceneInput(nodes, edges, {
    selection: { nodeId: 'hub', edgeId: null },
  }))
  const drawn = flattenScene(scene).filter(
    (command): command is EdgeDrawCommand => command.kind === 'edge',
  )
  const byId = new Map(drawn.map((edge) => [edge.id, edge]))

  const incident = ['hub-a', 'hub-b', 'hub-c'].map((id) => byId.get(id))
  const between = ['a-b', 'b-c'].map((id) => byId.get(id))
  for (const edge of [...incident, ...between]) assert.ok(edge)

  const focusColor = incident[0]!.color
  for (const edge of incident) {
    assert.equal(edge!.color, focusColor, `${edge!.id} 应当是高亮色`)
  }
  for (const edge of between) {
    assert.notEqual(
      edge!.color,
      focusColor,
      `${edge!.id} 不连到选中节点，不该被点亮`,
    )
    assert.ok(
      edge!.strokeWidth < incident[0]!.strokeWidth,
      `${edge!.id} 应当比直连边细`,
    )
  }
})

test('焦点节点被压暗时，焦点环跟着压暗——不留悬空的空心圈', () => {
  // 回归：FocusDrawCommand 原本没有 opacity 字段，永远全强度画。
  // 于是「双击某节点设支点（曾经会顺带设键盘焦点）→ 再选中别的节点」之后，
  // 前者被压到 0.22 几乎看不见，那圈却还亮着，画面上就是一个空心蓝圈。
  const nodes = [
    node('focused', { x: -200, y: 0 }),
    node('selected', { x: 200, y: 0, degree: 2 }),
    node('neighbor', { x: 260, y: 0 }),
  ]
  const edges: SceneEdgeInput[] = [
    { id: 'e1', source: 'selected', target: 'neighbor', relType: 'REQUIRES' },
  ]
  const scene = buildScene(sceneInput(nodes, edges, {
    selection: { nodeId: 'selected', edgeId: null },
    keyboardFocusId: 'focused',
  }))

  const focusRing = scene.focus.find((ring) => ring.id === 'focused')
  const focusedNode = scene.nodes.find((command) => command.id === 'focused')
  assert.ok(focusRing, '键盘焦点环仍然要画出来')
  assert.ok(focusedNode)
  assert.equal(
    focusRing!.opacity,
    focusedNode!.opacity,
    '焦点环的透明度必须和它所环绕的节点一致',
  )
  assert.ok(focusRing!.opacity < 1, '被别人的选中态压暗时应当同步变淡')
})

test('没有键盘焦点时不画焦点环——初次渲染不该凭空多一个圈', () => {
  // 回归：场景输入曾经把 keyboardFocusId 兜底成 stageNodes[0].id，
  // 于是图一渲染出来就必然有一个焦点环落在列表里的第一个节点上，
  // 与用户的任何操作无关、也不随选中变化。这才是那个「悬空空心圈」的真正成因，
  // 而不是某条指针路径把焦点设了上去。
  const nodes = [node('a', { x: -100, y: 0 }), node('b', { x: 100, y: 0 })]
  const scene = buildScene(sceneInput(nodes, [], {
    keyboardFocusId: null,
  }))

  assert.equal(scene.focus.length, 0, '无键盘焦点时不得有任何焦点环')

  // 有真实键盘焦点时照常画。
  const focused = buildScene(sceneInput(nodes, [], {
    keyboardFocusId: 'b',
  }))
  assert.equal(focused.focus.length, 1)
  assert.equal(focused.focus[0]?.id, 'b')
})
