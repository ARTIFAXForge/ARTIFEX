import { apiRequest } from '../../api/client'
import { buildSkillsListPath } from './skillLogic'
import type {
  CreateSkillInput,
  GetSkillsOptions,
  MergeSkillsInput,
  MergeSkillsResult,
  SkillMutationResult,
  SkillPage,
} from './types'

export type {
  CreateSkillInput,
  GetSkillsOptions,
  MergeSkillsInput,
  MergeSkillsResult,
  SkillCategory,
  SkillItem,
  SkillMutationResult,
  SkillPage,
  SkillRequestErrorHandler,
  SkillRequestOperation,
  SkillReviewStatus,
} from './types'

export function getSkills(
  options: GetSkillsOptions = {},
): Promise<SkillPage> {
  return apiRequest<SkillPage>(buildSkillsListPath(options), {
    signal: options.signal,
  })
}

export function createSkill(
  input: CreateSkillInput,
  signal?: AbortSignal,
): Promise<SkillMutationResult> {
  return apiRequest<SkillMutationResult>('/skills', {
    method: 'POST',
    body: JSON.stringify(input),
    signal,
  })
}

export function mergeSkills(
  input: MergeSkillsInput,
  signal?: AbortSignal,
): Promise<MergeSkillsResult> {
  return apiRequest<MergeSkillsResult>('/skills/merge', {
    method: 'POST',
    body: JSON.stringify(input),
    signal,
  })
}
