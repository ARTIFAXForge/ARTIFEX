import assert from 'node:assert/strict'
import { describe, it } from 'node:test'

import { buildRunControlPath, buildRunEventsPath } from './api.ts'
import {
  canCancelAgentRun,
  canContinueAgentPolling,
  canPauseAgentRun,
  canResumeAgentRun,
  createIdempotencyKey,
  formatBudgetUsage,
  getAgentEventLabel,
  getAgentEventReason,
  getAgentPollDelayMs,
  getAgentRunStatusClassName,
  getAgentRunStatusLabel,
  getNextEventCursor,
  isAgentRunTerminal,
  mergeAgentRunEvents,
  shouldPollAgentRun,
  validateAgentSubmission,
} from './agentLogic.ts'
import type { AgentRun, AgentRunEvent, AgentRunStatus } from './types.ts'

function makeRun(overrides: Partial<AgentRun> = {}): AgentRun {
  return {
    run_id: 'run_1',
    session_id: 'sess_1',
    supervision_session_id: 'sup_1',
    workspace_id: 'ws_1',
    created_by_actor_id: 'usr_1',
    workflow_name: 'job_research',
    workflow_version: '1.0.0',
    purpose: '梳理岗位要求',
    requested_mode: 'ask_me',
    effective_mode: 'ask_me',
    status: 'running',
    revision: 1,
    command_sequence: 0,
    last_event_sequence: 1,
    budget_limits: {
      max_turns: 8,
      max_llm_requests: 12,
      max_tool_calls: 16,
      max_repeated_action: 2,
    },
    budget_usage: {
      turns: 2,
      llm_requests: 3,
      input_tokens: 100,
      output_tokens: 50,
      tool_calls: 1,
    },
    terminal_reason: null,
    error_code: null,
    created_at: '2026-08-14T00:00:00Z',
    updated_at: '2026-08-14T00:01:00Z',
    ...overrides,
  }
}

function makeEvent(sequence: number, overrides: Partial<AgentRunEvent> = {}): AgentRunEvent {
  return {
    event_id: `evt_${sequence}`,
    run_id: 'run_1',
    sequence,
    event_type: 'run.created',
    payload: {},
    created_at: '2026-08-14T00:00:00Z',
    ...overrides,
  }
}

describe('agent request paths', () => {
  it('builds the event cursor path with stable defaults', () => {
    assert.equal(
      buildRunEventsPath('run_1'),
      '/agent/runs/run_1/events?after_sequence=0&limit=100',
    )
  })

  it('encodes the run id and carries the cursor', () => {
    assert.equal(
      buildRunEventsPath('run/2', { afterSequence: 12, limit: 50 }),
      '/agent/runs/run%2F2/events?after_sequence=12&limit=50',
    )
  })

  it('builds each control path', () => {
    assert.equal(buildRunControlPath('run_1', 'pause'), '/agent/runs/run_1/pause')
    assert.equal(buildRunControlPath('run_1', 'resume'), '/agent/runs/run_1/resume')
    assert.equal(buildRunControlPath('run 1', 'cancel'), '/agent/runs/run%201/cancel')
  })
})

describe('agent run status presentation', () => {
  it('labels every server status', () => {
    const statuses: AgentRunStatus[] = [
      'queued', 'running', 'waiting_input', 'waiting_decision', 'paused',
      'completed', 'failed', 'manual_repair', 'cancelling', 'cancelled',
    ]
    for (const status of statuses) {
      const label = getAgentRunStatusLabel(status)
      assert.ok(!label.startsWith('未知状态'), status)
    }
  })

  it('reports an unrecognised status honestly', () => {
    assert.equal(getAgentRunStatusLabel('exploded'), '未知状态（exploded）')
    assert.equal(getAgentRunStatusClassName('exploded'), 'unknown')
  })

  it('separates finished, active and waiting runs visually', () => {
    assert.equal(getAgentRunStatusClassName('completed'), 'done')
    assert.equal(getAgentRunStatusClassName('failed'), 'stopped')
    assert.equal(getAgentRunStatusClassName('cancelled'), 'stopped')
    assert.equal(getAgentRunStatusClassName('running'), 'active')
    assert.equal(getAgentRunStatusClassName('paused'), 'waiting')
  })

  it('treats manual_repair as terminal because the server stops advancing it', () => {
    assert.equal(isAgentRunTerminal('manual_repair'), true)
    assert.equal(isAgentRunTerminal('paused'), false)
    assert.equal(isAgentRunTerminal('cancelling'), false)
  })
})

describe('agent run controls', () => {
  it('offers pause only while the server is advancing the run', () => {
    assert.equal(canPauseAgentRun(makeRun({ status: 'running' })), true)
    assert.equal(canPauseAgentRun(makeRun({ status: 'queued' })), true)
    assert.equal(canPauseAgentRun(makeRun({ status: 'paused' })), false)
    assert.equal(canPauseAgentRun(makeRun({ status: 'completed' })), false)
    assert.equal(canPauseAgentRun(null), false)
  })

  it('offers resume only for a paused run', () => {
    assert.equal(canResumeAgentRun(makeRun({ status: 'paused' })), true)
    assert.equal(canResumeAgentRun(makeRun({ status: 'running' })), false)
    assert.equal(canResumeAgentRun(null), false)
  })

  it('offers cancel until the run settles or is already cancelling', () => {
    assert.equal(canCancelAgentRun(makeRun({ status: 'running' })), true)
    assert.equal(canCancelAgentRun(makeRun({ status: 'waiting_decision' })), true)
    assert.equal(canCancelAgentRun(makeRun({ status: 'cancelling' })), false)
    assert.equal(canCancelAgentRun(makeRun({ status: 'cancelled' })), false)
    assert.equal(canCancelAgentRun(null), false)
  })
})

describe('agent polling', () => {
  it('polls only while the server can advance the run on its own', () => {
    assert.equal(shouldPollAgentRun(makeRun({ status: 'running' })), true)
    assert.equal(shouldPollAgentRun(makeRun({ status: 'queued' })), true)
    assert.equal(shouldPollAgentRun(makeRun({ status: 'cancelling' })), true)
    assert.equal(shouldPollAgentRun(makeRun({ status: 'paused' })), false)
    assert.equal(shouldPollAgentRun(makeRun({ status: 'waiting_decision' })), false)
    assert.equal(shouldPollAgentRun(makeRun({ status: 'completed' })), false)
    assert.equal(shouldPollAgentRun(null), false)
  })

  it('backs off after failures and caps the delay', () => {
    assert.equal(getAgentPollDelayMs(0), 2_000)
    assert.equal(getAgentPollDelayMs(1), 4_000)
    assert.equal(getAgentPollDelayMs(3), 16_000)
    assert.equal(getAgentPollDelayMs(10), 30_000)
  })

  it('stops polling after five consecutive failures', () => {
    assert.equal(canContinueAgentPolling(4), true)
    assert.equal(canContinueAgentPolling(5), false)
  })
})

describe('agent event stream', () => {
  it('merges cursor pages without duplicating a replayed event', () => {
    const merged = mergeAgentRunEvents(
      [makeEvent(1), makeEvent(2)],
      [makeEvent(2), makeEvent(3)],
    )
    assert.deepEqual(merged.map((event) => event.sequence), [1, 2, 3])
  })

  it('keeps the timeline ordered when a page arrives out of order', () => {
    const merged = mergeAgentRunEvents([], [makeEvent(3), makeEvent(1), makeEvent(2)])
    assert.deepEqual(merged.map((event) => event.sequence), [1, 2, 3])
  })

  it('returns the current list untouched for an empty page', () => {
    const current = [makeEvent(1)]
    assert.equal(mergeAgentRunEvents(current, []), current)
  })

  it('derives the next cursor from the highest sequence seen', () => {
    assert.equal(getNextEventCursor([]), 0)
    assert.equal(getNextEventCursor([makeEvent(1), makeEvent(7), makeEvent(4)]), 7)
  })

  it('labels the lifecycle events the server actually emits', () => {
    assert.equal(getAgentEventLabel('run.created'), '运行已创建')
    assert.equal(getAgentEventLabel('run.paused'), '运行已暂停')
    assert.equal(getAgentEventLabel('run.cancelled'), '运行已取消')
  })

  it('shows an unknown event type rather than dropping it', () => {
    assert.equal(getAgentEventLabel('run.tool_called'), 'run.tool_called')
  })

  it('surfaces a reason from the event payload when present', () => {
    assert.equal(
      getAgentEventReason(makeEvent(1, { payload: { reason: '  预算超限  ' } })),
      '预算超限',
    )
    assert.equal(getAgentEventReason(makeEvent(1, { payload: { reason: '  ' } })), null)
    assert.equal(getAgentEventReason(makeEvent(1, { payload: {} })), null)
    assert.equal(getAgentEventReason(makeEvent(1, { payload: { reason: 7 } })), null)
  })
})

describe('agent submission validation', () => {
  it('requires a task description', () => {
    const result = validateAgentSubmission('   ')
    assert.equal(result.ok, false)
    if (result.ok) return
    assert.equal(result.errors.userMessage, '请先描述你要交给 Agent 的任务')
  })

  it('reuses the message as the purpose when none is given', () => {
    const result = validateAgentSubmission('  梳理岗位要求  ')
    assert.equal(result.ok, true)
    if (!result.ok) return
    assert.deepEqual(result.value, {
      purpose: '梳理岗位要求',
      userMessage: '梳理岗位要求',
    })
  })

  it('keeps a separate purpose when supplied', () => {
    const result = validateAgentSubmission('详细任务内容', '岗位研究')
    assert.equal(result.ok, true)
    if (!result.ok) return
    assert.equal(result.value.purpose, '岗位研究')
    assert.equal(result.value.userMessage, '详细任务内容')
  })

  it('rejects a message beyond the server limit', () => {
    const result = validateAgentSubmission('x'.repeat(20_001))
    assert.equal(result.ok, false)
    if (result.ok) return
    assert.equal(result.errors.userMessage, '任务描述不能超过 20000 个字符')
  })
})

describe('idempotency keys', () => {
  it('produces a distinct key per submission', () => {
    const keys = new Set(Array.from({ length: 20 }, () => createIdempotencyKey()))
    assert.equal(keys.size, 20)
  })

  it('stays inside the server length limit', () => {
    const key = createIdempotencyKey()
    assert.ok(key.length >= 1 && key.length <= 200)
  })
})

describe('budget presentation', () => {
  it('shows usage against every limit the server enforces', () => {
    assert.equal(
      formatBudgetUsage(makeRun()),
      '轮次 2/8 · 模型调用 3/12 · 工具调用 1/16',
    )
  })
})
