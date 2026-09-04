import assert from 'node:assert/strict'
import { afterEach, describe, it } from 'vitest'

import {
  buildRunFailuresPath,
  buildRunPath,
  createEvaluationRun,
  getEvaluationRun,
  isEvaluationRunActive,
  listEvaluationDatasets,
  listEvaluationFailures,
} from '../features/evaluation/api.ts'
import {
  createGraphSnapshot,
  deleteGraphSnapshot,
  getFieldGraph,
  getGraphFacets,
  getGraphFreshness,
  getGraphNodeNeighbors,
  getGraphSkillHub,
  getGraphSnapshot,
  getGraphSnapshotExport,
  getJobGraph,
  listGraphSnapshots,
  searchGraphNodes,
} from '../features/graphs/api.ts'

const originalFetch = globalThis.fetch

afterEach(() => {
  globalThis.fetch = originalFetch
})

type CapturedRequest = {
  url: string
  init: RequestInit | undefined
}

function successResponse(data: unknown = {}): Response {
  return new Response(JSON.stringify({
    success: true,
    data,
    error: null,
    meta: {
      request_id: 'req_additional_feature_apis',
      timestamp: '2026-08-31T00:00:00Z',
    },
  }), { headers: { 'Content-Type': 'application/json' } })
}

function captureRequests(
  responseData: unknown = {},
): CapturedRequest[] {
  const requests: CapturedRequest[] = []
  globalThis.fetch = (async (input, init) => {
    requests.push({ url: String(input), init })
    if (init?.method === 'DELETE') return new Response(null, { status: 204 })
    return successResponse(responseData)
  }) as typeof fetch
  return requests
}

describe('evaluation API request contract', () => {
  it('builds encoded paths and applies stable pagination defaults', () => {
    assert.equal(buildRunPath('run / 1'), '/evaluation/runs/run%20%2F%201')
    assert.equal(
      buildRunFailuresPath('run / 1'),
      '/evaluation/runs/run%20%2F%201/failures?page=1&page_size=20',
    )
    assert.equal(
      buildRunFailuresPath('run / 1', { page: 3, pageSize: 50 }),
      '/evaluation/runs/run%20%2F%201/failures?page=3&page_size=50',
    )
  })

  it('sends dataset filters, optional run fields and lookup signals', async () => {
    const requests = captureRequests({ task_id: 'run_001', status: 'pending' })
    const controller = new AbortController()

    await listEvaluationDatasets()
    await listEvaluationDatasets({
      page: 2,
      pageSize: 10,
      datasetType: 'matching',
      signal: controller.signal,
    })
    const accepted = await createEvaluationRun({
      datasetId: 'dataset_001',
      evaluationType: 'matching',
      modelVersion: 'v2',
      thresholds: { ndcg: 0.8 },
      notes: '发布门禁',
    }, controller.signal)
    await createEvaluationRun({
      datasetId: 'dataset_002',
      evaluationType: 'evolution',
      modelVersion: 'v3',
    })
    await getEvaluationRun('run / 1', controller.signal)
    await listEvaluationFailures('run / 1')
    await listEvaluationFailures('run / 1', {
      page: 4,
      pageSize: 5,
      signal: controller.signal,
    })

    assert.deepEqual(accepted, { runId: 'run_001', status: 'pending' })
    assert.equal(
      requests[1]?.url,
      '/api/v1/evaluation/datasets?page=2&page_size=10&dataset_type=matching',
    )
    assert.deepEqual(JSON.parse(String(requests[2]?.init?.body)), {
      dataset_id: 'dataset_001',
      evaluation_type: 'matching',
      model_version: 'v2',
      thresholds: { ndcg: 0.8 },
      notes: '发布门禁',
    })
    assert.deepEqual(JSON.parse(String(requests[3]?.init?.body)), {
      dataset_id: 'dataset_002',
      evaluation_type: 'evolution',
      model_version: 'v3',
    })
    assert.equal(requests[4]?.url, '/api/v1/evaluation/runs/run%20%2F%201')
    assert.equal(
      requests[6]?.url,
      '/api/v1/evaluation/runs/run%20%2F%201/failures?page=4&page_size=5',
    )
  })

  it('polls only active evaluation states', () => {
    assert.equal(isEvaluationRunActive('pending'), true)
    assert.equal(isEvaluationRunActive('running'), true)
    assert.equal(isEvaluationRunActive('succeeded'), false)
    assert.equal(isEvaluationRunActive('failed'), false)
  })
})

describe('graph API request contract', () => {
  it('wires graph reads, snapshot lifecycle and both export signatures', async () => {
    const requests = captureRequests()
    const controller = new AbortController()

    await getJobGraph('job / 1', controller.signal)
    await getFieldGraph('data science', controller.signal)
    await createGraphSnapshot({
      rebuild: false,
      label: '发布前快照',
    }, controller.signal)
    await listGraphSnapshots({}, controller.signal)
    await getGraphSnapshot('snapshot / 1', controller.signal)
    await deleteGraphSnapshot('snapshot / 1', controller.signal)
    await getGraphFreshness({}, controller.signal)
    await searchGraphNodes({}, controller.signal)
    await getGraphNodeNeighbors('skill / 1', {}, controller.signal)
    await getGraphFacets({}, controller.signal)
    await getGraphSkillHub('skill / 1', {}, controller.signal)
    await getGraphSnapshotExport('snapshot / 1', controller.signal)
    await getGraphSnapshotExport(
      'snapshot / 1',
      { include: ['source_url'], part: 'nodes', limit: 25 },
      controller.signal,
    )

    assert.equal(requests.length, 13)
    assert.equal(requests[2]?.init?.method, 'POST')
    assert.equal(requests[5]?.init?.method, 'DELETE')
    assert.equal(requests[11]?.init?.signal, controller.signal)
    assert.equal(requests[12]?.init?.signal, controller.signal)
    assert.match(requests[12]?.url ?? '', /include=source_url/)
  })
})
