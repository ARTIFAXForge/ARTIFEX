import {
  useCallback,
  useEffect,
  useMemo,
  useRef,
  useState,
  type PointerEvent as ReactPointerEvent,
  type KeyboardEvent as ReactKeyboardEvent,
  type ReactNode,
} from 'react'
import {
  Network,
  Target,
  X,
} from 'lucide-react'
import {
  applyGraphFilters,
  buildGraphModel,
  buildProgressiveGraph,
  emptyGraphFilters,
  getGraphEdgePresentation,
  getGraphNodeRadius,
  graphNodeKindLabels,
  graphRelationLabels,
  layoutEgoGraph,
  layoutGraph,
  layoutLayeredGraph,
  type GraphFilters,
  type GraphPoint,
  type GraphViewEdge,
  type GraphViewNode,
} from './graphModel'
import {
  graphAxisTokenIndex,
  graphAxisValue,
  graphAxisValues,
  jobLevelLabels,
  skillCategoryLabels,
  type GraphExplorerView,
} from './graphAxis'
import { getGraphNodeDetail } from './graphDetails'
import {
  graphDistanceToSegment,
  graphLabelBox,
  graphLabelBoxesOverlap,
  initializeSimulationNodes,
  stepGraphSimulation,
  warmGraphSimulation,
  type GraphLabelBox,
  type SimulationNode,
} from './graphSimulation'
import type { GraphSnapshotExport } from './types'
import './GraphCanvas.css'

const defaultCanvasWidth = 1100
const defaultCanvasHeight = 700
const minZoom = 0.65
// 密集图谱需要更高倍率来区分相邻节点；保留 800% 安全上限，避免无限放大造成失去画布定位。
const maxZoom = 8
const zoomStep = 0.15

const hopOptions = [1, 2, 3] as const
const denseOverviewLabelLimit = 48
const denseOverviewNodeLimit = 180
const detailOpenDelayMs = 280

type CanvasSize = {
  width: number
  height: number
}

type CanvasViewport = {
  scale: number
  x: number
  y: number
}

type CanvasDrag = {
  pointerId: number
  clientX: number
  clientY: number
  panX: number
  panY: number
}

type NodeDrag = {
  pointerId: number
  nodeId: string
  clientX: number
  clientY: number
  pointX: number
  pointY: number
}

function toggleInSet<T>(set: Set<T>, value: T): Set<T> {
  const next = new Set(set)
  if (next.has(value)) next.delete(value)
  else next.add(value)
  return next
}

function canvasNodeLabel(node: GraphViewNode): string {
  const characters = Array.from(node.label)
  const limit = node.kind === 'Evidence' ? 14 : 20
  return characters.length > limit
    ? `${characters.slice(0, limit).join('')}…`
    : node.label
}

type FilterMenuKey = 'kinds' | 'relations' | 'skills' | 'levels'

function FilterMenu({
  id,
  title,
  summary,
  open,
  onToggle,
  children,
}: {
  id: string
  title: string
  summary: string
  open: boolean
  onToggle: (button: HTMLButtonElement) => void
  children: ReactNode
}): ReactNode {
  return (
    <div className={`graph-canvas__filter-menu${open ? ' is-open' : ''}`}>
      <button
        type="button"
        className="graph-canvas__filter-trigger"
        aria-expanded={open}
        aria-controls={id}
        aria-haspopup="true"
        onClick={(event) => onToggle(event.currentTarget)}
      >
        <span>{title}</span>
        <small>{summary}</small>
        <span className="graph-canvas__chevron" aria-hidden="true">⌄</span>
      </button>
      {open && (
        <fieldset id={id} className="graph-canvas__filter-panel">
          <legend>{title}</legend>
          {children}
        </fieldset>
      )}
    </div>
  )
}

function canvasToken(name: string, fallback: string): string {
  if (typeof document === 'undefined') return fallback
  const value = getComputedStyle(document.documentElement)
    .getPropertyValue(name)
    .trim()
  return value || fallback
}

function drawCanvasLabel(
  context: CanvasRenderingContext2D,
  info: GraphViewNode,
  screenX: number,
  screenY: number,
  radius: number,
  labelBoxes: GraphLabelBox[],
  colors: { surface: string; ink: string; font: string },
  force = false,
): void {
  const text = canvasNodeLabel(info)
  context.font = `600 11px ${colors.font}`
  const width = Math.ceil(context.measureText(text).width)
  const x = screenX + radius + 5
  const y = screenY - 8
  const box = graphLabelBox(x, y, width)
  if (!force && graphLabelBoxesOverlap(box, labelBoxes)) return
  labelBoxes.push(box)
  context.fillStyle = colors.surface
  context.fillRect(box.left, box.top, box.right - box.left, box.bottom - box.top)
  context.fillStyle = colors.ink
  context.fillText(text, x, y)
}

/**
 * Canvas-only visual renderer. React keeps the semantic SVG layer below for
 * keyboard and screen-reader access, while this function paints the dense
 * graph without updating hundreds of SVG nodes on every animation frame.
 */
function drawCanvasGraph(
  canvas: HTMLCanvasElement,
  state: CanvasDrawState,
): void {
  const context = canvas.getContext('2d')
  if (!context || state.width <= 0 || state.height <= 0) return

  const colors = {
    edge: canvasToken('--n-300', '#777777'),
    edgeMuted: canvasToken('--n-200', '#666666'),
    edgeFocus: canvasToken('--graph-highlight', '#315f9d'),
    ink: canvasToken('--n-800', '#303030'),
    surface: canvasToken('--graph-surface-dock', '#ffffff'),
    selected: canvasToken('--graph-selected', '#1f714b'),
    muted: canvasToken('--graph-muted', '#a1a1a1'),
    focusRing: canvasToken('--graph-highlight', '#315f9d'),
    nodeJob: canvasToken('--graph-job', '#c68a35'),
    nodeField: canvasToken('--graph-field', '#4f83c2'),
    nodeSkill: canvasToken('--graph-skill', '#2da6a2'),
    nodeEvidence: canvasToken('--graph-evidence', '#7a8490'),
    nodeSource: canvasToken('--graph-source', '#936cbd'),
    nodeUnknown: canvasToken('--graph-unknown', '#a46767'),
    ring: canvasToken('--n-150', '#dddddd'),
    font: canvasToken('--artifex-font-sans', 'system-ui'),
    mono: canvasToken('--artifex-font-mono', 'ui-monospace'),
  }
  const nodeColors: Record<string, string> = {
    Job: colors.nodeJob,
    Field: colors.nodeField,
    Skill: colors.nodeSkill,
    Evidence: colors.nodeEvidence,
    Source: colors.nodeSource,
    Unknown: colors.nodeUnknown,
  }
  const nodeById = new Map(state.nodes.map((node) => [node.id, node]))
  const centerX = state.width / 2 + state.viewport.x
  const centerY = state.height / 2 + state.viewport.y
  const toScreen = (node: SimulationNode) => ({
    x: centerX + node.x * state.viewport.scale,
    y: centerY + node.y * state.viewport.scale,
  })
  const selectedNode = state.selectedNodeId
    ? nodeById.get(state.selectedNodeId) ?? null
    : null
  const connectedIds = new Set<string>()
  if (selectedNode) connectedIds.add(selectedNode.id)
  if (selectedNode) {
    for (const edge of state.edges) {
      if (edge.source === selectedNode.id) connectedIds.add(edge.target)
      if (edge.target === selectedNode.id) connectedIds.add(edge.source)
    }
  }
  const labelBoxes: GraphLabelBox[] = []
  const search = state.search.trim().toLocaleLowerCase('zh-CN')
  const selectedEdge = state.selectedEdgeId
    ? state.edges.find((edge) => edge.id === state.selectedEdgeId) ?? null
    : null

  context.save()
  context.setTransform(state.devicePixelRatio, 0, 0, state.devicePixelRatio, 0, 0)
  context.clearRect(0, 0, state.width, state.height)
  context.lineCap = 'round'

  if (state.ringRadii.length > 0) {
    context.save()
    context.setLineDash([3, 5])
    context.strokeStyle = colors.ring
    context.lineWidth = 1
    for (const radius of state.ringRadii) {
      context.beginPath()
      context.arc(centerX, centerY, radius * state.viewport.scale, 0, Math.PI * 2)
      context.stroke()
    }
    context.restore()
  }

  for (const edge of state.edges) {
    const source = nodeById.get(edge.source)
    const target = nodeById.get(edge.target)
    if (!source || !target) continue
    const sourceScreen = toScreen(source)
    const targetScreen = toScreen(target)
    const touchesPivot = Boolean(
      state.activePivotId
      && (edge.source === state.activePivotId || edge.target === state.activePivotId),
    )
    const isSelected = selectedEdge?.id === edge.id
    const isConnected = Boolean(
      selectedNode
      && (edge.source === selectedNode.id || edge.target === selectedNode.id),
    )
    const isFocused = isSelected || isConnected || touchesPivot
    const isMuted = Boolean((selectedNode || selectedEdge) && !isFocused)
    context.globalAlpha = isSelected ? 0.98 : isConnected ? 0.94 : touchesPivot ? 0.76 : isMuted ? 0.055 : 0.22
    context.strokeStyle = isSelected || isConnected
      ? colors.edgeFocus
      : isMuted
        ? colors.edgeMuted
        : colors.edge
    context.lineWidth = isSelected ? 2.5 : isConnected ? 1.8 : touchesPivot ? 1.45 : 0.75
    context.beginPath()
    context.moveTo(sourceScreen.x, sourceScreen.y)
    context.lineTo(targetScreen.x, targetScreen.y)
    context.stroke()

    if (isSelected || (isConnected && state.viewport.scale > 0.95)) {
      const label = graphRelationLabels[edge.relType] ?? edge.relType
      context.font = `10px ${colors.mono}`
      const labelWidth = Math.ceil(context.measureText(label).width)
      const labelX = (sourceScreen.x + targetScreen.x) / 2
      const labelY = (sourceScreen.y + targetScreen.y) / 2
      context.globalAlpha = 0.94
      context.fillStyle = colors.surface
      context.fillRect(labelX - labelWidth / 2 - 3, labelY - 10, labelWidth + 6, 14)
      context.fillStyle = colors.ink
      context.fillText(label, labelX - labelWidth / 2, labelY)
    }
  }

  for (const node of state.nodes) {
    const info = state.nodeInfoById.get(node.id)
    if (!info) continue
    const screen = toScreen(node)
    if (
      screen.x < -60
      || screen.x > state.width + 60
      || screen.y < -60
      || screen.y > state.height + 60
    ) continue
    const radius = Math.max(3.5, node.radius * Math.sqrt(state.viewport.scale))
    const isSelected = state.selectedNodeId === node.id
    const isConnected = connectedIds.has(node.id)
    const isSearchMatch = Boolean(search && info.searchText.includes(search))
    const isDimmed = Boolean(
      (selectedNode && !isConnected)
      || (selectedEdge && !isConnected && node.id !== selectedEdge.source && node.id !== selectedEdge.target)
      || (search && !isSearchMatch),
    )
    context.globalAlpha = isDimmed ? 0.22 : 1
    context.beginPath()
    context.arc(screen.x, screen.y, radius, 0, Math.PI * 2)
    const axisValue = state.effectiveColorMode === 'kind'
      ? null
      : graphAxisValue(info, state.effectiveColorMode)
    const axisIndex = axisValue ? graphAxisTokenIndex(axisValue, [...state.axisValues]) : 0
    const axisColor = axisIndex > 0
      ? canvasToken(`--graph-axis-${axisIndex}`, nodeColors[info.kind] ?? colors.nodeUnknown)
      : nodeColors[info.kind] ?? colors.nodeUnknown
    context.fillStyle = isSelected ? colors.selected : isDimmed ? colors.muted : axisColor
    context.fill()
    context.lineWidth = isSelected ? 2.6 : isSearchMatch ? 2.4 : isConnected ? 1.9 : 0.9
    context.strokeStyle = isSelected || isConnected
      ? colors.focusRing
      : colors.surface
    context.stroke()
    if (state.expandableNodeIds.has(node.id)) {
      context.globalAlpha = isDimmed ? 0.18 : 0.8
      context.setLineDash(state.expandedNodeIds.has(node.id) ? [] : [2, 2])
      context.beginPath()
      context.arc(screen.x, screen.y, radius + 5, 0, Math.PI * 2)
      context.strokeStyle = state.expandedNodeIds.has(node.id) ? colors.focusRing : colors.edge
      context.lineWidth = 1
      context.stroke()
      context.setLineDash([])
    }
    context.globalAlpha = 1

    const showLabel = info.kind !== 'Evidence' && (
      state.showAllLabels
      || isSelected
      || isConnected
      || isSearchMatch
      || info.kind === 'Field'
      || (info.kind === 'Job' && state.viewport.scale >= 0.9)
      || state.viewport.scale >= 1.35
      || (!state.overviewLabelsCollapsed && !state.isDenseOverview)
      || state.overviewHubLabelIds.has(node.id)
      || node.id === state.hoveredNodeId
    )
    if (showLabel && !isDimmed) {
      drawCanvasLabel(
        context,
        info,
        screen.x,
        screen.y - radius,
        radius,
        labelBoxes,
        colors,
        Boolean(isSelected || isSearchMatch || node.id === state.hoveredNodeId),
      )
    }
  }
  context.globalAlpha = 1
  context.restore()
}

export type GraphCanvasProps = {
  snapshot: GraphSnapshotExport
  colorMode?: GraphExplorerView | 'kind'
  /** 外部下钻列表请求画布定位并高亮的节点；不自动打开详情面板。 */
  focusNodeId?: string | null
  progressiveDisclosure?: boolean
  allowDisclosureModeSwitch?: boolean
  allowColorModeSwitch?: boolean
  /** 仅由沉浸式承载层补充的操作提示，避免在实时下钻页误报退出快捷键。 */
  immersiveHint?: string
  onActiveNodeChange?: (node: GraphViewNode | null) => void
  /** 返回 true 表示宿主已接管路由；否则保留链接自身的可导航 href。 */
  onDrillDownNode?: (node: GraphViewNode) => boolean | void
}

type CanvasInteraction = {
  mode: 'node' | 'pan'
  pointerId: number
  startX: number
  startY: number
  originX: number
  originY: number
  nodeId: string | null
  moved: boolean
}

type CanvasDrawState = {
  width: number
  height: number
  devicePixelRatio: number
  viewport: CanvasViewport
  nodes: readonly SimulationNode[]
  edges: readonly GraphViewEdge[]
  nodeInfoById: ReadonlyMap<string, GraphViewNode>
  selectedNodeId: string | null
  selectedEdgeId: string | null
  hoveredNodeId: string | null
  activePivotId: string | null
  search: string
  showAllLabels: boolean
  isProgressiveDisclosure: boolean
  isEgo: boolean
  isDenseOverview: boolean
  overviewLabelsCollapsed: boolean
  overviewHubLabelIds: ReadonlySet<string>
  hops: ReadonlyMap<string, number> | null
  ringRadii: readonly number[]
  expandableNodeIds: ReadonlySet<string>
  expandedNodeIds: ReadonlySet<string>
  draggingNodeId: string | null
  effectiveColorMode: GraphExplorerView | 'kind'
  axisValues: readonly string[]
}

type GraphDisclosureMode = 'overview' | 'progressive'

/**
 * 快照图谱画布。
 *
 * 交互沿用大图探索的通行范式：先定支点，再显示它周围的上下文，再按需扩大跳数
 * （search → show context → expand on demand）。支点视图用 ego 径向布局，跳数
 * 同时映射到半径与视觉强度；没有支点时退回力导向总览。
 *
 * 数据全部来自 GET /graphs/snapshots/{id}/export，界面不推导任何服务端没有
 * 返回的关系；被过滤或无法关联的部分都会明确计数告知。
 */
export function GraphCanvas({
  snapshot,
  colorMode = 'kind',
  focusNodeId = null,
  progressiveDisclosure = false,
  allowDisclosureModeSwitch = false,
  allowColorModeSwitch = false,
  immersiveHint,
  onActiveNodeChange,
  onDrillDownNode,
}: GraphCanvasProps): ReactNode {
  const model = useMemo(() => buildGraphModel(snapshot), [snapshot])
  const modelNodeById = useMemo(
    () => new Map(model.nodes.map((node) => [node.id, node])),
    [model.nodes],
  )
  const [disclosureMode, setDisclosureMode] = useState<GraphDisclosureMode>(
    progressiveDisclosure ? 'progressive' : 'overview',
  )
  const [selectedColorMode, setSelectedColorMode] = useState<GraphExplorerView>(
    colorMode === 'kind' ? 'technology' : colorMode,
  )
  const isProgressiveDisclosure = allowDisclosureModeSwitch
    ? disclosureMode === 'progressive'
    : progressiveDisclosure
  const effectiveColorMode = allowColorModeSwitch ? selectedColorMode : colorMode
  const axisValues = useMemo(
    () => effectiveColorMode === 'kind'
      ? []
      : graphAxisValues(model.nodes, effectiveColorMode),
    [effectiveColorMode, model.nodes],
  )
  const [filters, setFilters] = useState<GraphFilters>(() => emptyGraphFilters(model))
  const [pivotId, setPivotId] = useState<string | null>(null)
  const [expandedNodeIds, setExpandedNodeIds] = useState<Set<string>>(() => new Set())
  const [maxHops, setMaxHops] = useState<number>(2)
  const [detailId, setDetailId] = useState<string | null>(null)
  const [selectedEdgeId, setSelectedEdgeId] = useState<string | null>(null)
  const [view, setView] = useState<'graph' | 'table'>('graph')
  const [keyboardNodeId, setKeyboardNodeId] = useState<string | null>(null)
  const [selectedNodeId, setSelectedNodeId] = useState<string | null>(null)
  const [showAllLabels, setShowAllLabels] = useState(false)
  const [isSimulationPaused, setIsSimulationPaused] = useState(false)
  const [prefersReducedMotion, setPrefersReducedMotion] = useState(() => (
    typeof window !== 'undefined'
      && typeof window.matchMedia === 'function'
      && window.matchMedia('(prefers-reduced-motion: reduce)').matches
  ))
  const [activeFilterMenu, setActiveFilterMenu] =
    useState<FilterMenuKey | null>(null)
  const filterDockRef = useRef<HTMLDivElement>(null)
  const stageRef = useRef<HTMLDivElement>(null)
  const filterTriggerRef = useRef<HTMLButtonElement | null>(null)
  const detailReturnFocusRef = useRef<SVGCircleElement | null>(null)
  const detailTimerRef = useRef<number | null>(null)
  const lastExternalFocusIdRef = useRef<string | null>(null)
  const inspectorRef = useRef<HTMLElement>(null)
  const nodeElementRefs = useRef(new Map<string, SVGCircleElement>())
  const canvasRef = useRef<HTMLCanvasElement>(null)
  const canvasInteractionRef = useRef<CanvasInteraction | null>(null)
  const simulationNodesRef = useRef<SimulationNode[]>([])
  const simulationEdgesRef = useRef<GraphViewEdge[]>([])
  const simulationAlphaRef = useRef(0)
  const simulationRunningRef = useRef(true)
  const simulationFrameRef = useRef<number | null>(null)
  const canvasDevicePixelRatioRef = useRef(1)
  const drawStateRef = useRef<CanvasDrawState | null>(null)
  const dragRef = useRef<CanvasDrag | null>(null)
  const nodeDragRef = useRef<NodeDrag | null>(null)
  const suppressNextNodeClickRef = useRef(false)
  const svgRef = useRef<SVGSVGElement>(null)
  const [manualPositionState, setManualPositionState] = useState<{
    layout: Map<string, GraphPoint>
    positions: Map<string, GraphPoint>
  }>(() => ({ layout: new Map(), positions: new Map() }))
  const [canvasSize, setCanvasSize] = useState<CanvasSize>({
    width: defaultCanvasWidth,
    height: defaultCanvasHeight,
  })
  const [viewport, setViewport] = useState<CanvasViewport>({
    scale: 1,
    x: 0,
    y: 0,
  })
  const [isPanning, setIsPanning] = useState(false)
  const [hoveredNodeId, setHoveredNodeId] = useState<string | null>(null)
  const [draggingNodeId, setDraggingNodeId] = useState<string | null>(null)

  const canvasWidth = canvasSize.width
  const canvasHeight = canvasSize.height

  useEffect(() => {
    const initialStage = stageRef.current
    if (!initialStage || typeof ResizeObserver === 'undefined') return

    function updateCanvasSize() {
      const stage = stageRef.current
      if (!stage) return
      const rect = stage.getBoundingClientRect()
      const width = Math.round(rect.width)
      const height = Math.round(rect.height)
      if (width < 1 || height < 1) return
      setCanvasSize((current) => (
        current.width === width && current.height === height
          ? current
          : { width, height }
      ))
    }

    updateCanvasSize()
    const observer = new ResizeObserver(updateCanvasSize)
    observer.observe(initialStage)
    return () => observer.disconnect()
  }, [])

  useEffect(() => {
    if (typeof window === 'undefined' || typeof window.matchMedia !== 'function') return
    const media = window.matchMedia('(prefers-reduced-motion: reduce)')
    const handleChange = (event: MediaQueryListEvent) => {
      setPrefersReducedMotion(event.matches)
    }
    media.addEventListener?.('change', handleChange)
    return () => media.removeEventListener?.('change', handleChange)
  }, [])

  const requestCanvasDraw = useCallback(() => {
    if (typeof window === 'undefined' || simulationFrameRef.current !== null) return
    simulationFrameRef.current = window.requestAnimationFrame(() => {
      simulationFrameRef.current = null
      const canvas = canvasRef.current
      const state = drawStateRef.current
      if (!canvas || !state) return
      if (
        simulationRunningRef.current
        && simulationAlphaRef.current > 0.008
        && state.nodes.length > 0
      ) {
        stepGraphSimulation(
          simulationNodesRef.current,
          simulationEdgesRef.current,
          simulationAlphaRef.current,
          canvasInteractionRef.current?.nodeId ?? null,
        )
        simulationAlphaRef.current *= 0.986
        requestCanvasDraw()
      }
      drawCanvasGraph(canvas, state)
    })
  }, [])

  const warmCanvasSimulation = useCallback((alpha = 0.9) => {
    if (prefersReducedMotion || isSimulationPaused) {
      simulationAlphaRef.current = 0
      requestCanvasDraw()
      return
    }
    simulationAlphaRef.current = Math.max(simulationAlphaRef.current, alpha)
    requestCanvasDraw()
  }, [isSimulationPaused, prefersReducedMotion, requestCanvasDraw])

  useEffect(() => {
    simulationRunningRef.current = !prefersReducedMotion && !isSimulationPaused
    if (!simulationRunningRef.current) simulationAlphaRef.current = 0
    requestCanvasDraw()
  }, [isSimulationPaused, prefersReducedMotion, requestCanvasDraw])

  function cancelScheduledDetail() {
    if (detailTimerRef.current === null) return
    window.clearTimeout(detailTimerRef.current)
    detailTimerRef.current = null
  }

  function scheduleDetail(nodeId: string, trigger: SVGCircleElement | null) {
    // 留出一个短暂的双击窗口，避免第一击先打开停靠面板并重排画布，
    // 使第二击落在另一个节点上。dblclick 的 focusPivot 会取消该任务。
    cancelScheduledDetail()
    detailTimerRef.current = window.setTimeout(() => {
      detailTimerRef.current = null
      openDetail(nodeId, trigger)
    }, detailOpenDelayMs)
  }

  useEffect(() => () => {
    cancelScheduledDetail()
  }, [])

  function openDetail(nodeId: string, trigger: SVGCircleElement | null) {
    cancelScheduledDetail()
    setSelectedNodeId(nodeId)
    setSelectedEdgeId(null)
    onActiveNodeChange?.(modelNodeById.get(nodeId) ?? null)
    detailReturnFocusRef.current = trigger
    setDetailId(nodeId)
  }

  function openEdgeDetail(edgeId: string) {
    cancelScheduledDetail()
    setSelectedNodeId(null)
    setSelectedEdgeId(edgeId)
    setDetailId(null)
    onActiveNodeChange?.(null)
    canvasRef.current?.focus()
  }

  function closeDetail() {
    cancelScheduledDetail()
    const returnTarget = detailReturnFocusRef.current
    setDetailId(null)
    setSelectedEdgeId(null)
    if (returnTarget?.isConnected) returnTarget.focus()
  }

  function clearGraphSelection() {
    cancelScheduledDetail()
    setSelectedNodeId(null)
    setSelectedEdgeId(null)
    setDetailId(null)
    setPivotId(null)
    setExpandedNodeIds(new Set())
    setHoveredNodeId(null)
    setMaxHops(2)
    onActiveNodeChange?.(null)
  }

  function changeDisclosureMode(nextMode: GraphDisclosureMode) {
    if (nextMode === disclosureMode) return
    clearGraphSelection()
    setDisclosureMode(nextMode)
    setActiveFilterMenu(null)
    setKeyboardNodeId(null)
    setViewport({ scale: 1, x: 0, y: 0 })
    setManualPositionState({ layout: new Map(), positions: new Map() })
  }

  function focusPivot(nodeId: string, canToggleProgressive = false) {
    cancelScheduledDetail()
    if (isProgressiveDisclosure) {
      if (!canToggleProgressive) return
      const isExpanded = expandedNodeIds.has(nodeId)
      setSelectedNodeId(nodeId)
      setSelectedEdgeId(null)
      onActiveNodeChange?.(modelNodeById.get(nodeId) ?? null)
      setDetailId(null)
      setExpandedNodeIds((current) => {
        const next = new Set(current)
        if (isExpanded) next.delete(nodeId)
        else next.add(nodeId)
        return next
      })
      setPivotId(isExpanded ? null : nodeId)
      setFilters((current) => (
        current.search ? { ...current, search: '' } : current
      ))
      return
    }

    if (pivotId === nodeId) {
      clearGraphSelection()
      return
    }
    setSelectedNodeId(nodeId)
    onActiveNodeChange?.(modelNodeById.get(nodeId) ?? null)
    setDetailId(null)
    setPivotId(nodeId)
    setMaxHops(2)
    // 搜索负责定位节点；设为支点后必须恢复完整数据，才能展开它的真实邻居。
    setFilters((current) => (
      current.search ? { ...current, search: '' } : current
    ))
  }

  const available = useMemo(() => {
    const kinds = [...new Set(model.nodes.map((node) => node.kind))]
    const relTypes = [...new Set(model.edges.map((edge) => edge.relType))]
    const skillCategories = [...new Set(
      model.nodes.flatMap((node) => (node.skillCategory ? [node.skillCategory] : [])),
    )].sort()
    const levelOrder = Object.keys(jobLevelLabels)
    const jobLevels = [...new Set(
      model.nodes.flatMap((node) => (node.jobLevel ? [node.jobLevel] : [])),
    )].sort((a, b) => levelOrder.indexOf(a) - levelOrder.indexOf(b))
    return { kinds, relTypes, skillCategories, jobLevels }
  }, [model])

  function axisClassName(node: GraphViewNode): string {
    if (effectiveColorMode === 'kind') return ''
    const value = graphAxisValue(node, effectiveColorMode)
    return value
      ? ` is-axis-${graphAxisTokenIndex(value, axisValues)}`
      : ''
  }

  const filtered = useMemo(() => applyGraphFilters(model, filters), [model, filters])
  const nodeById = useMemo(
    () => new Map(filtered.nodes.map((node) => [node.id, node])),
    [filtered],
  )

  const progressiveGraph = useMemo(
    () => (isProgressiveDisclosure
      ? buildProgressiveGraph(filtered, expandedNodeIds)
      : null),
    [expandedNodeIds, filtered, isProgressiveDisclosure],
  )

  /* 筛选或折叠变化后原支点可能已不在图内；读取时派生，不用 effect 反向清 state。 */
  const activePivotId = pivotId
    && nodeById.has(pivotId)
    && (!progressiveGraph || progressiveGraph.nodes.some((node) => node.id === pivotId))
    ? pivotId
    : null

  const ego = useMemo(
    () => (!isProgressiveDisclosure && activePivotId
      ? layoutEgoGraph(filtered, {
        pivotId: activePivotId,
        width: canvasWidth,
        height: canvasHeight,
        maxHops,
      })
      : null),
    [canvasHeight, canvasWidth, filtered, activePivotId, maxHops, isProgressiveDisclosure],
  )
  const overview = useMemo(
    () => (isProgressiveDisclosure || activePivotId
      ? null
      : layoutGraph(filtered, { width: canvasWidth, height: canvasHeight })),
    [canvasHeight, canvasWidth, filtered, activePivotId, isProgressiveDisclosure],
  )
  const layered = useMemo(
    () => (progressiveGraph
      ? layoutLayeredGraph(progressiveGraph, {
        width: canvasWidth,
        height: canvasHeight,
      })
      : null),
    [canvasHeight, canvasWidth, progressiveGraph],
  )

  const basePositions = useMemo(
    () => layered ?? ego?.positions ?? overview ?? new Map<string, GraphPoint>(),
    [ego, layered, overview],
  )
  const manualPositions = useMemo(
    () => (manualPositionState.layout === basePositions
      ? manualPositionState.positions
      : new Map<string, GraphPoint>()),
    [basePositions, manualPositionState],
  )
  const positions = useMemo(() => {
    if (manualPositions.size === 0) return basePositions
    const next = new Map(basePositions)
    for (const [nodeId, point] of manualPositions) {
      if (next.has(nodeId)) next.set(nodeId, point)
    }
    return next
  }, [basePositions, manualPositions])
  const hops = ego?.hops ?? null

  /** 渐进/支点视图只画进入布局的节点，其余如实计数，不画在角落充数。 */
  const visibleNodes = useMemo(
    () => progressiveGraph?.nodes
      ?? (ego
        ? filtered.nodes.filter((node) => positions.has(node.id))
        : filtered.nodes),
    [ego, filtered.nodes, positions, progressiveGraph],
  )
  const visibleEdges = useMemo(
    () => (progressiveGraph?.edges ?? filtered.edges).filter(
      (edge) => positions.has(edge.source) && positions.has(edge.target),
    ),
    [filtered.edges, positions, progressiveGraph],
  )
  // The table is the complete filtered-data alternative promised by the SVG label.
  // Progressive disclosure only limits the graphical view; it must not hide raw rows.
  const tableEdges = filtered.edges
  const isDenseOverview = !isProgressiveDisclosure
    && !ego
    && visibleNodes.length > denseOverviewNodeLimit
  const overviewDegreeByNodeId = useMemo(() => {
    const degrees = new Map(visibleNodes.map((node) => [node.id, 0]))
    for (const edge of visibleEdges) {
      degrees.set(edge.source, (degrees.get(edge.source) ?? 0) + 1)
      degrees.set(edge.target, (degrees.get(edge.target) ?? 0) + 1)
    }
    return degrees
  }, [visibleEdges, visibleNodes])
  const maxVisibleDegree = useMemo(
    () => Math.max(1, ...overviewDegreeByNodeId.values()),
    [overviewDegreeByNodeId],
  )
  const overviewHubLabelIds = useMemo(() => {
    if (!isDenseOverview) return new Set<string>()
    const baseLabelLimit = Math.min(
      16,
      Math.max(8, Math.ceil(Math.sqrt(visibleNodes.length) / 2)),
    )
    const labelLimit = viewport.scale >= 6
      ? 96
      : viewport.scale >= 4
        ? 64
        : viewport.scale >= 2
          ? 32
          : baseLabelLimit
    return new Set(
      visibleNodes
        .filter((node) => (overviewDegreeByNodeId.get(node.id) ?? 0) > 0)
        .sort((left, right) => {
          const degreeDelta = (overviewDegreeByNodeId.get(right.id) ?? 0)
            - (overviewDegreeByNodeId.get(left.id) ?? 0)
          return degreeDelta || left.id.localeCompare(right.id)
        })
        .slice(0, labelLimit)
        .map((node) => node.id),
    )
  }, [isDenseOverview, overviewDegreeByNodeId, viewport.scale, visibleNodes])
  const overviewLabelsCollapsed = isProgressiveDisclosure
    ? visibleNodes.length > 15 && viewport.scale < 1.6
    : !ego
      && visibleNodes.length > denseOverviewLabelLimit
      && (isDenseOverview || viewport.scale < 3)
  const keyboardFocusId = keyboardNodeId
    && visibleNodes.some((node) => node.id === keyboardNodeId)
    ? keyboardNodeId
    : visibleNodes[0]?.id ?? null

  const ringRadii = useMemo(() => {
    if (isProgressiveDisclosure || !ego || ego.maxHop < 1) return []
    const padding = Math.max(48, Math.min(canvasWidth, canvasHeight) * 0.1)
    const safeRadius = Math.max(1, Math.min(canvasWidth, canvasHeight) / 2 - padding)
    const gap = safeRadius / (ego.maxHop + 0.65)
    return Array.from({ length: ego.maxHop }, (_, index) => gap * (index + 1))
  }, [canvasHeight, canvasWidth, ego, isProgressiveDisclosure])

  const expandableNodeIds = useMemo(
    () => new Set(
      progressiveGraph
        ? [...progressiveGraph.hiddenChildCountByNodeId.entries()]
          .filter(([, count]) => count > 0)
          .map(([nodeId]) => nodeId)
        : [],
    ),
    [progressiveGraph],
  )

  useEffect(() => {
    const canvas = canvasRef.current
    if (!canvas) return
    const devicePixelRatio = Math.min(window.devicePixelRatio || 1, 2)
    canvasDevicePixelRatioRef.current = devicePixelRatio
    canvas.width = Math.max(1, Math.floor(canvasWidth * devicePixelRatio))
    canvas.height = Math.max(1, Math.floor(canvasHeight * devicePixelRatio))
    const nextNodes = initializeSimulationNodes(
      visibleNodes,
      basePositions,
      canvasWidth,
      canvasHeight,
    )
    simulationNodesRef.current.splice(0, simulationNodesRef.current.length, ...nextNodes)
    simulationEdgesRef.current.splice(
      0,
      simulationEdgesRef.current.length,
      ...visibleEdges,
    )
    // Warm even in reduced-motion mode so the static fallback is the same
    // settled layout a moving graph would reach.
    warmGraphSimulation(nextNodes, simulationEdgesRef.current, 42)
    simulationAlphaRef.current = prefersReducedMotion ? 0 : 0.9
    requestCanvasDraw()
  }, [
    basePositions,
    canvasHeight,
    canvasWidth,
    prefersReducedMotion,
    requestCanvasDraw,
    visibleEdges,
    visibleNodes,
  ])

  drawStateRef.current = {
    width: canvasWidth,
    height: canvasHeight,
    devicePixelRatio: canvasDevicePixelRatioRef.current,
    viewport,
    nodes: simulationNodesRef.current,
    edges: simulationEdgesRef.current,
    nodeInfoById: modelNodeById,
    selectedNodeId,
    selectedEdgeId,
    hoveredNodeId,
    activePivotId,
    search: filters.search,
    showAllLabels,
    isProgressiveDisclosure,
    isEgo: Boolean(ego),
    isDenseOverview,
    overviewLabelsCollapsed,
    overviewHubLabelIds,
    hops,
    ringRadii,
    expandableNodeIds,
    expandedNodeIds,
    draggingNodeId,
    effectiveColorMode,
    axisValues,
  }

  useEffect(() => {
    requestCanvasDraw()
  }, [
    activePivotId,
    axisValues,
    effectiveColorMode,
    expandedNodeIds,
    filters.search,
    hoveredNodeId,
    isDenseOverview,
    isProgressiveDisclosure,
    overviewHubLabelIds,
    overviewLabelsCollapsed,
    requestCanvasDraw,
    ringRadii,
    selectedEdgeId,
    selectedNodeId,
    showAllLabels,
    viewport,
  ])

  useEffect(() => () => {
    if (simulationFrameRef.current !== null) {
      window.cancelAnimationFrame(simulationFrameRef.current)
      simulationFrameRef.current = null
    }
  }, [])

  const detailNode = detailId ? modelNodeById.get(detailId) ?? null : null
  const detail = useMemo(
    () => detailNode ? getGraphNodeDetail(detailNode, model) : null,
    [detailNode, model],
  )
  const detailEdge = selectedEdgeId
    ? model.edges.find((edge) => edge.id === selectedEdgeId) ?? null
    : null
  const detailCanToggleExpansion = Boolean(detailNode && (
    (progressiveGraph?.hiddenChildCountByNodeId.get(detailNode.id) ?? 0) > 0
    || expandedNodeIds.has(detailNode.id)
  ))
  const detailIsExpanded = Boolean(detailNode && expandedNodeIds.has(detailNode.id))
  const detailEdges = detailNode
    ? model.edges.filter(
      (edge) => edge.source === detailNode.id || edge.target === detailNode.id,
    )
    : []
  const pivotNode: GraphViewNode | null = activePivotId
    ? nodeById.get(activePivotId) ?? null
    : null
  const emphasisNodeId = selectedNodeId
    ?? detailNode?.id
    ?? hoveredNodeId
    ?? activePivotId
    ?? null
  const emphasis = useMemo(() => {
    if (
      (!emphasisNodeId || !positions.has(emphasisNodeId))
      && !selectedEdgeId
    ) return null

    const nodeIds = new Set<string>(emphasisNodeId ? [emphasisNodeId] : [])
    const edgeIds = new Set<string>()
    for (const edge of filtered.edges) {
      const touchesEmphasis = Boolean(
        emphasisNodeId
        && (edge.source === emphasisNodeId || edge.target === emphasisNodeId),
      )
      if (touchesEmphasis || edge.id === selectedEdgeId) {
        edgeIds.add(edge.id)
        nodeIds.add(edge.source)
        nodeIds.add(edge.target)
      }
    }
    return { nodeIds, edgeIds }
  }, [emphasisNodeId, filtered.edges, positions, selectedEdgeId])
  useEffect(() => {
    if (!activeFilterMenu && !detailNode && !detailEdge) return

    function handlePointerDown(event: PointerEvent) {
      if (
        event.target instanceof Node
        && !filterDockRef.current?.contains(event.target)
      ) {
        setActiveFilterMenu(null)
      }
    }

    function handleKeyDown(event: KeyboardEvent) {
      if (event.key !== 'Escape') return
      event.preventDefault()
      event.stopImmediatePropagation()

      if (activeFilterMenu) {
        setActiveFilterMenu(null)
        filterTriggerRef.current?.focus()
        return
      }

      const returnTarget = detailReturnFocusRef.current
      setDetailId(null)
      setSelectedEdgeId(null)
      if (returnTarget?.isConnected) returnTarget.focus()
    }

    if (activeFilterMenu) {
      document.addEventListener('pointerdown', handlePointerDown)
    }
    document.addEventListener('keydown', handleKeyDown, true)
    return () => {
      document.removeEventListener('pointerdown', handlePointerDown)
      document.removeEventListener('keydown', handleKeyDown, true)
    }
  }, [activeFilterMenu, detailEdge, detailNode])

  useEffect(() => {
    if (detailNode || detailEdge) inspectorRef.current?.focus()
  }, [detailEdge, detailNode])

  const hiddenByFilter = model.nodes.length - filtered.nodes.length
  const outsideHops = ego ? filtered.nodes.length - visibleNodes.length : 0
  const awaitingExpansion = progressiveGraph?.hiddenNodeCount ?? 0
  const hasCustomFilters = filters.search.length > 0
    || filters.kinds.size !== available.kinds.length
    || filters.relTypes.size !== available.relTypes.length
    || filters.skillCategories.size > 0
    || filters.jobLevels.size > 0

  function toggleFilterMenu(
    menu: FilterMenuKey,
    button: HTMLButtonElement,
  ) {
    filterTriggerRef.current = button
    setActiveFilterMenu((current) => current === menu ? null : menu)
  }

  function moveKeyboardFocus(nodeId: string, offset: number) {
    const currentIndex = visibleNodes.findIndex((node) => node.id === nodeId)
    if (currentIndex < 0 || visibleNodes.length === 0) return
    const nextIndex = (currentIndex + offset + visibleNodes.length)
      % visibleNodes.length
    const nextId = visibleNodes[nextIndex].id
    setKeyboardNodeId(nextId)
    nodeElementRefs.current.get(nextId)?.focus()
  }

  function setZoom(nextScale: number) {
    const clampedScale = Math.min(maxZoom, Math.max(minZoom, nextScale))
    setViewport((current) => {
      if (current.scale === clampedScale) return current

      // 以画布中心为缩放锚点，避免每次滚轮都把图推向左上角。
      const centerX = canvasWidth / 2
      const centerY = canvasHeight / 2
      const contentCenterX = (centerX - current.x) / current.scale
      const contentCenterY = (centerY - current.y) / current.scale
      return {
        scale: clampedScale,
        x: centerX - contentCenterX * clampedScale,
        y: centerY - contentCenterY * clampedScale,
      }
    })
  }

  function resetViewport() {
    setViewport({ scale: 1, x: 0, y: 0 })
    if (isProgressiveDisclosure) clearGraphSelection()
  }

  useEffect(() => {
    const element = canvasRef.current
    if (!element) return

    function handleCanvasWheel(event: WheelEvent) {
      event.preventDefault()
      setViewport((current) => {
        const nextScale = Math.min(
          maxZoom,
          Math.max(
            minZoom,
            current.scale + (event.deltaY < 0 ? zoomStep : -zoomStep),
          ),
        )
        if (current.scale === nextScale) return current

        const centerX = canvasWidth / 2
        const centerY = canvasHeight / 2
        const contentCenterX = (centerX - current.x) / current.scale
        const contentCenterY = (centerY - current.y) / current.scale
        return {
          scale: nextScale,
          x: centerX - contentCenterX * nextScale,
          y: centerY - contentCenterY * nextScale,
        }
      })
    }

    element.addEventListener('wheel', handleCanvasWheel, { passive: false })
    return () => element.removeEventListener('wheel', handleCanvasWheel)
  }, [canvasHeight, canvasWidth, view, visibleNodes.length])

  function handleCanvasPointerDown(event: ReactPointerEvent<SVGSVGElement>) {
    if (event.button !== 0 || event.target !== event.currentTarget) return

    if (isProgressiveDisclosure) {
      setSelectedNodeId(null)
      setDetailId(null)
      setHoveredNodeId(null)
    } else {
      clearGraphSelection()
    }
    dragRef.current = {
      pointerId: event.pointerId,
      clientX: event.clientX,
      clientY: event.clientY,
      panX: viewport.x,
      panY: viewport.y,
    }
    event.currentTarget.setPointerCapture?.(event.pointerId)
    setIsPanning(false)
  }

  function handleCanvasPointerMove(event: ReactPointerEvent<SVGSVGElement>) {
    const drag = dragRef.current
    if (!drag || drag.pointerId !== event.pointerId) return

    const rect = event.currentTarget.getBoundingClientRect()
    const viewBoxScale = rect.width > 0 ? canvasWidth / rect.width : 1
    const nextPanX = drag.panX + (event.clientX - drag.clientX) * viewBoxScale
    const nextPanY = drag.panY + (event.clientY - drag.clientY) * viewBoxScale
    dragRef.current = {
      ...drag,
      clientX: event.clientX,
      clientY: event.clientY,
      panX: nextPanX,
      panY: nextPanY,
    }
    setViewport((current) => ({ ...current, x: nextPanX, y: nextPanY }))
    setIsPanning(true)
  }

  function finishCanvasPointer(event: ReactPointerEvent<SVGSVGElement>) {
    const drag = dragRef.current
    if (!drag || drag.pointerId !== event.pointerId) return
    if (event.currentTarget.hasPointerCapture?.(event.pointerId)) {
      event.currentTarget.releasePointerCapture?.(event.pointerId)
    }
    dragRef.current = null
    setIsPanning(false)
  }

  function handleNodePointerDown(
    event: ReactPointerEvent<SVGCircleElement>,
    nodeId: string,
  ) {
    if (event.button !== 0) return
    const point = positions.get(nodeId)
    if (!point) return

    setSelectedNodeId(nodeId)
    setHoveredNodeId(nodeId)
    nodeDragRef.current = {
      pointerId: event.pointerId,
      nodeId,
      clientX: event.clientX,
      clientY: event.clientY,
      pointX: point.x,
      pointY: point.y,
    }
    // 不能在这里 preventDefault：在真实浏览器中它会抑制 SVG 圆点的后续
    // click，导致单击只留下选中态而不会打开详情。拖拽时仍由
    // suppressNextNodeClickRef 屏蔽那次 click。
    event.stopPropagation()
    event.currentTarget.setPointerCapture?.(event.pointerId)
  }

  function handleNodePointerMove(event: ReactPointerEvent<SVGElement>) {
    const drag = nodeDragRef.current
    if (!drag || drag.pointerId !== event.pointerId) return
    const svg = svgRef.current
    if (!svg) return
    const rect = svg.getBoundingClientRect()
    if (rect.width <= 0 || rect.height <= 0) return

    const deltaX = (event.clientX - drag.clientX)
      * (canvasWidth / rect.width)
      / viewport.scale
    const deltaY = (event.clientY - drag.clientY)
      * (canvasHeight / rect.height)
      / viewport.scale
    if (Math.abs(deltaX) + Math.abs(deltaY) < 0.01) return

    const nextPoint = {
      x: drag.pointX + deltaX,
      y: drag.pointY + deltaY,
    }
    nodeDragRef.current = {
      ...drag,
      clientX: event.clientX,
      clientY: event.clientY,
      pointX: nextPoint.x,
      pointY: nextPoint.y,
    }
    suppressNextNodeClickRef.current = true
    setDraggingNodeId(drag.nodeId)
    setManualPositionState((current) => {
      const next = current.layout === basePositions
        ? new Map(current.positions)
        : new Map<string, GraphPoint>()
      next.set(drag.nodeId, nextPoint)
      return { layout: basePositions, positions: next }
    })
  }

  function finishNodePointer(event: ReactPointerEvent<SVGElement>) {
    const drag = nodeDragRef.current
    if (!drag || drag.pointerId !== event.pointerId) return
    const wasDragged = suppressNextNodeClickRef.current
    const nodeElement = nodeElementRefs.current.get(drag.nodeId)
    if (nodeElement?.hasPointerCapture?.(event.pointerId)) {
      nodeElement.releasePointerCapture?.(event.pointerId)
    }
    nodeDragRef.current = null
    setDraggingNodeId(null)

    if (wasDragged) {
      // 某些浏览器会把释放后的 click 送回圆点，另一些会送到 SVG。
      // 让圆点 click 仍有机会消费这个标记，同时防止没有后续 click 时把
      // 下一次真正单击也一并吞掉。
      window.setTimeout(() => {
        suppressNextNodeClickRef.current = false
      }, 0)
      return
    }

    // 不同浏览器对 SVG 的指针捕获会把后续 click 送给圆点或画布；不能
    // 只依赖 circle 的 onClick。无拖拽的 pointerup 是单击详情的可靠入口，
    // 其延迟仍会被后续 dblclick 的 focusPivot 取消。
    const trigger = nodeElementRefs.current.get(drag.nodeId)
    if (trigger) scheduleDetail(drag.nodeId, trigger)
  }

  function canvasPointerPosition(event: ReactPointerEvent<HTMLCanvasElement>): GraphPoint {
    const rect = event.currentTarget.getBoundingClientRect()
    return {
      x: event.clientX - rect.left,
      y: event.clientY - rect.top,
    }
  }

  function canvasWorldPosition(point: GraphPoint): GraphPoint {
    return {
      x: (point.x - canvasWidth / 2 - viewport.x) / viewport.scale,
      y: (point.y - canvasHeight / 2 - viewport.y) / viewport.scale,
    }
  }

  function findCanvasNodeAt(point: GraphPoint): SimulationNode | null {
    const world = canvasWorldPosition(point)
    let result: SimulationNode | null = null
    let bestDistance = Number.POSITIVE_INFINITY
    for (const node of simulationNodesRef.current) {
      const distance = Math.hypot(node.x - world.x, node.y - world.y)
      const threshold = node.radius + 8 / Math.max(viewport.scale, 0.01)
      if (distance <= threshold && distance < bestDistance) {
        result = node
        bestDistance = distance
      }
    }
    return result
  }

  function findCanvasEdgeAt(point: GraphPoint): GraphViewEdge | null {
    const nodeById = new Map(simulationNodesRef.current.map((node) => [node.id, node]))
    let result: GraphViewEdge | null = null
    let bestDistance = 7
    for (const edge of simulationEdgesRef.current) {
      const source = nodeById.get(edge.source)
      const target = nodeById.get(edge.target)
      if (!source || !target) continue
      const sourceScreen = {
        x: canvasWidth / 2 + viewport.x + source.x * viewport.scale,
        y: canvasHeight / 2 + viewport.y + source.y * viewport.scale,
      }
      const targetScreen = {
        x: canvasWidth / 2 + viewport.x + target.x * viewport.scale,
        y: canvasHeight / 2 + viewport.y + target.y * viewport.scale,
      }
      const distance = graphDistanceToSegment(
        point.x,
        point.y,
        sourceScreen.x,
        sourceScreen.y,
        targetScreen.x,
        targetScreen.y,
      )
      if (distance < bestDistance) {
        result = edge
        bestDistance = distance
      }
    }
    return result
  }

  function handleCanvasStagePointerDown(event: ReactPointerEvent<HTMLCanvasElement>) {
    if (event.button !== 0) return
    const point = canvasPointerPosition(event)
    const node = findCanvasNodeAt(point)
    if (node) {
      setSelectedNodeId(node.id)
      setSelectedEdgeId(null)
      setHoveredNodeId(node.id)
      node.vx = 0
      node.vy = 0
    } else {
      clearGraphSelection()
    }
    canvasInteractionRef.current = {
      mode: node ? 'node' : 'pan',
      pointerId: event.pointerId,
      startX: point.x,
      startY: point.y,
      originX: node ? node.x : viewport.x,
      originY: node ? node.y : viewport.y,
      nodeId: node?.id ?? null,
      moved: false,
    }
    event.currentTarget.setPointerCapture?.(event.pointerId)
    setIsPanning(false)
  }

  function handleCanvasStagePointerMove(event: ReactPointerEvent<HTMLCanvasElement>) {
    const interaction = canvasInteractionRef.current
    if (!interaction || interaction.pointerId !== event.pointerId) {
      const hovered = findCanvasNodeAt(canvasPointerPosition(event))?.id ?? null
      setHoveredNodeId((current) => current === hovered ? current : hovered)
      return
    }
    const point = canvasPointerPosition(event)
    const deltaX = point.x - interaction.startX
    const deltaY = point.y - interaction.startY
    if (Math.hypot(deltaX, deltaY) > 3) interaction.moved = true
    if (interaction.mode === 'node' && interaction.nodeId) {
      const node = simulationNodesRef.current.find((item) => item.id === interaction.nodeId)
      if (node) {
        node.x = interaction.originX + deltaX / Math.max(viewport.scale, 0.01)
        node.y = interaction.originY + deltaY / Math.max(viewport.scale, 0.01)
        node.vx = 0
        node.vy = 0
        setDraggingNodeId(node.id)
        warmCanvasSimulation(0.2)
      }
    } else {
      setViewport((current) => ({
        ...current,
        x: interaction.originX + deltaX,
        y: interaction.originY + deltaY,
      }))
      setIsPanning(true)
    }
    requestCanvasDraw()
  }

  function finishCanvasStagePointer(event: ReactPointerEvent<HTMLCanvasElement>) {
    const interaction = canvasInteractionRef.current
    if (!interaction || interaction.pointerId !== event.pointerId) return
    const point = canvasPointerPosition(event)
    if (!interaction.moved) {
      const node = findCanvasNodeAt(point)
      if (node) {
        scheduleDetail(node.id, nodeElementRefs.current.get(node.id) ?? null)
      } else {
        const edge = findCanvasEdgeAt(point)
        if (edge) openEdgeDetail(edge.id)
        else clearGraphSelection()
      }
    }
    event.currentTarget.releasePointerCapture?.(event.pointerId)
    canvasInteractionRef.current = null
    setIsPanning(false)
    setDraggingNodeId(null)
    requestCanvasDraw()
  }

  function handleCanvasStageDoubleClick(event: ReactPointerEvent<HTMLCanvasElement>) {
    const node = findCanvasNodeAt(canvasPointerPosition(event))
    if (!node) return
    const canToggleExpansion = Boolean(
      progressiveGraph?.hiddenChildCountByNodeId.get(node.id)
      || expandedNodeIds.has(node.id),
    )
    if (isProgressiveDisclosure && !canToggleExpansion) {
      openDetail(node.id, nodeElementRefs.current.get(node.id) ?? null)
      return
    }
    focusPivot(node.id, canToggleExpansion)
  }

  function handleCanvasStagePointerLeave() {
    if (!canvasInteractionRef.current) setHoveredNodeId(null)
  }

  function handleCanvasStageKeyDown(event: ReactKeyboardEvent<HTMLCanvasElement>) {
    const amount = event.shiftKey ? 80 : 36
    if (event.key === 'ArrowLeft') {
      setViewport((current) => ({ ...current, x: current.x + amount }))
    } else if (event.key === 'ArrowRight') {
      setViewport((current) => ({ ...current, x: current.x - amount }))
    } else if (event.key === 'ArrowUp') {
      setViewport((current) => ({ ...current, y: current.y + amount }))
    } else if (event.key === 'ArrowDown') {
      setViewport((current) => ({ ...current, y: current.y - amount }))
    } else if (event.key === '+' || event.key === '=') {
      setZoom(viewport.scale + zoomStep)
    } else if (event.key === '-') {
      setZoom(viewport.scale - zoomStep)
    } else if (event.key === '0') {
      fitCanvasToGraph()
    } else if (event.key === 'Escape') {
      clearGraphSelection()
    } else {
      return
    }
    event.preventDefault()
    requestCanvasDraw()
  }

  function fitCanvasToGraph() {
    const nodes = simulationNodesRef.current
    if (nodes.length === 0) return
    const xs = nodes.map((node) => node.x)
    const ys = nodes.map((node) => node.y)
    const minX = Math.min(...xs)
    const maxX = Math.max(...xs)
    const minY = Math.min(...ys)
    const maxY = Math.max(...ys)
    const graphWidth = Math.max(180, maxX - minX + 120)
    const graphHeight = Math.max(180, maxY - minY + 120)
    const nextScale = Math.min(
      maxZoom,
      Math.max(minZoom, Math.min(canvasWidth / graphWidth, canvasHeight / graphHeight)),
    )
    setViewport({
      scale: nextScale,
      x: -(minX + maxX) / 2 * nextScale,
      y: -(minY + maxY) / 2 * nextScale,
    })
  }

  const focusNodeInCanvas = useCallback((nodeId: string) => {
    const node = simulationNodesRef.current.find((item) => item.id === nodeId)
    if (!node) return
    setSelectedNodeId(nodeId)
    setSelectedEdgeId(null)
    setKeyboardNodeId(nodeId)
    onActiveNodeChange?.(modelNodeById.get(nodeId) ?? null)
    setViewport((current) => ({
      scale: Math.max(current.scale, 1.25),
      x: -node.x * Math.max(current.scale, 1.25),
      y: -node.y * Math.max(current.scale, 1.25),
    }))
    canvasRef.current?.focus()
    requestCanvasDraw()
  }, [modelNodeById, onActiveNodeChange, requestCanvasDraw])

  useEffect(() => {
    if (!focusNodeId) {
      lastExternalFocusIdRef.current = null
      return
    }
    if (lastExternalFocusIdRef.current === focusNodeId) return
    if (!simulationNodesRef.current.some((node) => node.id === focusNodeId)) return

    lastExternalFocusIdRef.current = focusNodeId
    focusNodeInCanvas(focusNodeId)
  }, [focusNodeId, focusNodeInCanvas])

  function showOnlyNeighbors(nodeId: string) {
    if (activePivotId === nodeId && maxHops === 1) {
      clearGraphSelection()
      return
    }
    setSelectedNodeId(nodeId)
    setSelectedEdgeId(null)
    setDetailId(null)
    setPivotId(nodeId)
    setMaxHops(1)
    setFilters((current) => (current.search ? { ...current, search: '' } : current))
    onActiveNodeChange?.(modelNodeById.get(nodeId) ?? null)
  }

  function locateFirstSearchResult() {
    const query = filters.search.trim().toLocaleLowerCase('zh-CN')
    if (!query) {
      document.querySelector<HTMLInputElement>('.graph-canvas__search input')?.focus()
      return
    }
    const result = model.nodes.find((node) => node.searchText.includes(query))
    if (result) focusNodeInCanvas(result.id)
  }

  return (
    <section className="graph-canvas" aria-label="图谱画布">
      <div className="graph-canvas__toolbar">
        <p className="graph-canvas__headline">
          {isProgressiveDisclosure ? '当前展开' : '当前显示'} <strong>{visibleNodes.length.toLocaleString()}</strong> 个节点、
          <strong>{visibleEdges.length.toLocaleString()}</strong> 条关系
          {hiddenByFilter > 0 && <span>· 筛选隐藏 {hiddenByFilter}</span>}
          {outsideHops > 0 && <span>· 超出 {maxHops} 跳 {outsideHops}</span>}
          {awaitingExpansion > 0 && <span>· 待展开 {awaitingExpansion}</span>}
          {!pivotNode && (
            <span className="graph-canvas__headline-hint">
              {isProgressiveDisclosure ? '双击岗位或技能逐层展开' : '双击节点展开关系'}
            </span>
          )}
        </p>
        <div className="graph-canvas__toolbar-actions">
          {allowDisclosureModeSwitch && (
            <div
              className="graph-canvas__views graph-canvas__mode-switch"
              role="group"
              aria-label="图谱呈现模式"
            >
              <button
                type="button"
                aria-pressed={!isProgressiveDisclosure}
                className={!isProgressiveDisclosure ? 'is-active' : undefined}
                onClick={() => changeDisclosureMode('overview')}
              >星云全景</button>
              <button
                type="button"
                aria-pressed={isProgressiveDisclosure}
                className={isProgressiveDisclosure ? 'is-active' : undefined}
                onClick={() => changeDisclosureMode('progressive')}
              >逐层展开</button>
            </div>
          )}
          {allowColorModeSwitch && (
            <div
              className="graph-canvas__views graph-canvas__axis-switch"
              role="group"
              aria-label="图谱颜色维度"
            >
              <button
                type="button"
                aria-pressed={effectiveColorMode === 'technology'}
                className={effectiveColorMode === 'technology' ? 'is-active' : undefined}
                onClick={() => setSelectedColorMode('technology')}
              >按技术栈</button>
              <button
                type="button"
                aria-pressed={effectiveColorMode === 'level'}
                className={effectiveColorMode === 'level' ? 'is-active' : undefined}
                onClick={() => setSelectedColorMode('level')}
              >按级别</button>
            </div>
          )}
          <div className="graph-canvas__search">
            <input
              type="search"
              value={filters.search}
              placeholder="搜索节点"
              aria-label="搜索图谱节点"
              onChange={(event) => setFilters({ ...filters, search: event.target.value })}
              onKeyDown={(event) => {
                if (event.key === 'Enter') {
                  event.preventDefault()
                  locateFirstSearchResult()
                }
              }}
            />
          </div>
          <div className="graph-canvas__views" role="group" aria-label="图谱视图">
            <button
              type="button" aria-pressed={view === 'graph'}
              className={view === 'graph' ? 'is-active' : undefined}
              onClick={() => setView('graph')}
            >关系图</button>
            <button
              type="button" aria-pressed={view === 'table'}
              className={view === 'table' ? 'is-active' : undefined}
              onClick={() => setView('table')}
            >表格</button>
          </div>
          <div className="graph-canvas__zoom" role="group" aria-label="图谱缩放">
            <button
              type="button"
              aria-label="缩小图谱"
              onClick={() => setZoom(viewport.scale - zoomStep)}
              disabled={viewport.scale <= minZoom}
            >−</button>
            <output aria-label="当前缩放比例">{Math.round(viewport.scale * 100)}%</output>
            <button
              type="button"
              aria-label="放大图谱"
              onClick={() => setZoom(viewport.scale + zoomStep)}
              disabled={viewport.scale >= maxZoom}
            >+</button>
            <button
              type="button"
              aria-label="重置图谱视图"
              onClick={resetViewport}
            >
              <span aria-hidden="true">↺</span>
            </button>
          </div>
          <div className="graph-canvas__simulation-controls" role="group" aria-label="图谱布局控制">
            <button type="button" onClick={fitCanvasToGraph}>适应画布</button>
            <button
              type="button"
              aria-pressed={isSimulationPaused}
              onClick={() => {
                setIsSimulationPaused((paused) => {
                  simulationAlphaRef.current = paused ? 0.45 : 0
                  return !paused
                })
              }}
            >
              {isSimulationPaused ? '继续布局' : '暂停布局'}
            </button>
            <button
              type="button"
              aria-pressed={showAllLabels}
              onClick={() => setShowAllLabels((current) => !current)}
            >
              {showAllLabels ? '按缩放显示标签' : '始终显示标签'}
            </button>
          </div>
        </div>
      </div>

      {view === 'graph' && pivotNode && (
        <div className="graph-canvas__pivot-bar">
          <span className="graph-canvas__pivot-chip">
            <span aria-hidden="true">◎</span>
            {isProgressiveDisclosure ? '已展开：' : '支点：'}<strong>{pivotNode.label}</strong>
            <button
              type="button"
              aria-label={isProgressiveDisclosure ? '折叠全部，返回初始分层图' : '取消支点，返回总览'}
              onClick={clearGraphSelection}
            >
              <span aria-hidden="true">×</span>
            </button>
          </span>
          {!isProgressiveDisclosure && (
            <span className="graph-canvas__hops" role="group" aria-label="展开跳数">
              展开
              {hopOptions.map((hop) => (
                <button
                  key={hop}
                  type="button"
                  aria-pressed={maxHops === hop}
                  className={maxHops === hop ? 'is-active' : undefined}
                  onClick={() => setMaxHops(hop)}
                >{hop} 跳</button>
              ))}
            </span>
          )}
        </div>
      )}

      <div
        className="graph-canvas__filter-dock"
        role="group"
        aria-label="图谱筛选"
        ref={filterDockRef}
      >
        <span className="graph-canvas__filter-label">
          筛选
        </span>
        <FilterMenu
          id="graph-filter-kinds"
          title="节点类型"
          summary={filters.kinds.size === available.kinds.length
            ? '全部'
            : `${filters.kinds.size}/${available.kinds.length}`}
          open={activeFilterMenu === 'kinds'}
          onToggle={(button) => toggleFilterMenu('kinds', button)}
        >
          {available.kinds.map((kind) => (
            <label key={kind}>
              <input
                type="checkbox"
                checked={filters.kinds.has(kind)}
                onChange={() => setFilters({ ...filters, kinds: toggleInSet(filters.kinds, kind) })}
              />
              <span className="graph-canvas__checkbox-mark" aria-hidden="true">✓</span>
              <span className={`graph-canvas__swatch graph-canvas__swatch--${kind.toLowerCase()}`} aria-hidden="true" />
              <span>{graphNodeKindLabels[kind]}</span>
              <span className="graph-canvas__count">
                {model.nodes.filter((node) => node.kind === kind).length}
              </span>
            </label>
          ))}
        </FilterMenu>

        <FilterMenu
          id="graph-filter-relations"
          title="关系类型"
          summary={filters.relTypes.size === available.relTypes.length
            ? '全部'
            : `${filters.relTypes.size}/${available.relTypes.length}`}
          open={activeFilterMenu === 'relations'}
          onToggle={(button) => toggleFilterMenu('relations', button)}
        >
          {available.relTypes.map((relType) => (
            <label key={relType}>
              <input
                type="checkbox"
                checked={filters.relTypes.has(relType)}
                onChange={() => setFilters({ ...filters, relTypes: toggleInSet(filters.relTypes, relType) })}
              />
              <span className="graph-canvas__checkbox-mark" aria-hidden="true">✓</span>
              <span>{graphRelationLabels[relType] ?? relType}</span>
              <span className="graph-canvas__count">
                {model.edges.filter((edge) => edge.relType === relType).length}
              </span>
            </label>
          ))}
        </FilterMenu>

        {available.skillCategories.length > 0 && (
          <FilterMenu
            id="graph-filter-skills"
            title="技术栈"
            summary={filters.skillCategories.size === 0
              ? '全部'
              : `${filters.skillCategories.size} 项`}
            open={activeFilterMenu === 'skills'}
            onToggle={(button) => toggleFilterMenu('skills', button)}
          >
            <p className="graph-canvas__filter-help">未勾选表示全部技术栈。</p>
            {available.skillCategories.map((category) => (
              <label key={category}>
                <input
                  type="checkbox"
                  checked={filters.skillCategories.has(category)}
                  onChange={() => setFilters({
                    ...filters,
                    skillCategories: toggleInSet(filters.skillCategories, category),
                  })}
                />
                <span className="graph-canvas__checkbox-mark" aria-hidden="true">✓</span>
                <span>{skillCategoryLabels[category] ?? category}</span>
                <span className="graph-canvas__count">
                  {model.nodes.filter((node) => node.skillCategory === category).length}
                </span>
              </label>
            ))}
          </FilterMenu>
        )}

        {available.jobLevels.length > 0 && (
          <FilterMenu
            id="graph-filter-levels"
            title="岗位级别"
            summary={filters.jobLevels.size === 0
              ? '全部'
              : `${filters.jobLevels.size} 项`}
            open={activeFilterMenu === 'levels'}
            onToggle={(button) => toggleFilterMenu('levels', button)}
          >
            <p className="graph-canvas__filter-help">未勾选表示全部岗位级别。</p>
            {available.jobLevels.map((level) => (
              <label key={level}>
                <input
                  type="checkbox"
                  checked={filters.jobLevels.has(level)}
                  onChange={() => setFilters({
                    ...filters,
                    jobLevels: toggleInSet(filters.jobLevels, level),
                  })}
                />
                <span className="graph-canvas__checkbox-mark" aria-hidden="true">✓</span>
                <span>{jobLevelLabels[level] ?? level}</span>
                <span className="graph-canvas__count">
                  {model.nodes.filter((node) => node.jobLevel === level).length}
                </span>
              </label>
            ))}
          </FilterMenu>
        )}

        {hasCustomFilters && (
          <button
            type="button"
            className="graph-canvas__filter-reset"
            onClick={() => {
              setFilters(emptyGraphFilters(model))
              setActiveFilterMenu(null)
            }}
          >
            <span aria-hidden="true">↺</span> 重置
          </button>
        )}
      </div>

      {model.danglingEdgeCount > 0 && (
        <p className="graph-canvas__warning" role="status">
          有 {model.danglingEdgeCount} 条关系的端点不在节点列表中，无法绘制。
          服务端未随节点返回 element_id 时会出现这种情况，此处不补画推测的连线。
        </p>
      )}

      <div
        className={`graph-canvas__stage${view === 'graph' ? ' is-graph' : ' is-table'}${isProgressiveDisclosure && view === 'graph' ? ' is-progressive' : ''}${detailNode || detailEdge ? ' has-inspector' : ''}`}
      >
        <div className="graph-canvas__plot" ref={stageRef}>
          {view === 'graph' ? (
          visibleNodes.length === 0 ? (
            <p className="graph-canvas__empty">当前筛选条件下没有可显示的节点。</p>
          ) : (
            <>
            <canvas
              ref={canvasRef}
              className={`graph-canvas__canvas${isPanning ? ' is-panning' : ''}${draggingNodeId ? ' is-dragging-node' : ''}`}
              role="img"
              aria-label={isProgressiveDisclosure
                ? `分层展开图，${visibleNodes.length} 个节点、${visibleEdges.length} 条关系，尚有 ${awaitingExpansion} 个节点未展开。可使用鼠标拖动画布和节点、滚轮缩放，方向键移动，按加减号缩放。`
                : pivotNode
                  ? `以 ${pivotNode.label} 为支点的星状关系图，${visibleNodes.length} 个节点、${visibleEdges.length} 条关系。可使用鼠标拖动画布和节点、滚轮缩放，方向键移动，按加减号缩放。`
                  : `图谱总览，${visibleNodes.length} 个节点、${visibleEdges.length} 条关系。可使用鼠标拖动画布和节点、滚轮缩放，方向键移动，按加减号缩放。`}
              tabIndex={0}
              onPointerDown={handleCanvasStagePointerDown}
              onPointerMove={handleCanvasStagePointerMove}
              onPointerUp={finishCanvasStagePointer}
              onPointerCancel={finishCanvasStagePointer}
              onDoubleClick={handleCanvasStageDoubleClick}
              onPointerLeave={handleCanvasStagePointerLeave}
              onKeyDown={handleCanvasStageKeyDown}
            />
            <svg
              ref={svgRef}
              className={`graph-canvas__svg graph-canvas__a11y-svg${ego ? ' is-ego' : ''}${isProgressiveDisclosure ? ' is-progressive' : ''}${isDenseOverview ? ' is-dense-overview' : ''}${isPanning ? ' is-panning' : ''}${draggingNodeId ? ' is-dragging-node' : ''}`}
              viewBox={`0 0 ${canvasWidth} ${canvasHeight}`}
              role="group"
              aria-label={isProgressiveDisclosure
                ? `分层展开图，${visibleNodes.length} 个节点、${visibleEdges.length} 条关系，尚有 ${awaitingExpansion} 个节点未展开。完整数据可切换到表格视图。`
                : pivotNode
                  ? `以 ${pivotNode.label} 为支点的星状关系图，${visibleNodes.length} 个节点、${visibleEdges.length} 条关系。完整数据可切换到表格视图。`
                  : `图谱总览，${visibleNodes.length} 个节点、${visibleEdges.length} 条关系。完整数据可切换到表格视图。`}
              onPointerDown={handleCanvasPointerDown}
              onPointerMove={(event) => {
                handleCanvasPointerMove(event)
                handleNodePointerMove(event)
              }}
              onPointerUp={(event) => {
                finishCanvasPointer(event)
                finishNodePointer(event)
              }}
              onPointerCancel={(event) => {
                finishCanvasPointer(event)
                finishNodePointer(event)
              }}
            >
            <g
              className="graph-canvas__viewport"
              transform={`translate(${viewport.x} ${viewport.y}) scale(${viewport.scale})`}
            >
              {/* 跳数环：给"离支点多远"一个可读的刻度 */}
              {ringRadii.map((radius, index) => (
                <circle
                  key={radius}
                  className="graph-canvas__ring"
                  cx={canvasWidth / 2}
                  cy={canvasHeight / 2}
                  r={radius}
                >
                  <title>第 {index + 1} 跳</title>
                </circle>
              ))}

              <g>
                {visibleEdges.map((edge) => {
                  const source = positions.get(edge.source)!
                  const target = positions.get(edge.target)!
                  const touchesPivot = Boolean(activePivotId
                    && (edge.source === activePivotId || edge.target === activePivotId))
                  const isFocused = Boolean(emphasis?.edgeIds.has(edge.id) || touchesPivot)
                  const isMuted = Boolean(emphasis && !isFocused)
                  const presentation = getGraphEdgePresentation({
                    nodeCount: visibleNodes.length,
                    zoom: viewport.scale,
                    isFocused,
                    isMuted,
                    isSpoke: touchesPivot,
                  })
                  return (
                    <line
                      key={edge.id}
                      x1={source.x} y1={source.y}
                      x2={target.x} y2={target.y}
                      className={`graph-canvas__edge${touchesPivot ? ' is-spoke' : ''}${isFocused ? ' is-focused' : ''}${isMuted ? ' is-muted' : ''}`}
                      style={{
                        strokeWidth: presentation.strokeWidth,
                        strokeOpacity: presentation.strokeOpacity,
                      }}
                      vectorEffect="non-scaling-stroke"
                    />
                  )
                })}
              </g>

              <g>
                {visibleNodes.map((node) => {
                  const point = positions.get(node.id)!
                  const hop = hops?.get(node.id) ?? null
                  const progressiveDepth = progressiveGraph?.depthByNodeId.get(node.id) ?? null
                  const hiddenChildren = progressiveGraph?.hiddenChildCountByNodeId.get(node.id) ?? 0
                  const isExpanded = expandedNodeIds.has(node.id)
                  const canToggleExpansion = hiddenChildren > 0 || isExpanded
                  const isPivot = node.id === activePivotId
                  const isFocused = Boolean(emphasis?.nodeIds.has(node.id))
                  const isMuted = Boolean(emphasis && !isFocused)
                  const renderedNodeRadius = getGraphNodeRadius({
                    kind: node.kind,
                    degree: overviewDegreeByNodeId.get(node.id) ?? 0,
                    maxDegree: maxVisibleDegree,
                    nodeCount: visibleNodes.length,
                  })
                  const axisDescription = effectiveColorMode === 'technology' && node.skillCategory
                    ? `，技术栈：${skillCategoryLabels[node.skillCategory] ?? node.skillCategory}`
                    : effectiveColorMode === 'level' && node.jobLevel
                      ? `，岗位级别：${jobLevelLabels[node.jobLevel] ?? node.jobLevel}`
                      : ''
                  // 强度随跳数递减：第一跳最实，越外圈越淡。
                  const hopClass = hop === null ? '' : ` is-hop-${Math.min(hop, 3)}`
                  const progressiveClass = progressiveDepth === null
                    ? ''
                    : ` is-layer-${Math.min(progressiveDepth, 5)}${hiddenChildren > 0 ? ' is-expandable' : ''}${isExpanded ? ' is-expanded' : ''}`
                  const showLabel = node.kind !== 'Evidence' && (isProgressiveDisclosure
                    ? visibleNodes.length <= 15
                      || viewport.scale >= 1.6
                      || node.kind === 'Field'
                      || node.kind === 'Job'
                      || node.id === emphasisNodeId
                    : isPivot
                      || (hop === null
                        ? !overviewLabelsCollapsed
                          || overviewHubLabelIds.has(node.id)
                          || node.id === emphasisNodeId
                        : hop <= 1))
                  return (
                    <g
                      key={node.id}
                      transform={`translate(${point.x} ${point.y})`}
                      className={`graph-canvas__node graph-canvas__node--${node.kind.toLowerCase()}${axisClassName(node)}${hopClass}${progressiveClass}${isPivot ? ' is-pivot' : ''}${node.id === selectedNodeId ? ' is-selected' : ''}${draggingNodeId === node.id ? ' is-dragging' : ''}${isFocused ? ' is-focused' : ''}${isMuted ? ' is-muted' : ''}`}
                    >
                      <title>
                        {graphNodeKindLabels[node.kind]}：{node.label}{axisDescription}
                        {isProgressiveDisclosure && canToggleExpansion
                          ? `。双击${isExpanded ? '折叠' : '展开'}下一层`
                          : ''}
                      </title>
                      {isProgressiveDisclosure && canToggleExpansion && (
                        <circle
                          className="graph-canvas__expand-ring"
                          r={renderedNodeRadius + 5}
                          aria-hidden="true"
                        />
                      )}
                      <circle
                        ref={(element) => {
                          if (element) nodeElementRefs.current.set(node.id, element)
                          else nodeElementRefs.current.delete(node.id)
                        }}
                        r={isPivot ? renderedNodeRadius + 3 : renderedNodeRadius}
                        vectorEffect="non-scaling-stroke"
                        tabIndex={node.id === keyboardFocusId ? 0 : -1}
                        role="button"
                        aria-expanded={isProgressiveDisclosure && canToggleExpansion
                          ? isExpanded
                          : undefined}
                        aria-label={isProgressiveDisclosure
                          ? `${graphNodeKindLabels[node.kind]}：${node.label}${axisDescription}。方向键切换节点，回车查看详情${canToggleExpansion ? `，空格或双击${isExpanded ? '折叠' : '展开'}下一层` : ''}`
                          : `${graphNodeKindLabels[node.kind]}：${node.label}${axisDescription}${hop === null ? '' : `，距支点 ${hop} 跳`}。方向键切换节点，回车查看详情，空格设为支点`}
                        onClick={(event) => {
                          if (suppressNextNodeClickRef.current) {
                            suppressNextNodeClickRef.current = false
                            return
                          }
                          if (node.id === activePivotId) {
                            if (detailId === node.id) {
                              if (isProgressiveDisclosure) {
                                setSelectedNodeId(null)
                                setDetailId(null)
                              } else {
                                clearGraphSelection()
                              }
                            } else {
                              scheduleDetail(node.id, event.currentTarget)
                            }
                            return
                          }
                          scheduleDetail(node.id, event.currentTarget)
                        }}
                        onDoubleClick={(event) => {
                          if (isProgressiveDisclosure && !canToggleExpansion) {
                            openDetail(node.id, event.currentTarget)
                            return
                          }
                          focusPivot(node.id, canToggleExpansion)
                        }}
                        onPointerDown={(event) => handleNodePointerDown(event, node.id)}
                        onPointerEnter={() => setHoveredNodeId(node.id)}
                        onPointerLeave={() => setHoveredNodeId(null)}
                        onFocus={() => setKeyboardNodeId(node.id)}
                        onKeyDown={(event) => {
                          if (event.key === 'Enter') {
                            event.preventDefault()
                            openDetail(node.id, event.currentTarget)
                          }
                          if (event.key === ' ' && (!isProgressiveDisclosure || canToggleExpansion)) {
                            event.preventDefault()
                            focusPivot(node.id, canToggleExpansion)
                          }
                          if (event.key === 'ArrowRight' || event.key === 'ArrowDown') {
                            event.preventDefault()
                            moveKeyboardFocus(node.id, 1)
                          }
                          if (event.key === 'ArrowLeft' || event.key === 'ArrowUp') {
                            event.preventDefault()
                            moveKeyboardFocus(node.id, -1)
                          }
                        }}
                      />
                      {showLabel && (
                        <text y={renderedNodeRadius + 14}>{canvasNodeLabel(node)}</text>
                      )}
                    </g>
                  )
                })}
              </g>
            </g>
            </svg>
            </>
          )
        ) : (
          <div className="graph-canvas__table-wrap">
            <table className="graph-canvas__table">
              <caption>关系列表（{tableEdges.length} 条）</caption>
              <colgroup>
                <col className="graph-canvas__table-col graph-canvas__table-col--source" />
                <col className="graph-canvas__table-col graph-canvas__table-col--relation" />
                <col className="graph-canvas__table-col graph-canvas__table-col--target" />
                <col className="graph-canvas__table-col graph-canvas__table-col--properties" />
              </colgroup>
              <thead>
                <tr><th scope="col">起点</th><th scope="col">关系</th><th scope="col">终点</th><th scope="col">属性</th></tr>
              </thead>
              <tbody>
                {tableEdges.map((edge) => (
                  <tr key={edge.id}>
                    <td>{nodeById.get(edge.source)?.label ?? edge.source}</td>
                    <td>{graphRelationLabels[edge.relType] ?? edge.relType}</td>
                    <td>{nodeById.get(edge.target)?.label ?? edge.target}</td>
                    <td><code>{JSON.stringify(edge.properties)}</code></td>
                  </tr>
                ))}
              </tbody>
            </table>
          </div>
          )}

          {view === 'graph' && visibleNodes.length > 0 && (
            <p className="graph-canvas__hint">
              {isProgressiveDisclosure
                ? '单击节点看详情，双击或按空格逐层展开，再次操作即可折叠；拖动节点调整位置，滚轮缩放、拖拽空白处平移，方向键切换节点。'
                : `单击节点看详情，点击空白清除选中，再次点击当前支点取消支点；拖动节点或分支调整位置，双击设为支点；滚轮缩放、拖拽空白处平移，键盘方向键可切换节点${ego ? '，只有支点与第一跳显示名称' : ''}。`}
              {immersiveHint ? ` ${immersiveHint}` : ''}
            </p>
          )}
        </div>

        {detailNode && detail && (
          <aside
            className="graph-canvas__inspector"
            aria-labelledby="graph-node-inspector-title"
            ref={inspectorRef}
            tabIndex={-1}
          >
            <header>
              <div>
                <p>{graphNodeKindLabels[detailNode.kind]}</p>
                <h4 id="graph-node-inspector-title">
                  {detail.kind === 'Evidence' ? '证据详情' : detail.title}
                </h4>
              </div>
            <button type="button" aria-label="关闭节点详情" onClick={closeDetail}>
                <X size={16} aria-hidden="true" />
              </button>
            </header>

            <div className="graph-canvas__detail-actions">
              <button type="button" onClick={() => focusNodeInCanvas(detailNode.id)}>
                定位节点
              </button>
              <button
                type="button"
                onClick={() => showOnlyNeighbors(detailNode.id)}
              >
                {activePivotId === detailNode.id && maxHops === 1 ? '清除邻接视图' : '只看相邻'}
              </button>
            </div>

            {((isProgressiveDisclosure && detailCanToggleExpansion)
              || (!isProgressiveDisclosure && detailNode.id !== activePivotId)) && (
              <button
                type="button"
                className="graph-canvas__pivot-action"
                onClick={() => {
                  focusPivot(detailNode.id, detailCanToggleExpansion)
                  closeDetail()
                }}
              >
                <Target size={13} aria-hidden="true" />{' '}
                {isProgressiveDisclosure
                  ? detailIsExpanded ? '折叠此分支' : '展开下一层'
                  : '以此为支点展开'}
              </button>
            )}

            {detail.kind === 'Job' && detail.jobHref && (
              <a
                className="graph-canvas__detail-link"
                href={detail.jobHref}
                onClick={(event) => {
                  if (onDrillDownNode?.(detailNode)) event.preventDefault()
                }}
              >
                <Network size={13} aria-hidden="true" /> 打开岗位详情
              </a>
            )}

            {detail.kind === 'Field' && detail.fieldHref && (
              <a
                className="graph-canvas__detail-link"
                href={detail.fieldHref}
                onClick={(event) => {
                  if (onDrillDownNode?.(detailNode)) event.preventDefault()
                }}
              >
                <Network size={13} aria-hidden="true" /> 下钻到该领域
              </a>
            )}

            {detail.kind === 'Evidence' && (
              <section className="graph-canvas__evidence-detail">
                <h5>完整证据</h5>
                <p>{detail.text}</p>
              </section>
            )}

            <dl>
              {detail.entries.map((item) => (
                <div key={item.key}>
                  <dt>{item.label}</dt>
                  <dd>{item.value}</dd>
                </div>
              ))}
            </dl>

            <section>
              <h5>关系（{detailEdges.length}）</h5>
              {detailEdges.length ? (
                <ul>
                  {detailEdges.map((edge) => {
                    const isOutgoing = edge.source === detailNode.id
                    const otherId = isOutgoing ? edge.target : edge.source
                    const other = modelNodeById.get(otherId)
                    return (
                      <li key={edge.id}>
                        <span aria-hidden="true">{isOutgoing ? '→' : '←'}</span>
                        <strong>{graphRelationLabels[edge.relType] ?? edge.relType}</strong>
                        <button
                          type="button"
                          onClick={() => {
                            detailReturnFocusRef.current = nodeElementRefs.current.get(otherId) ?? null
                            setKeyboardNodeId(otherId)
                            setSelectedNodeId(otherId)
                            setDetailId(otherId)
                            onActiveNodeChange?.(modelNodeById.get(otherId) ?? null)
                          }}
                        >
                          {other?.label ?? otherId}
                        </button>
                      </li>
                    )
                  })}
                </ul>
              ) : (
                <p>当前节点没有关联关系。</p>
              )}
            </section>
          </aside>
        )}

        {detailEdge && !detailNode && (
          <aside
            className="graph-canvas__inspector"
            aria-labelledby="graph-edge-inspector-title"
            ref={inspectorRef}
            tabIndex={-1}
          >
            <header>
              <div>
                <p>关系</p>
                <h4 id="graph-edge-inspector-title">
                  {graphRelationLabels[detailEdge.relType] ?? detailEdge.relType}
                </h4>
              </div>
              <button type="button" aria-label="关闭关系详情" onClick={closeDetail}>
                <X size={16} aria-hidden="true" />
              </button>
            </header>

            <p className="graph-canvas__edge-route">
              {modelNodeById.get(detailEdge.source)?.label ?? detailEdge.source}
              {' → '}
              {modelNodeById.get(detailEdge.target)?.label ?? detailEdge.target}
            </p>

            <dl>
              <div>
                <dt>关系标识</dt>
                <dd>{detailEdge.id}</dd>
              </div>
              <div>
                <dt>关系类型</dt>
                <dd>{detailEdge.relType}</dd>
              </div>
              <div>
                <dt>关系属性</dt>
                <dd><code>{JSON.stringify(detailEdge.properties)}</code></dd>
              </div>
            </dl>

            <section>
              <h5>关系节点</h5>
              <ul>
                {[detailEdge.source, detailEdge.target].map((nodeId) => {
                  const node = modelNodeById.get(nodeId)
                  return (
                    <li key={nodeId}>
                      <button
                        type="button"
                        onClick={() => {
                          detailReturnFocusRef.current = nodeElementRefs.current.get(nodeId) ?? null
                          setSelectedEdgeId(null)
                          setSelectedNodeId(nodeId)
                          setDetailId(nodeId)
                          setKeyboardNodeId(nodeId)
                          onActiveNodeChange?.(node ?? null)
                        }}
                      >
                        {node ? `${graphNodeKindLabels[node.kind]} · ${node.label}` : nodeId}
                      </button>
                    </li>
                  )
                })}
              </ul>
            </section>
          </aside>
        )}
      </div>
    </section>
  )
}
