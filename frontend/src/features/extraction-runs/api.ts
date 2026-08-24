import { apiRequest } from '../../api/client.ts'

export type ExtractionStatus =
  | 'queued'
  | 'running'
  | 'succeeded'
  | 'failed'
  | 'cancelled'

export type ExtractionRunRecord = {
  extraction_id: string
  job_id: string | null
  job_number: string | null
  job_name: string
  source_name: string
  status: ExtractionStatus
  model_name: string
  prompt_version: string
  schema_version: string
  input_tokens: number | null
  output_tokens: number | null
  latency_ms: number | null
  error_message: string | null
  created_at: string
  finished_at: string | null
}

export type ExtractionRunPage = {
  items: ExtractionRunRecord[]
  page: number
  page_size: number
  total: number
  has_next: boolean
}

export type ExtractionRunClearResult = {
  deleted_count: number
  deleted_at: string
}

export type GetExtractionRunsOptions = {
  page?: number
  pageSize?: number
  status?: ExtractionStatus
  keyword?: string
  signal?: AbortSignal
}

export function getExtractionRuns(
  options: GetExtractionRunsOptions = {},
): Promise<ExtractionRunPage> {
  const query = new URLSearchParams({
    page: String(options.page ?? 1),
    page_size: String(options.pageSize ?? 20),
  })

  if (options.status) query.set('status', options.status)
  if (options.keyword?.trim()) query.set('keyword', options.keyword.trim())

  return apiRequest<ExtractionRunPage>(
    `/extraction-runs?${query.toString()}`,
    { signal: options.signal },
  )
}

export function clearExtractionRuns(
  signal?: AbortSignal,
): Promise<ExtractionRunClearResult> {
  return apiRequest<ExtractionRunClearResult>('/extraction-runs', {
    method: 'DELETE',
    signal,
  })
}
