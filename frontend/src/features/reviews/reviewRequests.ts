import type { ReviewResourceType } from './api'

export type ReviewCenterView = 'all' | 'reviewing' | 'mine'
export type ReviewCenterDetailTab = 'summary' | 'audit'

export type ReviewCenterLocation = {
  selectedResourceType?: ReviewResourceType
  selectedResourceId?: string
  detailTab: ReviewCenterDetailTab
}

const reviewResourceTypes = new Set<ReviewResourceType>([
  'job_version',
  'skill',
  'occupation_field',
])

export function readReviewCenterLocation(
  search: string,
): ReviewCenterLocation {
  const query = new URLSearchParams(search)
  const requestedResourceType = query.get('review_type')
  const selectedResourceId = query.get('review_id')?.trim()
  const selectedResourceType = reviewResourceTypes.has(
    requestedResourceType as ReviewResourceType,
  )
    ? (requestedResourceType as ReviewResourceType)
    : undefined
  const hasSelectedItem = Boolean(selectedResourceType && selectedResourceId)

  return {
    selectedResourceType: hasSelectedItem ? selectedResourceType : undefined,
    selectedResourceId: hasSelectedItem ? selectedResourceId : undefined,
    detailTab:
      hasSelectedItem && query.get('review_detail') === 'audit'
        ? 'audit'
        : 'summary',
  }
}

export function buildReviewCenterSearch(
  currentSearch: string,
  location: ReviewCenterLocation,
): string {
  const query = new URLSearchParams(currentSearch)

  // Queue tabs are transient workspace state. Keep legacy links usable, but
  // stop carrying their old query parameter into newly written detail URLs.
  query.delete('review_view')

  if (location.selectedResourceType && location.selectedResourceId) {
    query.set('review_type', location.selectedResourceType)
    query.set('review_id', location.selectedResourceId)
  } else {
    query.delete('review_type')
    query.delete('review_id')
  }

  if (
    location.detailTab === 'audit' &&
    location.selectedResourceType &&
    location.selectedResourceId
  ) {
    query.set('review_detail', 'audit')
  } else {
    query.delete('review_detail')
  }

  const serialized = query.toString()
  return serialized ? `?${serialized}` : ''
}

export function buildReviewTransitionPath(
  resourceType: ReviewResourceType,
  resourceId: string,
): string {
  const normalizedResourceId = resourceId.trim()
  if (!normalizedResourceId) {
    throw new Error('审核资源 ID 不能为空')
  }

  return `/review-items/${encodeURIComponent(resourceType)}/${encodeURIComponent(normalizedResourceId)}/transitions`
}
