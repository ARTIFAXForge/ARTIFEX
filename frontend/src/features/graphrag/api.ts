import { apiRequest } from '../../api/client'

export type GraphNode = {
  id: string
  label: string
  type: string
  description: string
  community_id: string | null
  community_ids: string[]
  degree: number
  knowledge_ids: string[]
  evidence_ids: string[]
  source_ids: string[]
  knowledge_class: string[]
}
export type GraphEdge = {
  id: string
  source: string
  target: string
  label: string
  description: string
  weight: number
  knowledge_ids: string[]
  evidence_ids: string[]
  source_ids: string[]
  knowledge_class: string[]
}
export type GraphData = {
  workspace_id: string
  index_version: string
  build_status: string
  stats: Record<string, number>
  nodes: GraphNode[]
  edges: GraphEdge[]
  communities: Array<{ id: string; title: string; level: number | null }>
  warning: string | null
}
export type GraphDetail = { kind: string; element: GraphNode | GraphEdge; evidence: Array<{ knowledge_id: string }> }
export type QueryResult = { query: string; answer: string | null; context: unknown; metadata: Record<string, unknown> }
export type EvidenceData = { evidence_id: string; text: string; excerpt: string; source_name: string | null; source_id: string | null; source_url: string | null; published_at: string | null; collected_at: string | null; created_at: string | null }

export function getGraphData(workspaceId: string, params: { communityId?: string; entityId?: string; hops?: number } = {}, signal?: AbortSignal) {
  const query = new URLSearchParams()
  if (params.communityId) query.set('community_id', params.communityId)
  if (params.entityId) query.set('entity_id', params.entityId)
  if (params.hops) query.set('hops', String(params.hops))
  return apiRequest<GraphData>(`/dev/graphrag/${encodeURIComponent(workspaceId)}/graph${query.size ? `?${query}` : ''}`, { signal })
}
export function getGraphDetail(workspaceId: string, kind: 'entity' | 'relationship', id: string, signal?: AbortSignal) {
  return apiRequest<GraphDetail>(`/dev/graphrag/${encodeURIComponent(workspaceId)}/${kind === 'entity' ? 'entities' : 'relationships'}/${encodeURIComponent(id)}`, { signal })
}
export function queryGraph(workspaceId: string, query: string, signal?: AbortSignal) {
  return apiRequest<QueryResult>(`/dev/graphrag/${encodeURIComponent(workspaceId)}/query`, { method: 'POST', body: JSON.stringify({ query }), signal })
}

export function getEvidence(workspaceId: string, evidenceId: string, signal?: AbortSignal) {
  return apiRequest<EvidenceData>(`/dev/evidence/${encodeURIComponent(workspaceId)}/${encodeURIComponent(evidenceId)}`, { signal })
}
