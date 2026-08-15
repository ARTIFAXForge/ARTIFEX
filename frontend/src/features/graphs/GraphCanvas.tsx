import { useEffect, useMemo, useRef, useState, type ReactNode } from 'react'
import { Search, Target, X } from 'lucide-react'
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

function toggleInSet<T>(set: Set<T>, value: T): Set<T> {
  const next = new Set(set)
  if (next.has(value)) next.delete(value)
  else next.add(value)
  return next
}

function FilterGroup({ title, children }: { title: string; children: ReactNode }): ReactNode {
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
    const dialog = dialogRef.current
    if (!dialog) return
    if (detailNode && !dialog.open) dialog.showModal()
    if (!detailNode && dialog.open) dialog.close()
  }, [detailNode])

  const hiddenByFilter = model.nodes.length - filtered.nodes.length
  const outsideHops = ego ? filtered.nodes.length - visibleNodes.length : 0

  return (
    <section className="graph-canvas" aria-label="图谱画布">
      <div className="graph-canvas__toolbar">
        <p className="graph-canvas__headline">
          当前显示 <strong>{visibleNodes.length.toLocaleString()}</strong> 个节点、
          <strong>{visibleEdges.length.toLocaleString()}</strong> 条关系
          {hiddenByFilter > 0 && <span>· 筛选隐藏 {hiddenByFilter}</span>}
          {outsideHops > 0 && <span>· 超出 {maxHops} 跳 {outsideHops}</span>}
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
              type="button" role="tab" aria-selected={view === 'graph'}
              className={view === 'graph' ? 'is-active' : undefined}
              onClick={() => setView('graph')}
            >关系图</button>
            <button
              type="button" role="tab" aria-selected={view === 'table'}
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
              总览视图。点任意节点将其设为支点，展开它周围的关系。
            </span>
          )}
        </div>
      )}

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
        visibleNodes.length === 0 ? (
          <p className="graph-canvas__empty">当前筛选条件下没有可显示的节点。</p>
        ) : (
          <svg
            className={`graph-canvas__svg${ego ? ' is-ego' : ''}`}
            viewBox={`0 0 ${canvasWidth} ${canvasHeight}`}
            role="img"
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
                    <circle
                      r={isPivot ? nodeRadius[node.kind] + 3 : nodeRadius[node.kind]}
                      tabIndex={0}
                      role="button"
                      aria-label={`${graphNodeKindLabels[node.kind]}：${node.label}${hop === null ? '' : `，距支点 ${hop} 跳`}。回车查看详情`}
                      onClick={() => setDetailId(node.id)}
                      onDoubleClick={() => { setPivotId(node.id); setMaxHops(2) }}
                      onKeyDown={(event) => {
                        if (event.key === 'Enter') { event.preventDefault(); setDetailId(node.id) }
                        if (event.key === ' ') { event.preventDefault(); setPivotId(node.id) }
                      }}
                    />
                    {(isPivot || hop === null || hop <= 1) && (
                      <text y={nodeRadius[node.kind] + 14}>{node.label}</text>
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

      {view === 'graph' && visibleNodes.length > 0 && (
        <p className="graph-canvas__hint">
          单击节点看详情，双击设为支点{ego ? '；只有支点与第一跳显示名称' : ''}。
        </p>
      )}

      <dialog
        className="graph-canvas__dialog"
        ref={dialogRef}
        aria-label={detailNode ? `${graphNodeKindLabels[detailNode.kind]}详情` : '节点详情'}
        onClose={() => setDetailId(null)}
        /*
         * 点遮罩关闭必须用 mousedown 配对判定：打开弹窗的那一次 click 会继续
         * 传播、落在刚出现的遮罩上，只看 click.target 会让弹窗一开即关。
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

            {detailNode.id !== activePivotId && (
              <button
                type="button"
                className="graph-canvas__pivot-action"
                onClick={() => { setPivotId(detailNode.id); setMaxHops(2); setDetailId(null) }}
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
          </article>
        )}
      </dialog>
    </section>
  )
}
