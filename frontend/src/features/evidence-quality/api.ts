import { ApiRequestError, apiRequest } from '../../api/client.ts'
import {
  getCurrentExtraction,
  getCurrentExtractionEvidence,
} from '../jobs/extractionApi.ts'
import { getJob } from '../jobs/api.ts'
import { buildVisibleEvidenceReport } from './fallback.ts'
import type { EvidenceQualityReport } from './types'
import type { JobGraphData } from '../graphs/types.ts'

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

  if (report.jd_quality !== undefined) {
    return { ...report, report_mode: report.report_mode ?? 'server_audit' }
  }

  const job = await getJob(jobId, signal)
  return {
    ...report,
    jd_quality: job.quality_scores,
    report_mode: report.report_mode ?? 'server_audit',
  }
}
