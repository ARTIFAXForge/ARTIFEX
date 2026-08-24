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

export type GetDiscoveryRecordsOptions = {
  page?: number
  pageSize?: number
  status?: DiscoveryRecordStatus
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
