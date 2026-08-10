import { apiRequest } from '../../api/client.ts'
import { buildReviewTransitionPath } from './reviewRequests.ts'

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

export type ReviewTransitionInput = {
  action: ReviewAction
  expected_status: ReviewStatus
  actor_id: string
  note?: string
}

export type ReviewTransitionResult = {
  resource_type: ReviewResourceType
  resource_id: string
  action: ReviewAction
  from_status: ReviewStatus
  status: ReviewStatus
  allowed_actions: ReviewAction[]
  audit_id: string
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

/**
 * Runtime transition access is intentionally kept separate from the read-only
 * review UI until a trusted authenticated actor_id is available.
 */
export function transitionReviewItem(
  resourceType: ReviewResourceType,
  resourceId: string,
  input: ReviewTransitionInput,
  signal?: AbortSignal,
): Promise<ReviewTransitionResult> {
  return apiRequest<ReviewTransitionResult>(
    buildReviewTransitionPath(resourceType, resourceId),
    {
      method: 'POST',
      body: JSON.stringify(input),
      signal,
    },
  )
}
