import assert from 'node:assert/strict'
import { afterEach, describe, it } from 'node:test'

import {
  getDashboardAttentionItems,
  getDashboardCleaningValidation,
  getDashboardDynamics,
  getDashboardEvaluationSummary,
  getDashboardGraph,
  getDashboardQualitySummary,
  getDashboardRoleGrowth,
} from './api.ts'

const originalFetch = globalThis.fetch

afterEach(() => {
  globalThis.fetch = originalFetch
})

function successResponse(): Response {
  return new Response(JSON.stringify({
    success: true,
    data: {},
    error: null,
    meta: {
      request_id: 'req_dashboard_api_test',
      timestamp: '2026-08-31T00:00:00Z',
    },
  }), {
    headers: { 'Content-Type': 'application/json' },
  })
}

function captureUrls(): string[] {
  const urls: string[] = []
  globalThis.fetch = (async (input) => {
    urls.push(String(input))
    return successResponse()
  }) as typeof fetch
  return urls
}

const window = {
  from: '2026-08-01T00:00:00+08:00',
  to: '2026-09-01T00:00:00+08:00',
}

describe('dashboard panorama API query contract', () => {
  it('uses stable defaults when optional filters are absent', async () => {
    const urls = captureUrls()

    await getDashboardGraph()
    await getDashboardDynamics({ window })
    await getDashboardQualitySummary()
    await getDashboardAttentionItems()
    await getDashboardEvaluationSummary()
    await getDashboardRoleGrowth({ window })
    await getDashboardCleaningValidation({ window })

    assert.deepEqual(urls, [
      '/api/v1/graphs/dashboard?job_limit=80&edge_limit=400',
      '/api/v1/dashboard/dynamics?from=2026-08-01T00%3A00%3A00%2B08%3A00&to=2026-09-01T00%3A00%3A00%2B08%3A00&bucket=day&timezone=Asia%2FShanghai&include_maintenance=false',
      '/api/v1/dashboard/quality-summary',
      '/api/v1/dashboard/attention-items?min_severity=minor&page=1&page_size=6',
      '/api/v1/dashboard/evaluation-summary',
      '/api/v1/dashboard/role-growth?from=2026-08-01T00%3A00%3A00%2B08%3A00&to=2026-09-01T00%3A00%3A00%2B08%3A00&page=1&page_size=6',
      '/api/v1/dashboard/cleaning-validation?from=2026-08-01T00%3A00%3A00%2B08%3A00&to=2026-09-01T00%3A00%3A00%2B08%3A00',
    ])
  })

  it('forwards every supported filter with the backend parameter names', async () => {
    const urls = captureUrls()
    const controller = new AbortController()

    await getDashboardGraph({
      field: 'Data Science',
      level: 'senior',
      category: '人工智能',
      jobLimit: 12,
      edgeLimit: 34,
      signal: controller.signal,
    })
    await getDashboardDynamics({
      window,
      bucket: 'week',
      timezone: 'UTC',
      sourceId: 'source / 1',
      includeMaintenance: true,
      signal: controller.signal,
    })
    await getDashboardQualitySummary({
      field: 'Data Science',
      level: 'senior',
      jobStatus: 'published',
      rubricVersion: 'v2',
      signal: controller.signal,
    })
    await getDashboardAttentionItems({
      kind: 'quality gap',
      minSeverity: 'major',
      field: 'Data Science',
      level: 'senior',
      page: 3,
      pageSize: 25,
      signal: controller.signal,
    })
    await getDashboardRoleGrowth({
      window,
      field: 'Data Science',
      level: 'senior',
      page: 2,
      pageSize: 10,
      signal: controller.signal,
    })
    await getDashboardCleaningValidation({
      window,
      sourceId: 'source / 1',
      signal: controller.signal,
    })

    assert.deepEqual(urls, [
      '/api/v1/graphs/dashboard?field=Data+Science&level=senior&category=%E4%BA%BA%E5%B7%A5%E6%99%BA%E8%83%BD&job_limit=12&edge_limit=34',
      '/api/v1/dashboard/dynamics?from=2026-08-01T00%3A00%3A00%2B08%3A00&to=2026-09-01T00%3A00%3A00%2B08%3A00&bucket=week&timezone=UTC&source_id=source+%2F+1&include_maintenance=true',
      '/api/v1/dashboard/quality-summary?field=Data+Science&level=senior&job_status=published&rubric_version=v2',
      '/api/v1/dashboard/attention-items?kind=quality+gap&min_severity=major&field=Data+Science&level=senior&page=3&page_size=25',
      '/api/v1/dashboard/role-growth?from=2026-08-01T00%3A00%3A00%2B08%3A00&to=2026-09-01T00%3A00%3A00%2B08%3A00&field=Data+Science&level=senior&page=2&page_size=10',
      '/api/v1/dashboard/cleaning-validation?from=2026-08-01T00%3A00%3A00%2B08%3A00&to=2026-09-01T00%3A00%3A00%2B08%3A00&source_id=source+%2F+1',
    ])
  })
})
