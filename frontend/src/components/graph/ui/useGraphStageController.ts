import {
  useCallback,
  useEffect,
  useRef,
  type KeyboardEvent as ReactKeyboardEvent,
  type MouseEvent as ReactMouseEvent,
  type PointerEvent as ReactPointerEvent,
  type RefObject,
} from 'react'

import {
  backgroundHit,
  createSpatialNavigator,
  initialPointerState,
  pointerMachineReducer,
  type HitTarget,
  type NavigationDirection,
  type PointerEffect,
  type PointerMachineEvent,
  type PointerState,
  type SpatialNavigator,
} from '../interaction/index.ts'
import type { GraphPoint } from '../model/index.ts'
import type { GraphStageProps } from './GraphStage.tsx'

const detailOpenDelayMs = 280
const keyboardPanStep = 80

const directionByKey: Record<string, NavigationDirection> = {
  ArrowLeft: 'left',
  ArrowRight: 'right',
  ArrowUp: 'up',
  ArrowDown: 'down',
}

type PositionedEvent = {
  currentTarget: HTMLElement
  clientX: number
  clientY: number
}

type StageRefs = {
  surfaceRef: RefObject<HTMLDivElement | null>
  canvasRef: RefObject<HTMLCanvasElement | null>
  descriptorRef: RefObject<HTMLSpanElement | null>
  hoverRef: RefObject<string | null>
  positionVersionRef: RefObject<number>
  propsRef: RefObject<GraphStageProps>
}

type PointerEffectContext = {
  refs: StageRefs
  cancelDetail: () => void
  detailTimerRef: RefObject<number | null>
}

export type GraphStageController = {
  surfaceRef: RefObject<HTMLDivElement | null>
  canvasRef: RefObject<HTMLCanvasElement | null>
  descriptorRef: RefObject<HTMLSpanElement | null>
  onPointerDown: (event: ReactPointerEvent<HTMLDivElement>) => void
  onPointerMove: (event: ReactPointerEvent<HTMLDivElement>) => void
  onPointerUp: (event: ReactPointerEvent<HTMLDivElement>) => void
  onPointerCancel: (event: ReactPointerEvent<HTMLDivElement>) => void
  onDoubleClick: (event: ReactMouseEvent<HTMLDivElement>) => void
  onKeyDown: (event: ReactKeyboardEvent<HTMLDivElement>) => void
  onBlur: () => void
}

function pointFrom(event: PositionedEvent): GraphPoint {
  const rect = event.currentTarget.getBoundingClientRect()
  return { x: event.clientX - rect.left, y: event.clientY - rect.top }
}

function useStageRefs(props: GraphStageProps): StageRefs {
  const surfaceRef = useRef<HTMLDivElement | null>(null)
  const canvasRef = useRef<HTMLCanvasElement>(null)
  const descriptorRef = useRef<HTMLSpanElement>(null)
  const hoverRef = useRef<string | null>(null)
  const positionVersionRef = useRef(0)
  const propsRef = useRef(props)
  useEffect(() => {
    propsRef.current = props
  })
  useEffect(() => {
    positionVersionRef.current += 1
  }, [props.nodes])
  return {
    surfaceRef,
    canvasRef,
    descriptorRef,
    hoverRef,
    positionVersionRef,
    propsRef,
  }
}

function useGraphStageLifecycle(props: GraphStageProps, refs: StageRefs): void {
  const { engine } = props
  const degradedRef = useRef(false)
  useEffect(() => {
    engine.setInput({
      nodes: props.nodes,
      edges: props.edges,
      selection: props.selection,
      emphasis: props.emphasis,
      filters: props.filters,
      hoverNodeId: refs.hoverRef.current,
      keyboardFocusId: props.keyboardFocusId,
      showAllLabels: props.showAllLabels,
    })
  })

  useEffect(() => {
    const surface = refs.surfaceRef.current
    const canvas = refs.canvasRef.current
    if (surface === null || canvas === null) return
    engine.attach(canvas)
    engine.attachSurface(surface)
    const measure = (): void => {
      const rect = surface.getBoundingClientRect()
      const width = Math.round(rect.width) || surface.clientWidth
      const height = Math.round(rect.height) || surface.clientHeight
      if (width < 1 || height < 1) return
      engine.setSize(width, height, Math.min(window.devicePixelRatio || 1, 2))
    }
    measure()
    if (typeof ResizeObserver === 'undefined') {
      return () => engine.attachSurface(null)
    }
    const observer = new ResizeObserver(measure)
    observer.observe(surface)
    return () => {
      observer.disconnect()
      engine.attachSurface(null)
    }
  }, [engine, refs.canvasRef, refs.surfaceRef])

  useEffect(() => engine.subscribeFrame((scene) => {
    const descriptor = refs.descriptorRef.current
    const focus = scene.focus[0]
    if (descriptor !== null && focus !== undefined) {
      const diameter = Math.max(12, focus.radius * 2)
      descriptor.style.insetInlineStart = `${focus.x - diameter / 2}px`
      descriptor.style.insetBlockStart = `${focus.y - diameter / 2}px`
      descriptor.style.inlineSize = `${diameter}px`
      descriptor.style.blockSize = `${diameter}px`
    }
    const degraded = scene.stats.aggregated || scene.stats.droppedLabelCount > 0
    if (degraded === degradedRef.current) return
    degradedRef.current = degraded
    refs.propsRef.current.onAnnounce(degraded
      ? '节点过密，已合并显示；放大或切到表格视图查看完整关系。'
      : '已恢复完整显示。')
  }), [engine, refs.descriptorRef, refs.propsRef])

  useEffect(() => {
    const surface = refs.surfaceRef.current
    if (surface === null) return
    const onWheel = (event: WheelEvent): void => {
      event.preventDefault()
      const rect = surface.getBoundingClientRect()
      engine.zoomStep(event.deltaY < 0 ? 1 : -1, {
        x: event.clientX - rect.left,
        y: event.clientY - rect.top,
      })
    }
    surface.addEventListener('wheel', onWheel, { passive: false })
    return () => surface.removeEventListener('wheel', onWheel)
  }, [engine, refs.surfaceRef])
}

function moveStageNode(effect: Extract<PointerEffect, { type: 'move-node' }>, context: PointerEffectContext): void {
  const { engine } = context.refs.propsRef.current
  const node = context.refs.propsRef.current.nodes.find((item) => item.id === effect.nodeId)
  if (node === undefined) return
  const scale = Math.max(engine.viewport.get().scale, 0.01)
  node.x += effect.dx / scale
  node.y += effect.dy / scale
  node.vx = 0
  node.vy = 0
  context.refs.positionVersionRef.current += 1
  engine.setPinnedNode(effect.nodeId)
  engine.reheat()
  engine.invalidatePositions()
}

function updateStageHover(effect: Extract<PointerEffect, { type: 'hover' }>, context: PointerEffectContext): void {
  const current = context.refs.propsRef.current
  const next = effect.target.type === 'node' ? effect.target.id : null
  if (next === context.refs.hoverRef.current) return
  context.refs.hoverRef.current = next
  current.engine.setInput({
    nodes: current.nodes,
    edges: current.edges,
    selection: current.selection,
    emphasis: current.emphasis,
    filters: current.filters,
    hoverNodeId: next,
    keyboardFocusId: current.keyboardFocusId,
    showAllLabels: current.showAllLabels,
  })
}

function applyStageSelection(effect: Extract<PointerEffect, { type: 'select' }>, context: PointerEffectContext): void {
  const current = context.refs.propsRef.current
  if (effect.target.type !== 'node') {
    current.onClearSelection()
    return
  }
  const nodeId = effect.target.id
  current.onSelectNode(nodeId)
  context.cancelDetail()
  context.detailTimerRef.current = window.setTimeout(() => {
    context.detailTimerRef.current = null
    context.refs.propsRef.current.onActivateNode(nodeId)
  }, detailOpenDelayMs)
}

function applyPointerEffect(effect: PointerEffect, context: PointerEffectContext): void {
  const surface = context.refs.surfaceRef.current
  const engine = context.refs.propsRef.current.engine
  switch (effect.type) {
    case 'capture':
      surface?.setPointerCapture?.(effect.pointerId)
      break
    case 'release':
      if (surface?.hasPointerCapture?.(effect.pointerId)) {
        surface.releasePointerCapture?.(effect.pointerId)
      }
      engine.setPinnedNode(null)
      break
    case 'pan':
      engine.pan(effect.dx, effect.dy)
      break
    case 'move-node':
      moveStageNode(effect, context)
      break
    case 'hover':
      updateStageHover(effect, context)
      break
    case 'cursor':
      if (surface !== null) surface.style.cursor = effect.value
      break
    case 'select':
      applyStageSelection(effect, context)
      break
  }
}

function pinchDistance(pointers: ReadonlyMap<number, GraphPoint>): number {
  const [first, second] = [...pointers.values()]
  return first === undefined || second === undefined
    ? 0
    : Math.hypot(first.x - second.x, first.y - second.y)
}

function pinchCenter(pointers: ReadonlyMap<number, GraphPoint>): GraphPoint {
  const [first, second] = [...pointers.values()]
  return first === undefined || second === undefined
    ? { x: 0, y: 0 }
    : { x: (first.x + second.x) / 2, y: (first.y + second.y) / 2 }
}

function useGraphStagePointerHandlers(props: GraphStageProps, refs: StageRefs) {
  const machineRef = useRef<PointerState>(initialPointerState())
  const pointersRef = useRef(new Map<number, GraphPoint>())
  const pinchRef = useRef<{ distance: number } | null>(null)
  const detailTimerRef = useRef<number | null>(null)
  const cancelDetail = useCallback(() => {
    if (detailTimerRef.current === null) return
    window.clearTimeout(detailTimerRef.current)
    detailTimerRef.current = null
  }, [])
  useEffect(() => () => cancelDetail(), [cancelDetail])
  const dispatch = useCallback((event: PointerMachineEvent) => {
    const transition = pointerMachineReducer(machineRef.current, event)
    machineRef.current = transition.state
    const context = { refs, cancelDetail, detailTimerRef }
    for (const effect of transition.effects) applyPointerEffect(effect, context)
  }, [cancelDetail, refs])

  const onPointerDown = (event: ReactPointerEvent<HTMLDivElement>): void => {
    if (event.button !== 0 && event.pointerType === 'mouse') return
    const point = pointFrom(event)
    pointersRef.current.set(event.pointerId, point)
    refs.surfaceRef.current?.focus({ preventScroll: true })
    if (pointersRef.current.size >= 2) {
      dispatch({ type: 'pointercancel', pointerId: event.pointerId })
      cancelDetail()
      pinchRef.current = { distance: pinchDistance(pointersRef.current) }
      return
    }
    dispatch({
      type: 'pointerdown',
      pointerId: event.pointerId,
      point,
      target: props.engine.hit(point),
    })
  }
  const onPointerMove = (event: ReactPointerEvent<HTMLDivElement>): void => {
    const point = pointFrom(event)
    if (pointersRef.current.has(event.pointerId)) pointersRef.current.set(event.pointerId, point)
    const pinch = pinchRef.current
    if (pinch !== null && pointersRef.current.size >= 2) {
      const distance = pinchDistance(pointersRef.current)
      if (distance > 0 && pinch.distance > 0) {
        props.engine.zoomBy(distance / pinch.distance, pinchCenter(pointersRef.current))
      }
      pinchRef.current = { distance }
      return
    }
    const hoverId = machineRef.current.status === 'idle' ? props.engine.hitNode(point) : null
    const hover: HitTarget = machineRef.current.status !== 'idle'
      ? machineRef.current.hover
      : hoverId === null ? backgroundHit : { type: 'node', id: hoverId }
    dispatch({ type: 'pointermove', pointerId: event.pointerId, point, hover })
  }
  const onPointerUp = (event: ReactPointerEvent<HTMLDivElement>): void => {
    pointersRef.current.delete(event.pointerId)
    if (pointersRef.current.size < 2) pinchRef.current = null
    dispatch({ type: 'pointerup', pointerId: event.pointerId, point: pointFrom(event) })
  }
  const onPointerCancel = (event: ReactPointerEvent<HTMLDivElement>): void => {
    pointersRef.current.delete(event.pointerId)
    pinchRef.current = null
    dispatch({ type: 'pointercancel', pointerId: event.pointerId })
  }
  const onDoubleClick = (event: ReactMouseEvent<HTMLDivElement>): void => {
    cancelDetail()
    const nodeId = props.engine.hitNode(pointFrom(event))
    if (nodeId !== null) props.onTogglePivot(nodeId)
  }
  return {
    onPointerDown,
    onPointerMove,
    onPointerUp,
    onPointerCancel,
    onDoubleClick,
    onBlur: () => dispatch({ type: 'blur' }),
  }
}

function panDelta(direction: NavigationDirection): GraphPoint {
  switch (direction) {
    case 'left': return { x: keyboardPanStep, y: 0 }
    case 'right': return { x: -keyboardPanStep, y: 0 }
    case 'up': return { x: 0, y: keyboardPanStep }
    case 'down': return { x: 0, y: -keyboardPanStep }
  }
}

function useGraphStageKeyboardHandler(props: GraphStageProps, refs: StageRefs) {
  const navigatorRef = useRef<{ value: SpatialNavigator; version: number } | null>(null)
  function navigator(): SpatialNavigator {
    const cached = navigatorRef.current
    if (cached?.version === refs.positionVersionRef.current) return cached.value
    const value = createSpatialNavigator(props.nodes)
    navigatorRef.current = { value, version: refs.positionVersionRef.current }
    return value
  }
  const moveFocus = (direction: NavigationDirection): void => {
    const from = props.keyboardFocusId
      ?? props.selection.nodeId
      ?? navigator().nearest({ x: 0, y: 0 })
    if (from === null) return
    const next = props.keyboardFocusId === null ? from : navigator().next(from, direction)
    if (next === null) {
      props.onAnnounce('该方向没有更多节点。')
      return
    }
    props.onFocusNodeChange(next)
    props.engine.ensureVisible(next)
    props.onAnnounce(props.describeNode(next))
  }
  return (event: ReactKeyboardEvent<HTMLDivElement>): void => {
    const direction = directionByKey[event.key]
    if (direction !== undefined) {
      event.preventDefault()
      if (event.shiftKey) {
        const delta = panDelta(direction)
        props.engine.pan(delta.x, delta.y)
      } else moveFocus(direction)
      return
    }
    const enterTarget = props.keyboardFocusId ?? props.selection.nodeId
    if (event.key === 'Enter' && enterTarget !== null) {
      event.preventDefault()
      props.onSelectNode(enterTarget)
      props.onActivateNode(enterTarget)
    } else if (event.key === ' ' && props.keyboardFocusId !== null) {
      event.preventDefault()
      props.onTogglePivot(props.keyboardFocusId)
    } else if (event.key === '+' || event.key === '=') {
      event.preventDefault()
      props.engine.zoomStep(1)
    } else if (event.key === '-') {
      event.preventDefault()
      props.engine.zoomStep(-1)
    } else if (event.key === '0') {
      event.preventDefault()
      props.engine.fit()
    } else if (event.key === 'Escape' && props.onEscape()) {
      event.preventDefault()
      event.stopPropagation()
    }
  }
}

export function useGraphStageController(props: GraphStageProps): GraphStageController {
  const refs = useStageRefs(props)
  useGraphStageLifecycle(props, refs)
  const pointer = useGraphStagePointerHandlers(props, refs)
  const onKeyDown = useGraphStageKeyboardHandler(props, refs)
  return {
    surfaceRef: refs.surfaceRef,
    canvasRef: refs.canvasRef,
    descriptorRef: refs.descriptorRef,
    onKeyDown,
    ...pointer,
  }
}
