import assert from 'node:assert/strict'
import { test } from 'node:test'

import {
  backgroundHit,
  dragThreshold,
  initialPointerState,
  pointerMachineReducer,
  runPointerMachine,
  sameTarget,
  type PointerEffect,
  type PointerMachineEvent,
} from './pointerMachine.ts'
import type { HitTarget } from './hitTest.ts'

const nodeTarget: HitTarget = { type: 'node', id: 'n1' }
const edgeTarget: HitTarget = { type: 'edge', id: 'e1' }

function effectTypes(effects: readonly PointerEffect[]): string[] {
  return effects.map((effect) => effect.type)
}

function down(point: { x: number; y: number }, target: HitTarget): PointerMachineEvent {
  return { type: 'pointerdown', pointerId: 1, point, target }
}

function move(
  point: { x: number; y: number },
  hover: HitTarget = backgroundHit,
): PointerMachineEvent {
  return { type: 'pointermove', pointerId: 1, point, hover }
}

function up(point: { x: number; y: number }): PointerMachineEvent {
  return { type: 'pointerup', pointerId: 1, point }
}

test('阈值以内的位移仍然算点击，产出 select 而不是 pan', () => {
  const result = runPointerMachine(initialPointerState(), [
    down({ x: 100, y: 100 }, nodeTarget),
    move({ x: 100 + dragThreshold - 1, y: 100 }),
    up({ x: 100 + dragThreshold - 1, y: 100 }),
  ])

  assert.equal(result.state.status, 'idle')
  const select = result.effects.find((effect) => effect.type === 'select')
  assert.deepEqual(select, { type: 'select', target: nodeTarget })
  assert.equal(result.effects.some((effect) => effect.type === 'pan'), false)
  assert.equal(result.effects.some((effect) => effect.type === 'move-node'), false)
})

test('超过阈值后按在节点上变成拖节点，且不再产生 select', () => {
  const result = runPointerMachine(initialPointerState(), [
    down({ x: 100, y: 100 }, nodeTarget),
    move({ x: 140, y: 130 }),
    move({ x: 150, y: 130 }),
    up({ x: 150, y: 130 }),
  ])

  const moves = result.effects.filter((effect) => effect.type === 'move-node')
  assert.equal(moves.length, 2)
  assert.deepEqual(moves[0], { type: 'move-node', nodeId: 'n1', dx: 40, dy: 30 })
  // 第二次位移是相对上一帧的增量，不是相对按下点的累计量。
  assert.deepEqual(moves[1], { type: 'move-node', nodeId: 'n1', dx: 10, dy: 0 })
  assert.equal(result.effects.some((effect) => effect.type === 'select'), false)
})

test('超过阈值后按在背景上变成平移画布', () => {
  const result = runPointerMachine(initialPointerState(), [
    down({ x: 500, y: 300 }, backgroundHit),
    move({ x: 480, y: 315 }),
    move({ x: 470, y: 315 }),
    up({ x: 470, y: 315 }),
  ])

  const pans = result.effects.filter((effect) => effect.type === 'pan')
  assert.deepEqual(pans, [
    { type: 'pan', dx: -20, dy: 15 },
    { type: 'pan', dx: -10, dy: 0 },
  ])
  assert.equal(result.effects.some((effect) => effect.type === 'select'), false)
})

test('按在边上不移动会选中边，移动则平移画布', () => {
  const click = runPointerMachine(initialPointerState(), [
    down({ x: 200, y: 200 }, edgeTarget),
    up({ x: 200, y: 200 }),
  ])
  assert.deepEqual(
    click.effects.find((effect) => effect.type === 'select'),
    { type: 'select', target: edgeTarget },
  )

  const dragged = runPointerMachine(initialPointerState(), [
    down({ x: 200, y: 200 }, edgeTarget),
    move({ x: 260, y: 200 }),
    up({ x: 260, y: 200 }),
  ])
  assert.ok(dragged.effects.some((effect) => effect.type === 'pan'))
  assert.equal(dragged.effects.some((effect) => effect.type === 'select'), false)
})

test('点击空白背景发出 select background，供上层清空选择', () => {
  const result = runPointerMachine(initialPointerState(), [
    down({ x: 10, y: 10 }, backgroundHit),
    up({ x: 10, y: 10 }),
  ])
  assert.deepEqual(
    result.effects.find((effect) => effect.type === 'select'),
    { type: 'select', target: backgroundHit },
  )
})

test('指针捕获与释放成对出现', () => {
  const result = runPointerMachine(initialPointerState(), [
    down({ x: 0, y: 0 }, nodeTarget),
    move({ x: 60, y: 0 }),
    up({ x: 60, y: 0 }),
  ])
  const captures = result.effects.filter((effect) => effect.type === 'capture')
  const releases = result.effects.filter((effect) => effect.type === 'release')
  assert.equal(captures.length, 1)
  assert.equal(releases.length, 1)
  assert.deepEqual(captures[0], { type: 'capture', pointerId: 1 })
  assert.deepEqual(releases[0], { type: 'release', pointerId: 1 })
})

test('pointercancel 与 blur 都会收尾并释放捕获', () => {
  const dragging = runPointerMachine(initialPointerState(), [
    down({ x: 0, y: 0 }, nodeTarget),
    move({ x: 60, y: 0 }),
  ])
  const cancelled = pointerMachineReducer(dragging.state, {
    type: 'pointercancel',
    pointerId: 1,
  })
  assert.equal(cancelled.state.status, 'idle')
  assert.ok(effectTypes(cancelled.effects).includes('release'))
  assert.equal(
    cancelled.effects.some((effect) => effect.type === 'select'),
    false,
    '取消不应产生选择',
  )

  const blurred = pointerMachineReducer(dragging.state, { type: 'blur' })
  assert.equal(blurred.state.status, 'idle')
  assert.ok(effectTypes(blurred.effects).includes('release'))
  assert.ok(effectTypes(blurred.effects).includes('hover'))
})

test('第二根手指在拖拽期间被忽略，不会打断当前手势', () => {
  const dragging = runPointerMachine(initialPointerState(), [
    down({ x: 0, y: 0 }, nodeTarget),
    move({ x: 60, y: 0 }),
  ])
  const second = pointerMachineReducer(dragging.state, {
    type: 'pointerdown',
    pointerId: 2,
    point: { x: 300, y: 300 },
    target: edgeTarget,
  })
  assert.equal(second.state, dragging.state)
  assert.deepEqual(second.effects, [])

  // 另一根手指抬起也不该结束当前拖拽。
  const otherUp = pointerMachineReducer(dragging.state, {
    type: 'pointerup',
    pointerId: 2,
    point: { x: 300, y: 300 },
  })
  assert.equal(otherUp.state, dragging.state)
})

test('悬停变化只在目标真的改变时发出一次', () => {
  const first = pointerMachineReducer(initialPointerState(), move({ x: 5, y: 5 }, nodeTarget))
  assert.deepEqual(
    first.effects.filter((effect) => effect.type === 'hover'),
    [{ type: 'hover', target: nodeTarget }],
  )

  const repeat = pointerMachineReducer(first.state, move({ x: 6, y: 6 }, nodeTarget))
  assert.equal(repeat.effects.some((effect) => effect.type === 'hover'), false)

  const left = pointerMachineReducer(repeat.state, move({ x: 7, y: 7 }, backgroundHit))
  assert.deepEqual(
    left.effects.filter((effect) => effect.type === 'hover'),
    [{ type: 'hover', target: backgroundHit }],
  )
})

test('光标提示随手势切换：抓取中显示 grabbing，悬停节点显示 pointer', () => {
  const panning = runPointerMachine(initialPointerState(), [
    down({ x: 100, y: 100 }, backgroundHit),
    move({ x: 200, y: 100 }),
  ])
  assert.deepEqual(
    panning.effects.filter((effect) => effect.type === 'cursor').at(-1),
    { type: 'cursor', value: 'grabbing' },
  )

  const hovering = pointerMachineReducer(
    initialPointerState(),
    move({ x: 10, y: 10 }, nodeTarget),
  )
  assert.deepEqual(
    hovering.effects.filter((effect) => effect.type === 'cursor'),
    [],
    'idle 下的悬停变化不改变抓取光标语义，由上层按 hover 目标决定',
  )
})

test('sameTarget 按类型与 id 比较，背景之间恒等', () => {
  assert.equal(sameTarget(backgroundHit, { type: 'background' }), true)
  assert.equal(sameTarget(nodeTarget, { type: 'node', id: 'n1' }), true)
  assert.equal(sameTarget(nodeTarget, { type: 'node', id: 'n2' }), false)
  assert.equal(sameTarget(nodeTarget, edgeTarget), false)
})

test('reducer 不修改传入的状态对象', () => {
  const state = initialPointerState()
  const snapshot = JSON.stringify(state)
  pointerMachineReducer(state, down({ x: 1, y: 2 }, nodeTarget))
  assert.equal(JSON.stringify(state), snapshot)
})

test('按在边上显示 grabbing 而不是手型：那一下走的是平移', () => {
  // 画布上不选中单条关系，按在边上和按在背景上一样是平移。
  // 手型光标会暗示一个并不存在的可点目标。
  const edgeTarget: HitTarget = { type: 'edge', id: 'edge-1' }
  const pressed = pointerMachineReducer(
    initialPointerState(),
    down({ x: 100, y: 100 }, edgeTarget),
  )
  assert.deepEqual(
    pressed.effects.filter((effect) => effect.type === 'cursor').at(-1),
    { type: 'cursor', value: 'grabbing' },
  )

  const pressedNode = pointerMachineReducer(
    initialPointerState(),
    down({ x: 100, y: 100 }, nodeTarget),
  )
  assert.deepEqual(
    pressedNode.effects.filter((effect) => effect.type === 'cursor').at(-1),
    { type: 'cursor', value: 'pointer' },
    '节点仍然是可点的',
  )
})
