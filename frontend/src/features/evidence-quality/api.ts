import { ApiRequestError, apiRequest } from '../../api/client.ts'
import type { JobDetail } from '../jobs/api.ts'
import { buildVisibleEvidenceReport } from './fallback.ts'
import type { EvidenceQualityReport } from './types'

export async function getJobEvidenceQuality(
  jobId: string,
  signal?: AbortSignal,
): Promise<EvidenceQualityReport> {
  try {
    const report = await apiRequest<EvidenceQualityReport>(
      `/jobs/${encodeURIComponent(jobId)}/evidence-quality`,
      { signal },
    )
    return { ...report, report_mode: report.report_mode ?? 'server_audit' }
  } catch (error) {
    if (!(error instanceof ApiRequestError) || error.status !== 404) throw error
    const job = await apiRequest<JobDetail>(
      `/jobs/${encodeURIComponent(jobId)}`,
      { signal },
    )
    return buildVisibleEvidenceReport(job)
  }
}
