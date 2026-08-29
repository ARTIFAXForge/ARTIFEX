import assert from 'node:assert/strict'
import { test } from 'node:test'

import {
  createEdgeHitIndex,
  createNodeHitIndex,
  defaultEdgeHitThreshold,
  hitTest,
  hitTestNode,
  nodeHitRadius,
  type HitTestNode,
} from './hitTest.ts'
import { toScreen, type Viewport } from './viewport.ts'
import { buildScene, emptySceneEmphasis, emptySceneFilters } from '../renderer/buildScene.ts'
import { defaultGraphPalette } from '../renderer/palette.ts'
import { nodeHitPadding } from '../renderer/nodeRadius.ts'
import type { GraphPoint } from '../model/graphTypes.ts'

const size = { width: 1000, height: 600 }

const nodes: HitTestNode[] = [
  { id: 'hub', kind: 'Field', x: 0, y: 0, degree: 20 },
  { id: 'leaf', kind: 'Skill', x: 260, y: 0, degree: 1 },
  { id: 'far', kind: 'Skill', x: -400, y: 220, degree: 3 },
]

test('命中阈值与绘制半径同源：贴边命中、超出一像素落空', () => {
  const viewport: Viewport = { scale: 8, x: 0, y: 0 }
  const index = createNodeHitIndex(nodes)
  const target = nodes[1]
  if (target === undefined) throw new Error('缺少测试节点')

  const center = toScreen(target, viewport, size)
  const radius = nodeHitRadius(target, index.context, viewport.scale)

  const inside: GraphPoint = { x: center.x + radius - 0.5, y: center.y }
  const outside: GraphPoint = { x: center.x + radius + 1, y: center.y }

  assert.equal(hitTestNode(index, inside, viewport, size)?.id, 'leaf')
  assert.equal(hitTestNode(index, outside, viewport, size), null)
})

test('高倍率下命中区不再溢出到远处：旧的 radius + 8/scale 会在这里误命中', () => {
  const viewport: Viewport = { scale: 8, x: 0, y: 0 }
  const index = createNodeHitIndex(nodes)
  const leaf = nodes[1]
  if (leaf === undefined) throw new Error('缺少测试节点')
  const center = toScreen(leaf, viewport, size)

  // 距离节点中心 40px —— 在 scale=8 下这一点明显是空白区域。
  const blank: GraphPoint = { x: center.x + 40, y: center.y + 40 }
  assert.equal(hitTestNode(index, blank, viewport, size), null)
})

test('命中半径与 buildScene 的绘制半径严格相差一个固定内边距', () => {
  const viewport: Viewport = { scale: 1.5, x: 0, y: 0 }
  const index = createNodeHitIndex(nodes)
  const scene = buildScene({
    nodes: nodes.map((item) => ({
      id: item.id,
      kind: item.kind,
      x: item.x,
      y: item.y,
      label: item.id,
      degree: item.degree,
      axisTokenIndex: 0,
    })),
    edges: [],
    viewport,
    size,
    selection: { nodeId: null, edgeId: null },
    hoverNodeId: null,
    keyboardFocusId: null,
    emphasis: emptySceneEmphasis(),
    filters: emptySceneFilters(),
    palette: defaultGraphPalette(),
  })

  // 视口外的节点不进场景，逐个比对实际画出来的那些。
  assert.ok(scene.nodes.length >= 2, '场景里至少要有两个节点可比对')
  for (const drawn of scene.nodes) {
    const source = nodes.find((node) => node.id === drawn.id)
    if (source === undefined) throw new Error(`场景多出了节点 ${drawn.id}`)
    assert.equal(
      nodeHitRadius(source, index.context, viewport.scale),
      drawn.radius + nodeHitPadding,
      `${drawn.id} 的命中半径与绘制半径脱钩`,
    )
  }
})

test('相邻节点竞争时命中最近的那个，大节点不会抢走小节点的点击', () => {
  const viewport: Viewport = { scale: 1, x: 0, y: 0 }
  const dense: HitTestNode[] = [
    { id: 'big', kind: 'Field', x: 0, y: 0, degree: 40 },
    { id: 'small', kind: 'Evidence', x: 24, y: 0, degree: 1 },
  ]
  const index = createNodeHitIndex(dense)
  const smallCenter = toScreen({ x: 24, y: 0 }, viewport, size)

  assert.equal(hitTestNode(index, smallCenter, viewport, size)?.id, 'small')
})

test('四叉树只回收查询半径内的候选，命中结果与线性扫描一致', () => {
  const viewport: Viewport = { scale: 1, x: 0, y: 0 }
  const many: HitTestNode[] = Array.from({ length: 2000 }, (_, i) => ({
    id: `n${i}`,
    kind: 'Skill' as const,
    x: ((i % 50) - 25) * 9,
    y: (Math.floor(i / 50) - 20) * 9,
    degree: (i % 5) + 1,
  }))
  const index = createNodeHitIndex(many)
  assert.equal(index.tree.size, 2000)

  for (const probe of [many[0], many[999], many[1999]]) {
    if (probe === undefined) throw new Error('缺少探针节点')
    const screen = toScreen(probe, viewport, size)
    const hit = hitTestNode(index, screen, viewport, size)
    if (hit === null) throw new Error(`${probe.id} 应当被命中`)
    // 网格间距 9px，多个节点的命中区互相重叠，这里只要求命中的是最近的那个。
    const distance = Math.hypot(hit.x - probe.x, hit.y - probe.y)
    assert.ok(distance < 1e-9, `期望命中 ${probe.id}，实际 ${hit.id}`)
  }
})

test('边索引只收录与视口相交的边，画面外的边点不中', () => {
  const viewport: Viewport = { scale: 1, x: 0, y: 0 }
  const positions = new Map<string, GraphPoint>([
    ['a', { x: -200, y: 0 }],
    ['b', { x: 200, y: 0 }],
    ['c', { x: 90_000, y: 90_000 }],
    ['d', { x: 91_000, y: 90_000 }],
  ])
  const index = createEdgeHitIndex(
    [
      { id: 'visible', source: 'a', target: 'b' },
      { id: 'offscreen', source: 'c', target: 'd' },
    ],
    positions,
    viewport,
    size,
  )

  assert.equal(index.segmentCount, 1)
  assert.ok(index.cellCount > 0)
  assert.equal(index.query({ x: 500, y: 300 }, defaultEdgeHitThreshold), 'visible')
  assert.equal(index.query({ x: 500, y: 340 }, defaultEdgeHitThreshold), null)
})

test('边命中在阈值边界上翻转', () => {
  const viewport: Viewport = { scale: 1, x: 0, y: 0 }
  const positions = new Map<string, GraphPoint>([
    ['a', { x: -300, y: 0 }],
    ['b', { x: 300, y: 0 }],
  ])
  const index = createEdgeHitIndex(
    [{ id: 'e', source: 'a', target: 'b' }],
    positions,
    viewport,
    size,
  )

  assert.equal(index.query({ x: 500, y: 300 + 6.5 }, 7), 'e')
  assert.equal(index.query({ x: 500, y: 300 + 7.5 }, 7), null)
})

test('节点优先于边，边优先于背景', () => {
  const viewport: Viewport = { scale: 1, x: 0, y: 0 }
  const positions = new Map<string, GraphPoint>([
    ['hub', { x: 0, y: 0 }],
    ['leaf', { x: 260, y: 0 }],
  ])
  const nodeIndex = createNodeHitIndex(nodes)
  const edgeIndex = createEdgeHitIndex(
    [{ id: 'edge', source: 'hub', target: 'leaf' }],
    positions,
    viewport,
    size,
  )

  // 节点中心同时也压在边上，必须选节点。
  assert.deepEqual(
    hitTest({ x: 500, y: 300 }, nodeIndex, edgeIndex, viewport, size),
    { type: 'node', id: 'hub' },
  )
  // 两个节点之间的线段中点只有边。
  assert.deepEqual(
    hitTest({ x: 630, y: 300 }, nodeIndex, edgeIndex, viewport, size),
    { type: 'edge', id: 'edge' },
  )
  assert.deepEqual(
    hitTest({ x: 120, y: 560 }, nodeIndex, edgeIndex, viewport, size),
    { type: 'background' },
  )
})

test('空图与缺失端点不会让命中检测抛错', () => {
  const viewport: Viewport = { scale: 1, x: 0, y: 0 }
  const empty = createNodeHitIndex([])
  assert.equal(hitTestNode(empty, { x: 10, y: 10 }, viewport, size), null)

  const dangling = createEdgeHitIndex(
    [{ id: 'x', source: 'missing', target: 'alsoMissing' }],
    new Map(),
    viewport,
    size,
  )
  assert.equal(dangling.segmentCount, 0)
  assert.equal(dangling.query({ x: 500, y: 300 }, 7), null)
})
