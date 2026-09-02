import assert from 'node:assert/strict'
import { test } from 'node:test'

import { createCanvas2DRenderer } from './Canvas2DRenderer.ts'
import { buildScene } from '../buildScene.ts'
import { defaultGraphPalette } from '../palette.ts'
import { emptyScene } from '../types.ts'
import type { Scene } from '../types.ts'
import type { ScenePositionedNode } from '../sceneTypes.ts'

type Call = { op: string; args: unknown[] }

type Recorder = {
  calls: Call[]
  context: CanvasRenderingContext2D
}

/** 记录式假上下文：无 DOM 也能断言绘制顺序与状态设置。 */
function createRecorder(): Recorder {
  const calls: Call[] = []
  const record = (op: string) => (...args: unknown[]) => {
    calls.push({ op, args })
  }
  const state: Record<string, unknown> = {}
  const target = {
    save: record('save'),
    restore: record('restore'),
    setTransform: record('setTransform'),
    clearRect: record('clearRect'),
    fillRect: record('fillRect'),
    beginPath: record('beginPath'),
    moveTo: record('moveTo'),
    lineTo: record('lineTo'),
    arc: record('arc'),
    fill: record('fill'),
    stroke: record('stroke'),
    fillText: record('fillText'),
    setLineDash: record('setLineDash'),
    measureText: (text: string) => ({ width: text.length * 6 }),
  }
  const context = new Proxy(target, {
    get(base, key) {
      if (key in base) return Reflect.get(base, key)
      return state[key as string]
    },
    set(_base, key, value) {
      state[key as string] = value
      calls.push({ op: `set:${String(key)}`, args: [value] })
      return true
    },
  }) as unknown as CanvasRenderingContext2D

  return { calls, context }
}

function fakeCanvas(): HTMLCanvasElement {
  return { width: 0, height: 0 } as unknown as HTMLCanvasElement
}

function node(
  id: string,
  overrides: Partial<ScenePositionedNode> = {},
): ScenePositionedNode {
  return {
    id,
    kind: 'Skill',
    x: 0,
    y: 0,
    label: `节点 ${id}`,
    degree: 4,
    axisTokenIndex: 0,
    ...overrides,
  }
}

function demoScene(): Scene {
  return buildScene({
    nodes: [node('a'), node('b', { x: 60, y: 20 })],
    edges: [{ id: 'e1', source: 'a', target: 'b', relType: 'REQUIRES' }],
    viewport: { scale: 2, x: 0, y: 0 },
    size: { width: 400, height: 300, devicePixelRatio: 2 },
    selection: { nodeId: 'a', edgeId: null },
    hoverNodeId: null,
    keyboardFocusId: 'b',
    emphasis: {
      pivotId: null,
      expandableNodeIds: new Set(['a']),
      expandedNodeIds: new Set<string>(),
      hubNodeIds: new Set<string>(),
    },
    filters: { search: '', searchMatchIds: new Set<string>() },
    palette: defaultGraphPalette(),
  })
}

test('按 边 → 环 → 节点 → 焦点 → 标签 的顺序发出绘制命令', () => {
  const recorder = createRecorder()
  const renderer = createCanvas2DRenderer({
    createContext: () => recorder.context,
  })
  renderer.mount(fakeCanvas())
  renderer.resize(400, 300, 2)
  const scene = demoScene()
  assert.ok(scene.edges.length > 0, '样例场景必须有边')
  assert.ok(scene.rings.length > 0, '样例场景必须有可展开环')
  assert.ok(scene.focus.length > 0, '样例场景必须有键盘焦点环')
  renderer.render(scene)

  const ops = recorder.calls.map((call) => call.op)
  const firstEdge = ops.indexOf('lineTo')
  const firstDash = ops.indexOf('set:setLineDash') >= 0
    ? ops.indexOf('set:setLineDash')
    : ops.indexOf('setLineDash')
  const firstFill = ops.indexOf('fill')
  const firstText = ops.indexOf('fillText')
  assert.ok(firstEdge >= 0 && firstDash >= 0 && firstFill >= 0)
  assert.ok(firstEdge < firstDash, '边必须先于装饰环')
  assert.ok(firstDash < firstFill, '装饰环必须先于节点填充')
  if (firstText >= 0) assert.ok(firstFill < firstText, '标签必须最后画')
})

test('同样式边合并为一次 Canvas stroke 提交', () => {
  const recorder = createRecorder()
  const renderer = createCanvas2DRenderer({
    createContext: () => recorder.context,
  })
  renderer.mount(fakeCanvas())
  renderer.resize(400, 300, 1)

  const base = emptyScene(400, 300, 1, 'transparent')
  renderer.render({
    ...base,
    edges: Array.from({ length: 1_099 }, (_, index) => ({
      kind: 'edge' as const,
      id: `edge-${index}`,
      x1: index,
      y1: 0,
      x2: index + 1,
      y2: 1,
      color: '#64748b',
      strokeWidth: 1,
      strokeOpacity: 0.42,
    })),
  })

  assert.equal(
    recorder.calls.filter((call) => call.op === 'stroke').length,
    1,
    '1099 条同样式边应只向 Canvas 提交一次 stroke',
  )
  assert.equal(
    recorder.calls.filter((call) => call.op === 'lineTo').length,
    1_099,
    '批处理不能漏掉任何边段',
  )
})

test('设备像素比同时作用于位图尺寸与画布变换', () => {
  const recorder = createRecorder()
  const canvas = fakeCanvas()
  const renderer = createCanvas2DRenderer({
    createContext: () => recorder.context,
  })
  renderer.mount(canvas)
  renderer.resize(401, 300, 2)

  assert.equal(canvas.width, 802)
  assert.equal(canvas.height, 600)

  renderer.render(demoScene())
  const transform = recorder.calls.find((call) => call.op === 'setTransform')
  assert.deepEqual(transform?.args, [2, 0, 0, 2, 0, 0])
  // clearRect 用 CSS 像素，因为变换已经把坐标系换算好了。
  const clear = recorder.calls.find((call) => call.op === 'clearRect')
  assert.deepEqual(clear?.args, [0, 0, 401, 300])
})

test('焦点环画成背景内环 + 强调外环的双环', () => {
  const recorder = createRecorder()
  const renderer = createCanvas2DRenderer({
    createContext: () => recorder.context,
  })
  renderer.mount(fakeCanvas())
  renderer.resize(400, 300, 1)
  const scene = demoScene()
  const focus = scene.focus[0]
  assert.ok(focus !== undefined)
  renderer.render({ ...scene, edges: [], rings: [], nodes: [], labels: [] })

  const arcs = recorder.calls.filter((call) => call.op === 'arc')
  assert.equal(arcs.length, 2, '双环各画一次弧')
  assert.equal(arcs[0]?.args[2], focus.radius)
  assert.equal(arcs[1]?.args[2], focus.radius + focus.strokeWidth)
  const strokeColors = recorder.calls
    .filter((call) => call.op === 'set:strokeStyle')
    .map((call) => call.args[0])
  assert.deepEqual(strokeColors, [scene.background, focus.color])
})

test('聚合计数用节点自身的描边色与调用方提供的字体', () => {
  const recorder = createRecorder()
  const renderer = createCanvas2DRenderer({
    createContext: () => recorder.context,
    aggregateFont: () => '600 9px 测试字体',
  })
  renderer.mount(fakeCanvas())
  renderer.resize(400, 300, 1)

  const base = emptyScene(400, 300, 1, '#101010')
  renderer.render({
    ...base,
    nodes: [{
      kind: 'node',
      id: 'cluster',
      x: 10,
      y: 20,
      radius: 6,
      fill: '#123456',
      strokeColor: '#fedcba',
      strokeWidth: 1,
      opacity: 1,
      aggregateCount: 12,
      nodeKind: 'Skill',
    }],
  })

  const text = recorder.calls.find((call) => call.op === 'fillText')
  assert.deepEqual(text?.args, ['12', 10, 20])
  const fonts = recorder.calls
    .filter((call) => call.op === 'set:font')
    .map((call) => call.args[0])
  assert.deepEqual(fonts, ['600 9px 测试字体'])
  const fills = recorder.calls
    .filter((call) => call.op === 'set:fillStyle')
    .map((call) => call.args[0])
  assert.deepEqual(fills, ['#101010', '#123456', '#fedcba'])
})

test('拿不到 2D 上下文时渲染降级为空操作而不是抛错', () => {
  const renderer = createCanvas2DRenderer({ createContext: () => null })
  renderer.mount(fakeCanvas())
  renderer.resize(400, 300, 1)
  assert.doesNotThrow(() => renderer.render(demoScene()))
  renderer.dispose()
  assert.doesNotThrow(() => renderer.render(demoScene()))
})
