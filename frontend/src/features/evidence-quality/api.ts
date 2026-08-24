import { ApiRequestError, apiRequest } from '../../api/client.ts'
import {
  getCurrentExtraction,
  getCurrentExtractionEvidence,
} from '../jobs/extractionApi.ts'
import { getJob, type JobDetail } from '../jobs/api.ts'
import { buildVisibleEvidenceReport } from './fallback.ts'
import type {
  EvidenceQualityReport,
  EvidenceQualityJobContext,
  JobQualityReasonDimensionKey,
  JobQualityReasons,
} from './types'
import type { JobGraphData } from '../graphs/types.ts'

export type GetJobQualityReasonsOptions = {
  dimension?: JobQualityReasonDimensionKey
  limit?: number
  offset?: number
  includeEvidence?: boolean
  signal?: AbortSignal
}

function toJobContext(job: JobDetail): EvidenceQualityJobContext {
  return {
    field: job.field,
    field_name: job.field_name,
    level: job.level,
    status: job.status,
    published_at: job.published_at,
    updated_at: job.updated_at,
  }
}

export function getJobQualityReasons(
  jobId: string,
  options: GetJobQualityReasonsOptions = {},
): Promise<JobQualityReasons> {
  const params = new URLSearchParams()
  if (options.dimension) params.set('dimension', options.dimension)
  if (options.limit !== undefined) params.set('limit', String(options.limit))
  if (options.offset !== undefined) params.set('offset', String(options.offset))
  if (options.includeEvidence !== undefined) {
    params.set('include_evidence', String(options.includeEvidence))
  }
  const query = params.toString()
  return apiRequest<JobQualityReasons>(
    `/jobs/${encodeURIComponent(jobId)}/quality-reasons${query ? `?${query}` : ''}`,
    { signal: options.signal },
  )
}

export async function getJobEvidenceQuality(
  jobId: string,
  signal?: AbortSignal,
): Promise<EvidenceQualityReport> {
  let report: EvidenceQualityReport

  try {
    report = await apiRequest<EvidenceQualityReport>(
      `/jobs/${encodeURIComponent(jobId)}/evidence-quality`,
      { signal },
    )
  } catch (error) {
    if (!(error instanceof ApiRequestError) || error.status !== 404) throw error
    const job = await getJob(jobId, signal)
    const [extractionResult, visibleEvidenceResult, graphResult] = await Promise.allSettled([
      getCurrentExtraction(jobId, signal),
      getCurrentExtractionEvidence(jobId, signal),
      apiRequest<JobGraphData>(
        `/graphs/jobs/${encodeURIComponent(jobId)}`,
        { signal },
      ),
    ])
    if (signal?.aborted) {
      throw extractionResult.status === 'rejected'
        ? extractionResult.reason
        : visibleEvidenceResult.status === 'rejected'
          ? visibleEvidenceResult.reason
          : graphResult.status === 'rejected'
            ? graphResult.reason
            : new DOMException('The operation was aborted.', 'AbortError')
    }
    return buildVisibleEvidenceReport(
      job,
      graphResult.status === 'fulfilled' ? graphResult.value : null,
      extractionResult.status === 'fulfilled' ? extractionResult.value.payload : null,
      visibleEvidenceResult.status === 'fulfilled'
        ? visibleEvidenceResult.value.claims
        : null,
    )
  }

  if (report.job_context) {
    return { ...report, report_mode: report.report_mode ?? 'server_audit' }
  }

  const job = await getJob(jobId, signal)
  return {
    ...report,
    job_context: toJobContext(job),
    jd_quality: report.jd_quality === undefined ? job.quality_scores : report.jd_quality,
    report_mode: report.report_mode ?? 'server_audit',
  }
}
