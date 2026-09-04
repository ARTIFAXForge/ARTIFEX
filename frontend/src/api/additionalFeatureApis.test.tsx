import assert from 'node:assert/strict'
import { afterEach, describe, it } from 'vitest'

import {
  buildRunFailuresPath,
  buildRunPath,
  buildAcceptanceRunPath,
  buildAcceptanceRunsPath,
  createAcceptanceRun,
  createEvaluationRun,
  getAcceptanceCapabilities,
  getAcceptanceRun,
  getEvaluationRun,
  isAcceptanceRunActive,
  isEvaluationRunActive,
  listAcceptanceRuns,
  listEvaluationDatasets,
  listEvaluationFailures,
} from '../features/evaluation/api.ts'
import {
  analyzeEmergingRoles,
  buildCandidatePath,
  buildCandidatesPath,
  editEmergingRoleCandidate,
  getEmergingRoleCandidate,
  listEmergingRoleCandidates,
} from '../features/emerging-jobs/api.ts'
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

describe('evaluation acceptance API request contract', () => {
  it('builds encoded run paths with pagination and phase filters', () => {
    assert.equal(
      buildAcceptanceRunPath('run / 1'),
      '/evaluation/acceptance/runs/run%20%2F%201',
    )
    assert.equal(
      buildAcceptanceRunsPath(),
      '/evaluation/acceptance/runs?page=1&page_size=20',
    )
    assert.equal(
      buildAcceptanceRunsPath({ page: 2, pageSize: 5, phase: 'matching' }),
      '/evaluation/acceptance/runs?page=2&page_size=5&phase=matching',
    )
  })

  it('sends only the chosen sample and model and forwards signals', async () => {
    const requests = captureRequests({ run_id: 'eval_acc_1', status: 'pending' })
    const controller = new AbortController()

    await getAcceptanceCapabilities(controller.signal)
    const created = await createAcceptanceRun({
      phase: 'jd',
      sampleLimit: 10,
      model: 'kimi/kimi-k3',
    }, controller.signal)
    await createAcceptanceRun({ phase: 'matching', sampleLimit: null, model: null })
    await listAcceptanceRuns({
      page: 3,
      pageSize: 10,
      phase: 'jd',
      signal: controller.signal,
    })
    await getAcceptanceRun('run / 1', controller.signal)

    assert.equal(created.run_id, 'eval_acc_1')
    assert.equal(requests[0]?.url, '/api/v1/evaluation/acceptance/capabilities')
    assert.equal(requests[0]?.init?.signal, controller.signal)
    assert.equal(requests[1]?.init?.method, 'POST')
    assert.deepEqual(JSON.parse(String(requests[1]?.init?.body)), {
      phase: 'jd',
      sample_limit: 10,
      model: 'kimi/kimi-k3',
    })
    // 全量 + 场景默认模型：两个字段都不发，由后端按场景默认处理并记录 effective_model。
    assert.deepEqual(JSON.parse(String(requests[2]?.init?.body)), { phase: 'matching' })
    assert.equal(
      requests[3]?.url,
      '/api/v1/evaluation/acceptance/runs?page=3&page_size=10&phase=jd',
    )
    assert.equal(requests[4]?.url, '/api/v1/evaluation/acceptance/runs/run%20%2F%201')
    assert.equal(requests[4]?.init?.signal, controller.signal)
  })

  it('polls queued and running acceptance runs only', () => {
    assert.equal(isAcceptanceRunActive('pending'), true)
    assert.equal(isAcceptanceRunActive('running'), true)
    assert.equal(isAcceptanceRunActive('succeeded'), false)
    assert.equal(isAcceptanceRunActive('failed'), false)
  })
})

describe('emerging-role API request contract', () => {
  it('builds candidate paths with encoding and pagination', () => {
    assert.equal(
      buildCandidatesPath(),
      '/emerging-jobs/candidates?page=1&page_size=20',
    )
    assert.equal(
      buildCandidatesPath({ page: 4, pageSize: 8 }),
      '/emerging-jobs/candidates?page=4&page_size=8',
    )
    assert.equal(
      buildCandidatePath('candidate / 1'),
      '/emerging-jobs/candidates/candidate%20%2F%201',
    )
  })

  it('omits absent optional fields and forwards present review fields', async () => {
    const requests = captureRequests()
    const controller = new AbortController()

    await analyzeEmergingRoles()
    await analyzeEmergingRoles({ noveltyThreshold: 0.72, minClusterMembers: 5 }, controller.signal)
    await listEmergingRoleCandidates()
    await listEmergingRoleCandidates({ page: 2, pageSize: 6, signal: controller.signal })
    await getEmergingRoleCandidate('candidate / 1', controller.signal)
    await editEmergingRoleCandidate('candidate_1', {}, controller.signal)
    await editEmergingRoleCandidate('candidate_1', {
      name: 'AI 安全工程师',
      summary: '新兴岗位摘要',
      status: 'approved',
    })

    assert.deepEqual(JSON.parse(String(requests[0]?.init?.body)), {})
    assert.deepEqual(JSON.parse(String(requests[1]?.init?.body)), {
      novelty_threshold: 0.72,
      min_cluster_members: 5,
    })
    assert.equal(
      requests[3]?.url,
      '/api/v1/emerging-jobs/candidates?page=2&page_size=6',
    )
    assert.deepEqual(JSON.parse(String(requests[5]?.init?.body)), {})
    assert.deepEqual(JSON.parse(String(requests[6]?.init?.body)), {
      name: 'AI 安全工程师',
      summary: '新兴岗位摘要',
      status: 'approved',
    })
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
