export type JsonPrimitive = string | number | boolean | null

export type JsonValue =
  | JsonPrimitive
  | JsonObject
  | JsonValue[]

export type JsonObject = {
  [key: string]: JsonValue
}

export type JobSkillGraphEdge = {
  relationship: JsonObject
  skill: JsonObject
}

export type GraphEvidenceEdge = {
  evidence: JsonObject
  source: JsonObject | null
}

export type JobGraphData = {
  job: JsonObject
  field: JsonObject | null
  skills: JobSkillGraphEdge[]
  evidences: GraphEvidenceEdge[]
}

export type FieldGraphData = {
  field: JsonObject
  jobs: JsonObject[]
  skill_edges: JobSkillGraphEdge[]
  evidences_by_job: Record<string, GraphEvidenceEdge[]>
}

export type CreateGraphSnapshotInput = {
  rebuild: boolean
  label: string | null
}

export type GraphSnapshotBuildResult = {
  snapshot_id: string
  job_count: number
  skill_count: number
  field_count: number
  evidence_count: number
  source_count: number
  edge_count: number
  created_at: string
  rebuild_performed: boolean
}

export type GraphSnapshotNode = {
  labels: string[]
  properties: JsonObject
}

export type GraphSnapshotEdge = {
  source_element_id: string
  target_element_id: string
  relationship_id: string
  rel_type: string
  properties: JsonObject
}

export type GraphSnapshotStats = {
  job_count: number
  skill_count: number
  field_count: number
  evidence_count: number
  source_count: number
  edge_count: number | null
}

export type GraphSnapshotExport = {
  snapshot_id: string
  label: string | null
  created_at: string
  nodes: GraphSnapshotNode[]
  edges: GraphSnapshotEdge[]
  stats: GraphSnapshotStats
}
