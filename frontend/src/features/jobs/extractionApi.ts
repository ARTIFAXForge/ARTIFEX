import { apiRequest } from '../../api/client.ts'
import type { JobLevel } from './api.ts'

export type ExtractionRevisionSource = 'ai' | 'human' | 'import' | 'restore'

export type ExtractionText = {
  text: string
  confidence: number
  evidence_ids: string[]
}

export type ExtractionSkill = {
  skill_id: string
  name: string
  required: boolean
  weight: number
  confidence: number
  evidence_ids: string[]
  category?: string | null
}

export type ExtractionPayload = {
  title: string
  field: string
  level: JobLevel
  definition: ExtractionText
  responsibilities: ExtractionText[]
  application_scenarios: ExtractionText[]
  skills: ExtractionSkill[]
  overall_confidence: number
  warnings: string[]
}

export type VisibleEvidenceExcerpt = {
  evidence_id: string
  segment_id: string
  text_span: string
  source_text: string
}

export type VisibleEvidenceClaim = {
  claim_type:
    | 'title'
    | 'field'
    | 'level'
    | 'definition'
    | 'responsibility'
    | 'skill'
    | 'scenario'
  text: string
  requirement_type: 'required' | 'preferred' | null
  evidence: VisibleEvidenceExcerpt[]
}

export type VisibleEvidenceData = {
  claims: VisibleEvidenceClaim[]
}

export type ExtractionChange = {
  path: string
  operation: 'add' | 'remove' | 'replace'
  before: unknown
  after: unknown
}

export type ExtractionSkillUpdate = {
  skill_id: string
  changes: ExtractionChange[]
}

export type ExtractionDiff = {
  version: string
  changes: ExtractionChange[]
  skills: {
    added: ExtractionSkill[]
    removed: ExtractionSkill[]
    updated: ExtractionSkillUpdate[]
  }
}

export type ExtractionRevisionMetadata = {
  job_id: string
  revision_id: string
  revision_no: number
  source: ExtractionRevisionSource
  parent_revision_id: string | null
  restored_from_revision_id: string | null
  run_id: string | null
  created_by: string | null
  created_at: string
  change_reason: string | null
  schema_version: string
  normalizer_version: string
  diff_version: string
  payload_digest: string
  source_revision_id: string | null
  source_content_digest: string | null
  diff_from_previous: ExtractionDiff | null
  diff_summary: string
}

export type ExtractionRevisionData = ExtractionRevisionMetadata & {
  payload: ExtractionPayload
}

export type ExtractionRevisionPage = {
  items: ExtractionRevisionMetadata[]
  page: number
  page_size: number
  total: number
  has_next: boolean
}

export type ExtractionMutationRequest = {
  payload: ExtractionPayload
  reason: string
}

export type ExtractionRestoreRequest = {
  reason?: string | null
}

export type ExtractionMutationData = {
  changed: boolean
  current: ExtractionRevisionData
  revision: ExtractionRevisionData | null
}

export type ExtractionRequestOptions = {
  signal?: AbortSignal
}

export type ExtractionRevisionMutationOptions = {
  revisionNo: number
  idempotencyKey: string
  signal?: AbortSignal
}

const extractionPath = (jobId: string): string =>
  `/jobs/${encodeURIComponent(jobId)}/extraction`

export function formatRevisionETag(revisionNo: number): string {
  return `"${revisionNo}"`
}

export function getCurrentExtraction(
  jobId: string,
  signal?: AbortSignal,
): Promise<ExtractionRevisionData> {
  return apiRequest<ExtractionRevisionData>(extractionPath(jobId), { signal })
}

export function getCurrentExtractionEvidence(
  jobId: string,
  signal?: AbortSignal,
): Promise<VisibleEvidenceData> {
  return apiRequest<VisibleEvidenceData>(`${extractionPath(jobId)}/evidence`, { signal })
}

export function updateCurrentExtraction(
  jobId: string,
  input: ExtractionMutationRequest,
  options: ExtractionRevisionMutationOptions,
): Promise<ExtractionMutationData> {
  return apiRequest<ExtractionMutationData>(extractionPath(jobId), {
    method: 'PUT',
    headers: {
      'If-Match': formatRevisionETag(options.revisionNo),
      'Idempotency-Key': options.idempotencyKey,
    },
    body: JSON.stringify(input),
    signal: options.signal,
  })
}

export function getExtractionRevisions(
  jobId: string,
  page = 1,
  pageSize = 20,
  signal?: AbortSignal,
): Promise<ExtractionRevisionPage> {
  const query = new URLSearchParams({
    page: String(page),
    page_size: String(pageSize),
  })

  return apiRequest<ExtractionRevisionPage>(
    `${extractionPath(jobId)}/revisions?${query.toString()}`,
    { signal },
  )
}

export function getExtractionRevision(
  jobId: string,
  revisionNo: number,
  signal?: AbortSignal,
): Promise<ExtractionRevisionData> {
  return apiRequest<ExtractionRevisionData>(
    `${extractionPath(jobId)}/revisions/${revisionNo}`,
    { signal },
  )
}

export function restoreExtractionRevision(
  jobId: string,
  revisionNo: number,
  input: ExtractionRestoreRequest | null | undefined,
  options: ExtractionRevisionMutationOptions,
): Promise<ExtractionMutationData> {
  const request: RequestInit = {
    method: 'POST',
    headers: {
      'If-Match': formatRevisionETag(options.revisionNo),
      'Idempotency-Key': options.idempotencyKey,
    },
    signal: options.signal,
  }

  if (input !== undefined && input !== null) {
    request.body = JSON.stringify(input)
  }

  return apiRequest<ExtractionMutationData>(
    `${extractionPath(jobId)}/revisions/${revisionNo}/restore`,
    request,
  )
}
