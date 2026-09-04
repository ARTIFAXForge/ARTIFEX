import assert from 'node:assert/strict'
import { afterEach, describe, it } from 'node:test'

import {
  clearExtractionRuns,
  getExtractionRuns,
} from '../features/extraction-runs/api.ts'
import {
  getDiscoveryRecords,
  getDiscoveryRunRecords,
} from '../features/discovery-records/api.ts'
import {
  archiveDataSource,
  createDataSource,
  deleteDataSource,
  getAllDataSources,
  getDataSources,
  getDiscoveryRun,
  probeDataSource,
  reprofileDataSource,
  startDataSourceDiscovery,
  unarchiveDataSource,
  updateDataSource,
} from '../features/data-sources/api.ts'
import {
  createOccupationField,
  getAllOccupationFields,
  getOccupationField,
  getOccupationFields,
  updateOccupationField,
} from '../features/fields/api.ts'
import {
  getDependencyHealth,
  getHealth,
} from '../features/health/api.ts'
import {
  cancelImportTask,
  cancelImportTasks,
  clearImportTasks,
  getImportTask,
  getImportTaskItems,
  getImportTasks,
  importJobPostings,
  reviewDiscoveryImportTask,
  rerunImportTask,
  retryFailedImportTask,
} from '../features/imports/api.ts'
import type { ImportJobPostingsInput } from '../features/imports/api.ts'
import {
  getPanoramaJobs,
  getPanoramaOverview,
  getPanoramaSkills,
} from '../features/workspace-overview/api.ts'
import { ApiRequestError } from './client.ts'

const originalFetch = globalThis.fetch

type CapturedRequest = {
  url: string
  init: RequestInit | undefined
}

afterEach(() => {
  globalThis.fetch = originalFetch
})

function successResponse(data: unknown): Response {
  return new Response(
    JSON.stringify({
      success: true,
      data,
      error: null,
      meta: {
        request_id: 'req_test',
        timestamp: '2026-08-08T00:00:00Z',
      },
    }),
    {
      status: 200,
      headers: { 'Content-Type': 'application/json' },
    },
  )
}

async function captureRequest(
  action: () => Promise<unknown>,
  responseData: unknown = {},
): Promise<CapturedRequest> {
  let captured: CapturedRequest | null = null
  globalThis.fetch = (async (input, init) => {
    captured = { url: String(input), init }
    return successResponse(responseData)
  }) as typeof fetch

  await action()
  assert.ok(captured)
  return captured
}

describe('feature API read routes', () => {
  it('maps filters and encoded identifiers to the backend contract', async () => {
    const cases: Array<{
      name: string
      action: () => Promise<unknown>
      url: string
      signal?: AbortSignal
      responseData?: unknown
    }> = [
      {
        name: 'data sources',
        action: () => getDataSources({
          page: 2,
          pageSize: 50,
          sourceType: 'manual',
        }),
        url: '/api/v1/data-sources?page=2&page_size=50&source_type=manual',
      },
      {
        name: 'discovery run detail',
        action: () => getDiscoveryRun('crawl /1'),
        url: '/api/v1/discovery-runs/crawl%20%2F1',
      },
      {
        name: 'occupation fields',
        action: () => getOccupationFields({
          page: 3,
          pageSize: 10,
          status: 'needs_review',
        }),
        url: '/api/v1/fields?page=3&page_size=10&status=needs_review',
      },
      {
        name: 'occupation field detail',
        action: () => getOccupationField('K /AI'),
        url: '/api/v1/fields/K%20%2FAI',
      },
      {
        name: 'health',
        action: () => getHealth(),
        url: '/api/v1/health',
      },
      {
        name: 'dependency health',
        action: () => getDependencyHealth(),
        url: '/api/v1/health/dependencies',
      },
      {
        name: 'panorama overview',
        action: () => getPanoramaOverview({
          field: 'AI / ML',
          level: 'senior',
          category: 'machine_learning',
          topN: 7,
        }),
        url: '/api/v1/panorama/overview?field=AI+%2F+ML&level=senior&category=machine_learning&top_n=7',
      },
      {
        name: 'panorama jobs',
        action: () => getPanoramaJobs({
          field: 'AI',
          level: 'intermediate',
          category: 'data',
          page: 2,
          pageSize: 30,
        }),
        url: '/api/v1/panorama/jobs?field=AI&level=intermediate&category=data&page=2&page_size=30',
      },
      {
        name: 'panorama skills',
        action: () => getPanoramaSkills({
          category: 'cloud_native',
          minDemand: 4,
          page: 3,
          pageSize: 40,
        }),
        url: '/api/v1/panorama/skills?category=cloud_native&min_demand=4&page=3&page_size=40',
      },
      {
        name: 'discovery records',
        action: () => getDiscoveryRecords({
          page: 2,
          pageSize: 10,
          status: 'pending_review',
          sourceId: 'source / 1',
          keyword: '智能体 岗位',
        }),
        url: '/api/v1/discovery-records?page=2&page_size=10&status=pending_review&source_id=source+%2F+1&keyword=%E6%99%BA%E8%83%BD%E4%BD%93+%E5%B2%97%E4%BD%8D',
      },
      {
        name: 'discovery run records',
        action: () => getDiscoveryRunRecords({
          page: 2,
          pageSize: 10,
          status: 'succeeded',
          sourceId: 'source / 1',
          keyword: '招聘 官网',
        }),
        url: '/api/v1/discovery-runs?page=2&page_size=10&status=succeeded&source_id=source+%2F+1&keyword=%E6%8B%9B%E8%81%98+%E5%AE%98%E7%BD%91',
        responseData: {
          items: [],
          page: 2,
          page_size: 10,
          total: 0,
          has_next: false,
        },
      },
      {
        name: 'extraction runs',
        action: () => getExtractionRuns({
          page: 2,
          pageSize: 10,
          status: 'failed',
          keyword: '招聘 官网',
        }),
        url: '/api/v1/extraction-runs?page=2&page_size=10&status=failed&keyword=%E6%8B%9B%E8%81%98+%E5%AE%98%E7%BD%91',
      },
      {
        name: 'import tasks',
        action: () => getImportTasks({
          page: 2,
          pageSize: 25,
          status: 'failed',
          sourceId: 'source / 1',
        }),
        url: '/api/v1/imports?page=2&page_size=25&status=failed&source_id=source+%2F+1',
      },
      {
        name: 'import task detail',
        action: () => getImportTask('task /1'),
        url: '/api/v1/imports/task%20%2F1',
      },
      {
        name: 'import task items',
        action: () => getImportTaskItems('task /1', {
          page: 4,
          pageSize: 15,
          status: 'failed',
        }),
        url: '/api/v1/imports/task%20%2F1/items?page=4&page_size=15&status=failed',
      },
    ]

    for (const item of cases) {
      const request = await captureRequest(item.action, item.responseData)
      assert.equal(request.url, item.url, item.name)
      assert.equal(request.init?.method, undefined, item.name)
      if (item.signal) {
        assert.equal(request.init?.signal, item.signal, item.name)
      }
    }
  })

  it('rejects a stale discovery-run response before rendering it', async () => {
    globalThis.fetch = (async () => successResponse({
      items: [
        {
          run_id: 'crawl_internal_001',
          source_id: 'source_internal_001',
          run_type: 'incremental',
          trigger_type: 'manual',
          status: 'succeeded',
          pages_fetched: 2,
          items_discovered: 8,
          known_items: 3,
          new_candidates: 5,
          new_jobs_created: 3,
          failed_items: 0,
          started_at: '2026-08-24T08:00:00Z',
          finished_at: '2026-08-24T08:00:01Z',
          created_at: '2026-08-24T08:00:00Z',
          updated_at: '2026-08-24T08:00:01Z',
        },
      ],
      page: 1,
      page_size: 20,
      total: 1,
      has_next: false,
    })) as typeof fetch

    await assert.rejects(
      () => getDiscoveryRunRecords(),
      (error: unknown) => {
        assert.ok(error instanceof ApiRequestError)
        assert.equal(error.code, 'INVALID_RESPONSE')
        assert.equal(error.message, '岗位发现记录暂不可用，请稍后重试')
        return true
      },
    )
  })

  it('loads all data-source pages in order', async () => {
    const requestedUrls: string[] = []
    const pages = [
      {
        items: [{ source_id: 'source_1' }],
        page: 1,
        page_size: 100,
        total: 2,
        has_next: true,
      },
      {
        items: [{ source_id: 'source_2' }],
        page: 2,
        page_size: 100,
        total: 2,
        has_next: false,
      },
    ]
    globalThis.fetch = (async (input) => {
      requestedUrls.push(String(input))
      const page = pages.shift()
      assert.ok(page)
      return successResponse(page)
    }) as typeof fetch

    const result = await getAllDataSources()

    assert.deepEqual(
      result.map((source) => source.source_id),
      ['source_1', 'source_2'],
    )
    assert.deepEqual(requestedUrls, [
      '/api/v1/data-sources?page=1&page_size=100',
      '/api/v1/data-sources?page=2&page_size=100',
    ])
  })

  it('loads all occupation-field pages in order', async () => {
    const requestedUrls: string[] = []
    const pages = [
      {
        items: [{ code: 'field_001', display_name: '领域 1', description: null, status: 'published' }],
        page: 1,
        page_size: 100,
        total: 101,
        has_next: true,
      },
      {
        items: [{ code: 'field_101', display_name: '领域 101', description: null, status: 'published' }],
        page: 2,
        page_size: 100,
        total: 101,
        has_next: false,
      },
    ]
    globalThis.fetch = (async (input) => {
      requestedUrls.push(String(input))
      const page = pages.shift()
      assert.ok(page)
      return successResponse(page)
    }) as typeof fetch

    const result = await getAllOccupationFields()

    assert.deepEqual(result.map((field) => field.code), ['field_001', 'field_101'])
    assert.deepEqual(requestedUrls, [
      '/api/v1/fields?page=1&page_size=100',
      '/api/v1/fields?page=2&page_size=100',
    ])
  })
})

describe('feature API mutation routes', () => {
  it('uses the contract method, path, and JSON body', async () => {
    const dataSourceInput = {
      name: 'Manual',
      source_type: 'manual' as const,
      trust_level: 'medium' as const,
    }
    const dataSourceUpdateInput = {
      name: 'Example Jobs',
      source_type: 'company_site' as const,
      base_url: 'https://example.com',
      license: null,
      trust_level: 'high' as const,
      description: null,
      allowed_domains: ['example.com'],
      crawl_enabled: true,
      crawl_interval_seconds: 3600,
      endpoints: [{
        endpoint_id: 'endpoint_1',
        name: '岗位入口',
        url: 'https://example.com/jobs',
        endpoint_type: 'listing' as const,
        fetch_mode: 'http' as const,
        scope: {},
        priority: 100,
        enabled: true,
      }],
    }
    const fieldCreateInput = {
      code: 'K01',
      display_name: 'AI',
    }
    const fieldUpdateInput = { description: null }
    const importInput: ImportJobPostingsInput = {
      source_id: 'source_1',
      items: [
        {
          external_id: 'job_1',
          raw_jd: '岗位职责',
        },
      ],
    }
    const cases: Array<{
      name: string
      action: () => Promise<unknown>
      method: string
      url: string
      body?: unknown
    }> = [
      {
        name: 'create data source',
        action: () => createDataSource(dataSourceInput),
        method: 'POST',
        url: '/api/v1/data-sources',
        body: dataSourceInput,
      },
      {
        name: 'update data source',
        action: () => updateDataSource('source /1', dataSourceUpdateInput),
        method: 'PUT',
        url: '/api/v1/data-sources/source%20%2F1',
        body: dataSourceUpdateInput,
      },
      {
        name: 'archive data source',
        action: () => archiveDataSource('source /1'),
        method: 'POST',
        url: '/api/v1/data-sources/source%20%2F1/archive',
      },
      {
        name: 'unarchive data source',
        action: () => unarchiveDataSource('source /1'),
        method: 'POST',
        url: '/api/v1/data-sources/source%20%2F1/unarchive',
      },
      {
        name: 'delete data source',
        action: () => deleteDataSource('source /1'),
        method: 'DELETE',
        url: '/api/v1/data-sources/source%20%2F1',
      },
      {
        name: 'create occupation field',
        action: () => createOccupationField(fieldCreateInput),
        method: 'POST',
        url: '/api/v1/fields',
        body: fieldCreateInput,
      },
      {
        name: 'update occupation field',
        action: () => updateOccupationField('K /AI', fieldUpdateInput),
        method: 'PATCH',
        url: '/api/v1/fields/K%20%2FAI',
        body: fieldUpdateInput,
      },
      {
        name: 'clear extraction run history',
        action: () => clearExtractionRuns(),
        method: 'DELETE',
        url: '/api/v1/extraction-runs',
      },
      {
        name: 'clear import task history',
        action: () => clearImportTasks(),
        method: 'DELETE',
        url: '/api/v1/imports',
      },
      {
        name: 'cancel import task',
        action: () => cancelImportTask('task /1'),
        method: 'POST',
        url: '/api/v1/imports/task%20%2F1/cancel',
      },
      {
        name: 'batch cancel import tasks',
        action: () => cancelImportTasks({ task_ids: ['task /1', 'task /2'] }),
        method: 'POST',
        url: '/api/v1/imports/cancel',
        body: { task_ids: ['task /1', 'task /2'] },
      },
      {
        name: 'import job postings',
        action: () => importJobPostings(importInput),
        method: 'POST',
        url: '/api/v1/imports/job-postings',
        body: importInput,
      },
      {
        name: 'rerun import task',
        action: () => rerunImportTask('task /1'),
        method: 'POST',
        url: '/api/v1/imports/task%20%2F1/rerun',
      },
      {
        name: 'retry failed import task',
        action: () => retryFailedImportTask('task /1'),
        method: 'POST',
        url: '/api/v1/imports/task%20%2F1/retry-failed',
      },
      {
        name: 'review discovered import items',
        action: () => reviewDiscoveryImportTask('task /1', {
          decision: 'approve',
          selection_mode: 'selected',
          selected_item_ids: [2, 5],
        }),
        method: 'POST',
        url: '/api/v1/imports/task%20%2F1/review',
        body: {
          decision: 'approve',
          selection_mode: 'selected',
          selected_item_ids: [2, 5],
        },
      },
      {
        name: 'probe data source',
        action: () => probeDataSource('source /1'),
        method: 'POST',
        url: '/api/v1/data-sources/source%20%2F1/probe',
      },
      {
        name: 'start data-source discovery',
        action: () => startDataSourceDiscovery('source /1', {
          run_type: 'incremental',
          endpoint_ids: ['endpoint_1'],
          reason: 'manual test',
        }),
        method: 'POST',
        url: '/api/v1/data-sources/source%20%2F1/discovery-runs',
        body: {
          run_type: 'incremental',
          endpoint_ids: ['endpoint_1'],
          reason: 'manual test',
        },
      },
      {
        name: 'reprofile data source',
        action: () => reprofileDataSource('source /1'),
        method: 'POST',
        url: '/api/v1/data-sources/source%20%2F1/reprofile',
      },
    ]

    for (const item of cases) {
      const request = await captureRequest(item.action)
      assert.equal(request.url, item.url, item.name)
      assert.equal(request.init?.method, item.method, item.name)
      if (item.body === undefined) {
        assert.equal(request.init?.body, undefined, item.name)
      } else {
        assert.deepEqual(
          JSON.parse(String(request.init?.body)),
          item.body,
          item.name,
        )
      }
    }
  })
})
