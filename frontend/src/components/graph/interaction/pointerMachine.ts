/**
 * 指针状态机：pan / drag / select 的纯 reducer。
 *
 * 输入是「已经命中过的事件」，输出是新状态加一串副作用描述。它不碰 DOM、
 * 不调 setState、不读 ref，所以「按下后移动 3px 应该算点击还是拖拽」这类
 * 只能靠手点的交互规则，在这里可以被完整单测。
 */

import type { GraphPoint } from '../model/graphTypes.ts'
import type { HitTarget } from './hitTest.ts'

/** 小于这个位移仍算点击，避免手抖把选择变成拖拽。 */
export const dragThreshold = 4

export type PointerCursor = 'default' | 'grab' | 'grabbing' | 'pointer'

export type PointerState =
  | { status: 'idle'; hover: HitTarget }
  | {
      status: 'pressing'
      pointerId: number
      origin: GraphPoint
      target: HitTarget
      hover: HitTarget
    }
  | { status: 'panning'; pointerId: number; last: GraphPoint; hover: HitTarget }
  | {
      status: 'dragging'
      pointerId: number
      nodeId: string
      last: GraphPoint
      hover: HitTarget
    }

export type PointerMachineEvent =
  | {
      type: 'pointerdown'
      pointerId: number
      point: GraphPoint
      target: HitTarget
    }
  | {
      type: 'pointermove'
      pointerId: number
      point: GraphPoint
      hover: HitTarget
    }
  | { type: 'pointerup'; pointerId: number; point: GraphPoint }
  | { type: 'pointercancel'; pointerId: number }
  | { type: 'blur' }

export type PointerEffect =
  | { type: 'capture'; pointerId: number }
  | { type: 'release'; pointerId: number }
  /** 平移画布，单位为屏幕像素。 */
  | { type: 'pan'; dx: number; dy: number }
  /** 拖动节点，单位为屏幕像素；调用方按当前 scale 换算成世界位移。 */
  | { type: 'move-node'; nodeId: string; dx: number; dy: number }
  | { type: 'select'; target: HitTarget }
  | { type: 'hover'; target: HitTarget }
  | { type: 'cursor'; value: PointerCursor }

export type PointerTransition = {
  state: PointerState
  effects: PointerEffect[]
}

export const backgroundHit: HitTarget = { type: 'background' }

export function initialPointerState(): PointerState {
  return { status: 'idle', hover: backgroundHit }
}

export function sameTarget(left: HitTarget, right: HitTarget): boolean {
  if (left.type !== right.type) return false
  if (left.type === 'background' || right.type === 'background') return true
  return left.id === right.id
}

function cursorFor(state: PointerState): PointerCursor {
  switch (state.status) {
    case 'panning':
    case 'dragging':
      return 'grabbing'
    // 只有节点是可点的。边在画布上不参与选中，按下它走的也是平移
    // （见下面 pressing→panning 的分支），所以光标不能给手型暗示可点。
    case 'pressing':
      return state.target.type === 'node' ? 'pointer' : 'grabbing'
    case 'idle':
      return state.hover.type === 'node' ? 'pointer' : 'grab'
  }
}

function withCursor(
  previous: PointerState,
  next: PointerState,
  effects: PointerEffect[],
): PointerTransition {
  const before = cursorFor(previous)
  const after = cursorFor(next)
  return {
    state: next,
    effects: before === after
      ? effects
      : [...effects, { type: 'cursor', value: after }],
  }
}

function hoverEffects(
  state: PointerState,
  hover: HitTarget,
): PointerEffect[] {
  return sameTarget(state.hover, hover) ? [] : [{ type: 'hover', target: hover }]
}

function handlePointerDown(
  state: PointerState,
  event: Extract<PointerMachineEvent, { type: 'pointerdown' }>,
): PointerTransition {
  // 已有活跃指针时忽略第二根手指：多指手势属于后续的 pinch-zoom 车道。
  if (state.status !== 'idle') return { state, effects: [] }
  const next: PointerState = {
    status: 'pressing',
    pointerId: event.pointerId,
    origin: event.point,
    target: event.target,
    hover: state.hover,
  }
  return withCursor(state, next, [{ type: 'capture', pointerId: event.pointerId }])
}

function handlePressingMove(
  state: Extract<PointerState, { status: 'pressing' }>,
  event: Extract<PointerMachineEvent, { type: 'pointermove' }>,
): PointerTransition {
  const dx = event.point.x - state.origin.x
  const dy = event.point.y - state.origin.y
  if (Math.hypot(dx, dy) < dragThreshold) {
    return { state: { ...state, hover: event.hover }, effects: [] }
  }

  if (state.target.type === 'node') {
    const nodeId = state.target.id
    const next: PointerState = {
      status: 'dragging',
      pointerId: state.pointerId,
      nodeId,
      last: event.point,
      hover: event.hover,
    }
    return withCursor(state, next, [{ type: 'move-node', nodeId, dx, dy }])
  }

  const next: PointerState = {
    status: 'panning',
    pointerId: state.pointerId,
    last: event.point,
    hover: event.hover,
  }
  return withCursor(state, next, [{ type: 'pan', dx, dy }])
}

function handlePointerMove(
  state: PointerState,
  event: Extract<PointerMachineEvent, { type: 'pointermove' }>,
): PointerTransition {
  if (state.status === 'idle') {
    return {
      state: { status: 'idle', hover: event.hover },
      effects: hoverEffects(state, event.hover),
    }
  }
  if (state.pointerId !== event.pointerId) return { state, effects: [] }

  if (state.status === 'pressing') return handlePressingMove(state, event)

  const dx = event.point.x - state.last.x
  const dy = event.point.y - state.last.y
  if (dx === 0 && dy === 0) {
    return { state: { ...state, hover: event.hover }, effects: [] }
  }

  if (state.status === 'panning') {
    return {
      state: { ...state, last: event.point, hover: event.hover },
      effects: [{ type: 'pan', dx, dy }],
    }
  }

  return {
    state: { ...state, last: event.point, hover: event.hover },
    effects: [{ type: 'move-node', nodeId: state.nodeId, dx, dy }],
  }
}

function handlePointerUp(
  state: PointerState,
  event: Extract<PointerMachineEvent, { type: 'pointerup' }>,
): PointerTransition {
  if (state.status === 'idle' || state.pointerId !== event.pointerId) {
    return { state, effects: [] }
  }

  const next: PointerState = { status: 'idle', hover: state.hover }
  const release: PointerEffect = { type: 'release', pointerId: event.pointerId }

  // 只有「按下后没超过阈值」才算选择；拖拽结束不改变选中项。
  if (state.status === 'pressing') {
    return withCursor(state, next, [
      release,
      { type: 'select', target: state.target },
    ])
  }
  return withCursor(state, next, [release])
}

export function pointerMachineReducer(
  state: PointerState,
  event: PointerMachineEvent,
): PointerTransition {
  switch (event.type) {
    case 'pointerdown':
      return handlePointerDown(state, event)
    case 'pointermove':
      return handlePointerMove(state, event)
    case 'pointerup':
      return handlePointerUp(state, event)
    case 'pointercancel': {
      if (state.status === 'idle' || state.pointerId !== event.pointerId) {
        return { state, effects: [] }
      }
      const next: PointerState = { status: 'idle', hover: state.hover }
      return withCursor(state, next, [
        { type: 'release', pointerId: event.pointerId },
      ])
    }
    case 'blur': {
      if (state.status === 'idle') {
        return sameTarget(state.hover, backgroundHit)
          ? { state, effects: [] }
          : {
              state: { status: 'idle', hover: backgroundHit },
              effects: [{ type: 'hover', target: backgroundHit }],
            }
      }
      const next: PointerState = { status: 'idle', hover: backgroundHit }
      return withCursor(state, next, [
        { type: 'release', pointerId: state.pointerId },
        { type: 'hover', target: backgroundHit },
      ])
    }
  }
}

/** 便捷折叠：把一串事件依次喂给 reducer，返回末态与全部副作用。 */
export function runPointerMachine(
  state: PointerState,
  events: readonly PointerMachineEvent[],
): PointerTransition {
  let current = state
  const effects: PointerEffect[] = []
  for (const event of events) {
    const transition = pointerMachineReducer(current, event)
    current = transition.state
    effects.push(...transition.effects)
  }
  return { state: current, effects }
}
