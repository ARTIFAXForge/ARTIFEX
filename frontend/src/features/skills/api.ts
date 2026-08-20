import { apiRequest } from '../../api/client.ts'
import { buildSkillsListPath } from './skillLogic.ts'
import type {
  CreateSkillInput,
  GetSkillsOptions,
  MergeSkillsInput,
  MergeSkillsResult,
  SkillMutationResult,
  SkillPage,
} from './types.ts'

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
} from './types.ts'

export type SkillArchiveResult = {
  resource_type: 'skill'
  resource_id: string
  status: 'archived'
}

export type SkillUnarchiveResult = {
  resource_type: 'skill'
  resource_id: string
  status: 'published' | 'active'
}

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

export function archiveSkill(
  skillId: string,
  signal?: AbortSignal,
): Promise<SkillArchiveResult> {
  return apiRequest<SkillArchiveResult>(
    `/skills/${encodeURIComponent(skillId)}/archive`,
    { method: 'POST', signal },
  )
}

export function unarchiveSkill(
  skillId: string,
  signal?: AbortSignal,
): Promise<SkillUnarchiveResult> {
  return apiRequest<SkillUnarchiveResult>(
    `/skills/${encodeURIComponent(skillId)}/unarchive`,
    { method: 'POST', signal },
  )
}
