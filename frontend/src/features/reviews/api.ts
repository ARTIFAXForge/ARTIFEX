import { apiRequest } from '../../api/client.ts'

export type ReviewStatus =
  | 'draft'
  | 'needs_review'
  | 'approved'
  | 'rejected'
  | 'published'
  | 'archived'

export type ReviewResourceType =
  | 'job_version'
  | 'skill'
  | 'occupation_field'

export type ReviewAction =
  | 'submit'
  | 'approve'
  | 'reject'
  | 'withdraw'
  | 'publish'
  | 'archive'

export type ReviewItem = {
  resource_type: ReviewResourceType
  resource_id: string
  title: string
  status: ReviewStatus
  created_at: string
  allowed_actions: ReviewAction[]
}

export type ReviewItemPage = {
  items: ReviewItem[]
  page: number
  page_size: number
  total: number
  has_next: boolean
}

export type GetReviewItemsOptions = {
  page?: number
  pageSize?: number
  resourceType?: ReviewResourceType
  status?: ReviewStatus
  signal?: AbortSignal
}

export function getReviewItems(
  options: GetReviewItemsOptions = {},
): Promise<ReviewItemPage> {
  const query = new URLSearchParams({
    page: String(options.page ?? 1),
    page_size: String(options.pageSize ?? 20),
  })

  if (options.resourceType) {
    query.set('resource_type', options.resourceType)
  }

  if (options.status) {
    query.set('status', options.status)
  }

  return apiRequest<ReviewItemPage>(
    `/review-items?${query.toString()}`,
    { signal: options.signal },
  )
}
