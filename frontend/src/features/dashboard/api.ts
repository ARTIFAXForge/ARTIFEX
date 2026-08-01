import { apiRequest } from '../../api/client'
import {
  getJobs,
  type JobSummary,
} from '../jobs/api'

export type { JobSummary } from '../jobs/api'

export type ReviewStatus =
  | 'draft'
  | 'needs_review'
  | 'published'
  | 'archived'
  | 'approved'
  | 'rejected'

export type SkillSummary = {
  skill_id: string
  skill_name: string
  normalized_name: string
  category: string
  description: string | null
  aliases: string[]
  status: ReviewStatus
  merged_into_skill_id: string | null
}

export type DashboardPageData<T> = {
  items: T[]
  page: number
  page_size: number
  total: number
  has_next: boolean
}

export function getDashboardJobs(
  signal?: AbortSignal,
): Promise<DashboardPageData<JobSummary>> {
  return getJobs({ page: 1, pageSize: 5, signal })
}

export function getDashboardSkills(
  signal?: AbortSignal,
): Promise<DashboardPageData<SkillSummary>> {
  return apiRequest<DashboardPageData<SkillSummary>>(
    '/skills?page=1&page_size=5',
    { signal },
  )
}
