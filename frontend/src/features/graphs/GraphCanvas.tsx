import {
  useEffect,
  useMemo,
  useRef,
  useState,
  type PointerEvent as ReactPointerEvent,
  type ReactNode,
  type WheelEvent as ReactWheelEvent,
} from 'react'
import {
  ChevronDown,
  RotateCcw,
  Search,
  SlidersHorizontal,
  Target,
  X,
} from 'lucide-react'
import {
  applyGraphFilters,
  buildGraphModel,
  emptyGraphFilters,
  graphNodeKindLabels,
  graphRelationLabels,
  layoutEgoGraph,
  layoutGraph,
  type GraphFilters,
  type GraphNodeKind,
  type GraphPoint,
  type GraphViewNode,
} from './graphModel'
import type { GraphSnapshotExport } from './types'
import './GraphCanvas.css'

const defaultCanvasWidth = 1100
const defaultCanvasHeight = 700
const minZoom = 0.65
// 密集图谱需要更高倍率来区分相邻节点；保留 800% 安全上限，避免无限放大造成失去画布定位。
const maxZoom = 8
const zoomStep = 0.15

/** 技术栈标签与后端 SkillCategory 枚举一一对应，未登记的值原样显示。 */
const skillCategoryLabels: Record<string, string> = {
  software_development: '软件开发',
  data_ai: '数据与人工智能',
  digital_tools: '数字化工具',
  infrastructure_network: '基础设施与网络',
  cybersecurity_privacy: '安全与隐私',
  hardware_automation: '硬件与自动化',
  science_engineering: '科学与工程',
  quantitative_methods: '量化方法',
  business_finance: '业务与财务',
  sales_marketing: '销售与市场',
  operations_supply_chain: '运营与供应链',
  service_customer: '服务与客户',
  law_policy_compliance: '法务与合规',
  quality_safety: '质量与安全',
  domain_knowledge: '行业知识',
  design_creative: '设计与创意',
  education_training: '教育与培训',
  language_communication: '语言与沟通',
  interpersonal: '人际协作',
  management_leadership: '管理与领导',
  physical_practical: '体能与实务',
}

/** 级别标签与后端 JobLevel 枚举一一对应。 */
const jobLevelLabels: Record<string, string> = {
  intern: '实习',
  junior: '初级',
  intermediate: '中级',
  senior: '高级',
  expert: '专家',
}

const nodeRadius: Record<GraphNodeKind, number> = {
  Job: 4,
  Field: 3.6,
  Skill: 2.9,
  Evidence: 2.2,
  Source: 3.2,
  Unknown: 2.5,
}

const hopOptions = [1, 2, 3] as const
const denseOverviewLabelLimit = 48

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
        <ChevronDown size={13} aria-hidden="true" />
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

export type GraphCanvasProps = {
  snapshot: GraphSnapshotExport
}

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
export function GraphCanvas({ snapshot }: GraphCanvasProps): ReactNode {
  const model = useMemo(() => buildGraphModel(snapshot), [snapshot])
  const [filters, setFilters] = useState<GraphFilters>(() => emptyGraphFilters(model))
  const [pivotId, setPivotId] = useState<string | null>(null)
  const [maxHops, setMaxHops] = useState<number>(2)
  const [detailId, setDetailId] = useState<string | null>(null)
  const [view, setView] = useState<'graph' | 'table'>('graph')
  const [keyboardNodeId, setKeyboardNodeId] = useState<string | null>(null)
  const [selectedNodeId, setSelectedNodeId] = useState<string | null>(null)
  const [activeFilterMenu, setActiveFilterMenu] =
    useState<FilterMenuKey | null>(null)
  const filterDockRef = useRef<HTMLDivElement>(null)
  const stageRef = useRef<HTMLDivElement>(null)
  const filterTriggerRef = useRef<HTMLButtonElement | null>(null)
  const detailReturnFocusRef = useRef<SVGCircleElement | null>(null)
  const inspectorRef = useRef<HTMLElement>(null)
  const nodeElementRefs = useRef(new Map<string, SVGCircleElement>())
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

  function scheduleDetail(nodeId: string, trigger: SVGCircleElement) {
    setSelectedNodeId(nodeId)
    detailReturnFocusRef.current = trigger
    setDetailId(nodeId)
  }

  function openDetail(nodeId: string, trigger: SVGCircleElement) {
    setSelectedNodeId(nodeId)
    detailReturnFocusRef.current = trigger
    setDetailId(nodeId)
  }

  function closeDetail() {
    const returnTarget = detailReturnFocusRef.current
    setDetailId(null)
    if (returnTarget?.isConnected) returnTarget.focus()
  }

  function clearGraphSelection() {
    setSelectedNodeId(null)
    setDetailId(null)
    setPivotId(null)
    setHoveredNodeId(null)
    setMaxHops(2)
  }

  function focusPivot(nodeId: string) {
    if (pivotId === nodeId) {
      clearGraphSelection()
      return
    }
    setSelectedNodeId(nodeId)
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

  const filtered = useMemo(() => applyGraphFilters(model, filters), [model, filters])
  const nodeById = useMemo(
    () => new Map(filtered.nodes.map((node) => [node.id, node])),
    [filtered],
  )

  /* 筛选变化后原支点可能已不在图内；读取时派生，不用 effect 反向清 state。 */
  const activePivotId = pivotId && nodeById.has(pivotId) ? pivotId : null

  const ego = useMemo(
    () => (activePivotId
      ? layoutEgoGraph(filtered, {
        pivotId: activePivotId,
        width: canvasWidth,
        height: canvasHeight,
        maxHops,
      })
      : null),
    [canvasHeight, canvasWidth, filtered, activePivotId, maxHops],
  )
  const overview = useMemo(
    () => (activePivotId
      ? null
      : layoutGraph(filtered, { width: canvasWidth, height: canvasHeight })),
    [canvasHeight, canvasWidth, filtered, activePivotId],
  )

  const basePositions = useMemo(
    () => ego?.positions ?? overview ?? new Map<string, GraphPoint>(),
    [ego, overview],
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

  /** 支点视图只画进入布局的节点，其余按"未纳入"如实计数，不画在角落充数。 */
  const visibleNodes = ego
    ? filtered.nodes.filter((node) => positions.has(node.id))
    : filtered.nodes
  const visibleEdges = filtered.edges.filter(
    (edge) => positions.has(edge.source) && positions.has(edge.target),
  )
  const overviewLabelsCollapsed = !ego
    && visibleNodes.length > denseOverviewLabelLimit
  const keyboardFocusId = keyboardNodeId
    && visibleNodes.some((node) => node.id === keyboardNodeId)
    ? keyboardNodeId
    : visibleNodes[0]?.id ?? null

  const ringRadii = useMemo(() => {
    if (!ego || ego.maxHop < 1) return []
    const padding = Math.max(48, Math.min(canvasWidth, canvasHeight) * 0.1)
    const safeRadius = Math.max(1, Math.min(canvasWidth, canvasHeight) / 2 - padding)
    const gap = safeRadius / (ego.maxHop + 0.65)
    return Array.from({ length: ego.maxHop }, (_, index) => gap * (index + 1))
  }, [canvasHeight, canvasWidth, ego])

  const detailNode = detailId ? nodeById.get(detailId) ?? null : null
  const detailEdges = detailNode
    ? filtered.edges.filter(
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
    if (!emphasisNodeId || !positions.has(emphasisNodeId)) return null

    const nodeIds = new Set([emphasisNodeId])
    const edgeIds = new Set<string>()
    for (const edge of filtered.edges) {
      if (edge.source !== emphasisNodeId && edge.target !== emphasisNodeId) continue
      edgeIds.add(edge.id)
      nodeIds.add(edge.source)
      nodeIds.add(edge.target)
    }
    return { nodeIds, edgeIds }
  }, [emphasisNodeId, filtered.edges, positions])
  const edgeVisualScale = Math.max(
    0.28,
    1 / Math.sqrt(Math.max(1, viewport.scale)),
  )

  useEffect(() => {
    if (!activeFilterMenu && !detailNode) return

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
  }, [activeFilterMenu, detailNode])

  useEffect(() => {
    if (detailNode) inspectorRef.current?.focus()
  }, [detailNode])

  const hiddenByFilter = model.nodes.length - filtered.nodes.length
  const outsideHops = ego ? filtered.nodes.length - visibleNodes.length : 0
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
  }

  function handleCanvasWheel(event: ReactWheelEvent<SVGSVGElement>) {
    event.preventDefault()
    setZoom(viewport.scale + (event.deltaY < 0 ? zoomStep : -zoomStep))
  }

  function handleCanvasPointerDown(event: ReactPointerEvent<SVGSVGElement>) {
    if (event.button !== 0 || event.target !== event.currentTarget) return

    clearGraphSelection()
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
    event.preventDefault()
    event.stopPropagation()
    event.currentTarget.setPointerCapture?.(event.pointerId)
    svgRef.current?.setPointerCapture?.(event.pointerId)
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
    if (event.currentTarget.hasPointerCapture?.(event.pointerId)) {
      event.currentTarget.releasePointerCapture?.(event.pointerId)
    }
    if (svgRef.current?.hasPointerCapture?.(event.pointerId)) {
      svgRef.current.releasePointerCapture?.(event.pointerId)
    }
    nodeDragRef.current = null
    setDraggingNodeId(null)
  }

  return (
    <section className="graph-canvas" aria-label="图谱画布">
      <div className="graph-canvas__toolbar">
        <p className="graph-canvas__headline">
          当前显示 <strong>{visibleNodes.length.toLocaleString()}</strong> 个节点、
          <strong>{visibleEdges.length.toLocaleString()}</strong> 条关系
          {hiddenByFilter > 0 && <span>· 筛选隐藏 {hiddenByFilter}</span>}
          {outsideHops > 0 && <span>· 超出 {maxHops} 跳 {outsideHops}</span>}
          {overviewLabelsCollapsed && <span>· 密集总览已收起名称，搜索或悬停可定位节点</span>}
        </p>
        <div className="graph-canvas__toolbar-actions">
          <div className="graph-canvas__search">
            <Search size={13} aria-hidden="true" />
            <input
              type="search"
              value={filters.search}
              placeholder="搜索节点"
              aria-label="搜索图谱节点"
              onChange={(event) => setFilters({ ...filters, search: event.target.value })}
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
              <RotateCcw size={13} aria-hidden="true" />
            </button>
          </div>
        </div>
      </div>

      {view === 'graph' && (
        <div className="graph-canvas__pivot-bar">
          {pivotNode ? (
            <>
              <span className="graph-canvas__pivot-chip">
                <Target size={12} aria-hidden="true" />
                支点：<strong>{pivotNode.label}</strong>
                <button type="button" aria-label="取消支点，返回总览" onClick={() => setPivotId(null)}>
                  <X size={12} aria-hidden="true" />
                </button>
              </span>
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
            </>
          ) : (
            <span className="graph-canvas__pivot-empty">
              总览视图。搜索定位后双击任意节点，将它设为支点并展开周围关系。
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
          <SlidersHorizontal size={13} aria-hidden="true" /> 筛选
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
            <RotateCcw size={12} aria-hidden="true" /> 重置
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
        className={`graph-canvas__stage${view === 'graph' ? ' is-graph' : ' is-table'}${detailNode ? ' has-inspector' : ''}`}
        ref={stageRef}
      >
        {view === 'graph' ? (
          visibleNodes.length === 0 ? (
            <p className="graph-canvas__empty">当前筛选条件下没有可显示的节点。</p>
          ) : (
            <svg
              ref={svgRef}
              className={`graph-canvas__svg${ego ? ' is-ego' : ''}${isPanning ? ' is-panning' : ''}${draggingNodeId ? ' is-dragging-node' : ''}`}
              viewBox={`0 0 ${canvasWidth} ${canvasHeight}`}
              role="group"
              aria-label={pivotNode
                ? `以 ${pivotNode.label} 为支点的星状关系图，${visibleNodes.length} 个节点、${visibleEdges.length} 条关系。完整数据可切换到表格视图。`
                : `图谱总览，${visibleNodes.length} 个节点、${visibleEdges.length} 条关系。完整数据可切换到表格视图。`}
              onWheel={handleCanvasWheel}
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
                  const baseStrokeWidth = isFocused ? 1.8 : touchesPivot ? 1.5 : 0.8
                  const baseOpacity = isMuted ? 0.14 : isFocused
                    ? 0.92
                    : touchesPivot ? 0.85 : 0.38
                  return (
                    <line
                      key={edge.id}
                      x1={source.x} y1={source.y}
                      x2={target.x} y2={target.y}
                      className={`graph-canvas__edge${touchesPivot ? ' is-spoke' : ''}${isFocused ? ' is-focused' : ''}${isMuted ? ' is-muted' : ''}`}
                      style={{
                        strokeWidth: baseStrokeWidth * edgeVisualScale,
                        opacity: baseOpacity * edgeVisualScale,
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
                  const isPivot = node.id === activePivotId
                  const isFocused = Boolean(emphasis?.nodeIds.has(node.id))
                  const isMuted = Boolean(emphasis && !isFocused)
                  // 强度随跳数递减：第一跳最实，越外圈越淡。
                  const hopClass = hop === null ? '' : ` is-hop-${Math.min(hop, 3)}`
                  return (
                    <g
                      key={node.id}
                      transform={`translate(${point.x} ${point.y})`}
                      className={`graph-canvas__node graph-canvas__node--${node.kind.toLowerCase()}${hopClass}${isPivot ? ' is-pivot' : ''}${node.id === selectedNodeId ? ' is-selected' : ''}${draggingNodeId === node.id ? ' is-dragging' : ''}${isFocused ? ' is-focused' : ''}${isMuted ? ' is-muted' : ''}`}
                    >
                      <title>{graphNodeKindLabels[node.kind]}：{node.label}</title>
                      <circle
                        ref={(element) => {
                          if (element) nodeElementRefs.current.set(node.id, element)
                          else nodeElementRefs.current.delete(node.id)
                        }}
                        r={isPivot ? nodeRadius[node.kind] + 3 : nodeRadius[node.kind]}
                        tabIndex={node.id === keyboardFocusId ? 0 : -1}
                        role="button"
                        aria-label={`${graphNodeKindLabels[node.kind]}：${node.label}${hop === null ? '' : `，距支点 ${hop} 跳`}。方向键切换节点，回车查看详情，空格设为支点`}
                        onClick={(event) => {
                          if (suppressNextNodeClickRef.current) {
                            suppressNextNodeClickRef.current = false
                            return
                          }
                          if (node.id === activePivotId) {
                            if (detailId === node.id) {
                              clearGraphSelection()
                            } else {
                              openDetail(node.id, event.currentTarget)
                            }
                            return
                          }
                          scheduleDetail(node.id, event.currentTarget)
                        }}
                        onDoubleClick={() => focusPivot(node.id)}
                        onPointerDown={(event) => handleNodePointerDown(event, node.id)}
                        onPointerEnter={() => setHoveredNodeId(node.id)}
                        onPointerLeave={() => setHoveredNodeId(null)}
                        onFocus={() => setKeyboardNodeId(node.id)}
                        onKeyDown={(event) => {
                          if (event.key === 'Enter') {
                            event.preventDefault()
                            openDetail(node.id, event.currentTarget)
                          }
                          if (event.key === ' ') { event.preventDefault(); focusPivot(node.id) }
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
                      {(isPivot
                        || (hop === null
                          ? !overviewLabelsCollapsed
                          : hop <= 1)) && (
                        <text y={nodeRadius[node.kind] + 14}>{canvasNodeLabel(node)}</text>
                      )}
                    </g>
                  )
                })}
              </g>
            </g>
            </svg>
          )
        ) : (
          <div className="graph-canvas__table-wrap">
            <table className="graph-canvas__table">
              <caption>关系列表（{visibleEdges.length} 条）</caption>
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
                {visibleEdges.map((edge) => (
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

        {detailNode && (
          <aside
            className="graph-canvas__inspector"
            aria-labelledby="graph-node-inspector-title"
            ref={inspectorRef}
            tabIndex={-1}
          >
            <header>
              <div>
                <p>{graphNodeKindLabels[detailNode.kind]}</p>
                <h4 id="graph-node-inspector-title">{detailNode.label}</h4>
              </div>
              <button type="button" aria-label="关闭节点详情" onClick={closeDetail}>
                <X size={16} aria-hidden="true" />
              </button>
            </header>

            {detailNode.id !== activePivotId && (
              <button
                type="button"
                className="graph-canvas__pivot-action"
                onClick={() => { focusPivot(detailNode.id); closeDetail() }}
              >
                <Target size={13} aria-hidden="true" /> 以此为支点展开
              </button>
            )}

            <dl>
              {Object.entries(detailNode.properties).map(([key, value]) => (
                <div key={key}>
                  <dt>{key}</dt>
                  <dd>{typeof value === 'object' ? JSON.stringify(value) : String(value)}</dd>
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
                    const other = nodeById.get(otherId)
                    return (
                      <li key={edge.id}>
                        <span aria-hidden="true">{isOutgoing ? '→' : '←'}</span>
                        <strong>{graphRelationLabels[edge.relType] ?? edge.relType}</strong>
                        <button
                          type="button"
                          onClick={() => {
                            setSelectedNodeId(otherId)
                            setDetailId(otherId)
                          }}
                        >
                          {other?.label ?? otherId}
                        </button>
                      </li>
                    )
                  })}
                </ul>
              ) : (
                <p>当前筛选下没有可见关系。</p>
              )}
            </section>
          </aside>
        )}
      </div>

      {view === 'graph' && visibleNodes.length > 0 && (
        <p className="graph-canvas__hint">
          单击节点看详情，点击空白清除选中，再次点击当前支点取消支点；拖动节点或分支调整位置，双击设为支点；滚轮缩放、拖拽空白处平移，键盘方向键可切换节点
          {ego ? '，只有支点与第一跳显示名称' : ''}。
        </p>
      )}

    </section>
  )
}
