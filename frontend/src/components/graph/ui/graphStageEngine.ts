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
  fitLabelBudgetToViewport,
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
const alphaDecay = 0.94
// 只限制布局模拟；拖拽、缩放的重绘仍由 requestAnimationFrame 合并调度。
const simulationFrameInterval = 1000 / 60
const labelFont = 11

function planFor(input: StageInput, scale: number, size: ViewportSize): LodPlan {
  const plan = resolveLodPlan({ nodeCount: input.nodes.length, scale })
  // 「始终显示标签」是用户的显式请求，但 XL 档不给：那一档连标签排版本身
  // 都会超出帧预算，硬画只会让画面糊成一片还掉帧。
  if (!input.showAllLabels || plan.tier === 'XL') {
    return fitLabelBudgetToViewport(plan, size.width, size.height)
  }
  return { ...plan, labelPolicy: 'all', labelBudget: Number.POSITIVE_INFINITY }
}

class DefaultGraphStageEngine implements GraphStageEngine {
  readonly viewport = createViewportStore()

  private readonly options: GraphStageEngineOptions
  private readonly paletteSource: GraphPaletteSource
  private readonly renderer: GraphRenderer
  private readonly unsubscribeViewport: () => void
  private readonly frameListeners = new Set<(scene: Scene) => void>()
  private measureContext: CanvasRenderingContext2D | null = null
  private surface: HTMLElement | null = null
  private input: StageInput | null = null
  private scene: Scene | null = null
  private viewportSize: ViewportSize = { width: 0, height: 0 }
  private ratio = 1
  private frame: number | null = null
  private simulationTimer: ReturnType<typeof setTimeout> | null = null
  private nextSimulationStepAt = 0
  private alpha = 0
  private simulationEnabled = true
  private pinnedNodeId: string | null = null
  private positionVersion = 0
  private nodeIndex: { value: NodeHitIndex; version: number } | null = null
  private edgeIndex: { value: EdgeHitIndex; version: number; viewport: Viewport } | null = null

  constructor(options: GraphStageEngineOptions) {
    this.options = options
    this.paletteSource = createGraphPaletteSource(options.paletteTarget ?? null)
    this.renderer = createCanvas2DRenderer({
      aggregateFont: () => `600 9px ${this.paletteSource.get().fontSans}`,
    })
    // 视口不进入 React，但这不等于视口变化可以不重绘。此前 pan 只更新 store，
    // 布局模拟仍在运行时会“碰巧”被下一次模拟帧带着刷新；模拟收敛或 M/L 档冻结后，
    // 拖动空白处则完全没有绘制帧，视觉上就像画布卡住后突然跳动。
    // 在引擎内部订阅 store，让 pan / zoom / fit 都走同一个 rAF 合并器。
    this.unsubscribeViewport = this.viewport.subscribe(this.requestDraw)
  }

  requestDraw = (): void => {
    if (this.frame !== null || typeof requestAnimationFrame !== 'function') return
    this.frame = requestAnimationFrame(this.draw)
  }

  private readonly scheduleSimulationDraw = (delay: number): void => {
    if (this.simulationTimer !== null) return
    this.simulationTimer = setTimeout(() => {
      this.simulationTimer = null
      this.requestDraw()
    }, Math.max(0, delay))
  }

  private readonly draw = (timestamp = 0): void => {
    this.frame = null
    const current = this.input
    if (
      current === null
      || this.viewportSize.width <= 0
      || this.viewportSize.height <= 0
    ) return

    const palette = this.paletteSource.get()
    const plan = planFor(current, this.viewport.get().scale, this.viewportSize)
    if (this.shouldStep(plan) && timestamp >= this.nextSimulationStepAt) {
      this.options.step?.(current.nodes, current.edges, this.alpha, this.pinnedNodeId)
      this.alpha *= alphaDecay
      this.positionVersion += 1
      this.nextSimulationStepAt = timestamp + simulationFrameInterval
    }
    if (this.shouldStep(plan)) {
      this.scheduleSimulationDraw(this.nextSimulationStepAt - timestamp)
    }

    if (this.measureContext !== null) {
      this.measureContext.font = `600 ${labelFont}px ${palette.fontSans}`
    }
    this.scene = buildScene({
      nodes: current.nodes,
      edges: current.edges,
      viewport: this.viewport.get(),
      size: { ...this.viewportSize, devicePixelRatio: this.ratio },
      selection: current.selection,
      hoverNodeId: current.hoverNodeId,
      keyboardFocusId: current.keyboardFocusId,
      emphasis: current.emphasis,
      filters: current.filters,
      palette,
      lod: plan,
      ...(this.measureContext === null
        ? {}
        : { measureLabel: (text: string) => this.measureLabel(text) ?? 0 }),
    })
    this.renderer.render(this.scene)
    for (const listener of [...this.frameListeners]) listener(this.scene)
  }

  private shouldStep(plan: LodPlan): boolean {
    return this.options.step !== undefined
      && this.simulationEnabled
      && plan.simulation !== 'off'
      && this.alpha > alphaFloor
  }

  private measureLabel(text: string): number | null {
    return this.measureContext?.measureText(text).width ?? null
  }

  private nodes(): readonly StageNode[] {
    return this.input?.nodes ?? []
  }

  private ensureNodeIndex(): NodeHitIndex {
    if (this.nodeIndex?.version === this.positionVersion) return this.nodeIndex.value
    const value = createNodeHitIndex(this.nodes().map((node) => ({
      id: node.id,
      kind: node.kind,
      x: node.x,
      y: node.y,
      degree: node.degree,
    })))
    this.nodeIndex = { value, version: this.positionVersion }
    return value
  }

  private ensureEdgeIndex(): EdgeHitIndex | null {
    const current = this.input
    if (current === null || current.edges.length === 0) return null
    const now = this.viewport.get()
    if (
      this.edgeIndex?.version === this.positionVersion
      && this.edgeIndex.viewport === now
    ) return this.edgeIndex.value

    const positions = new Map<string, GraphPoint>()
    for (const node of current.nodes) positions.set(node.id, { x: node.x, y: node.y })
    const value = createEdgeHitIndex(
      current.edges,
      positions,
      now,
      this.viewportSize,
    )
    this.edgeIndex = { value, version: this.positionVersion, viewport: now }
    return value
  }

  private centerAnchor(): GraphPoint {
    return { x: this.viewportSize.width / 2, y: this.viewportSize.height / 2 }
  }

  attach(element: HTMLCanvasElement): void {
    this.renderer.mount(element)
    try {
      this.measureContext = element.getContext('2d')
    } catch {
      this.measureContext = null
    }
    this.paletteSource.subscribe(this.requestDraw)
    this.requestDraw()
  }

  attachSurface(element: HTMLElement | null): void {
    this.surface = element
  }

  focusSurface(): void {
    this.surface?.focus()
  }

  setSize(width: number, height: number, devicePixelRatio: number): void {
    this.viewportSize = { width, height }
    this.ratio = devicePixelRatio > 0 ? devicePixelRatio : 1
    this.renderer.resize(width, height, this.ratio)
    this.positionVersion += 1
    this.requestDraw()
  }

  setInput(next: StageInput): void {
    if (this.input === null || this.input.nodes !== next.nodes) this.positionVersion += 1
    this.input = next
    this.requestDraw()
  }

  setSimulationEnabled(enabled: boolean): void {
    this.simulationEnabled = enabled
    if (!enabled) {
      this.alpha = 0
      if (this.simulationTimer !== null) clearTimeout(this.simulationTimer)
      this.simulationTimer = null
    }
    this.nextSimulationStepAt = 0
    this.requestDraw()
  }

  warm(next = 0.9): void {
    // 环境预热只在力导向常驻的档位生效；否则换一次筛选就会让 M/L 档整图重排。
    if (
      this.input !== null
      && planFor(this.input, this.viewport.get().scale, this.viewportSize).simulation !== 'always-on'
    ) return
    this.alpha = Math.max(this.alpha, next)
    this.nextSimulationStepAt = 0
    this.requestDraw()
  }

  reheat(next = 0.32): void {
    // 直接操作可以在冻结档位升温，只有 XL（力导向关闭）例外。
    if (
      this.input !== null
      && planFor(this.input, this.viewport.get().scale, this.viewportSize).simulation === 'off'
    ) return
    this.alpha = Math.max(this.alpha, next)
    this.nextSimulationStepAt = 0
    this.requestDraw()
  }

  setPinnedNode(nodeId: string | null): void {
    this.pinnedNodeId = nodeId
  }

  invalidatePositions(): void {
    this.positionVersion += 1
    this.requestDraw()
  }

  subscribeFrame(listener: (next: Scene) => void): () => void {
    this.frameListeners.add(listener)
    return () => this.frameListeners.delete(listener)
  }

  size(): ViewportSize {
    return this.viewportSize
  }

  lastScene(): Scene | null {
    return this.scene
  }

  hitNode(point: GraphPoint): string | null {
    if (this.input === null) return null
    return hitTestNode(
      this.ensureNodeIndex(),
      point,
      this.viewport.get(),
      this.viewportSize,
    )?.id ?? null
  }

  hit(point: GraphPoint): HitTarget {
    if (this.input === null) return { type: 'background' }
    return hitTest(
      point,
      this.ensureNodeIndex(),
      this.ensureEdgeIndex(),
      this.viewport.get(),
      this.viewportSize,
    )
  }

  screenOf(nodeId: string): GraphPoint | null {
    const node = this.nodes().find((item) => item.id === nodeId)
    return node === undefined
      ? null
      : toScreen(node, this.viewport.get(), this.viewportSize)
  }

  pan(dx: number, dy: number): void {
    this.viewport.update((current) => panBy(current, dx, dy))
  }

  zoomStep(direction: number, anchor?: GraphPoint | null): void {
    this.viewport.update((current) => zoomByStep(
      current,
      anchor ?? this.centerAnchor(),
      direction,
      this.viewportSize,
    ))
  }

  zoomBy(factor: number, anchor: GraphPoint): void {
    this.viewport.update((current) => zoomAt(
      current,
      anchor,
      factor,
      this.viewportSize,
    ))
  }

  fit(): void {
    if (computeBounds(this.nodes()) === null) return
    this.viewport.set(fitToBounds(this.nodes(), this.viewportSize, { padding: 60 }))
  }

  reset(): void {
    this.viewport.set({ scale: 1, x: 0, y: 0 })
  }

  focusNode(nodeId: string, minScale = 1.25): void {
    const node = this.nodes().find((item) => item.id === nodeId)
    if (node === undefined) return
    this.viewport.update((current) => {
      const scale = Math.max(current.scale, minScale)
      return { scale, x: -node.x * scale, y: -node.y * scale }
    })
  }

  ensureVisible(nodeId: string): void {
    const node = this.nodes().find((item) => item.id === nodeId)
    if (node === undefined || this.viewportSize.width <= 0) return
    const current = this.viewport.get()
    const screen = toScreen(node, current, this.viewportSize)
    const margin = 48
    if (
      screen.x >= margin && screen.x <= this.viewportSize.width - margin
      && screen.y >= margin && screen.y <= this.viewportSize.height - margin
    ) return
    this.viewport.set({
      scale: current.scale,
      x: -node.x * current.scale,
      y: -node.y * current.scale,
    })
  }

  dispose(): void {
    if (this.frame !== null && typeof cancelAnimationFrame === 'function') {
      cancelAnimationFrame(this.frame)
    }
    this.frame = null
    if (this.simulationTimer !== null) clearTimeout(this.simulationTimer)
    this.simulationTimer = null
    this.frameListeners.clear()
    this.unsubscribeViewport()
    this.surface = null
    this.paletteSource.dispose()
    this.renderer.dispose()
    this.measureContext = null
    this.input = null
    this.scene = null
    this.nodeIndex = null
    this.edgeIndex = null
  }
}

export function createGraphStageEngine(
  options: GraphStageEngineOptions = {},
): GraphStageEngine {
  return new DefaultGraphStageEngine(options)
}
