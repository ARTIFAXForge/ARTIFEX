import { apiRequest } from '../../api/client.ts'

export type PanoramaFieldCount = {
  field: string
  name: string
  job_count: number
}

export type PanoramaLevelCount = {
  level: string
  job_count: number
}

export type PanoramaCategoryCount = {
  category: string
  name: string
  job_count: number
}

export type PanoramaTopSkill = {
  skill_id: string
  name: string
  category: string
  demand_jobs: number
  avg_weight: number
}

export type PanoramaOverviewData = {
  total_jobs: number
  total_skills: number
  total_fields: number
  total_levels: number
  by_field: PanoramaFieldCount[]
  by_level: PanoramaLevelCount[]
  by_category: PanoramaCategoryCount[]
  top_skills: PanoramaTopSkill[]
}

export type PanoramaJobSkill = {
  skill_id: string
  name: string
  weight: number
  required: boolean
}

export type PanoramaJobItem = {
  job_id: string
  name: string
  field: string
  field_name: string
  level: string
  skill_count: number
  top_skills: PanoramaJobSkill[]
}

export type PanoramaJobListData = {
  items: PanoramaJobItem[]
  page: number
  page_size: number
  total: number
  has_next: boolean
}

export type PanoramaSkillJob = {
  job_id: string
  name: string
  level: string
  weight: number
  required: boolean
}

export type PanoramaSkillItem = {
  skill_id: string
  name: string
  category: string
  demand_jobs: number
  demand_fields: number
  avg_weight: number
  top_jobs: PanoramaSkillJob[]
}

export type PanoramaSkillListData = {
  items: PanoramaSkillItem[]
  page: number
  page_size: number
  total: number
  has_next: boolean
}

export type PanoramaFilters = {
  field?: string
  level?: string
  category?: string
}

export type GetPanoramaOverviewOptions = PanoramaFilters & {
  topN?: number
  signal?: AbortSignal
}

export type GetPanoramaJobsOptions = PanoramaFilters & {
  page?: number
  pageSize?: number
  signal?: AbortSignal
}

export type GetPanoramaSkillsOptions = PanoramaFilters & {
  minDemand?: number
  page?: number
  pageSize?: number
  signal?: AbortSignal
}

function appendFilters(
  query: URLSearchParams,
  filters: PanoramaFilters,
): void {
  if (filters.field) query.set('field', filters.field)
  if (filters.level) query.set('level', filters.level)
  if (filters.category) query.set('category', filters.category)
}

export function getPanoramaOverview(
  options: GetPanoramaOverviewOptions = {},
): Promise<PanoramaOverviewData> {
  const query = new URLSearchParams()
  appendFilters(query, options)
  query.set('top_n', String(options.topN ?? 5))

  return apiRequest<PanoramaOverviewData>(
    `/panorama/overview?${query.toString()}`,
    { signal: options.signal },
  )
}

export function getPanoramaJobs(
  options: GetPanoramaJobsOptions = {},
): Promise<PanoramaJobListData> {
  const query = new URLSearchParams()
  appendFilters(query, options)
  query.set('page', String(options.page ?? 1))
  query.set('page_size', String(options.pageSize ?? 20))

  return apiRequest<PanoramaJobListData>(
    `/panorama/jobs?${query.toString()}`,
    { signal: options.signal },
  )
}

export function getPanoramaSkills(
  options: GetPanoramaSkillsOptions = {},
): Promise<PanoramaSkillListData> {
  const query = new URLSearchParams()
  appendFilters(query, options)
  query.set('min_demand', String(options.minDemand ?? 1))
  query.set('page', String(options.page ?? 1))
  query.set('page_size', String(options.pageSize ?? 20))

  return apiRequest<PanoramaSkillListData>(
    `/panorama/skills?${query.toString()}`,
    { signal: options.signal },
  )
}
