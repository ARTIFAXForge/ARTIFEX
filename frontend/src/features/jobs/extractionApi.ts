import { apiRequest } from '../../api/client.ts'
import type { JobLevel } from './api.ts'

export type ExtractionText = {
  text: string
  confidence: number
  evidence_ids: string[]
  evidence_texts?: string[]
}

export type ExtractionSkill = {
  skill_id: string
  name: string
  required: boolean
  weight: number
  confidence: number
  evidence_ids: string[]
  evidence_texts?: string[]
  ecosystem_evidence_ids?: string[]
  ecosystem_skill_candidate_ids?: string[]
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

export type ExtractionRevisionData = {
  job_id: string
  revision_id: string
  revision_no: number
  source: 'ai' | 'human' | 'import' | 'restore'
  parent_revision_id: string | null
  restored_from_revision_id: string | null
  run_id: string | null
  created_by: string | null
  created_at: string
  change_reason: string | null
  payload: ExtractionPayload
  schema_version: string
  normalizer_version: string
  diff_version: string
  payload_digest: string
  source_revision_id: string | null
  source_content_digest: string | null
  /**
   * 结构化差异。OpenAPI 把它声明成 `additionalProperties: true`，所以这里保持
   * `unknown`：任何读取都必须先过 `parseExtractionDiff` 做运行时校验，不能靠断言。
   */
  diff_from_previous: unknown
  diff_summary: string
}

export type ExtractionRevisionMetadata = Omit<
  ExtractionRevisionData,
  'payload'
>

export type ExtractionRevisionPage = {
  items: ExtractionRevisionMetadata[]
  page: number
  page_size: number
  total: number
  has_next: boolean
}

export type ExtractionMutationData = {
  changed: boolean
  current: ExtractionRevisionData
  revision: ExtractionRevisionData | null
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

const extractionPath = (jobId: string): string =>
  `/jobs/${encodeURIComponent(jobId)}/extraction`

export function getCurrentExtraction(
  jobId: string,
  signal?: AbortSignal,
): Promise<ExtractionRevisionData> {
  return apiRequest<ExtractionRevisionData>(extractionPath(jobId), { signal })
}

export function createIdempotencyKey(): string {
  if (typeof crypto !== 'undefined' && typeof crypto.randomUUID === 'function') {
    return crypto.randomUUID()
  }
  return `job-edit-${Date.now()}-${Math.random().toString(36).slice(2)}`
}

export function updateCurrentExtraction(
  jobId: string,
  input: { payload: ExtractionPayload; reason: string },
  options: {
    revisionNo: number
    idempotencyKey: string
    signal?: AbortSignal
  },
): Promise<ExtractionMutationData> {
  return apiRequest<ExtractionMutationData>(extractionPath(jobId), {
    method: 'PUT',
    body: JSON.stringify(input),
    headers: {
      'If-Match': `"${options.revisionNo}"`,
      'Idempotency-Key': options.idempotencyKey,
    },
    signal: options.signal,
  })
}

export function getCurrentExtractionEvidence(
  jobId: string,
  signal?: AbortSignal,
): Promise<VisibleEvidenceData> {
  return apiRequest<VisibleEvidenceData>(`${extractionPath(jobId)}/evidence`, { signal })
}

export function getExtractionRevisions(
  jobId: string,
  options: { page?: number; pageSize?: number; signal?: AbortSignal } = {},
): Promise<ExtractionRevisionPage> {
  const params = new URLSearchParams()
  if (options.page !== undefined) params.set('page', String(options.page))
  if (options.pageSize !== undefined) params.set('page_size', String(options.pageSize))
  const query = params.toString()
  return apiRequest<ExtractionRevisionPage>(
    `${extractionPath(jobId)}/revisions${query ? `?${query}` : ''}`,
    { signal: options.signal },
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
  input: { reason?: string | null },
  options: {
    revisionNo: number
    idempotencyKey: string
    signal?: AbortSignal
  },
): Promise<ExtractionMutationData> {
  return apiRequest<ExtractionMutationData>(
    `${extractionPath(jobId)}/revisions/${revisionNo}/restore`,
    {
      method: 'POST',
      body: JSON.stringify(input),
      headers: {
        'If-Match': `"${options.revisionNo}"`,
        'Idempotency-Key': options.idempotencyKey,
      },
      signal: options.signal,
    },
  )
}
