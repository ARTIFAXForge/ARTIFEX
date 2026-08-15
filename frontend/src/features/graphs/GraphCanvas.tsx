import { useEffect, useMemo, useRef, useState, type ReactNode } from 'react'
import { Search, X } from 'lucide-react'
import {
  applyGraphFilters,
  buildGraphModel,
  emptyGraphFilters,
  graphNodeKindLabels,
  graphRelationLabels,
  layoutGraph,
  type GraphFilters,
  type GraphNodeKind,
} from './graphModel'
import type { GraphSnapshotExport } from './types'
import './GraphCanvas.css'

const canvasWidth = 1200
const canvasHeight = 760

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
  Job: 13,
  Field: 11,
  Skill: 9,
  Evidence: 6,
  Source: 8,
  Unknown: 6,
}

/**
 * 节点数超过这个量级时不再默认显示全部标签——密集图里堆满文字反而什么都读不到。
 * 少量节点时保留标签，避免小图看起来空荡荡。
 */
const labelAllThreshold = 24

function toggleInSet<T>(set: Set<T>, value: T): Set<T> {
  const next = new Set(set)
  if (next.has(value)) next.delete(value)
  else next.add(value)
  return next
}

function FilterGroup({
  title,
  children,
}: {
  title: string
  children: ReactNode
}): ReactNode {
  return (
    <fieldset className="graph-canvas__filter-group">
      <legend>{title}</legend>
      {children}
    </fieldset>
  )
}

export type GraphCanvasProps = {
  snapshot: GraphSnapshotExport
}

/**
 * 快照图谱画布。数据全部来自 GET /graphs/snapshots/{id}/export，界面不推导
 * 任何服务端没有返回的关系；被过滤掉或无法关联的部分都会明确计数告知。
 */
export function GraphCanvas({ snapshot }: GraphCanvasProps): ReactNode {
  const model = useMemo(() => buildGraphModel(snapshot), [snapshot])
  const [filters, setFilters] = useState<GraphFilters>(() => emptyGraphFilters(model))
  const [focusId, setFocusId] = useState<string | null>(null)
  const [detailId, setDetailId] = useState<string | null>(null)
  const [view, setView] = useState<'graph' | 'table'>('graph')
  const dialogRef = useRef<HTMLDialogElement>(null)
  const backdropPressRef = useRef(false)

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

  const filtered = useMemo(
    () => applyGraphFilters(model, filters),
    [model, filters],
  )
  const positions = useMemo(
    () => layoutGraph(filtered, { width: canvasWidth, height: canvasHeight }),
    [filtered],
  )
  const nodeById = useMemo(
    () => new Map(filtered.nodes.map((node) => [node.id, node])),
    [filtered],
  )

  /*
   * 筛选变化后，之前选中的节点可能已经不在图里。这里在读取时派生有效值，
   * 而不是用 effect 反向清空 state——后者会多渲染一轮，也更容易写出循环。
   */
  const activeFocusId = focusId && nodeById.has(focusId) ? focusId : null

  /** 聚焦节点的直接邻居；参考图里也只强调这一层。 */
  const neighbourIds = useMemo(() => {
    if (!activeFocusId) return new Set<string>()
    const ids = new Set<string>()
    for (const edge of filtered.edges) {
      if (edge.source === activeFocusId) ids.add(edge.target)
      if (edge.target === activeFocusId) ids.add(edge.source)
    }
    return ids
  }, [filtered, activeFocusId])

  const detailNode = detailId ? nodeById.get(detailId) ?? null : null
  const detailEdges = detailNode
    ? filtered.edges.filter(
      (edge) => edge.source === detailNode.id || edge.target === detailNode.id,
    )
    : []

  useEffect(() => {
    const dialog = dialogRef.current
    if (!dialog) return
    if (detailNode && !dialog.open) dialog.showModal()
    if (!detailNode && dialog.open) dialog.close()
  }, [detailNode])

  const showAllLabels = !activeFocusId && filtered.nodes.length <= labelAllThreshold
  const hiddenNodeCount = model.nodes.length - filtered.nodes.length

  function openNode(nodeId: string) {
    setFocusId(nodeId)
    setDetailId(nodeId)
  }

  return (
    <section className="graph-canvas" aria-label="图谱画布">
      <div className="graph-canvas__toolbar">
        <p className="graph-canvas__headline">
          当前显示 <strong>{filtered.nodes.length.toLocaleString()}</strong> 个节点、
          <strong>{filtered.edges.length.toLocaleString()}</strong> 条关系
          {hiddenNodeCount > 0 && <span>（已按筛选隐藏 {hiddenNodeCount} 个）</span>}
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
          <div className="graph-canvas__views" role="tablist" aria-label="图谱视图">
            <button
              type="button"
              role="tab"
              aria-selected={view === 'graph'}
              className={view === 'graph' ? 'is-active' : undefined}
              onClick={() => setView('graph')}
            >
              关系图
            </button>
            <button
              type="button"
              role="tab"
              aria-selected={view === 'table'}
              className={view === 'table' ? 'is-active' : undefined}
              onClick={() => setView('table')}
            >
              表格
            </button>
          </div>
        </div>
      </div>

      <div className="graph-canvas__filters" aria-label="图谱筛选">
        <FilterGroup title="节点类型">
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
        </FilterGroup>

        <FilterGroup title="关系类型">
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
        </FilterGroup>

        {available.skillCategories.length > 0 && (
          <FilterGroup title="技术栈">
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
          </FilterGroup>
        )}

        {available.jobLevels.length > 0 && (
          <FilterGroup title="岗位级别">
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
          </FilterGroup>
        )}
      </div>

      {model.danglingEdgeCount > 0 && (
        <p className="graph-canvas__warning" role="status">
          有 {model.danglingEdgeCount} 条关系的端点不在节点列表中，无法绘制。
          服务端未随节点返回 element_id 时会出现这种情况，此处不补画推测的连线。
        </p>
      )}

      {view === 'graph' ? (
        filtered.nodes.length === 0 ? (
          <p className="graph-canvas__empty">当前筛选条件下没有可显示的节点。</p>
        ) : (
          <div className="graph-canvas__stage">
            <svg
              className={`graph-canvas__svg${activeFocusId ? ' has-focus' : ''}`}
              viewBox={`0 0 ${canvasWidth} ${canvasHeight}`}
              role="img"
              aria-label={`图谱关系视图，${filtered.nodes.length} 个节点，${filtered.edges.length} 条关系。完整数据可切换到表格视图查看。`}
            >
              {/* 点空白处取消聚焦 */}
              <rect
                width={canvasWidth}
                height={canvasHeight}
                fill="transparent"
                onClick={() => setFocusId(null)}
              />
              <g>
                {filtered.edges.map((edge) => {
                  const source = positions.get(edge.source)
                  const target = positions.get(edge.target)
                  if (!source || !target) return null
                  const isActive = activeFocusId
                    && (edge.source === activeFocusId || edge.target === activeFocusId)
                  return (
                    <line
                      key={edge.id}
                      x1={source.x}
                      y1={source.y}
                      x2={target.x}
                      y2={target.y}
                      className={`graph-canvas__edge${isActive ? ' is-active' : ''}`}
                    />
                  )
                })}
              </g>
              <g>
                {filtered.nodes.map((node) => {
                  const point = positions.get(node.id)
                  if (!point) return null
                  const isFocus = node.id === activeFocusId
                  const isNeighbour = neighbourIds.has(node.id)
                  const showLabel = showAllLabels || isFocus || isNeighbour
                  const state = isFocus
                    ? ' is-focus'
                    : isNeighbour
                      ? ' is-neighbour'
                      : ''
                  return (
                    <g
                      key={node.id}
                      transform={`translate(${point.x} ${point.y})`}
                      className={`graph-canvas__node graph-canvas__node--${node.kind.toLowerCase()}${state}`}
                    >
                      <circle
                        r={nodeRadius[node.kind]}
                        tabIndex={0}
                        role="button"
                        aria-label={`${graphNodeKindLabels[node.kind]}：${node.label}，回车查看详情`}
                        onClick={() => openNode(node.id)}
                        onFocus={() => setFocusId(node.id)}
                        onKeyDown={(event) => {
                          if (event.key === 'Enter' || event.key === ' ') {
                            event.preventDefault()
                            openNode(node.id)
                          }
                        }}
                      />
                      {showLabel && (
                        <text y={nodeRadius[node.kind] + 14}>{node.label}</text>
                      )}
                    </g>
                  )
                })}
              </g>
            </svg>
            <p className="graph-canvas__hint">
              {activeFocusId
                ? '已聚焦一个节点，只显示它与直接相邻节点的名称；点击空白处取消。'
                : '点击任意节点查看详情与关系。'}
            </p>
          </div>
        )
      ) : (
        <div className="graph-canvas__table-wrap">
          <table className="graph-canvas__table">
            <caption>关系列表（{filtered.edges.length} 条）</caption>
            <thead>
              <tr><th scope="col">起点</th><th scope="col">关系</th><th scope="col">终点</th><th scope="col">属性</th></tr>
            </thead>
            <tbody>
              {filtered.edges.map((edge) => (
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

      <dialog
        className="graph-canvas__dialog"
        ref={dialogRef}
        aria-label={detailNode ? `${graphNodeKindLabels[detailNode.kind]}详情` : '节点详情'}
        onClose={() => setDetailId(null)}
        /*
         * 点遮罩关闭。必须用 mousedown 配对判定：打开弹窗的那一次 click 会继续
         * 传播，落在刚出现的遮罩上，只看 click.target 会让弹窗一开即关。
         * 而那次 mousedown 发生在节点上、弹窗还不存在，因此不会误判。
         */
        onMouseDown={(event) => {
          backdropPressRef.current = event.target === dialogRef.current
        }}
        onClick={(event) => {
          if (backdropPressRef.current && event.target === dialogRef.current) {
            setDetailId(null)
          }
          backdropPressRef.current = false
        }}
      >
        {detailNode && (
          <article className="graph-canvas__dialog-body">
            <header>
              <div>
                <p>{graphNodeKindLabels[detailNode.kind]}</p>
                <h4>{detailNode.label}</h4>
              </div>
              <button type="button" aria-label="关闭节点详情" onClick={() => setDetailId(null)}>
                <X size={16} aria-hidden="true" />
              </button>
            </header>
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
                        <button type="button" onClick={() => openNode(otherId)}>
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
          </article>
        )}
      </dialog>
    </section>
  )
}
