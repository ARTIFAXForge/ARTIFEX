/**
 * 画布引擎：把渲染内核与交互内核接到一块真实的 `<canvas>` 上。
 *
 * 这里是「内核不再是死代码」的接线点，也是三条硬规则的落地处：
 *
 * 1. **绘制与命中同源**。两者都从 buildScene / hitTest 出发，而它们又都从
 *    renderer/nodeRadius.ts 取半径，所以看到的圆点和点得到的圆点永远一致。
 * 2. **视口不进 React**。视口存在 ViewportStore 里，重绘走 rAF，
 *    一次拖拽平移不产生任何 React 渲染。
 * 3. **绘制期零 getComputedStyle**。调色板由 palette source 在挂载与主题变更时
 *    各解析一次，帧内只读缓存。
 *
 * 本文件不认识 React，可以在任何宿主里复用。
 */

import {
  buildScene,
  createCanvas2DRenderer,
  createGraphPaletteSource,
  resolveLodPlan,
  type GraphPaletteSource,
  type GraphRenderer,
  type LodPlan,
  type Scene,
  type SceneEdgeInput,
  type SceneEmphasis,
  type SceneFilters,
  type ScenePositionedNode,
  type SceneSelection,
} from '../renderer/index.ts'
import {
  computeBounds,
  createEdgeHitIndex,
  createNodeHitIndex,
  fitToBounds,
  hitTest,
  hitTestNode,
  createViewportStore,
  panBy,
  toScreen,
  zoomAt,
  zoomByStep,
  type EdgeHitIndex,
  type HitTarget,
  type NodeHitIndex,
  type Viewport,
  type ViewportSize,
  type ViewportStore,
} from '../interaction/index.ts'
import type { GraphPoint } from '../model/index.ts'

/** 场景节点 + 力导向布局需要的可变字段。位置由引擎与拖拽就地修改。 */
export type StageNode = ScenePositionedNode & {
  vx: number
  vy: number
  radius: number
}

export type StageInput = {
  nodes: readonly StageNode[]
  edges: readonly SceneEdgeInput[]
  selection: SceneSelection
  emphasis: SceneEmphasis
  filters: SceneFilters
  hoverNodeId: string | null
  keyboardFocusId: string | null
  showAllLabels: boolean
}

export type GraphStageEngineOptions = {
  /**
   * 力导向单步。缺省表示布局完全冻结（只用预热后的种子位置）。
   * 边由引擎回传，调用方因此不需要为了拿到边而在渲染期读 ref。
   */
  step?: ((
    nodes: readonly StageNode[],
    edges: readonly SceneEdgeInput[],
    alpha: number,
    pinnedNodeId: string | null,
  ) => void) | undefined
  /** 读取主题令牌的元素，缺省是 documentElement。 */
  paletteTarget?: Element | null | undefined
}

export type GraphStageEngine = {
  readonly viewport: ViewportStore
  attach(canvas: HTMLCanvasElement): void
  /** 登记可聚焦的表面元素，宿主借它把焦点还给画布。 */
  attachSurface(element: HTMLElement | null): void
  focusSurface(): void
  setSize(width: number, height: number, devicePixelRatio: number): void
  setInput(input: StageInput): void
  setSimulationEnabled(enabled: boolean): void
  /**
   * 环境预热：只在力导向常驻的档位（tier S）生效。
   * M/L 档用预热后的种子位置冻结呈现，不该因为换了一次筛选就整图重排。
   */
  warm(alpha?: number): void
  /**
   * 直接操作引发的升温（拖拽节点）。除 XL 关闭力导向外一律生效——
   * 冻结的含义是「不自行漂移」，不是「拖了也不动」；少了这条，
   * 拖动节点只会让它瞬移，邻居不再跟随，手感与旧实现不一致。
   */
  reheat(alpha?: number): void
  /** 拖拽期间钉住该节点，力导向不再把它拽离指针。 */
  setPinnedNode(nodeId: string | null): void
  /** 位置被外部改动（拖拽节点）后调用，作废命中索引。 */
  invalidatePositions(): void
  requestDraw(): void
  /** 每帧绘制后收到该帧的 Scene，宿主用它更新焦点描述元素与降级播报。 */
  subscribeFrame(listener: (scene: Scene) => void): () => void
  size(): ViewportSize
  lastScene(): Scene | null
  hitNode(point: GraphPoint): string | null
  hit(point: GraphPoint): HitTarget
  screenOf(nodeId: string): GraphPoint | null
  pan(dx: number, dy: number): void
  zoomStep(direction: number, anchor?: GraphPoint | null): void
  zoomBy(factor: number, anchor: GraphPoint): void
  fit(): void
  reset(): void
  focusNode(nodeId: string, minScale?: number): void
  /** 键盘焦点移动后把节点带进视野；已经可见则不动，避免无谓的画面跳动。 */
  ensureVisible(nodeId: string): void
  dispose(): void
}

const alphaFloor = 0.008
const alphaDecay = 0.986
const labelFont = 11

function planFor(input: StageInput, scale: number): LodPlan {
  const plan = resolveLodPlan({ nodeCount: input.nodes.length, scale })
  // 「始终显示标签」是用户的显式请求，但 XL 档不给：那一档连标签排版本身
  // 都会超出帧预算，硬画只会让画面糊成一片还掉帧。
  if (!input.showAllLabels || plan.tier === 'XL') return plan
  return { ...plan, labelPolicy: 'all', labelBudget: Number.POSITIVE_INFINITY }
}

export function createGraphStageEngine(
  options: GraphStageEngineOptions = {},
): GraphStageEngine {
  const viewport = createViewportStore()
  const paletteSource: GraphPaletteSource = createGraphPaletteSource(
    options.paletteTarget ?? null,
  )
  const renderer: GraphRenderer = createCanvas2DRenderer({
    aggregateFont: () => `600 9px ${paletteSource.get().fontSans}`,
  })

  let measureContext: CanvasRenderingContext2D | null = null
  let surface: HTMLElement | null = null
  let input: StageInput | null = null
  let scene: Scene | null = null
  let size: ViewportSize = { width: 0, height: 0 }
  let ratio = 1
  let frame: number | null = null
  let alpha = 0
  let simulationEnabled = true
  let pinnedNodeId: string | null = null
  let positionVersion = 0
  let nodeIndex: { value: NodeHitIndex; version: number } | null = null
  let edgeIndex: { value: EdgeHitIndex; version: number; viewport: Viewport } | null = null
  const frameListeners = new Set<(scene: Scene) => void>()

  function requestDraw(): void {
    if (frame !== null || typeof requestAnimationFrame !== 'function') return
    frame = requestAnimationFrame(draw)
  }

  function measureLabel(text: string): number | null {
    if (measureContext === null) return null
    return measureContext.measureText(text).width
  }

  function draw(): void {
    frame = null
    const current = input
    if (current === null || size.width <= 0 || size.height <= 0) return

    const palette = paletteSource.get()
    const plan = planFor(current, viewport.get().scale)
    if (
      options.step !== undefined
      && simulationEnabled
      && plan.simulation !== 'off'
      && alpha > alphaFloor
    ) {
      options.step(current.nodes, current.edges, alpha, pinnedNodeId)
      alpha *= alphaDecay
      positionVersion += 1
      requestDraw()
    }

    if (measureContext !== null) {
      measureContext.font = `600 ${labelFont}px ${palette.fontSans}`
    }
    scene = buildScene({
      nodes: current.nodes,
      edges: current.edges,
      viewport: viewport.get(),
      size: { ...size, devicePixelRatio: ratio },
      selection: current.selection,
      hoverNodeId: current.hoverNodeId,
      keyboardFocusId: current.keyboardFocusId,
      emphasis: current.emphasis,
      filters: current.filters,
      palette,
      lod: plan,
      ...(measureContext === null
        ? {}
        : { measureLabel: (text: string) => measureLabel(text) ?? 0 }),
    })
    renderer.render(scene)
    for (const listener of [...frameListeners]) listener(scene)
  }

  function nodes(): readonly StageNode[] {
    return input?.nodes ?? []
  }

  function ensureNodeIndex(): NodeHitIndex {
    if (nodeIndex !== null && nodeIndex.version === positionVersion) {
      return nodeIndex.value
    }
    const value = createNodeHitIndex(nodes().map((node) => ({
      id: node.id,
      kind: node.kind,
      x: node.x,
      y: node.y,
      degree: node.degree,
    })))
    nodeIndex = { value, version: positionVersion }
    return value
  }

  function ensureEdgeIndex(): EdgeHitIndex | null {
    const current = input
    if (current === null || current.edges.length === 0) return null
    const now = viewport.get()
    if (
      edgeIndex !== null
      && edgeIndex.version === positionVersion
      && edgeIndex.viewport === now
    ) return edgeIndex.value

    const positions = new Map<string, GraphPoint>()
    for (const node of current.nodes) positions.set(node.id, { x: node.x, y: node.y })
    const value = createEdgeHitIndex(current.edges, positions, now, size)
    edgeIndex = { value, version: positionVersion, viewport: now }
    return value
  }

  function centerAnchor(): GraphPoint {
    return { x: size.width / 2, y: size.height / 2 }
  }

  return {
    viewport,

    attach(element: HTMLCanvasElement): void {
      renderer.mount(element)
      try {
        measureContext = element.getContext('2d')
      } catch {
        measureContext = null
      }
      paletteSource.subscribe(requestDraw)
      requestDraw()
    },

    attachSurface(element: HTMLElement | null): void {
      surface = element
    },

    focusSurface(): void {
      surface?.focus()
    },

    setSize(width: number, height: number, devicePixelRatio: number): void {
      size = { width, height }
      ratio = devicePixelRatio > 0 ? devicePixelRatio : 1
      renderer.resize(width, height, ratio)
      positionVersion += 1
      requestDraw()
    },

    setInput(next: StageInput): void {
      if (input === null || input.nodes !== next.nodes) positionVersion += 1
      input = next
      requestDraw()
    },

    setSimulationEnabled(enabled: boolean): void {
      simulationEnabled = enabled
      if (!enabled) alpha = 0
      requestDraw()
    },

    warm(next = 0.9): void {
      // 环境预热只在力导向常驻的档位生效；否则换一次筛选就会让 M/L 档整图重排，
      // 与 PERFORMANCE_BUDGET.md 里「预热后冻结」的契约冲突。
      if (
        input !== null
        && planFor(input, viewport.get().scale).simulation !== 'always-on'
      ) return
      alpha = Math.max(alpha, next)
      requestDraw()
    },

    reheat(next = 0.32): void {
      // 直接操作可以在冻结档位升温，只有 XL（力导向关闭）例外。
      if (
        input !== null
        && planFor(input, viewport.get().scale).simulation === 'off'
      ) return
      alpha = Math.max(alpha, next)
      requestDraw()
    },

    setPinnedNode(nodeId: string | null): void {
      pinnedNodeId = nodeId
    },

    invalidatePositions(): void {
      positionVersion += 1
      requestDraw()
    },

    requestDraw,

    subscribeFrame(listener: (next: Scene) => void): () => void {
      frameListeners.add(listener)
      return () => {
        frameListeners.delete(listener)
      }
    },

    size(): ViewportSize {
      return size
    },

    lastScene(): Scene | null {
      return scene
    },

    hitNode(point: GraphPoint): string | null {
      if (input === null) return null
      return hitTestNode(ensureNodeIndex(), point, viewport.get(), size)?.id ?? null
    },

    hit(point: GraphPoint): HitTarget {
      if (input === null) return { type: 'background' }
      return hitTest(
        point,
        ensureNodeIndex(),
        ensureEdgeIndex(),
        viewport.get(),
        size,
      )
    },

    screenOf(nodeId: string): GraphPoint | null {
      const node = nodes().find((item) => item.id === nodeId)
      if (node === undefined) return null
      return toScreen(node, viewport.get(), size)
    },

    pan(dx: number, dy: number): void {
      viewport.update((current) => panBy(current, dx, dy))
    },

    zoomStep(direction: number, anchor?: GraphPoint | null): void {
      viewport.update((current) => zoomByStep(
        current,
        anchor ?? centerAnchor(),
        direction,
        size,
      ))
    },

    zoomBy(factor: number, anchor: GraphPoint): void {
      viewport.update((current) => zoomAt(current, anchor, factor, size))
    },

    fit(): void {
      // computeBounds/fitToBounds 内部用 reduce：旧实现的 Math.min(...xs) 在
      // 约 65000 个参数时会抛 RangeError，而「适应画布」正好绑在那颗地雷上。
      if (computeBounds(nodes()) === null) return
      viewport.set(fitToBounds(nodes(), size, { padding: 60 }))
    },

    reset(): void {
      viewport.set({ scale: 1, x: 0, y: 0 })
    },

    focusNode(nodeId: string, minScale = 1.25): void {
      const node = nodes().find((item) => item.id === nodeId)
      if (node === undefined) return
      viewport.update((current) => {
        const scale = Math.max(current.scale, minScale)
        return { scale, x: -node.x * scale, y: -node.y * scale }
      })
    },

    ensureVisible(nodeId: string): void {
      const node = nodes().find((item) => item.id === nodeId)
      if (node === undefined || size.width <= 0) return
      const current = viewport.get()
      const screen = toScreen(node, current, size)
      const margin = 48
      if (
        screen.x >= margin && screen.x <= size.width - margin
        && screen.y >= margin && screen.y <= size.height - margin
      ) return
      viewport.set({
        scale: current.scale,
        x: -node.x * current.scale,
        y: -node.y * current.scale,
      })
    },

    dispose(): void {
      if (frame !== null && typeof cancelAnimationFrame === 'function') {
        cancelAnimationFrame(frame)
      }
      frame = null
      frameListeners.clear()
      surface = null
      paletteSource.dispose()
      renderer.dispose()
      measureContext = null
      input = null
      scene = null
      nodeIndex = null
      edgeIndex = null
    },
  }
}
