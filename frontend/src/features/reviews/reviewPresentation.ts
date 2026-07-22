import type {
  ReviewAction,
  ReviewResourceType,
  ReviewStatus,
} from './api'

export type ReviewStatusTone =
  | 'draft'
  | 'needs-review'
  | 'approved'
  | 'rejected'
  | 'published'
  | 'archived'
  | 'unknown'

export type ReviewStatusMeta = {
  label: string
  tone: ReviewStatusTone
}

export type ReviewResourceTypeMeta = {
  label: string
  shortLabel: string
}

const reviewStatusMeta: Record<ReviewStatus, ReviewStatusMeta> = {
  draft: { label: '草稿', tone: 'draft' },
  needs_review: { label: '待审核', tone: 'needs-review' },
  approved: { label: '已通过', tone: 'approved' },
  rejected: { label: '已驳回', tone: 'rejected' },
  published: { label: '已发布', tone: 'published' },
  archived: { label: '已归档', tone: 'archived' },
}

const reviewResourceTypeMeta: Record<
  ReviewResourceType,
  ReviewResourceTypeMeta
> = {
  job_version: { label: '岗位版本', shortLabel: '岗位' },
  skill: { label: '技能', shortLabel: '技能' },
  occupation_field: { label: '领域', shortLabel: '领域' },
}

const reviewActionLabels: Record<ReviewAction, string> = {
  submit: '提交审核',
  approve: '通过',
  reject: '驳回',
  withdraw: '撤回',
  publish: '发布',
  archive: '归档',
}

export const reviewStatusOrder: ReviewStatus[] = [
  'draft',
  'needs_review',
  'approved',
  'rejected',
  'published',
  'archived',
]

export const reviewResourceTypeOrder: ReviewResourceType[] = [
  'job_version',
  'skill',
  'occupation_field',
]

export function getReviewStatusMeta(
  status: string,
): ReviewStatusMeta {
  if (
    Object.prototype.hasOwnProperty.call(reviewStatusMeta, status)
  ) {
    return reviewStatusMeta[status as ReviewStatus]
  }

  return { label: status, tone: 'unknown' }
}

export function getReviewResourceTypeMeta(
  resourceType: string,
): ReviewResourceTypeMeta {
  if (
    Object.prototype.hasOwnProperty.call(
      reviewResourceTypeMeta,
      resourceType,
    )
  ) {
    return reviewResourceTypeMeta[
      resourceType as ReviewResourceType
    ]
  }

  return { label: resourceType, shortLabel: resourceType }
}

export function getReviewActionLabel(action: string): string {
  if (
    Object.prototype.hasOwnProperty.call(reviewActionLabels, action)
  ) {
    return reviewActionLabels[action as ReviewAction]
  }

  return action
}
