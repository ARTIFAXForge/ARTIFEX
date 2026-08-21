import { ApiRequestError, apiRequest } from '../../api/client.ts'
import {
  getRememberedArtifactId,
  getRememberedMatchIds,
  rememberDerivedArtifact,
  rememberMatchId,
} from './artifactRegistry.ts'
import type {
  CreateLearningPathInput,
  CreateMatchInput,
  CreateRecommendationInput,
  LearningPath,
  MatchDetail,
  MatchPage,
  MatchStatus,
  Recommendation,
} from './types.ts'

const matchesPath = '/matches'
const recommendationsPath = '/recommendations'
const learningPathsPath = '/learning-paths'

type MatchDetailPayload = Omit<
  MatchDetail,
  'error_message' | 'recommendation_id' | 'learning_path_id' | 'missing_skills'
> & {
  error_message?: string | null
  recommendation_id?: string | null
  learning_path_id?: string | null
  missing_skills: Array<Omit<MatchDetail['missing_skills'][number], 'job_evidence_ids'> & {
    job_evidence_ids?: string[]
  }>
}

type RecommendationPayload = Omit<Recommendation, 'generation'> & {
  generation?: number | null
}

type LearningPathPayload = Omit<
  LearningPath,
  'generation' | 'requested_time_budget_weeks' | 'weekly_hours' | 'total_weeks' | 'steps'
> & {
  generation?: number | null
  requested_time_budget_weeks?: number | null
  weekly_hours?: number | null
  total_weeks?: number
  steps: Array<Omit<LearningPath['steps'][number], 'weekly_hours'> & {
    weekly_hours?: number | null
  }>
}

function normalizeGeneration(value: number | null | undefined): number | null {
  return typeof value === 'number' && Number.isInteger(value) && value > 0
    ? value
    : null
}

function normalizeMatchDetail(payload: MatchDetailPayload): MatchDetail {
  const data: MatchDetail = {
    ...payload,
    error_message: payload.error_message ?? null,
    recommendation_id: payload.recommendation_id ?? null,
    learning_path_id: payload.learning_path_id ?? null,
    missing_skills: payload.missing_skills.map((skill) => ({
      ...skill,
      job_evidence_ids: skill.job_evidence_ids ?? [],
    })),
  }
  rememberMatchId(data.match_id)
  rememberDerivedArtifact(data.match_id, 'recommendation', data.recommendation_id)
  rememberDerivedArtifact(data.match_id, 'learning-path', data.learning_path_id)
  return data
}

function normalizeRecommendation(payload: RecommendationPayload): Recommendation {
  const data: Recommendation = {
    ...payload,
    generation: normalizeGeneration(payload.generation),
  }
  rememberDerivedArtifact(data.match_id, 'recommendation', data.recommendation_id)
  return data
}

function normalizeLearningPath(
  payload: LearningPathPayload,
  requestDefaults: {
    requestedTimeBudgetWeeks?: number | null
    weeklyHours?: number | null
  } = {},
): LearningPath {
  const totalWeeks = payload.total_weeks
    ?? payload.steps.reduce((sum, step) => sum + step.estimated_weeks, 0)
  const weeklyHours = payload.weekly_hours
    ?? requestDefaults.weeklyHours
    ?? null
  const data: LearningPath = {
    ...payload,
    generation: normalizeGeneration(payload.generation),
    requested_time_budget_weeks: payload.requested_time_budget_weeks
      ?? requestDefaults.requestedTimeBudgetWeeks
      ?? null,
    weekly_hours: weeklyHours,
    total_weeks: totalWeeks,
    steps: payload.steps.map((step) => ({
      ...step,
      weekly_hours: step.weekly_hours ?? weeklyHours,
    })),
  }
  rememberDerivedArtifact(data.match_id, 'learning-path', data.learning_path_id)
  return data
}

export type GetMatchesOptions = {
  page?: number
  pageSize?: number
  jobId?: string
  resumeId?: string
  status?: MatchStatus
  signal?: AbortSignal
}

export function buildMatchesPath(options: GetMatchesOptions = {}): string {
  const query = new URLSearchParams({
    page: String(options.page ?? 1),
    page_size: String(options.pageSize ?? 20),
  })

  if (options.jobId?.trim()) query.set('job_id', options.jobId.trim())
  if (options.resumeId?.trim()) query.set('resume_id', options.resumeId.trim())
  if (options.status) query.set('status', options.status)

  return `${matchesPath}?${query.toString()}`
}

export async function getMatches(options: GetMatchesOptions = {}): Promise<MatchPage> {
  try {
    const page = await apiRequest<MatchPage>(buildMatchesPath(options), {
      signal: options.signal,
    })
    page.items.forEach((item) => rememberMatchId(item.match_id))
    return page
  } catch (error) {
    if (!(error instanceof ApiRequestError) || error.status < 500) throw error

    const rememberedIds = getRememberedMatchIds()
    if (rememberedIds.length === 0) throw error

    const settled = await Promise.allSettled(
      rememberedIds.map((matchId) => getMatch(matchId, options.signal)),
    )
    if (options.signal?.aborted) throw error

    const recovered = settled
      .filter((result): result is PromiseFulfilledResult<MatchDetail> => (
        result.status === 'fulfilled'
      ))
      .map(({ value }) => value)
      .filter((match) => !options.jobId?.trim()
        || match.target_job_id === options.jobId.trim())
      .filter((match) => !options.resumeId?.trim()
        || match.resume_id === options.resumeId.trim())
      .filter((match) => !options.status || match.status === options.status)
      .sort((left, right) => (
        Date.parse(right.created_at) - Date.parse(left.created_at)
      ))

    if (recovered.length === 0) throw error

    const page = options.page ?? 1
    const pageSize = options.pageSize ?? 20
    const start = (page - 1) * pageSize
    const items = recovered.slice(start, start + pageSize).map((match) => ({
      match_id: match.match_id,
      target_job_id: match.target_job_id,
      target_job_title: null,
      resume_id: match.resume_id,
      candidate_name: match.candidate_name,
      overall_score: match.overall_score,
      match_level: match.match_level,
      status: match.status,
      created_at: match.created_at,
    }))

    return {
      items,
      page,
      page_size: pageSize,
      total: recovered.length,
      has_next: start + pageSize < recovered.length,
      recovery_mode: 'exact_id_fallback',
    }
  }
}

export async function createMatch(
  input: CreateMatchInput,
  signal?: AbortSignal,
): Promise<MatchDetail> {
  const payload = await apiRequest<MatchDetailPayload>(matchesPath, {
    method: 'POST',
    body: JSON.stringify(input),
    signal,
  })
  return normalizeMatchDetail(payload)
}

export async function getMatch(
  matchId: string,
  signal?: AbortSignal,
): Promise<MatchDetail> {
  const payload = await apiRequest<MatchDetailPayload>(
    `${matchesPath}/${encodeURIComponent(matchId)}`,
    { signal },
  )
  return normalizeMatchDetail(payload)
}

export function getMatchRecommendation(
  matchId: string,
  signal?: AbortSignal,
): Promise<Recommendation> {
  const recommendationId = getRememberedArtifactId(matchId, 'recommendation')
  if (!recommendationId) {
    return Promise.reject(new ApiRequestError(
      404,
      'RECOMMENDATION_NOT_FOUND',
      '当前浏览器尚未记录该匹配的建议编号',
    ))
  }
  return getRecommendation(recommendationId, signal)
}

export async function createRecommendation(
  input: CreateRecommendationInput,
  signal?: AbortSignal,
): Promise<Recommendation> {
  const payload = await apiRequest<RecommendationPayload>(recommendationsPath, {
    method: 'POST',
    body: JSON.stringify(input),
    signal,
  })
  return normalizeRecommendation(payload)
}

export async function getRecommendation(
  recommendationId: string,
  signal?: AbortSignal,
): Promise<Recommendation> {
  const payload = await apiRequest<RecommendationPayload>(
    `${recommendationsPath}/${encodeURIComponent(recommendationId)}`,
    { signal },
  )
  return normalizeRecommendation(payload)
}

export function getMatchLearningPath(
  matchId: string,
  signal?: AbortSignal,
): Promise<LearningPath> {
  const learningPathId = getRememberedArtifactId(matchId, 'learning-path')
  if (!learningPathId) {
    return Promise.reject(new ApiRequestError(
      404,
      'LEARNING_PATH_NOT_FOUND',
      '当前浏览器尚未记录该匹配的学习路径编号',
    ))
  }
  return getLearningPath(learningPathId, signal)
}

export async function createLearningPath(
  input: CreateLearningPathInput,
  signal?: AbortSignal,
): Promise<LearningPath> {
  const payload = await apiRequest<LearningPathPayload>(learningPathsPath, {
    method: 'POST',
    body: JSON.stringify(input),
    signal,
  })
  return normalizeLearningPath(payload, {
    requestedTimeBudgetWeeks: input.time_budget_weeks,
    weeklyHours: input.weekly_hours,
  })
}

export async function getLearningPath(
  learningPathId: string,
  signal?: AbortSignal,
): Promise<LearningPath> {
  const payload = await apiRequest<LearningPathPayload>(
    `${learningPathsPath}/${encodeURIComponent(learningPathId)}`,
    { signal },
  )
  return normalizeLearningPath(payload)
}
