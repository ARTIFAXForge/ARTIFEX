import { ApiRequestError, apiRequest } from '../../api/client.ts'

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
  /**
   * 按 `first_discovered_at` 过滤的半开区间 `[from, to)`，RFC 3339 带时区偏移。
   * 服务端 `GET /discovery-records` 一直接受 `first_discovered_from` /
   * `first_discovered_to`，只是过去没有页面传过。
   */
  firstDiscoveredFrom?: string
  firstDiscoveredTo?: string
  signal?: AbortSignal
}

export type GetDiscoveryRunRecordsOptions = {
  page?: number
  pageSize?: number
  status?: DiscoveryRunStatus
  sourceId?: string
  keyword?: string
  /** RFC 3339; only runs created at or after this instant (`created_from`). */
  createdFrom?: string
  signal?: AbortSignal
}

const discoveryRunTypes = new Set<DiscoveryRunType>([
  'incremental',
  'extended',
  'full',
])

const discoveryRunTriggers = new Set<DiscoveryRunTrigger>([
  'manual',
  'scheduled',
  'locator_repair',
  'system',
])

const discoveryRunStatuses = new Set<DiscoveryRunStatus>([
  'pending',
  'running',
  'succeeded',
  'failed',
  'cancelled',
])

function isRecord(value: unknown): value is Record<string, unknown> {
  return typeof value === 'object' && value !== null && !Array.isArray(value)
}

function isNullableString(value: unknown): value is string | null {
  return value === null || typeof value === 'string'
}

function isNonNegativeNumber(value: unknown): value is number {
  return typeof value === 'number' && Number.isFinite(value) && value >= 0
}

function isDiscoveredJobPreview(value: unknown): value is DiscoveredJobPreview {
  return isRecord(value)
    && typeof value.title === 'string'
    && isNullableString(value.location)
}

function isDiscoveryRunRecord(value: unknown): value is DiscoveryRunRecord {
  if (!isRecord(value)) return false

  const numericFields = [
    value.pages_fetched,
    value.items_discovered,
    value.known_items,
    value.new_jobs,
    value.imported_jobs,
    value.locator_updates,
    value.failed_items,
    value.input_tokens,
    value.output_tokens,
    value.total_tokens,
  ]

  return typeof value.source_name === 'string'
    && discoveryRunTypes.has(value.run_type as DiscoveryRunType)
    && discoveryRunTriggers.has(value.trigger_type as DiscoveryRunTrigger)
    && discoveryRunStatuses.has(value.status as DiscoveryRunStatus)
    && isNullableString(value.reason)
    && numericFields.every(isNonNegativeNumber)
    && isNullableString(value.error_summary)
    && (value.duration_ms === null || isNonNegativeNumber(value.duration_ms))
    && typeof value.token_usage_available === 'boolean'
    && Array.isArray(value.new_job_previews)
    && value.new_job_previews.every(isDiscoveredJobPreview)
    && isNullableString(value.started_at)
    && isNullableString(value.finished_at)
    && typeof value.created_at === 'string'
    && typeof value.updated_at === 'string'
}

function isDiscoveryRunRecordPage(value: unknown): value is DiscoveryRunRecordPage {
  return isRecord(value)
    && Array.isArray(value.items)
    && value.items.every(isDiscoveryRunRecord)
    && isNonNegativeNumber(value.page)
    && isNonNegativeNumber(value.page_size)
    && isNonNegativeNumber(value.total)
    && typeof value.has_next === 'boolean'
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
  if (options.firstDiscoveredFrom) {
    query.set('first_discovered_from', options.firstDiscoveredFrom)
  }
  if (options.firstDiscoveredTo) {
    query.set('first_discovered_to', options.firstDiscoveredTo)
  }

  return apiRequest<DiscoveryRecordPage>(
    `/discovery-records?${query.toString()}`,
    { signal: options.signal },
  )
}

export async function getDiscoveryRunRecords(
  options: GetDiscoveryRunRecordsOptions = {},
): Promise<DiscoveryRunRecordPage> {
  const query = new URLSearchParams({
    page: String(options.page ?? 1),
    page_size: String(options.pageSize ?? 20),
  })

  if (options.status) query.set('status', options.status)
  if (options.sourceId) query.set('source_id', options.sourceId)
  if (options.keyword?.trim()) query.set('keyword', options.keyword.trim())
  if (options.createdFrom) query.set('created_from', options.createdFrom)

  const data = await apiRequest<unknown>(
    `/discovery-runs?${query.toString()}`,
    { signal: options.signal },
  )

  if (!isDiscoveryRunRecordPage(data)) {
    throw new ApiRequestError(
      200,
      'INVALID_RESPONSE',
      '岗位发现记录暂不可用，请稍后重试',
    )
  }

  return data
}
