import { apiRequest } from '../../api/client.ts'
import { shouldLoadNextDataSourcePage } from './dataSourcePagination.ts'

export type SourceType =
  | 'job_board'
  | 'company_site'
  | 'public_dataset'
  | 'industry_report'
  | 'technical_community'
  | 'manual'
  | 'resume_sample'

export type TrustLevel = 'low' | 'medium' | 'high'

export type EndpointType =
  | 'auto'
  | 'listing'
  | 'sitemap'
  | 'api'
  | 'rss'
  | 'search'
  | 'detail_seed'

export type FetchMode = 'auto' | 'http' | 'browser'

export type EndpointStatus =
  | 'pending'
  | 'active'
  | 'degraded'
  | 'disabled'

export type DataSourceStatus =
  | 'pending_probe'
  | 'active'
  | 'degraded'
  | 'paused'
  | 'authorization_required'
  | 'unsupported'
  | 'inactive'
  | 'archived'

export type CrawlRunType =
  | 'incremental'
  | 'extended'
  | 'full'
  | 'repair'
  | 'probe'
  | 'reprofile'

export type CrawlRunStatus =
  | 'pending'
  | 'running'
  | 'succeeded'
  | 'failed'
  | 'cancelled'

export type DataSourceEndpoint = {
  endpoint_id: string
  name: string
  url: string
  endpoint_type: EndpointType
  fetch_mode: FetchMode
  scope_json: Record<string, unknown>
  priority: number
  enabled: boolean
  endpoint_status: EndpointStatus
}

export type DataSource = {
  source_id: string
  name: string
  source_type: SourceType
  base_url: string | null
  license: string | null
  trust_level: TrustLevel
  description: string | null
  status: DataSourceStatus
  allowed_domains?: string[]
  crawl_enabled?: boolean
  crawl_interval_seconds?: number
  active_profile_id?: string | null
  health_score?: number
  consecutive_failures?: number
  last_probe_at?: string | null
  last_discovery_at?: string | null
  last_success_at?: string | null
  next_discovery_at?: string | null
  archived_at?: string | null
  endpoints?: DataSourceEndpoint[]
  probe_run_id?: string | null
}

export type DataSourcePage = {
  items: DataSource[]
  page: number
  page_size: number
  total: number
  has_next: boolean
}

export type CreateDataSourceInput = {
  name: string
  source_type: SourceType
  base_url?: string
  license?: string
  trust_level: TrustLevel
  description?: string
  allowed_domains?: string[]
  crawl_enabled?: boolean
  crawl_interval_seconds?: number
  endpoints?: CreateDataSourceEndpointInput[]
}

export type CreateDataSourceEndpointInput = {
  name: string
  url: string
  endpoint_type?: EndpointType
  fetch_mode?: FetchMode
  scope?: Record<string, unknown>
  priority?: number
  enabled?: boolean
}

export type UpdateDataSourceEndpointInput = {
  endpoint_id: string | null
  name: string
  url: string
  endpoint_type: EndpointType
  fetch_mode: FetchMode
  scope: Record<string, unknown>
  priority: number
  enabled: boolean
}

export type UpdateDataSourceInput = {
  name: string
  source_type: SourceType
  base_url: string | null
  license: string | null
  trust_level: TrustLevel
  description: string | null
  allowed_domains: string[]
  crawl_enabled: boolean
  crawl_interval_seconds: number
  endpoints: UpdateDataSourceEndpointInput[]
}

export type DataSourceLifecycleResult = {
  source_id: string
  status: DataSourceStatus
  affected_job_count: number
  shared_job_count: number
}

export type StartDiscoveryRunInput = {
  run_type?: Extract<CrawlRunType, 'incremental' | 'extended' | 'full'>
  endpoint_ids?: string[]
  reason?: string
}

export type CrawlRunAccepted = {
  run_id: string
  status: CrawlRunStatus
}

export type CrawlRun = {
  run_id: string
  source_id: string
  endpoint_id: string | null
  profile_id: string | null
  run_type: CrawlRunType
  trigger_type: 'manual' | 'scheduled' | 'locator_repair' | 'system'
  status: CrawlRunStatus
  reason: string | null
  pages_fetched: number
  items_discovered: number
  known_items: number
  new_candidates: number
  new_jobs_created: number
  locator_updates: number
  failed_items: number
  error_summary: string | null
  stats: Record<string, unknown>
  candidate_status_counts: Record<string, number>
  candidate_processing_complete: boolean
  started_at: string | null
  finished_at: string | null
  created_at: string
  updated_at: string
}

export type GetDataSourcesOptions = {
  page?: number | undefined
  pageSize?: number | undefined
  sourceType?: SourceType | undefined
  signal?: AbortSignal | undefined
}

export function getDataSources(
  options: GetDataSourcesOptions = {},
): Promise<DataSourcePage> {
  const query = new URLSearchParams({
    page: String(options.page ?? 1),
    page_size: String(options.pageSize ?? 20),
  })

  if (options.sourceType) {
    query.set('source_type', options.sourceType)
  }

  return apiRequest<DataSourcePage>(
    `/data-sources?${query.toString()}`,
    {
      signal: options.signal,
    },
  )
}

export async function getAllDataSources(
  signal?: AbortSignal,
): Promise<DataSource[]> {
  const sources: DataSource[] = []
  let page = 1

  while (true) {
    const result = await getDataSources({
      page,
      pageSize: 100,
      signal,
    })

    sources.push(...result.items)

    if (
      !shouldLoadNextDataSourcePage({
        hasNext: result.has_next,
        pageItemCount: result.items.length,
        loadedCount: sources.length,
        total: result.total,
      })
    ) {
      return sources
    }

    page += 1
  }
}

export function createDataSource(
  input: CreateDataSourceInput,
  signal?: AbortSignal,
): Promise<DataSource> {
  return apiRequest<DataSource>('/data-sources', {
    method: 'POST',
    body: JSON.stringify(input),
    signal,
  })
}

export function updateDataSource(
  sourceId: string,
  input: UpdateDataSourceInput,
  signal?: AbortSignal,
): Promise<DataSource> {
  return apiRequest<DataSource>(
    `/data-sources/${encodeURIComponent(sourceId)}`,
    {
      method: 'PUT',
      body: JSON.stringify(input),
      signal,
    },
  )
}

export function archiveDataSource(
  sourceId: string,
  signal?: AbortSignal,
): Promise<DataSourceLifecycleResult> {
  return apiRequest<DataSourceLifecycleResult>(
    `/data-sources/${encodeURIComponent(sourceId)}/archive`,
    { method: 'POST', signal },
  )
}

export function unarchiveDataSource(
  sourceId: string,
  signal?: AbortSignal,
): Promise<DataSourceLifecycleResult> {
  return apiRequest<DataSourceLifecycleResult>(
    `/data-sources/${encodeURIComponent(sourceId)}/unarchive`,
    { method: 'POST', signal },
  )
}

export function deleteDataSource(
  sourceId: string,
  signal?: AbortSignal,
): Promise<void> {
  return apiRequest(
    `/data-sources/${encodeURIComponent(sourceId)}`,
    { method: 'DELETE', responseType: 'empty', signal },
  )
}

export function probeDataSource(
  sourceId: string,
  signal?: AbortSignal,
): Promise<CrawlRunAccepted> {
  return apiRequest<CrawlRunAccepted>(
    `/data-sources/${encodeURIComponent(sourceId)}/probe`,
    {
      method: 'POST',
      signal,
    },
  )
}

export function startDataSourceDiscovery(
  sourceId: string,
  input: StartDiscoveryRunInput = {},
  signal?: AbortSignal,
): Promise<CrawlRunAccepted> {
  return apiRequest<CrawlRunAccepted>(
    `/data-sources/${encodeURIComponent(sourceId)}/discovery-runs`,
    {
      method: 'POST',
      body: JSON.stringify({
        run_type: input.run_type ?? 'incremental',
        ...(input.endpoint_ids ? { endpoint_ids: input.endpoint_ids } : {}),
        ...(input.reason ? { reason: input.reason } : {}),
      }),
      signal,
    },
  )
}

export function reprofileDataSource(
  sourceId: string,
  signal?: AbortSignal,
): Promise<CrawlRunAccepted> {
  return apiRequest<CrawlRunAccepted>(
    `/data-sources/${encodeURIComponent(sourceId)}/reprofile`,
    {
      method: 'POST',
      signal,
    },
  )
}

export function getDiscoveryRun(
  runId: string,
  signal?: AbortSignal,
): Promise<CrawlRun> {
  return apiRequest<CrawlRun>(
    `/discovery-runs/${encodeURIComponent(runId)}`,
    { signal },
  )
}
