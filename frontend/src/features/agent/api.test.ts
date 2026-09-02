import assert from 'node:assert/strict'
import { afterEach, describe, it } from 'node:test'

import {
  archiveAgentSession,
  buildRunArtifactsPath,
  buildSessionLifecyclePath,
  buildSessionRunsPath,
  buildSessionsPath,
  getAgentObservationSummary,
  getAgentRolloutState,
  listAgentRunArtifacts,
  listAgentSessionRuns,
  pinAgentSession,
} from './api.ts'

const originalFetch = globalThis.fetch

afterEach(() => {
  globalThis.fetch = originalFetch
})

function responseEnvelope(data: unknown): Response {
  return new Response(JSON.stringify({
    success: true,
    data,
    error: null,
    meta: {
      request_id: 'req_agent_api_test',
      timestamp: '2026-08-31T00:00:00Z',
    },
  }), {
    status: 200,
    headers: { 'Content-Type': 'application/json' },
  })
}

describe('complete Agent API surface', () => {
  it('builds encoded session Run and artifact paths with contract defaults', () => {
    assert.equal(
      buildSessionRunsPath('sess/1'),
      '/agent/sessions/sess%2F1/runs?after_sequence=0&limit=100',
    )
    assert.equal(
      buildSessionRunsPath('sess 2', { afterSequence: 20, limit: 10 }),
      '/agent/sessions/sess%202/runs?after_sequence=20&limit=10',
    )
    assert.equal(
      buildRunArtifactsPath('run/1'),
      '/agent/runs/run%2F1/artifacts?limit=50',
    )
    assert.equal(
      buildRunArtifactsPath('run 2', { limit: 200 }),
      '/agent/runs/run%202/artifacts?limit=200',
    )
    assert.equal(buildSessionsPath(), '/agent/sessions?limit=30')
    assert.equal(
      buildSessionsPath({ archived: true, limit: 20 }),
      '/agent/sessions?limit=20&archived=true',
    )
    assert.equal(
      buildSessionLifecyclePath('sess/1', 'archive'),
      '/agent/sessions/sess%2F1/archive',
    )
  })

  it('sends Session pin and archive transitions as bodyless POST requests', async () => {
    const requests: Array<{ url: string; method: string | undefined }> = []
    globalThis.fetch = (async (input, init) => {
      requests.push({ url: String(input), method: init?.method })
      return responseEnvelope({
        session_id: 'sess_1',
        workspace_id: 'ws_1',
        created_by_actor_id: 'usr_1',
        title: '对话',
        created_at: '2026-09-02T00:00:00Z',
        updated_at: '2026-09-02T00:00:00Z',
        pinned_at: null,
        archived_at: null,
      })
    }) as typeof fetch

    await pinAgentSession('sess_1')
    await archiveAgentSession('sess_1')

    assert.deepEqual(requests, [
      { url: '/api/v1/agent/sessions/sess_1/pin', method: 'POST' },
      { url: '/api/v1/agent/sessions/sess_1/archive', method: 'POST' },
    ])
  })

  it('wraps the Session Run history and forwards its AbortSignal', async () => {
    let requestedUrl = ''
    let requestedSignal: AbortSignal | null | undefined
    const controller = new AbortController()
    globalThis.fetch = (async (input, init) => {
      requestedUrl = String(input)
      requestedSignal = init?.signal
      return responseEnvelope({
        items: [],
        after_sequence: 5,
        next_after_sequence: 5,
        has_more: false,
      })
    }) as typeof fetch

    const result = await listAgentSessionRuns('sess_1', {
      afterSequence: 5,
      limit: 25,
      signal: controller.signal,
    })

    assert.equal(
      requestedUrl,
      '/api/v1/agent/sessions/sess_1/runs?after_sequence=5&limit=25',
    )
    assert.equal(requestedSignal, controller.signal)
    assert.deepEqual(result, {
      items: [],
      after_sequence: 5,
      next_after_sequence: 5,
      has_more: false,
    })
  })

  it('wraps the Run artifact projection and unwraps the response', async () => {
    let requestedUrl = ''
    globalThis.fetch = (async (input) => {
      requestedUrl = String(input)
      return responseEnvelope({ items: [] })
    }) as typeof fetch

    const result = await listAgentRunArtifacts('run_1', { limit: 75 })

    assert.equal(
      requestedUrl,
      '/api/v1/agent/runs/run_1/artifacts?limit=75',
    )
    assert.deepEqual(result, { items: [] })
  })

  it('wraps both operations-plane reads', async () => {
    const requestedUrls: string[] = []
    globalThis.fetch = (async (input) => {
      const url = String(input)
      requestedUrls.push(url)
      if (url.endsWith('/observation')) {
        return responseEnvelope({
          total_records: 0,
          total_requests: 0,
          total_input_tokens: 0,
          total_output_tokens: 0,
          total_cache_read_tokens: 0,
          total_cache_write_tokens: 0,
          latency_ms: { p50: null, p95: null, p99: null },
          cache_hit_rate: null,
          empty_result_rate: null,
          success_rate: null,
          expert_intervention_rate: null,
          accepted_count: 0,
          total_cost_rmb: 0,
          cost_per_accepted_rmb: null,
        })
      }
      return responseEnvelope({
        workspace_id: 'ws_1',
        stage: 'shadow',
        updated_at: '2026-08-31T00:00:00Z',
        updated_by: null,
        reason: null,
      })
    }) as typeof fetch

    const observation = await getAgentObservationSummary()
    const rollout = await getAgentRolloutState()

    assert.deepEqual(requestedUrls, [
      '/api/v1/agent/operations/observation',
      '/api/v1/agent/operations/rollout',
    ])
    assert.equal(observation.total_records, 0)
    assert.equal(rollout.stage, 'shadow')
  })
})
