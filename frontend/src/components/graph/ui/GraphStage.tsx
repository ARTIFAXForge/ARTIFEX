/**
 * 画布舞台：canvas + 无障碍语义 + 指针/键盘接线。
 *
 * 这里替代了那层被 CSS 压成 1px、`pointer-events: none`、却承载着全部键盘语义的
 * 假 SVG。删掉它意味着必须把无障碍重建在真实的画布上：
 *
 * - 一个 `role="application"` 容器承担焦点与全部按键；
 * - `aria-activedescendant` 指向一个**视觉隐藏但尺寸真实**的当前焦点描述元素，
 *   它每帧被摆到焦点节点的屏幕位置上，屏幕放大镜与触摸探索因此能跟到正确的地方；
 * - 方向键走 interaction/spatialNavigation 的空间最近邻，而不是数组下标循环。
 *
 * 指针交互全部由 interaction/pointerMachine 这个纯 reducer 决策，本组件只负责
 * 把 DOM 事件翻成机器事件、再把机器吐出的副作用执行掉。
 */

import {
  useCallback,
  useEffect,
  useId,
  useRef,
  type KeyboardEvent as ReactKeyboardEvent,
  type MouseEvent as ReactMouseEvent,
  type PointerEvent as ReactPointerEvent,
  type ReactNode,
} from 'react'

import {
  backgroundHit,
  createSpatialNavigator,
  pointerMachineReducer,
  initialPointerState,
  type HitTarget,
  type NavigationDirection,
  type PointerEffect,
  type PointerMachineEvent,
  type PointerState,
  type SpatialNavigator,
} from '../interaction/index.ts'
import type { SceneEdgeInput, SceneEmphasis, SceneFilters, SceneSelection } from '../renderer/index.ts'
import type { GraphPoint } from '../model/index.ts'
import type { GraphStageEngine, StageNode } from './graphStageEngine.ts'

/** 单击详情的延迟：留出双击窗口，双击会取消这次延迟任务。 */
const detailOpenDelayMs = 280
const keyboardPanStep = 80

const directionByKey: Record<string, NavigationDirection> = {
  ArrowLeft: 'left',
  ArrowRight: 'right',
  ArrowUp: 'up',
  ArrowDown: 'down',
}

export type GraphStageProps = {
  engine: GraphStageEngine
  nodes: readonly StageNode[]
  edges: readonly SceneEdgeInput[]
  selection: SceneSelection
  emphasis: SceneEmphasis
  filters: SceneFilters
  showAllLabels: boolean
  label: string
  roleDescription: string
  keyboardFocusId: string | null
  describeNode: (nodeId: string) => string
  onFocusNodeChange: (nodeId: string) => void
  onSelectNode: (nodeId: string) => void
  onActivateNode: (nodeId: string) => void
  onTogglePivot: (nodeId: string) => void
  onClearSelection: () => void
  onAnnounce: (message: string) => void
  /** 返回 true 表示这一层消费掉了 Escape；返回 false 则放行给宿主。 */
  onEscape: () => boolean
}

type PositionedEvent = {
  currentTarget: HTMLElement
  clientX: number
  clientY: number
}

function pointFrom(event: PositionedEvent): GraphPoint {
  const rect = event.currentTarget.getBoundingClientRect()
  return { x: event.clientX - rect.left, y: event.clientY - rect.top }
}

export function GraphStage(props: GraphStageProps): ReactNode {
  const { engine, nodes, keyboardFocusId } = props
  const descriptorId = `${useId()}-graph-focus`
  const surfaceRef = useRef<HTMLDivElement | null>(null)
  const canvasRef = useRef<HTMLCanvasElement>(null)
  const descriptorRef = useRef<HTMLSpanElement>(null)
  const machineRef = useRef<PointerState>(initialPointerState())
  const pointersRef = useRef(new Map<number, GraphPoint>())
  const pinchRef = useRef<{ distance: number } | null>(null)
  const detailTimerRef = useRef<number | null>(null)
  const hoverRef = useRef<string | null>(null)
  const navigatorRef = useRef<{ value: SpatialNavigator; version: number } | null>(null)
  const positionVersionRef = useRef(0)
  const degradedRef = useRef(false)
  const propsRef = useRef(props)
  // 渲染期不写 ref：回调靠这份快照读到最新的 props，更新放在提交之后。
  useEffect(() => {
    propsRef.current = props
  })

  const cancelDetail = useCallback(() => {
    if (detailTimerRef.current === null) return
    window.clearTimeout(detailTimerRef.current)
    detailTimerRef.current = null
  }, [])

  /** 场景输入每次渲染都重算：它是 React 状态到引擎的唯一通道。 */
  useEffect(() => {
    engine.setInput({
      nodes: props.nodes,
      edges: props.edges,
      selection: props.selection,
      emphasis: props.emphasis,
      filters: props.filters,
      hoverNodeId: hoverRef.current,
      keyboardFocusId: props.keyboardFocusId,
      showAllLabels: props.showAllLabels,
    })
  })

  useEffect(() => () => cancelDetail(), [cancelDetail])

  /* 画布尺寸与设备像素比。ResizeObserver 缺席时退回一次性测量。 */
  useEffect(() => {
    const surface = surfaceRef.current
    const canvas = canvasRef.current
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
  }, [engine])

  /* 每帧把焦点描述元素摆到焦点节点上，并在降级发生时播报一次。 */
  useEffect(() => engine.subscribeFrame((scene) => {
    const descriptor = descriptorRef.current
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
    propsRef.current.onAnnounce(degraded
      ? `节点过密，已合并显示；放大或切到表格视图查看完整关系。`
      : '已恢复完整显示。')
  }), [engine])

  const navigator = useCallback((): SpatialNavigator => {
    const cached = navigatorRef.current
    if (cached !== null && cached.version === positionVersionRef.current) {
      return cached.value
    }
    const value = createSpatialNavigator(nodes)
    navigatorRef.current = { value, version: positionVersionRef.current }
    return value
  }, [nodes])

  useEffect(() => {
    positionVersionRef.current += 1
  }, [nodes])

  const runEffects = useCallback((effects: readonly PointerEffect[]) => {
    const surface = surfaceRef.current
    const current = propsRef.current
    for (const effect of effects) {
      if (effect.type === 'capture') surface?.setPointerCapture?.(effect.pointerId)
      else if (effect.type === 'release') {
        if (surface?.hasPointerCapture?.(effect.pointerId)) {
          surface.releasePointerCapture?.(effect.pointerId)
        }
        // 松手后解除钉住，让节点重新参与松弛并平滑落位。
        engine.setPinnedNode(null)
      } else if (effect.type === 'pan') engine.pan(effect.dx, effect.dy)
      else if (effect.type === 'move-node') {
        const node = current.nodes.find((item) => item.id === effect.nodeId)
        if (node === undefined) continue
        const scale = Math.max(engine.viewport.get().scale, 0.01)
        node.x += effect.dx / scale
        node.y += effect.dy / scale
        node.vx = 0
        node.vy = 0
        positionVersionRef.current += 1
        // 钉住被拖的节点并给力导向升温，邻居才会跟着让位——
        // 少了这两句，拖动只是把节点瞬移过去，全图纹丝不动。
        engine.setPinnedNode(effect.nodeId)
        engine.reheat()
        engine.invalidatePositions()
      } else if (effect.type === 'hover') {
        const next = effect.target.type === 'node' ? effect.target.id : null
        if (next === hoverRef.current) continue
        hoverRef.current = next
        engine.setInput({
          nodes: current.nodes,
          edges: current.edges,
          selection: current.selection,
          emphasis: current.emphasis,
          filters: current.filters,
          hoverNodeId: next,
          keyboardFocusId: current.keyboardFocusId,
          showAllLabels: current.showAllLabels,
        })
      } else if (effect.type === 'cursor') {
        if (surface !== null) surface.style.cursor = effect.value
      } else if (effect.type === 'select') {
        // 画布上不选中单条关系：一条线只有几像素宽，点它既难瞄准，
        // 选中后又会把其余节点压暗成一片灰点、只剩一根孤线，读不出任何结构。
        // 关系的权重/置信度/证据数在表格视图里逐行列着，那里才是读它们的地方。
        if (
          effect.target.type === 'background'
          || effect.target.type === 'edge'
        ) {
          current.onClearSelection()
        } else {
          const nodeId = effect.target.id
          current.onSelectNode(nodeId)
          // 鼠标点选**不**设置键盘焦点：焦点环是 :focus-visible 语义的东西，
          // 用指针点一下就在节点外面套一圈大光环，既没必要也很吵。
          // 选中本身已经由节点自己的描边表达。
          // 后续按方向键时 moveFocus 会从当前选中项接着走，不会丢上下文。
          cancelDetail()
          detailTimerRef.current = window.setTimeout(() => {
            detailTimerRef.current = null
            propsRef.current.onActivateNode(nodeId)
          }, detailOpenDelayMs)
        }
      }
    }
  }, [cancelDetail, engine])

  const dispatch = useCallback((event: PointerMachineEvent) => {
    const transition = pointerMachineReducer(machineRef.current, event)
    machineRef.current = transition.state
    runEffects(transition.effects)
  }, [runEffects])

  const pinchDistance = (): number => {
    const [first, second] = [...pointersRef.current.values()]
    if (first === undefined || second === undefined) return 0
    return Math.hypot(first.x - second.x, first.y - second.y)
  }

  const pinchCenter = (): GraphPoint => {
    const [first, second] = [...pointersRef.current.values()]
    if (first === undefined || second === undefined) return { x: 0, y: 0 }
    return { x: (first.x + second.x) / 2, y: (first.y + second.y) / 2 }
  }

  function handlePointerDown(event: ReactPointerEvent<HTMLDivElement>): void {
    if (event.button !== 0 && event.pointerType === 'mouse') return
    const point = pointFrom(event)
    pointersRef.current.set(event.pointerId, point)
    surfaceRef.current?.focus({ preventScroll: true })

    if (pointersRef.current.size >= 2) {
      // 第二根手指落下：把单指手势取消掉，转入双指缩放。
      dispatch({ type: 'pointercancel', pointerId: event.pointerId })
      cancelDetail()
      pinchRef.current = { distance: pinchDistance() }
      return
    }
    dispatch({
      type: 'pointerdown',
      pointerId: event.pointerId,
      point,
      target: engine.hit(point),
    })
  }

  function handlePointerMove(event: ReactPointerEvent<HTMLDivElement>): void {
    const point = pointFrom(event)
    if (pointersRef.current.has(event.pointerId)) {
      pointersRef.current.set(event.pointerId, point)
    }
    const pinch = pinchRef.current
    if (pinch !== null && pointersRef.current.size >= 2) {
      const distance = pinchDistance()
      if (distance > 0 && pinch.distance > 0) {
        engine.zoomBy(distance / pinch.distance, pinchCenter())
      }
      pinchRef.current = { distance }
      return
    }
    // 悬停只查节点：边的命中要按当前视口重建一张屏幕网格索引，
    // 而悬停态在场景里只用到 hoverNodeId，为它每次移动重建索引不划算。
    // 只有空闲态才查，拖拽中算悬停纯属浪费。
    const hoverId = machineRef.current.status === 'idle'
      ? engine.hitNode(point)
      : null
    const hover: HitTarget = machineRef.current.status !== 'idle'
      ? machineRef.current.hover
      : hoverId === null ? backgroundHit : { type: 'node', id: hoverId }
    dispatch({ type: 'pointermove', pointerId: event.pointerId, point, hover })
  }

  function handlePointerUp(event: ReactPointerEvent<HTMLDivElement>): void {
    pointersRef.current.delete(event.pointerId)
    if (pointersRef.current.size < 2) pinchRef.current = null
    dispatch({ type: 'pointerup', pointerId: event.pointerId, point: pointFrom(event) })
  }

  function handlePointerCancel(event: ReactPointerEvent<HTMLDivElement>): void {
    pointersRef.current.delete(event.pointerId)
    pinchRef.current = null
    dispatch({ type: 'pointercancel', pointerId: event.pointerId })
  }

  function handleDoubleClick(event: ReactMouseEvent<HTMLDivElement>): void {
    cancelDetail()
    const nodeId = engine.hitNode(pointFrom(event))
    if (nodeId === null) return
    // 双击设支点同样是指针手势，不设键盘焦点。
    // 之前这里会把焦点钉在被双击的节点上，之后无论选中谁，
    // 那个位置都留着一圈焦点环——而它自己被压暗后看着就是个空心圈。
    props.onTogglePivot(nodeId)
  }

  function moveFocus(direction: NavigationDirection): void {
    // 没有键盘焦点时优先从当前选中项起步：用户刚用鼠标点过某个节点，
    // 再按方向键理应从那里继续，而不是跳回画布原点附近。
    const from = keyboardFocusId
      ?? props.selection.nodeId
      ?? navigator().nearest({ x: 0, y: 0 })
    if (from === null) return
    const next = keyboardFocusId === null ? from : navigator().next(from, direction)
    if (next === null) {
      props.onAnnounce('该方向没有更多节点。')
      return
    }
    props.onFocusNodeChange(next)
    engine.ensureVisible(next)
    props.onAnnounce(props.describeNode(next))
  }

  function handleKeyDown(event: ReactKeyboardEvent<HTMLDivElement>): void {
    const direction = directionByKey[event.key]
    if (direction !== undefined) {
      event.preventDefault()
      if (event.shiftKey) {
        const step = keyboardPanStep
        engine.pan(
          direction === 'left' ? step : direction === 'right' ? -step : 0,
          direction === 'up' ? step : direction === 'down' ? -step : 0,
        )
        return
      }
      moveFocus(direction)
      return
    }
    // 鼠标点选不再设键盘焦点，所以这里也要能从当前选中项接着走，
    // 否则「点一个节点再按回车」会毫无反应。
    const enterTarget = keyboardFocusId ?? props.selection.nodeId
    if (event.key === 'Enter' && enterTarget !== null) {
      event.preventDefault()
      props.onSelectNode(enterTarget)
      props.onActivateNode(enterTarget)
    } else if (event.key === ' ' && keyboardFocusId !== null) {
      event.preventDefault()
      props.onTogglePivot(keyboardFocusId)
    } else if (event.key === '+' || event.key === '=') {
      event.preventDefault()
      engine.zoomStep(1)
    } else if (event.key === '-') {
      event.preventDefault()
      engine.zoomStep(-1)
    } else if (event.key === '0') {
      event.preventDefault()
      engine.fit()
    } else if (event.key === 'Escape') {
      // 分级冒泡：只有自己确实关掉了一层才拦下这次 Escape，
      // 否则放行，让宿主的「Esc 关闭图谱」照常生效。
      if (!props.onEscape()) return
      event.preventDefault()
      event.stopPropagation()
    }
  }

  useEffect(() => {
    const surface = surfaceRef.current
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
  }, [engine])

  const description = keyboardFocusId === null
    ? ''
    : props.describeNode(keyboardFocusId)

  return (
    <div
      ref={surfaceRef}
      className="graph-canvas__surface"
      role="application"
      aria-roledescription={props.roleDescription}
      aria-label={props.label}
      {...(keyboardFocusId === null ? {} : { 'aria-activedescendant': descriptorId })}
      tabIndex={0}
      onPointerDown={handlePointerDown}
      onPointerMove={handlePointerMove}
      onPointerUp={handlePointerUp}
      onPointerCancel={handlePointerCancel}
      onDoubleClick={handleDoubleClick}
      onKeyDown={handleKeyDown}
      onBlur={() => dispatch({ type: 'blur' })}
    >
      <canvas ref={canvasRef} className="graph-canvas__canvas" aria-hidden="true" />
      <span
        ref={descriptorRef}
        id={descriptorId}
        className="graph-canvas__focus-descriptor"
        role="img"
        aria-label={description}
      />
    </div>
  )
}
