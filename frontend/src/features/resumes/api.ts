import { apiRequest } from '../../api/client.ts'

export type ResumeParseStatus =
  | 'pending'
  | 'running'
  | 'succeeded'
  | 'failed'
  | 'cancelled'

export type ResumeSkillResolutionStatus =
  | 'resolved'
  | 'needs_review'
  | 'unresolved'
  | 'ambiguous'

export type ResumeSkillResolutionMethod =
  | 'exact_name'
  | 'alias'
  | 'normalized_name'
  | 'fuzzy'
  | 'manual_review'
  | 'auto_created'

export type ResumeJobSkillMapping = {
  skill_id: string
  mapping_type: 'exact' | 'equivalent' | 'narrower' | 'broader' | 'related'
  confidence: number
}

export type CandidateResumeSkill = {
  resume_skill_id: string | null
  skill_name: string
  category: string | null
  level: string | null
  experience_months: number | null
  confidence: number
  evidence_segment_ids: string[]
  evidence_text: string
  resolution_status: ResumeSkillResolutionStatus
  resolution_method: ResumeSkillResolutionMethod | null
  mapped_job_skills: ResumeJobSkillMapping[]
}

export type CandidateProfile = {
  schema_version: string
  education: Array<Record<string, unknown>>
  work_experience_years: number
  work_experiences: Array<Record<string, unknown>>
  project_experiences: Array<Record<string, unknown>>
  skills: CandidateResumeSkill[]
  overall_confidence: number
  warnings: string[]
}

export type ResumeFailure = {
  code: string
  message: string
}

export type ResumeAccepted = {
  resume_id: string
  file_name: string
  parse_status: 'pending'
}

export type ResumeDetail = {
  resume_id: string
  file_name: string
  parse_status: ResumeParseStatus
  candidate_profile: CandidateProfile | null
  warnings: string[]
  failure: ResumeFailure | null
}

export type ResumeSummary = {
  resume_id: string
  file_name: string
  parse_status: ResumeParseStatus
  created_at: string
  updated_at: string
}

export type ResumePage = {
  items: ResumeSummary[]
  page: number
  page_size: number
  total: number
  has_next: boolean
}

export type GetResumesOptions = {
  page?: number
  pageSize?: number
  keyword?: string
  status?: ResumeParseStatus
  signal?: AbortSignal
}

export function getResumes(options: GetResumesOptions = {}): Promise<ResumePage> {
  const query = new URLSearchParams({
    page: String(options.page ?? 1),
    page_size: String(options.pageSize ?? 20),
  })
  if (options.keyword) query.set('keyword', options.keyword)
  if (options.status) query.set('status', options.status)

  return apiRequest<ResumePage>(`/resumes?${query.toString()}`, {
    signal: options.signal,
  })
}

export function parseResume(
  file: File,
  signal?: AbortSignal,
): Promise<ResumeAccepted> {
  const body = new FormData()
  body.append('file', file, file.name)

  return apiRequest<ResumeAccepted>('/resumes/parse', {
    method: 'POST',
    body,
    signal,
  })
}

export function getResume(
  resumeId: string,
  signal?: AbortSignal,
): Promise<ResumeDetail> {
  return apiRequest<ResumeDetail>(
    `/resumes/${encodeURIComponent(resumeId)}`,
    { signal },
  )
}

export function deleteResume(
  resumeId: string,
  signal?: AbortSignal,
): Promise<void> {
  return apiRequest(
    `/resumes/${encodeURIComponent(resumeId)}`,
    {
      method: 'DELETE',
      responseType: 'empty',
      signal,
    },
  )
}
