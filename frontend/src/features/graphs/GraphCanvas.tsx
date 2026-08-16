import { useEffect, useMemo, useRef, useState, type ReactNode } from 'react'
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
  type GraphViewNode,
} from './graphModel'
import type { GraphSnapshotExport } from './types'
import './GraphCanvas.css'

const canvasWidth = 1100
const canvasHeight = 700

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
  Job: 12,
  Field: 10,
  Skill: 9,
  Evidence: 6,
  Source: 8,
  Unknown: 6,
}

const hopOptions = [1, 2, 3] as const
const denseOverviewLabelLimit = 48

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
  const [activeFilterMenu, setActiveFilterMenu] =
    useState<FilterMenuKey | null>(null)
  const filterDockRef = useRef<HTMLDivElement>(null)
  const filterTriggerRef = useRef<HTMLButtonElement | null>(null)
  const detailReturnFocusRef = useRef<SVGCircleElement | null>(null)
  const inspectorRef = useRef<HTMLElement>(null)
  const nodeElementRefs = useRef(new Map<string, SVGCircleElement>())
  const detailOpenTimerRef = useRef<number | null>(null)

  function clearPendingDetail() {
    if (detailOpenTimerRef.current === null) return
    window.clearTimeout(detailOpenTimerRef.current)
    detailOpenTimerRef.current = null
  }

  function scheduleDetail(nodeId: string, trigger: SVGCircleElement) {
    clearPendingDetail()
    detailReturnFocusRef.current = trigger
    // 等待浏览器确认这不是双击；否则第一次 click 会先打开检查器。
    detailOpenTimerRef.current = window.setTimeout(() => {
      detailOpenTimerRef.current = null
      setDetailId(nodeId)
    }, 220)
  }

  function openDetail(nodeId: string, trigger: SVGCircleElement) {
    clearPendingDetail()
    detailReturnFocusRef.current = trigger
    setDetailId(nodeId)
  }

  function closeDetail() {
    const returnTarget = detailReturnFocusRef.current
    setDetailId(null)
    if (returnTarget?.isConnected) returnTarget.focus()
  }

  function focusPivot(nodeId: string) {
    clearPendingDetail()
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
    [filtered, activePivotId, maxHops],
  )
  const overview = useMemo(
    () => (activePivotId
      ? null
      : layoutGraph(filtered, { width: canvasWidth, height: canvasHeight })),
    [filtered, activePivotId],
  )

  const positions = ego?.positions ?? overview ?? new Map()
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
    const gap = Math.min(canvasWidth, canvasHeight) / 2 / (ego.maxHop + 0.65)
    return Array.from({ length: ego.maxHop }, (_, index) => gap * (index + 1))
  }, [ego])

  const detailNode = detailId ? nodeById.get(detailId) ?? null : null
  const detailEdges = detailNode
    ? filtered.edges.filter(
      (edge) => edge.source === detailNode.id || edge.target === detailNode.id,
    )
    : []
  const pivotNode: GraphViewNode | null = activePivotId
    ? nodeById.get(activePivotId) ?? null
    : null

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

  useEffect(() => () => {
    if (detailOpenTimerRef.current !== null) {
      window.clearTimeout(detailOpenTimerRef.current)
    }
  }, [])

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

      <div className={`graph-canvas__stage${detailNode ? ' has-inspector' : ''}`}>
        {view === 'graph' ? (
          visibleNodes.length === 0 ? (
            <p className="graph-canvas__empty">当前筛选条件下没有可显示的节点。</p>
          ) : (
            <svg
              className={`graph-canvas__svg${ego ? ' is-ego' : ''}`}
              viewBox={`0 0 ${canvasWidth} ${canvasHeight}`}
              role="group"
              aria-label={pivotNode
                ? `以 ${pivotNode.label} 为支点的星状关系图，${visibleNodes.length} 个节点、${visibleEdges.length} 条关系。完整数据可切换到表格视图。`
                : `图谱总览，${visibleNodes.length} 个节点、${visibleEdges.length} 条关系。完整数据可切换到表格视图。`}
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
                const touchesPivot = activePivotId
                  && (edge.source === activePivotId || edge.target === activePivotId)
                return (
                  <line
                    key={edge.id}
                    x1={source.x} y1={source.y}
                    x2={target.x} y2={target.y}
                    className={`graph-canvas__edge${touchesPivot ? ' is-spoke' : ''}`}
                  />
                )
              })}
            </g>

            <g>
              {visibleNodes.map((node) => {
                const point = positions.get(node.id)!
                const hop = hops?.get(node.id) ?? null
                const isPivot = node.id === activePivotId
                // 强度随跳数递减：第一跳最实，越外圈越淡。
                const hopClass = hop === null ? '' : ` is-hop-${Math.min(hop, 3)}`
                return (
                  <g
                    key={node.id}
                    transform={`translate(${point.x} ${point.y})`}
                    className={`graph-canvas__node graph-canvas__node--${node.kind.toLowerCase()}${hopClass}${isPivot ? ' is-pivot' : ''}`}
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
                      onClick={(event) => scheduleDetail(node.id, event.currentTarget)}
                      onDoubleClick={() => focusPivot(node.id)}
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
            </svg>
          )
        ) : (
          <div className="graph-canvas__table-wrap">
            <table className="graph-canvas__table">
              <caption>关系列表（{visibleEdges.length} 条）</caption>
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
                        <button type="button" onClick={() => setDetailId(otherId)}>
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
          单击节点看详情，双击设为支点；键盘方向键可切换节点
          {ego ? '，只有支点与第一跳显示名称' : ''}。
        </p>
      )}

    </section>
  )
}
