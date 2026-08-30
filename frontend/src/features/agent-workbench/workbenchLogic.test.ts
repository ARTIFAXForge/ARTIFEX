import assert from 'node:assert/strict'
import { describe, it } from 'node:test'

import type {
  AgentSessionSummary,
  AgentTimelineEvent,
} from '../agent/types.ts'
import {
  countCompletedPhases,
  deriveAgentPhaseRows,
  deriveAgentToolCalls,
  describeSessionMeta,
  formatElapsed,
  formatToolDuration,
  getAgentPhaseLabel,
  getAgentSessionTitle,
  getAgentTaskDotKind,
  getAgentToolCallStatusLabel,
  getAgentToolLabel,
  groupAgentSessions,
  isTerminalRunStatus,
} from './workbenchLogic.ts'

function event(
  overrides: Partial<AgentTimelineEvent> & Pick<AgentTimelineEvent, 'event_type'>,
): AgentTimelineEvent {
  return {
    event_id: `evt_${overrides.sequence ?? 1}`,
    run_id: 'agent_run_001',
    sequence: 1,
    stream_sequence: 1,
    payload: {},
    occurred_at: '2026-08-13T08:00:00.000Z',
    ...overrides,
  }
}

function session(
  overrides: Partial<AgentSessionSummary> = {},
): AgentSessionSummary {
  return {
    session_id: 'agsess_1',
    workspace_id: 'ws_default',
    created_by_actor_id: 'user_001',
    title: '发现新兴岗位',
    run_count: 1,
    active_run_count: 0,
    latest_run: null,
    created_at: '2026-08-13T08:00:00.000Z',
    updated_at: '2026-08-13T08:00:00.000Z',
    ...overrides,
  }
}

function run(
  overrides: Partial<NonNullable<AgentSessionSummary['latest_run']>> = {},
): NonNullable<AgentSessionSummary['latest_run']> {
  return {
    run_id: 'agent_run_001',
    session_id: 'agsess_1',
    workflow_name: 'job_research',
    workflow_version: '1',
    purpose: '发现新兴岗位',
    status: 'running',
    last_event_sequence: 3,
    budget_usage: {
      turns: 1,
      llm_requests: 1,
      input_tokens: 10,
      output_tokens: 5,
      tool_calls: 2,
    },
    terminal_reason: null,
    error_code: null,
    started_at: '2026-08-13T08:00:00.000Z',
    finished_at: null,
    created_at: '2026-08-13T08:00:00.000Z',
    updated_at: '2026-08-13T08:00:00.000Z',
    ...overrides,
  }
}

describe('tool call derivation', () => {
  it('pairs a call with its result and measures the gap between them', () => {
    const calls = deriveAgentToolCalls([
      event({
        event_type: 'run.tool_called',
        sequence: 1,
        occurred_at: '2026-08-13T08:00:00.000Z',
        payload: {
          call_id: 'call_1',
          tool_name: 'jobs.search',
          tool_version: '1',
          status: 'started',
          risk_level: 1,
          input_digest: 'a'.repeat(64),
        },
      }),
      event({
        event_type: 'run.tool_result',
        sequence: 2,
        occurred_at: '2026-08-13T08:00:01.800Z',
        payload: {
          call_id: 'call_1',
          tool_name: 'jobs.search',
          status: 'succeeded',
          result_keys: ['items', 'total'],
          output_digest: 'b'.repeat(64),
        },
      }),
    ])

    assert.equal(calls.length, 1)
    assert.equal(calls[0].callId, 'call_1')
    assert.equal(calls[0].status, 'succeeded')
    assert.equal(calls[0].durationMs, 1800)
    assert.equal(formatToolDuration(calls[0].durationMs), '1.8s')
    assert.deepEqual(calls[0].resultKeys, ['items', 'total'])
    assert.equal(calls[0].riskLevel, 1)
  })

  it('keeps a call open when its result has not arrived', () => {
    const calls = deriveAgentToolCalls([
      event({
        event_type: 'run.tool_called',
        payload: { call_id: 'call_1', tool_name: 'web.search' },
      }),
    ])

    assert.equal(calls.length, 1)
    assert.equal(calls[0].status, null)
    assert.equal(calls[0].durationMs, null)
    assert.equal(calls[0].finishedAt, null)
    assert.equal(getAgentToolCallStatusLabel(calls[0].status), '执行中')
  })

  it('renders a result whose call event was never received', () => {
    // Happens when the page joins mid-run and backfills from a later cursor.
    const calls = deriveAgentToolCalls([
      event({
        event_type: 'run.tool_result',
        payload: {
          call_id: 'call_9',
          tool_name: 'matching.create_match',
          status: 'waiting_human',
          approval_required: true,
          action_id: 'agact_1',
        },
      }),
    ])

    assert.equal(calls.length, 1)
    assert.equal(calls[0].status, 'waiting_human')
    assert.equal(calls[0].approvalRequired, true)
    assert.equal(calls[0].actionId, 'agact_1')
    // No start event means no trustworthy duration.
    assert.equal(calls[0].durationMs, null)
  })

  it('preserves call order and ignores unrelated events', () => {
    const calls = deriveAgentToolCalls([
      event({
        event_type: 'run.tool_called',
        sequence: 1,
        payload: { call_id: 'call_a', tool_name: 'jobs.search' },
      }),
      event({ event_type: 'run.progress', sequence: 2, payload: {} }),
      event({
        event_type: 'run.tool_called',
        sequence: 3,
        payload: { call_id: 'call_b', tool_name: 'skills.search' },
      }),
    ])

    assert.deepEqual(
      calls.map((call) => call.callId),
      ['call_a', 'call_b'],
    )
  })

  it('drops tool events with no call id rather than inventing one', () => {
    const calls = deriveAgentToolCalls([
      event({ event_type: 'run.tool_called', payload: { tool_name: 'x.y' } }),
    ])

    assert.deepEqual(calls, [])
  })

  it('labels registered tools in Chinese and falls back to the wire name', () => {
    assert.equal(getAgentToolLabel('matching.create_match'), '人岗匹配分析')
    assert.equal(getAgentToolLabel('future.tool'), 'future.tool')
  })
})

describe('execution phases', () => {
  it('marks reached phases done and the newest phase current', () => {
    const rows = deriveAgentPhaseRows(
      [
        event({
          event_type: 'run.progress',
          sequence: 1,
          payload: { phase: 'planning', summary: '正在分析你的请求' },
        }),
        event({
          event_type: 'run.progress',
          sequence: 2,
          payload: { phase: 'tool', summary: '正在检索岗位' },
        }),
      ],
      'running',
    )

    assert.deepEqual(
      rows.map((row) => row.state),
      ['done', 'current', 'pending', 'pending'],
    )
    assert.equal(rows[1].summary, '正在检索岗位')
    assert.equal(rows[1].label, '调用工具取证')
    assert.equal(countCompletedPhases(rows), 1)
  })

  it('marks every phase done once the run reaches a success terminal', () => {
    const rows = deriveAgentPhaseRows(
      [
        event({
          event_type: 'run.progress',
          payload: { phase: 'finalizing', summary: '整理结论' },
        }),
      ],
      'completed',
    )

    assert.deepEqual(
      rows.map((row) => row.state),
      ['done', 'done', 'done', 'done'],
    )
  })

  it('marks the reached phase failed when the run failed', () => {
    const rows = deriveAgentPhaseRows(
      [
        event({
          event_type: 'run.progress',
          sequence: 1,
          payload: { phase: 'planning' },
        }),
        event({
          event_type: 'run.progress',
          sequence: 2,
          payload: { phase: 'tool' },
        }),
      ],
      'failed',
    )

    assert.equal(rows[0].state, 'done')
    assert.equal(rows[1].state, 'failed')
    assert.equal(rows[2].state, 'pending')
  })

  it('shows every phase pending before the first progress event', () => {
    const rows = deriveAgentPhaseRows([], 'queued')

    assert.deepEqual(
      rows.map((row) => row.state),
      ['pending', 'pending', 'pending', 'pending'],
    )
    assert.equal(countCompletedPhases(rows), 0)
  })

  it('labels the error phase without inventing a fifth step', () => {
    assert.equal(getAgentPhaseLabel('error'), '执行失败')
    assert.equal(getAgentPhaseLabel('unknown_phase'), 'unknown_phase')
    assert.equal(deriveAgentPhaseRows([], null).length, 4)
  })
})

describe('task track grouping', () => {
  const now = new Date('2026-08-13T20:00:00.000Z')

  it('puts live sessions first regardless of their day', () => {
    const groups = groupAgentSessions(
      [
        session({
          session_id: 'old_active',
          active_run_count: 1,
          updated_at: '2026-08-01T08:00:00.000Z',
        }),
        session({
          session_id: 'today_done',
          updated_at: now.toISOString(),
        }),
      ],
      now,
    )

    assert.deepEqual(
      groups.map((group) => group.id),
      ['active', 'today'],
    )
    assert.equal(groups[0].label, '运行中 · 1')
    assert.equal(groups[0].sessions[0].session_id, 'old_active')
  })

  it('splits finished sessions across today, yesterday and earlier', () => {
    const groups = groupAgentSessions(
      [
        session({ session_id: 'a', updated_at: now.toISOString() }),
        session({
          session_id: 'b',
          updated_at: new Date(now.getTime() - 86_400_000).toISOString(),
        }),
        session({
          session_id: 'c',
          updated_at: new Date(now.getTime() - 5 * 86_400_000).toISOString(),
        }),
      ],
      now,
    )

    assert.deepEqual(
      groups.map((group) => group.id),
      ['today', 'yesterday', 'earlier'],
    )
  })

  it('drops empty groups so no header renders without rows', () => {
    assert.deepEqual(groupAgentSessions([], now), [])
  })

  it('buckets an unparseable timestamp instead of dropping the session', () => {
    const groups = groupAgentSessions(
      [session({ session_id: 'weird', updated_at: 'not-a-date' })],
      now,
    )

    assert.deepEqual(
      groups.map((group) => group.id),
      ['earlier'],
    )
  })
})

describe('task rows', () => {
  it('falls back from title to purpose to a placeholder', () => {
    assert.equal(getAgentSessionTitle(session({ title: '  标题  ' })), '标题')
    assert.equal(
      getAgentSessionTitle(
        session({ title: null, latest_run: run({ purpose: '比对能力项' }) }),
      ),
      '比对能力项',
    )
    assert.equal(
      getAgentSessionTitle(session({ title: null, latest_run: null })),
      '未命名任务',
    )
  })

  it('shows elapsed time and tool count while a run is live', () => {
    const now = new Date('2026-08-13T08:02:14.000Z')
    const meta = describeSessionMeta(
      session({
        active_run_count: 1,
        latest_run: run({ started_at: '2026-08-13T08:00:00.000Z' }),
      }),
      now,
    )

    assert.equal(meta, '工具 2 · 02:14')
  })

  it('shows the end time once a run is terminal', () => {
    const meta = describeSessionMeta(
      session({
        latest_run: run({
          status: 'completed',
          finished_at: '2026-08-13T08:06:41.000Z',
        }),
      }),
      new Date('2026-08-13T09:00:00.000Z'),
    )

    assert.match(meta, /^完成 · /)
  })

  it('describes a session that has never run', () => {
    assert.equal(describeSessionMeta(session({ latest_run: null })), '尚无运行')
  })

  it('maps run status to a status dot', () => {
    assert.equal(getAgentTaskDotKind('running'), 'running')
    assert.equal(getAgentTaskDotKind('queued'), 'running')
    assert.equal(getAgentTaskDotKind('waiting_decision'), 'waiting')
    assert.equal(getAgentTaskDotKind('waiting_input'), 'waiting')
    assert.equal(getAgentTaskDotKind('completed'), 'done')
    assert.equal(getAgentTaskDotKind('cancelled'), 'done')
    assert.equal(getAgentTaskDotKind('failed'), 'failed')
    assert.equal(getAgentTaskDotKind('manual_repair'), 'failed')
    assert.equal(getAgentTaskDotKind(null), 'done')
  })

  it('treats only the four documented terminal statuses as terminal', () => {
    assert.equal(isTerminalRunStatus('completed'), true)
    assert.equal(isTerminalRunStatus('cancelling'), false)
    assert.equal(isTerminalRunStatus(null), false)
  })
})

describe('elapsed formatting', () => {
  it('pads minutes and seconds and grows to hours', () => {
    assert.equal(formatElapsed(134_000), '02:14')
    assert.equal(formatElapsed(0), '00:00')
    assert.equal(formatElapsed(3_723_000), '1:02:03')
  })

  it('never renders a negative clock', () => {
    assert.equal(formatElapsed(-5000), '00:00')
  })

  it('formats sub-second tool durations in milliseconds', () => {
    assert.equal(formatToolDuration(420), '420ms')
    assert.equal(formatToolDuration(null), null)
  })
})
