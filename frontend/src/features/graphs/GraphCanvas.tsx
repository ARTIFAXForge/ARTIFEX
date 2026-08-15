import { useMemo, useState, type ReactNode } from 'react'
import { Search, X } from 'lucide-react'
import {
  applyGraphFilters,
  buildGraphModel,
  emptyGraphFilters,
  graphNodeKindLabels,
  graphRelationLabels,
  layoutGraph,
  summariseGraph,
  type GraphFilters,
  type GraphNodeKind,
  type GraphViewNode,
} from './graphModel'
import type { GraphSnapshotExport } from './types'
import './GraphCanvas.css'

const canvasWidth = 900
const canvasHeight = 620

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
  Job: 15,
  Field: 13,
  Skill: 11,
  Evidence: 8,
  Source: 10,
  Unknown: 8,
}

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
  const [selectedId, setSelectedId] = useState<string | null>(null)
  const [view, setView] = useState<'graph' | 'table'>('graph')

  const available = useMemo(() => {
    const kinds = [...new Set(model.nodes.map((node) => node.kind))]
    const relTypes = [...new Set(model.edges.map((edge) => edge.relType))]
    const skillCategories = [...new Set(
      model.nodes.flatMap((node) => (node.skillCategory ? [node.skillCategory] : [])),
    )].sort()
    const jobLevels = [...new Set(
      model.nodes.flatMap((node) => (node.jobLevel ? [node.jobLevel] : [])),
    )].sort((a, b) => {
      const order = Object.keys(jobLevelLabels)
      return order.indexOf(a) - order.indexOf(b)
    })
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
  const summary = useMemo(() => summariseGraph(filtered), [filtered])

  const selected: GraphViewNode | null = selectedId
    ? filtered.nodes.find((node) => node.id === selectedId) ?? null
    : null
  const selectedEdges = selected
    ? filtered.edges.filter((edge) => edge.source === selected.id || edge.target === selected.id)
    : []
  const nodeById = useMemo(
    () => new Map(filtered.nodes.map((node) => [node.id, node])),
    [filtered],
  )

  const hiddenNodeCount = model.nodes.length - filtered.nodes.length

  return (
    <section className="graph-canvas" aria-label="图谱画布">
      <div className="graph-canvas__toolbar">
        <div className="graph-canvas__search">
          <Search size={14} aria-hidden="true" />
          <input
            type="search"
            value={filters.search}
            placeholder="搜索节点名称或属性"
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

      <div className="graph-canvas__body">
        <aside className="graph-canvas__filters" aria-label="图谱筛选">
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
              <p className="graph-canvas__filter-hint">不勾选表示全部技术栈</p>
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
              <p className="graph-canvas__filter-hint">不勾选表示全部级别</p>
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
        </aside>

        <div className="graph-canvas__stage">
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
              <svg
                className="graph-canvas__svg"
                viewBox={`0 0 ${canvasWidth} ${canvasHeight}`}
                role="img"
                aria-label={`图谱关系视图，${filtered.nodes.length} 个节点，${filtered.edges.length} 条关系。完整数据可切换到表格视图查看。`}
              >
                <g>
                  {filtered.edges.map((edge) => {
                    const source = positions.get(edge.source)
                    const target = positions.get(edge.target)
                    if (!source || !target) return null
                    const isActive = selected
                      && (edge.source === selected.id || edge.target === selected.id)
                    return (
                      <line
                        key={edge.id}
                        x1={source.x}
                        y1={source.y}
                        x2={target.x}
                        y2={target.y}
                        className={`graph-canvas__edge graph-canvas__edge--${edge.relType.toLowerCase()}${isActive ? ' is-active' : ''}`}
                      />
                    )
                  })}
                </g>
                <g>
                  {filtered.nodes.map((node) => {
                    const point = positions.get(node.id)
                    if (!point) return null
                    const radius = nodeRadius[node.kind]
                    return (
                      <g
                        key={node.id}
                        transform={`translate(${point.x} ${point.y})`}
                        className={`graph-canvas__node graph-canvas__node--${node.kind.toLowerCase()}${selectedId === node.id ? ' is-selected' : ''}`}
                      >
                        <circle
                          r={radius}
                          tabIndex={0}
                          role="button"
                          aria-label={`${graphNodeKindLabels[node.kind]}：${node.label}`}
                          onClick={() => setSelectedId(node.id)}
                          onKeyDown={(event) => {
                            if (event.key === 'Enter' || event.key === ' ') {
                              event.preventDefault()
                              setSelectedId(node.id)
                            }
                          }}
                        />
                        <text y={radius + 13}>{node.label}</text>
                      </g>
                    )
                  })}
                </g>
              </svg>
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

          <footer className="graph-canvas__stats">
            <span>节点 {filtered.nodes.length} / {model.nodes.length}</span>
            <span>关系 {filtered.edges.length} / {model.edges.length}</span>
            {hiddenNodeCount > 0 && <span>已按筛选隐藏 {hiddenNodeCount} 个节点</span>}
            {summary.kinds.map((item) => (
              <span key={item.kind}>{graphNodeKindLabels[item.kind]} {item.count}</span>
            ))}
          </footer>
        </div>

        {selected && (
          <aside className="graph-canvas__inspector" aria-label="节点详情">
            <header>
              <div>
                <p>{graphNodeKindLabels[selected.kind]}</p>
                <h4>{selected.label}</h4>
              </div>
              <button type="button" aria-label="关闭节点详情" onClick={() => setSelectedId(null)}>
                <X size={15} aria-hidden="true" />
              </button>
            </header>
            <dl>
              {Object.entries(selected.properties).map(([key, value]) => (
                <div key={key}>
                  <dt>{key}</dt>
                  <dd>{typeof value === 'object' ? JSON.stringify(value) : String(value)}</dd>
                </div>
              ))}
            </dl>
            <section>
              <h5>关系（{selectedEdges.length}）</h5>
              {selectedEdges.length ? (
                <ul>
                  {selectedEdges.map((edge) => {
                    const isOutgoing = edge.source === selected.id
                    const otherId = isOutgoing ? edge.target : edge.source
                    const other = nodeById.get(otherId)
                    return (
                      <li key={edge.id}>
                        <span>{isOutgoing ? '→' : '←'}</span>
                        <strong>{graphRelationLabels[edge.relType] ?? edge.relType}</strong>
                        <button type="button" onClick={() => setSelectedId(otherId)}>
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
    </section>
  )
}
