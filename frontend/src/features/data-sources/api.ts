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

export type DataSource = {
  source_id: string
  name: string
  source_type: SourceType
  base_url: string | null
  license: string | null
  trust_level: TrustLevel
  description: string | null
  status: 'active' | 'inactive'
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
}

export type GetDataSourcesOptions = {
  page?: number
  pageSize?: number
  sourceType?: SourceType
  signal?: AbortSignal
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
