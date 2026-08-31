import { apiRequest } from '../../api/client.ts'

export type TaskStatus =
  | 'pending'
  | 'running'
  | 'succeeded'
  | 'failed'
  | 'cancelled'

export type ImportTaskOrigin = 'manual' | 'discovery'

export type ImportReviewStatus =
  | 'not_required'
  | 'pending'
  | 'preparing'
  | 'approved'
  | 'rejected'

export type RawJobPostingInput = {
  external_id: string
  raw_jd: string
  company?: string | null
  url?: string | null
  published_at?: string | null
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
  origin: ImportTaskOrigin
  review_status: ImportReviewStatus
  discovery_run_id: string | null
  discovery_run_count: number
  reviewed_by_actor_id: string | null
  reviewed_at: string | null
  accepted_count: number
  pending_count: number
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

export type ImportTaskClearResult = {
  deleted_count: number
  deleted_at: string
}

export type ImportTaskCancelResult = {
  task_id: string
  status: 'cancelled'
}

export type ImportTaskBatchCancelInput = {
  task_ids: string[]
}

export type ImportTaskBatchCancelResult = {
  requested_count: number
  cancelled_count: number
  skipped_count: number
  cancelled_task_ids: string[]
  skipped_task_ids: string[]
}

export type ImportTaskDetail = {
  task_id: string
  task_type: 'import_job_postings'
  status: TaskStatus
  progress: number
  origin: ImportTaskOrigin
  review_status: ImportReviewStatus
  discovery_run_id?: string | null
  discovery_run_count: number
  reviewed_by_actor_id?: string | null
  reviewed_at?: string | null
  message?: string | null
  result_id?: string | null
  result?: Record<string, unknown> | null
  created_at: string
  updated_at: string
}

export type ImportItemStatus =
  | 'pending_review'
  | 'accepted'
  | 'rejected'
  | 'processing'
  | 'succeeded'
  | 'failed'

export type ImportTaskItem = {
  item_id: number
  raw_posting_id: string | null
  candidate_id: string | null
  external_id: string
  title: string | null
  location: string | null
  source_url: string | null
  published_at: string | null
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

export type ReviewDiscoveryImportTaskInput =
  | {
      decision: 'approve'
      selection_mode: 'selected'
      selected_item_ids: number[]
    }
  | {
      decision: 'approve'
      selection_mode: 'all'
      selected_item_ids?: []
    }
  | {
      decision: 'reject'
      selection_mode?: 'selected'
      selected_item_ids?: []
    }

export type ImportTaskReviewResult = {
  task_id: string
  import_task_id: string | null
  status: TaskStatus
  review_status: ImportReviewStatus
  selected_count: number
  rejected_count: number
  pending_count: number
  reviewed_at: string
  reviewed_by_actor_id: string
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

export function clearImportTasks(
  signal?: AbortSignal,
): Promise<ImportTaskClearResult> {
  return apiRequest<ImportTaskClearResult>('/imports', {
    method: 'DELETE',
    signal,
  })
}

export function cancelImportTask(
  taskId: string,
  signal?: AbortSignal,
): Promise<ImportTaskCancelResult> {
  return apiRequest<ImportTaskCancelResult>(
    `/imports/${encodeURIComponent(taskId)}/cancel`,
    { method: 'POST', signal },
  )
}

export function cancelImportTasks(
  input: ImportTaskBatchCancelInput,
  signal?: AbortSignal,
): Promise<ImportTaskBatchCancelResult> {
  return apiRequest<ImportTaskBatchCancelResult>('/imports/cancel', {
    method: 'POST',
    body: JSON.stringify(input),
    signal,
  })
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

export function reviewDiscoveryImportTask(
  taskId: string,
  input: ReviewDiscoveryImportTaskInput,
  signal?: AbortSignal,
): Promise<ImportTaskReviewResult> {
  return apiRequest<ImportTaskReviewResult>(
    `/imports/${encodeURIComponent(taskId)}/review`,
    {
      method: 'POST',
      body: JSON.stringify(input),
      signal,
    },
  )
}
