import assert from 'node:assert/strict'
import { describe, it } from 'node:test'

import {
  buildAgentActionDecisionPath,
  buildAgentActionPath,
  buildRunControlPath,
  buildRunEventsPath,
  buildSessionMessagesPath,
  buildWorkspaceEventsPath,
} from './api.ts'
import {
  canCancelAgentRun,
  canPauseAgentRun,
  canResumeAgentRun,
  createIdempotencyKey,
  derivePendingActionRef,
  derivePendingInput,
  formatBudgetUsage,
  getAgentAnswers,
  getAgentActionStatusLabel,
  getAgentActionSummaryRows,
  getAgentActionToolLabel,
  getAgentEventLabel,
  getAgentEventReason,
  getAgentInputQuestions,
  getAgentMessageText,
  getAgentRunStatusClassName,
  getAgentRunStatusLabel,
  getAgentStreamStatusLabel,
  getNextMessageCursor,
  getNextRunEventCursor,
  getNextStreamCursor,
  isAgentRunTerminal,
  isAgentStreamDegraded,
  mergeAgentMessages,
  mergeAgentTimelineEvents,
  mergeStreamRun,
  mergeWorkspaceEventRun,
  selectRunMessages,
  toTimelineEvent,
  toTimelineEventFromWorkspace,
  validateAgentAnswers,
  validateAgentSubmission,
} from './agentLogic.ts'
import type {
  AgentAction,
  AgentMessage,
  AgentRun,
  AgentRunEvent,
  AgentRunStatus,
  AgentTimelineEvent,
  AgentWorkspaceEvent,
} from './types.ts'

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
    requested_reasoning_effort: null,
    effective_reasoning_effort: null,
    status: 'running',
    revision: 1,
    command_sequence: 0,
    last_event_sequence: 1,
    pending_input_id: null,
    pending_input_version: null,
    pending_action_id: null,
    pending_action_version: null,
    checkpoint_version: null,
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

function makeAction(overrides: Partial<AgentAction> = {}): AgentAction {
  return {
    action_id: 'action_1',
    run_id: 'run_1',
    invocation_id: 'inv_1',
    tool_name: 'matching.create_match',
    tool_version: '1',
    action_version: 2,
    action_digest: 'a'.repeat(64),
    input_digest: 'b'.repeat(64),
    risk_level: 2,
    status: 'waiting_decision',
    summary: { resume_id: 'resume_1', enabled: true },
    current_decision_id: null,
    current_decision_source: null,
    current_decision_outcome: null,
    created_at: '2026-08-14T00:00:00Z',
    updated_at: '2026-08-14T00:00:00Z',
    ...overrides,
  }
}

function makeRunEvent(
  sequence: number,
  overrides: Partial<AgentRunEvent> = {},
): AgentRunEvent {
  return {
    event_id: `evt_${sequence}`,
    run_id: 'run_1',
    sequence,
    stream_sequence: 1_000 + sequence,
    event_type: 'run.created',
    payload: {},
    created_at: '2026-08-14T00:00:00Z',
    ...overrides,
  }
}

function makeTimelineEvent(
  sequence: number,
  overrides: Partial<AgentTimelineEvent> = {},
): AgentTimelineEvent {
  return toTimelineEvent(makeRunEvent(sequence, overrides as Partial<AgentRunEvent>))
}

function makeMessage(
  sequence: number,
  overrides: Partial<AgentMessage> = {},
): AgentMessage {
  return {
    message_id: `agmsg_${sequence}`,
    session_id: 'sess_1',
    run_id: 'run_1',
    sequence,
    role: 'user',
    message_type: 'user_message',
    content_schema_version: 'artifex-agent-message/1.0',
    content: { text: '请分析这位候选人' },
    pending_input_id: null,
    created_at: '2026-08-14T00:00:00Z',
    ...overrides,
  }
}

function makeInputRequest(
  overrides: Partial<AgentMessage> = {},
  content: Record<string, unknown> = {},
): AgentMessage {
  return makeMessage(2, {
    role: 'assistant',
    message_type: 'input_request',
    pending_input_id: 'agin_1',
    content: {
      pending_input_id: 'agin_1',
      pending_input_version: 1,
      checkpoint_version: 4,
      questions: [
        { question_id: 'target_job', prompt: '要匹配哪个岗位？', options: [] },
      ],
      ...content,
    },
    ...overrides,
  })
}

function makeWorkspaceEvent(
  overrides: Partial<AgentWorkspaceEvent> = {},
): AgentWorkspaceEvent {
  return {
    event_id: 'agevt_1',
    stream_sequence: 1_042,
    session_id: 'sess_1',
    run_id: 'run_1',
    run_sequence: 13,
    event_type: 'run.input_requested',
    run: null,
    message: null,
    payload: {},
    occurred_at: '2026-08-14T10:01:00Z',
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

  it('builds the session message and workspace event paths', () => {
    assert.equal(
      buildSessionMessagesPath('sess/1', { afterSequence: 3 }),
      '/agent/sessions/sess%2F1/messages?after_sequence=3&limit=100',
    )
    assert.equal(
      buildWorkspaceEventsPath({ afterSequence: 1_040, limit: 200 }),
      '/agent/events?after_sequence=1040&limit=200',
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
    assert.equal(getAgentRunStatusLabel('exploded'), '未知状态')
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

describe('agent stream status presentation', () => {
  it('warns only while the page is not live', () => {
    assert.equal(isAgentStreamDegraded('open'), false)
    assert.equal(isAgentStreamDegraded('connecting'), false)
    assert.equal(isAgentStreamDegraded('recovering'), false)
    assert.equal(isAgentStreamDegraded('reconnecting'), true)
    assert.equal(isAgentStreamDegraded('unauthorized'), true)
    assert.equal(isAgentStreamDegraded('forbidden'), true)
    assert.equal(isAgentStreamDegraded('stopped'), true)
  })

  it('labels every stream status', () => {
    assert.equal(getAgentStreamStatusLabel('open'), '实时连接正常')
    assert.equal(getAgentStreamStatusLabel('unauthorized'), '登录状态已失效，请重新登录')
  })
})

describe('agent timeline events', () => {
  it('normalises a run page and a stream frame to the same shape', () => {
    const fromRun = toTimelineEvent(makeRunEvent(13))
    const fromStream = toTimelineEventFromWorkspace(makeWorkspaceEvent({
      event_id: 'evt_13',
      run_sequence: 13,
      stream_sequence: 1_013,
      event_type: 'run.created',
      occurred_at: '2026-08-14T00:00:00Z',
    }))
    assert.deepEqual(fromRun, fromStream)
  })

  it('merges a replayed event by identity rather than duplicating it', () => {
    const merged = mergeAgentTimelineEvents(
      [makeTimelineEvent(1), makeTimelineEvent(2)],
      [makeTimelineEvent(2), makeTimelineEvent(3)],
    )
    assert.deepEqual(merged.map((event) => event.sequence), [1, 2, 3])
  })

  it('keeps the timeline ordered when a page arrives out of order', () => {
    const merged = mergeAgentTimelineEvents(
      [],
      [makeTimelineEvent(3), makeTimelineEvent(1), makeTimelineEvent(2)],
    )
    assert.deepEqual(merged.map((event) => event.sequence), [1, 2, 3])
  })

  it('returns the current list untouched for an empty page', () => {
    const current = [makeTimelineEvent(1)]
    assert.equal(mergeAgentTimelineEvents(current, []), current)
  })

  it('derives the run cursor from the highest run sequence', () => {
    assert.equal(getNextRunEventCursor([]), 0)
    assert.equal(
      getNextRunEventCursor([makeTimelineEvent(1), makeTimelineEvent(7), makeTimelineEvent(4)]),
      7,
    )
  })

  it('derives the workspace cursor from stream_sequence, never the run sequence', () => {
    assert.equal(getNextStreamCursor([makeTimelineEvent(1), makeTimelineEvent(7)]), 1_007)
    assert.equal(getNextStreamCursor([], 1_040), 1_040)
    assert.equal(getNextStreamCursor([makeTimelineEvent(1)], 1_040), 1_040)
  })

  it('labels the lifecycle events the server actually emits', () => {
    assert.equal(getAgentEventLabel('run.created'), '运行已创建')
    assert.equal(getAgentEventLabel('run.input_requested'), '请求补充信息')
    assert.equal(getAgentEventLabel('run.completed'), '运行已完成')
  })

  it('uses the real progress summary instead of a fixed event label', () => {
    assert.equal(
      getAgentEventLabel('run.progress', {
        phase: 'planning',
        summary: '  已找到 1 个匹配的数据源，正在准备岗位描述导入  ',
      }),
      '已找到 1 个匹配的数据源，正在准备岗位描述导入',
    )
    assert.equal(
      getAgentEventLabel('run.tool_called', {
        summary: '正在搜索与「AI Agent」相关的已发布岗位',
      }),
      '正在搜索与「AI Agent」相关的已发布岗位',
    )
    assert.equal(
      getAgentEventLabel('run.tool_result', {
        summary: '已找到 4 个相关的已发布岗位',
      }),
      '已找到 4 个相关的已发布岗位',
    )
  })

  it('preserves lifecycle labels and falls back for missing progress summaries', () => {
    assert.equal(
      getAgentEventLabel('run.completed', { summary: '内部生命周期摘要' }),
      '运行已完成',
    )
    assert.equal(getAgentEventLabel('run.progress', { summary: '  ' }), '运行进度更新')
    assert.equal(getAgentEventLabel('run.tool_called', { summary: 42 }), '开始调用工具')
    assert.equal(getAgentEventLabel('run.tool_result', null), '收到工具结果')
  })

  it('shows an unknown event type rather than dropping it', () => {
    assert.equal(getAgentEventLabel('run.future_event'), 'run.future_event')
  })

  it('surfaces a reason from the event payload when present', () => {
    assert.equal(
      getAgentEventReason(makeTimelineEvent(1, { payload: { reason: '  预算超限  ' } })),
      '预算超限',
    )
    assert.equal(getAgentEventReason(makeTimelineEvent(1, { payload: { reason: '  ' } })), null)
    assert.equal(getAgentEventReason(makeTimelineEvent(1, { payload: {} })), null)
    assert.equal(getAgentEventReason(makeTimelineEvent(1, { payload: { reason: 7 } })), null)
  })
})

describe('agent run projection', () => {
  it('applies a stream projection to the run it belongs to', () => {
    const merged = mergeStreamRun(makeRun(), {
      run_id: 'run_1',
      session_id: 'sess_1',
      status: 'waiting_input',
      revision: 5,
      last_event_sequence: 13,
    })
    assert.equal(merged?.status, 'waiting_input')
    assert.equal(merged?.revision, 5)
    assert.equal(merged?.last_event_sequence, 13)
    assert.equal(merged?.purpose, '梳理岗位要求')
  })

  it('ignores a projection for another run', () => {
    const current = makeRun()
    const merged = mergeStreamRun(current, {
      run_id: 'run_2',
      session_id: 'sess_1',
      status: 'completed',
      revision: 9,
      last_event_sequence: 20,
    })
    assert.equal(merged, current)
  })

  it('does not let a late frame roll the status backwards', () => {
    const current = makeRun({ status: 'completed', revision: 6 })
    const merged = mergeStreamRun(current, {
      run_id: 'run_1',
      session_id: 'sess_1',
      status: 'running',
      revision: 3,
      last_event_sequence: 8,
    })
    assert.equal(merged, current)
  })
})

describe('agent messages', () => {
  it('merges by message id and orders by sequence', () => {
    const merged = mergeAgentMessages(
      [makeMessage(1)],
      [makeMessage(3), makeMessage(1), makeMessage(2)],
    )
    assert.deepEqual(merged.map((message) => message.sequence), [1, 2, 3])
  })

  it('derives the message cursor from the highest sequence', () => {
    assert.equal(getNextMessageCursor([]), 0)
    assert.equal(getNextMessageCursor([makeMessage(1), makeMessage(4)]), 4)
  })

  it('shows only the messages of the run on screen', () => {
    const messages = [makeMessage(1), makeMessage(2, { run_id: 'run_2' })]
    assert.deepEqual(
      selectRunMessages(messages, 'run_1').map((message) => message.sequence),
      [1],
    )
    assert.deepEqual(selectRunMessages(messages, null), [])
  })

  it('reads the text of a user or assistant message', () => {
    assert.equal(getAgentMessageText(makeMessage(1)), '请分析这位候选人')
    assert.equal(getAgentMessageText(makeMessage(1, { content: {} })), null)
  })

  it('reads submitted answers and ignores non-string values', () => {
    const message = makeMessage(3, {
      message_type: 'input_response',
      content: { answers: { target_job: '软件工程师', bad: 7 } },
    })
    assert.deepEqual(getAgentAnswers(message), { target_job: '软件工程师' })
    assert.deepEqual(getAgentAnswers(makeMessage(3)), {})
  })

  it('drops a question that has no id or prompt to render', () => {
    const message = makeInputRequest({}, {
      questions: [
        { question_id: 'target_job', prompt: '要匹配哪个岗位？', options: ['A', 7] },
        { question_id: 'missing_prompt' },
        'not-an-object',
      ],
    })
    assert.deepEqual(getAgentInputQuestions(message), [
      { question_id: 'target_job', prompt: '要匹配哪个岗位？', options: ['A'] },
    ])
  })
})

describe('pending input', () => {
  it('joins the waiting run with the question message it points at', () => {
    const pending = derivePendingInput(
      makeRun({ status: 'waiting_input', pending_input_id: 'agin_1' }),
      [makeMessage(1), makeInputRequest()],
    )
    assert.deepEqual(pending, {
      pending_input_id: 'agin_1',
      pending_input_version: 1,
      checkpoint_version: 4,
      questions: [
        { question_id: 'target_job', prompt: '要匹配哪个岗位？', options: [] },
      ],
    })
  })

  it('prefers the versions carried by the question message', () => {
    const pending = derivePendingInput(
      makeRun({
        status: 'waiting_input',
        pending_input_id: 'agin_1',
        pending_input_version: 1,
        checkpoint_version: 2,
      }),
      [makeInputRequest({}, { pending_input_version: 2, checkpoint_version: 7 })],
    )
    assert.equal(pending?.pending_input_version, 2)
    assert.equal(pending?.checkpoint_version, 7)
  })

  it('falls back to the run snapshot when the message omits the versions', () => {
    const pending = derivePendingInput(
      makeRun({
        status: 'waiting_input',
        pending_input_id: 'agin_1',
        pending_input_version: 3,
        checkpoint_version: 9,
      }),
      [makeInputRequest({}, { pending_input_version: null, checkpoint_version: null })],
    )
    assert.equal(pending?.pending_input_version, 3)
    assert.equal(pending?.checkpoint_version, 9)
  })

  it('reads the suspension point from the message when the run only projects status', () => {
    // A stream event carries status but no pending fields, so the question
    // message is the only place the suspension point comes from.
    const pending = derivePendingInput(
      makeRun({ status: 'waiting_input', pending_input_id: null }),
      [makeInputRequest()],
    )
    assert.equal(pending?.pending_input_id, 'agin_1')
    assert.equal(pending?.pending_input_version, 1)
  })

  it('offers no form while the run is not waiting on the user', () => {
    assert.equal(
      derivePendingInput(makeRun({ status: 'running' }), [makeInputRequest()]),
      null,
    )
  })

  it('offers no form until the matching question message arrives', () => {
    assert.equal(
      derivePendingInput(
        makeRun({ status: 'waiting_input', pending_input_id: 'agin_2' }),
        [makeInputRequest()],
      ),
      null,
    )
  })
})

describe('answer validation', () => {
  const questions = [
    { question_id: 'target_job', prompt: '岗位？', options: [] },
    { question_id: 'seniority', prompt: '级别？', options: [] },
  ]

  it('requires every question to be answered', () => {
    const result = validateAgentAnswers(questions, { target_job: '软件工程师' })
    assert.equal(result.ok, false)
    if (result.ok) return
    assert.equal(result.errors.seniority, '请先回答该问题')
    assert.equal(result.errors.target_job, undefined)
  })

  it('trims answers and drops anything the questions did not ask for', () => {
    const result = validateAgentAnswers(questions, {
      target_job: '  软件工程师  ',
      seniority: 'P6',
      extra: '忽略',
    })
    assert.equal(result.ok, true)
    if (!result.ok) return
    assert.deepEqual(result.value, { target_job: '软件工程师', seniority: 'P6' })
  })

  it('rejects an answer beyond the server limit', () => {
    const result = validateAgentAnswers(
      [questions[0]],
      { target_job: 'x'.repeat(20_001) },
    )
    assert.equal(result.ok, false)
    if (result.ok) return
    assert.equal(result.errors.target_job, '回答不能超过 20000 个字符')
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
  it('produces a distinct key per action', () => {
    const keys = new Set(Array.from({ length: 20 }, () => createIdempotencyKey('run')))
    assert.equal(keys.size, 20)
  })

  it('separates the run, answer, control and decision scopes', () => {
    assert.ok(createIdempotencyKey('run').startsWith('artifex-run-'))
    assert.ok(createIdempotencyKey('answer').startsWith('artifex-answer-'))
    assert.ok(createIdempotencyKey('control').startsWith('artifex-control-'))
    assert.ok(createIdempotencyKey('decision').startsWith('artifex-decision-'))
  })

  it('stays inside the server length limit', () => {
    const key = createIdempotencyKey('control')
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

describe('Agent Action contracts', () => {
  it('builds encoded Action read and decision paths', () => {
    assert.equal(buildAgentActionPath('act/中文'), '/agent/actions/act%2F%E4%B8%AD%E6%96%87')
    assert.equal(
      buildAgentActionDecisionPath('action_1'),
      '/agent/actions/action_1/decision',
    )
  })

  it('derives the pending Action from the Run snapshot', () => {
    assert.deepEqual(
      derivePendingActionRef(makeRun({
        status: 'waiting_decision',
        pending_action_id: 'action_1',
        pending_action_version: 2,
      }), []),
      { action_id: 'action_1', action_version: 2 },
    )
  })

  it('bridges the pending Action from a live event until the snapshot catches up', () => {
    assert.deepEqual(
      derivePendingActionRef(
        makeRun({ status: 'waiting_decision' }),
        [makeTimelineEvent(3, {
          event_type: 'run.action_requested',
          payload: { action_id: 'action_3', action_version: 4 },
        })],
      ),
      { action_id: 'action_3', action_version: 4 },
    )
  })

  it('applies Action suspension fields from a Workspace event and clears them on decision', () => {
    const waiting = mergeWorkspaceEventRun(makeRun(), makeWorkspaceEvent({
      event_type: 'run.action_requested',
      run: {
        run_id: 'run_1',
        session_id: 'sess_1',
        status: 'waiting_decision',
        revision: 2,
        last_event_sequence: 13,
      },
      payload: { action_id: 'action_1', action_version: 2 },
    }))
    assert.equal(waiting?.pending_action_id, 'action_1')
    assert.equal(waiting?.pending_action_version, 2)

    const decided = mergeWorkspaceEventRun(waiting, makeWorkspaceEvent({
      event_type: 'run.action_decided',
      run: {
        run_id: 'run_1',
        session_id: 'sess_1',
        status: 'queued',
        revision: 3,
        last_event_sequence: 14,
      },
    }))
    assert.equal(decided?.pending_action_id, null)
    assert.equal(decided?.pending_action_version, null)
  })

  it('presents the server-safe summary without exposing raw arguments', () => {
    const action = makeAction()
    assert.equal(getAgentActionToolLabel(action.tool_name), '创建人岗匹配分析')
    assert.equal(getAgentActionStatusLabel(action.status), '待审批')
    assert.deepEqual(getAgentActionSummaryRows(action), [
      { key: 'resume_id', label: '简历 ID', value: 'resume_1' },
      { key: 'enabled', label: 'enabled', value: '是' },
    ])
  })
})
