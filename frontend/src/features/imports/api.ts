import { apiRequest } from '../../api/client.ts'

export type TaskStatus =
  | 'pending'
  | 'running'
  | 'succeeded'
  | 'failed'
  | 'cancelled'

export type RawJobPostingInput = {
  external_id: string
  title: string
  company?: string
  location?: string
  raw_text: string
  url?: string
  published_at?: string
}

export type ImportJobPostingsInput = {
  source_id: string
  items: RawJobPostingInput[]
}

export type ImportTaskAccepted = {
  task_id: string
  status: TaskStatus
  accepted_count: number
  rejected_count: number
}

export type ImportTaskSummary = {
  task_id: string
  source_id: string
  task_type: 'import_job_postings'
  status: TaskStatus
  progress: number
  accepted_count: number
  rejected_count: number
  processed_count: number
  failed_count: number
  message: string | null
  created_at: string
  updated_at: string
}

export type ImportTaskPage = {
  items: ImportTaskSummary[]
  page: number
  page_size: number
  total: number
  has_next: boolean
}

export type ImportTaskDetail = {
  task_id: string
  task_type: 'import_job_postings'
  status: TaskStatus
  progress: number
  message?: string | null
  result_id?: string | null
  result?: Record<string, unknown> | null
  created_at: string
  updated_at: string
}

export type ImportItemStatus =
  | 'accepted'
  | 'rejected'
  | 'processing'
  | 'succeeded'
  | 'failed'

export type ImportTaskItem = {
  item_id: number
  raw_posting_id: string | null
  external_id: string
  title: string | null
  status: ImportItemStatus
  error_code: string | null
  error_message: string | null
  created_at: string
  updated_at: string
}

export type ImportTaskItemPage = {
  items: ImportTaskItem[]
  page: number
  page_size: number
  total: number
  has_next: boolean
}

export type GetImportTasksOptions = {
  page?: number
  pageSize?: number
  status?: TaskStatus
  sourceId?: string
  signal?: AbortSignal
}

export function getImportTasks(
  options: GetImportTasksOptions = {},
): Promise<ImportTaskPage> {
  const query = new URLSearchParams({
    page: String(options.page ?? 1),
    page_size: String(options.pageSize ?? 20),
  })

  if (options.status) {
    query.set('status', options.status)
  }

  if (options.sourceId) {
    query.set('source_id', options.sourceId)
  }

  return apiRequest<ImportTaskPage>(
    `/imports?${query.toString()}`,
    {
      signal: options.signal,
    },
  )
}

export function importJobPostings(
  input: ImportJobPostingsInput,
  signal?: AbortSignal,
): Promise<ImportTaskAccepted> {
  return apiRequest<ImportTaskAccepted>(
    '/imports/job-postings',
    {
      method: 'POST',
      body: JSON.stringify(input),
      signal,
    },
  )
}

export function getImportTask(
  taskId: string,
  signal?: AbortSignal,
): Promise<ImportTaskDetail> {
  return apiRequest<ImportTaskDetail>(
    `/imports/${encodeURIComponent(taskId)}`,
    {
      signal,
    },
  )
}

export type GetImportTaskItemsOptions = {
  page?: number
  pageSize?: number
  status?: ImportItemStatus
  signal?: AbortSignal
}

export function getImportTaskItems(
  taskId: string,
  options: GetImportTaskItemsOptions = {},
): Promise<ImportTaskItemPage> {
  const query = new URLSearchParams({
    page: String(options.page ?? 1),
    page_size: String(options.pageSize ?? 20),
  })

  if (options.status) {
    query.set('status', options.status)
  }

  return apiRequest<ImportTaskItemPage>(
    `/imports/${encodeURIComponent(taskId)}/items?${query.toString()}`,
    { signal: options.signal },
  )
}

export function rerunImportTask(
  taskId: string,
  signal?: AbortSignal,
): Promise<ImportTaskAccepted> {
  return apiRequest<ImportTaskAccepted>(
    `/imports/${encodeURIComponent(taskId)}/rerun`,
    { method: 'POST', signal },
  )
}

export function retryFailedImportTask(
  taskId: string,
  signal?: AbortSignal,
): Promise<ImportTaskAccepted> {
  return apiRequest<ImportTaskAccepted>(
    `/imports/${encodeURIComponent(taskId)}/retry-failed`,
    { method: 'POST', signal },
  )
}
