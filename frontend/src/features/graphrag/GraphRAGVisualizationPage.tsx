import { useCallback, useEffect, useMemo, useState } from 'react'
import { Network, RefreshCw, Search } from 'lucide-react'
import { ApiRequestError } from '../../api/client'
import { getEvidence, getGraphData, getGraphDetail, queryGraph, type EvidenceData, type GraphData, type GraphEdge, type GraphNode, type QueryResult } from './api'
import './GraphRAGVisualizationPage.css'

type Props = { workspaceId: string }
type Selected = { kind: 'entity'; item: GraphNode } | { kind: 'relationship'; item: GraphEdge } | null

export function GraphRAGVisualizationPage({ workspaceId }: Props) {
  const [data, setData] = useState<GraphData | null>(null)
  const [community, setCommunity] = useState('')
  const [focus, setFocus] = useState('')
  const [hops, setHops] = useState(1)
  const [search, setSearch] = useState('')
  const [selected, setSelected] = useState<Selected>(null)
  const [evidence, setEvidence] = useState<EvidenceData[]>([])
  const [evidenceLoading, setEvidenceLoading] = useState(false)
  const [query, setQuery] = useState('')
  const [queryResult, setQueryResult] = useState<QueryResult | null>(null)
  const [error, setError] = useState<string | null>(null)
  const [loading, setLoading] = useState(true)

  const load = useCallback(async () => {
    setLoading(true); setError(null)
    try { setData(await getGraphData(workspaceId, { communityId: community || undefined, entityId: focus || undefined, hops })) }
    catch (cause) { setError(cause instanceof ApiRequestError ? cause.message : 'GraphRAG 产物读取失败') }
    finally { setLoading(false) }
  }, [workspaceId, community, focus, hops])
  useEffect(() => {
    const timer = window.setTimeout(() => { void load() }, 0)
    return () => window.clearTimeout(timer)
  }, [load])

  const positioned = useMemo(() => {
    if (!data) return []
    const radius = Math.max(100, Math.min(215, data.nodes.length * 12))
    return data.nodes.map((node, index) => {
      const angle = (index / Math.max(data.nodes.length, 1)) * Math.PI * 2 - Math.PI / 2
      return { node, x: 380 + Math.cos(angle) * radius, y: 225 + Math.sin(angle) * Math.min(radius * 0.75, 165) }
    })
  }, [data])
  const byId = useMemo(() => new Map(positioned.map(item => [item.node.id, item])), [positioned])
  const visibleNodes = positioned.filter(({ node }) => !search || node.label.toLowerCase().includes(search.toLowerCase()))

  async function select(item: Selected) {
    setSelected(item)
    setEvidence([])
    if (!item) return
    try {
      const detail = await getGraphDetail(workspaceId, item.kind, item.item.id)
      const selectedItem = detail.element as GraphNode | GraphEdge
      setSelected({ kind: item.kind, item: selectedItem as never })
      setEvidenceLoading(true)
      setEvidence(await Promise.all((selectedItem.evidence_ids ?? []).map(id => getEvidence(workspaceId, id))))
    } catch { /* the graph response remains useful if detail is unavailable */ }
    finally { setEvidenceLoading(false) }
  }
  async function submitQuery() {
    if (!query.trim()) return
    try { setQueryResult(await queryGraph(workspaceId, query.trim())) } catch (cause) { setError(cause instanceof ApiRequestError ? cause.message : '查询失败') }
  }

  return <main className="graphrag-page">
    <header className="graphrag-header"><div><p className="eyebrow">DEVELOPER / READ ONLY</p><h1><Network size={24} /> GraphRAG 知识图谱</h1><p>展示 Microsoft GraphRAG 已生成的真实 artifacts，不执行重建或二次图谱生成。</p></div><button className="ghost-button" onClick={() => void load()} disabled={loading}><RefreshCw size={16} /> 刷新</button></header>
    {error && <div className="graphrag-error" role="alert">{error}</div>}
    <section className="graphrag-stats">{['documents', 'entities', 'relationships', 'communities', 'text_units'].map(key => <div className="stat-card" key={key}><span>{key.replace('_', ' ')}</span><strong>{data?.stats[key] ?? '—'}</strong></div>)}<div className="stat-card"><span>index</span><strong>{data?.index_version ?? '—'}</strong></div></section>
    <section className="graphrag-toolbar"><label>社区<select value={community} onChange={event => setCommunity(event.target.value)}><option value="">全部社区</option>{data?.communities.map(item => <option value={item.id} key={item.id}>{item.title || item.id}</option>)}</select></label><label>邻居层数<select value={hops} onChange={event => setHops(Number(event.target.value))}><option value={1}>1-hop</option><option value={2}>2-hop</option></select></label><label className="search-field"><Search size={16} /><input placeholder="搜索节点名称（回车聚焦）" value={search} onChange={event => setSearch(event.target.value)} onKeyDown={event => { if (event.key === 'Enter') setFocus(data?.nodes.find(node => node.label.toLowerCase().includes(search.toLowerCase()))?.id ?? '') }} /></label><span className="toolbar-status">workspace: {workspaceId} · {data?.build_status ?? (loading ? 'loading' : 'unknown')}</span></section>
    {data?.warning && <div className="graphrag-warning">{data.warning}</div>}
    <section className="graphrag-layout"><div className="graph-card"><div className="graph-card__title"><strong>实体关系图</strong><span>{visibleNodes.length} nodes / {data?.edges.length ?? 0} edges</span></div><svg className="graph-svg" viewBox="0 0 760 450" role="img" aria-label="GraphRAG entity relationship graph">{data?.edges.map(edge => { const source = byId.get(edge.source); const target = byId.get(edge.target); return source && target ? <g key={edge.id} onClick={() => void select({ kind: 'relationship', item: edge })} className="graph-edge"><line x1={source.x} y1={source.y} x2={target.x} y2={target.y} /><title>{edge.label}</title></g> : null })}{visibleNodes.map(({ node, x, y }) => <g key={node.id} transform={`translate(${x},${y})`} onClick={() => void select({ kind: 'entity', item: node })} className={`graph-node${selected?.kind === 'entity' && selected.item.id === node.id ? ' is-selected' : ''}`}><circle r={Math.max(8, Math.min(18, 8 + node.degree / 3))} /><text y={30} textAnchor="middle">{node.label.slice(0, 18)}</text><title>{node.description || node.label}</title></g>)}</svg></div><aside className="detail-card"><h2>{selected ? (selected.kind === 'entity' ? '实体详情' : '关系详情') : '选择图元素'}</h2>{selected ? <><h3>{selected.item.label || selected.item.id}</h3><p>{selected.item.description || '暂无描述'}</p><dl><dt>类型</dt><dd>{'type' in selected.item ? selected.item.type : `${selected.item.source} → ${selected.item.target}`}</dd><dt>knowledge_ids</dt><dd>{selected.item.knowledge_ids.join(', ') || '—'}</dd><dt>evidence_ids</dt><dd>{selected.item.evidence_ids.join(', ') || '—'}</dd><dt>source_ids</dt><dd>{selected.item.source_ids.join(', ') || '—'}</dd></dl><section className="evidence-panel"><h3>证据正文与来源</h3>{evidenceLoading && <p>正在加载 Evidence…</p>}{!evidenceLoading && evidence.length === 0 && <p>该元素暂无可读取的 evidence_id。</p>}{evidence.map(item => <article className="evidence-item" key={item.evidence_id}><small>{item.evidence_id}</small><blockquote>{item.excerpt || '暂无摘录'}</blockquote><p>{item.text}</p><dl><dt>来源</dt><dd>{item.source_name || item.source_id || '—'}</dd><dt>URL</dt><dd>{item.source_url ? <a href={item.source_url} target="_blank" rel="noreferrer">{item.source_url}</a> : '—'}</dd><dt>时间</dt><dd>{item.published_at || item.collected_at || item.created_at || '—'}</dd></dl></article>)}</section></> : <p>点击节点或边查看原始产物关联的知识、证据和来源 ID。</p>}</aside></section>
    <section className="query-card"><div><h2>Local Search 查询台</h2><p>复用现有 GraphRAG local_search；查询结果不会通过文本猜测高亮节点。</p></div><textarea value={query} onChange={event => setQuery(event.target.value)} placeholder="输入查询，例如：哪些技能与数据工程相关？" /><button className="primary-button" onClick={() => void submitQuery()} disabled={!query.trim()}>查询</button>{queryResult && <pre>{queryResult.answer || JSON.stringify(queryResult.context, null, 2)}</pre>}</section>
  </main>
}
