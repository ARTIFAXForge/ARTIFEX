import { apiRequest } from '../../api/client.ts'
import type {
  ApproveResumeSkillCandidateInput,
  GetResumeSkillCandidatesOptions,
  RejectResumeSkillCandidateInput,
  ResumeSkillCandidatePage,
  ResumeSkillReviewCandidate,
} from './types.ts'

const candidatesPath = '/resume-skill-candidates'

export function buildResumeSkillCandidatesPath(
  options: GetResumeSkillCandidatesOptions = {},
): string {
  const query = new URLSearchParams({
    page: String(options.page ?? 1),
    page_size: String(options.pageSize ?? 20),
  })

  if (options.status) {
    query.set('status', options.status)
  }

  return `${candidatesPath}?${query.toString()}`
}

export function getResumeSkillCandidates(
  options: GetResumeSkillCandidatesOptions = {},
): Promise<ResumeSkillCandidatePage> {
  return apiRequest<ResumeSkillCandidatePage>(
    buildResumeSkillCandidatesPath(options),
    { signal: options.signal },
  )
}

export function approveResumeSkillCandidate(
  candidateId: string,
  input: ApproveResumeSkillCandidateInput,
  signal?: AbortSignal,
): Promise<ResumeSkillReviewCandidate> {
  return apiRequest<ResumeSkillReviewCandidate>(
    `${candidatesPath}/${encodeURIComponent(candidateId)}/approve`,
    {
      method: 'POST',
      body: JSON.stringify(input),
      signal,
    },
  )
}

export function rejectResumeSkillCandidate(
  candidateId: string,
  input: RejectResumeSkillCandidateInput,
  signal?: AbortSignal,
): Promise<ResumeSkillReviewCandidate> {
  return apiRequest<ResumeSkillReviewCandidate>(
    `${candidatesPath}/${encodeURIComponent(candidateId)}/reject`,
    {
      method: 'POST',
      body: JSON.stringify(input),
      signal,
    },
  )
}

export type {
  ApproveResumeSkillCandidateInput,
  GetResumeSkillCandidatesOptions,
  RejectResumeSkillCandidateInput,
  ResumeSkillCandidateEvidence,
  ResumeSkillCandidatePage,
  ResumeSkillReviewCandidate,
  ResumeSkillReviewStatus,
} from './types.ts'
