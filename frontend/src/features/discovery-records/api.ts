import { apiRequest } from '../../api/client.ts'

export type DiscoveryRecordStatus =
  | 'discovered'
  | 'pending_review'
  | 'approved'
  | 'queued'
  | 'fetching'
  | 'ingested'
  | 'known'
  | 'dismissed'
  | 'retryable_failed'
  | 'permanent_failed'

export type DiscoveryRecord = {
  candidate_id: string
  job_id: string | null
  job_number: string | null
  job_title: string
  source_name: string
  location: string | null
  source_url: string | null
  status: DiscoveryRecordStatus
  date_posted: string | null
  first_discovered_at: string
  updated_at: string
  error_message: string | null
}

export type DiscoveryRecordPage = {
  items: DiscoveryRecord[]
  page: number
  page_size: number
  total: number
  has_next: boolean
}

export type DiscoveryRunStatus =
  | 'pending'
  | 'running'
  | 'succeeded'
  | 'failed'
  | 'cancelled'

export type DiscoveryRunType = 'incremental' | 'extended' | 'full'

export type DiscoveryRunTrigger =
  | 'manual'
  | 'scheduled'
  | 'locator_repair'
  | 'system'

export type DiscoveredJobPreview = {
  title: string
  location: string | null
}

export type DiscoveryRunRecord = {
  source_name: string
  run_type: DiscoveryRunType
  trigger_type: DiscoveryRunTrigger
  status: DiscoveryRunStatus
  reason: string | null
  pages_fetched: number
  items_discovered: number
  known_items: number
  new_jobs: number
  imported_jobs: number
  locator_updates: number
  failed_items: number
  error_summary: string | null
  duration_ms: number | null
  input_tokens: number
  output_tokens: number
  total_tokens: number
  token_usage_available: boolean
  new_job_previews: DiscoveredJobPreview[]
  started_at: string | null
  finished_at: string | null
  created_at: string
  updated_at: string
}

export type DiscoveryRunRecordPage = {
  items: DiscoveryRunRecord[]
  page: number
  page_size: number
  total: number
  has_next: boolean
}

export type GetDiscoveryRecordsOptions = {
  page?: number
  pageSize?: number
  status?: DiscoveryRecordStatus
  sourceId?: string
  keyword?: string
  signal?: AbortSignal
}

export type GetDiscoveryRunRecordsOptions = {
  page?: number
  pageSize?: number
  status?: DiscoveryRunStatus
  sourceId?: string
  keyword?: string
  signal?: AbortSignal
}

export function getDiscoveryRecords(
  options: GetDiscoveryRecordsOptions = {},
): Promise<DiscoveryRecordPage> {
  const query = new URLSearchParams({
    page: String(options.page ?? 1),
    page_size: String(options.pageSize ?? 20),
  })

  if (options.status) query.set('status', options.status)
  if (options.sourceId) query.set('source_id', options.sourceId)
  if (options.keyword?.trim()) query.set('keyword', options.keyword.trim())

  return apiRequest<DiscoveryRecordPage>(
    `/discovery-records?${query.toString()}`,
    { signal: options.signal },
  )
}

export function getDiscoveryRunRecords(
  options: GetDiscoveryRunRecordsOptions = {},
): Promise<DiscoveryRunRecordPage> {
  const query = new URLSearchParams({
    page: String(options.page ?? 1),
    page_size: String(options.pageSize ?? 20),
  })

  if (options.status) query.set('status', options.status)
  if (options.sourceId) query.set('source_id', options.sourceId)
  if (options.keyword?.trim()) query.set('keyword', options.keyword.trim())

  return apiRequest<DiscoveryRunRecordPage>(
    `/discovery-runs?${query.toString()}`,
    { signal: options.signal },
  )
}
