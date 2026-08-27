import { useState } from 'react'
import { apiRequest } from '../../api/client'

type DebugData = { stages: Record<string, Array<{ evidence_id: string; rank: number; score: number | null }>> }

export function EvidenceDebugPage({ workspaceId }: { workspaceId: string }) {
  const [query, setQuery] = useState('Which Evidence says AI Agent Engineer requires Python?')
  const [result, setResult] = useState<DebugData>()
  const [error, setError] = useState<string>()
  const [loading, setLoading] = useState(false)
  async function search() {
    setLoading(true); setError(undefined)
    try { const response = await apiRequest<DebugData>('/internal/evidence/debug/search', { method: 'POST', body: JSON.stringify({ workspace_id: workspaceId, query, top_k: 10, retrieval_mode: 'hybrid' }) }); setResult(response) }
    catch (cause) { setError(cause instanceof Error ? cause.message : 'Debug API 不可用') }
    finally { setLoading(false) }
  }
  return <main className="resource-page" aria-labelledby="evidence-debug-heading"><header className="resource-page__header"><div><p className="eyebrow">RAG PHASE 6</p><h1 id="evidence-debug-heading">Evidence Debug</h1><p>观察 Sparse、Dense、RRF、Reranker 与最终 Policy 排名演化。</p></div></header><section className="resource-page__content"><label htmlFor="evidence-debug-query">Query</label><textarea id="evidence-debug-query" value={query} onChange={(event) => setQuery(event.target.value)} rows={3} /><button type="button" onClick={() => void search()} disabled={loading || !query.trim()}>{loading ? '检索中…' : '运行 Debug Search'}</button>{error && <p role="alert">{error}</p>}{result && Object.entries(result.stages).map(([name, items]) => <section key={name}><h2>{name}</h2><ol>{items.map((item) => <li key={`${name}-${item.evidence_id}`}><code>{item.evidence_id}</code> <small>score={item.score ?? '—'}</small></li>)}</ol></section>)}</section></main>
}
