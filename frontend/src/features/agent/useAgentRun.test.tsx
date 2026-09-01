import { act, renderHook, waitFor } from '@testing-library/react'
import { beforeEach, describe, expect, it, vi } from 'vitest'

import { ApiRequestError } from '../../api/client'
import { writeAgentStreamCursor } from './agentStream'
import {
  cancelAgentRun,
  createAgentRun,
  createAgentSession,
  decideAgentAction,
  getAgentAction,
  getAgentRun,
  listAgentRunEvents,
  listAgentSessionMessages,
  listAgentWorkspaceEvents,
  pauseAgentRun,
  submitAgentAnswers,
} from './api'
import type {
  AgentAction,
  AgentMessage,
  AgentRun,
  AgentSession,
  AgentSessionConfigurationInput,
  AgentWorkspaceEvent,
} from './types'
import { useAgentRun } from './useAgentRun'

const streamHarness = vi.hoisted(() => ({
  onEvent: null as ((event: unknown) => void) | null,
}))

vi.mock('./api', () => ({
  cancelAgentRun: vi.fn(),
  createAgentRun: vi.fn(),
  createAgentSession: vi.fn(),
  decideAgentAction: vi.fn(),
  getAgentAction: vi.fn(),
  getAgentRun: vi.fn(),
  listAgentRunEvents: vi.fn(),
  listAgentSessionMessages: vi.fn(),
  listAgentWorkspaceEvents: vi.fn(),
  pauseAgentRun: vi.fn(),
  resumeAgentRun: vi.fn(),
  submitAgentAnswers: vi.fn(),
}))

vi.mock('./agentStream', () => ({
  AgentEventStream: class {
    constructor(options: { onEvent: (event: unknown) => void }) {
      streamHarness.onEvent = options.onEvent
    }

    start(): void {}
    close(): void {}
  },
  readAgentStreamCursor: vi.fn(() => 0),
  writeAgentStreamCursor: vi.fn(),
}))

const configuration: AgentSessionConfigurationInput = {
  model: 'deepseek-chat',
  reasoning_effort: 'medium',
  permission_mode: 'ask_me',
  approval_policy: 'always_ask',
}

function session(
  workspaceId = 'ws_1',
  sessionId = 'sess_1',
): AgentSession {
  return {
    session_id: sessionId,
    workspace_id: workspaceId,
    created_by_actor_id: 'usr_1',
    title: '测试会话',
    created_at: '2026-08-31T00:00:00Z',
    updated_at: '2026-08-31T00:00:00Z',
  }
}

function run(overrides: Partial<AgentRun> = {}): AgentRun {
  return {
    run_id: 'run_1',
    session_id: 'sess_1',
    supervision_session_id: 'sup_1',
    workspace_id: 'ws_1',
    created_by_actor_id: 'usr_1',
    workflow_name: 'agent_chat',
    workflow_version: '1',
    purpose: '重复问题',
    requested_mode: 'ask_me',
    effective_mode: 'ask_me',
    requested_reasoning_effort: 'medium',
    effective_reasoning_effort: 'medium',
    requested_model: 'deepseek-chat',
    effective_model: 'deepseek-chat',
    approval_policy: 'always_ask',
    status: 'completed',
    revision: 1,
    command_sequence: 0,
    last_event_sequence: 0,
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
      turns: 1,
      llm_requests: 1,
      input_tokens: 10,
      output_tokens: 5,
      tool_calls: 0,
    },
    terminal_reason: 'completed',
    error_code: null,
    created_at: '2026-08-31T00:00:00Z',
    updated_at: '2026-08-31T00:00:01Z',
    ...overrides,
  }
}

function message(
  text: string,
  workspaceSession = 'sess_1',
  runId = 'run_1',
): AgentMessage {
  return {
    message_id: `msg_${workspaceSession}_${runId}`,
    session_id: workspaceSession,
    run_id: runId,
    sequence: 1,
    role: 'user',
    message_type: 'user_message',
    content_schema_version: '1',
    content: { text },
    pending_input_id: null,
    created_at: '2026-08-31T00:00:00Z',
  }
}

function action(overrides: Partial<AgentAction> = {}): AgentAction {
  return {
    action_id: 'action_1',
    run_id: 'run_1',
    invocation_id: 'invocation_1',
    tool_name: 'preview.generate_summary',
    tool_version: '1',
    action_version: 1,
    action_digest: 'a'.repeat(64),
    input_digest: 'b'.repeat(64),
    risk_level: 2,
    status: 'waiting_decision',
    summary: { operation: '生成预览' },
    current_decision_id: null,
    current_decision_source: null,
    current_decision_outcome: null,
    created_at: '2026-08-31T00:00:00Z',
    updated_at: '2026-08-31T00:00:00Z',
    ...overrides,
  }
}

function deferred<T>() {
  let resolve!: (value: T) => void
  let reject!: (reason?: unknown) => void
  const promise = new Promise<T>((done, fail) => {
    resolve = done
    reject = fail
  })
  return { promise, reject, resolve }
}

function mocked<T extends (...args: never[]) => unknown>(value: T) {
  return vi.mocked(value)
}

beforeEach(() => {
  streamHarness.onEvent = null
  mocked(listAgentRunEvents).mockResolvedValue({
    items: [],
    after_sequence: 0,
    next_after_sequence: 0,
    has_more: false,
  })
  mocked(listAgentSessionMessages).mockResolvedValue({
    items: [],
    after_sequence: 0,
    next_after_sequence: 0,
    has_more: false,
  })
  mocked(listAgentWorkspaceEvents).mockResolvedValue({
    items: [],
    after_sequence: 0,
    next_after_sequence: 0,
    has_more: false,
    head_sequence: 0,
  })
})

describe('useAgentRun Session ownership', () => {
  it('retains a new Run frame that arrives before the create response and reconciles HTTP state', async () => {
    const createResponse = deferred<AgentRun>()
    const waiting = run({
      status: 'waiting_input',
      revision: 2,
      terminal_reason: null,
      pending_input_id: 'input_early',
      pending_input_version: 1,
      checkpoint_version: 1,
    })
    const inputRequest: AgentMessage = {
      ...message('需要补充范围', 'sess_1', 'run_1'),
      message_id: 'msg_input_early',
      role: 'assistant',
      message_type: 'input_request',
      content: {
        pending_input_version: 1,
        checkpoint_version: 1,
        questions: [{
          question_id: 'scope',
          prompt: '覆盖范围？',
          options: [],
        }],
      },
      pending_input_id: 'input_early',
    }
    const earlyEvent: AgentWorkspaceEvent = {
      event_id: 'evt_input_early',
      stream_sequence: 8,
      session_id: 'sess_1',
      run_id: 'run_1',
      run_sequence: 2,
      event_type: 'run.input_requested',
      run: {
        run_id: 'run_1',
        session_id: 'sess_1',
        status: 'waiting_input',
        revision: 2,
        last_event_sequence: 2,
      },
      message: inputRequest,
      payload: { pending_input_id: 'input_early' },
      occurred_at: '2026-08-31T00:00:01Z',
    }
    mocked(createAgentSession).mockResolvedValue(session())
    mocked(createAgentRun).mockReturnValueOnce(createResponse.promise)
    mocked(getAgentRun).mockResolvedValueOnce(waiting)

    const { result } = renderHook(() => useAgentRun({
      workflowName: 'agent_chat',
      workflowVersion: '1',
      workspaceId: 'ws_1',
    }))

    let submission!: Promise<AgentRun | null>
    act(() => {
      submission = result.current.submit('先发事件', undefined, configuration)
    })
    await waitFor(() => expect(createAgentRun).toHaveBeenCalledTimes(1))
    act(() => {
      streamHarness.onEvent?.(earlyEvent)
    })
    expect(writeAgentStreamCursor).toHaveBeenCalledWith('ws_1', 8)

    await act(async () => {
      createResponse.resolve(run({ status: 'running', terminal_reason: null }))
      expect(await submission).not.toBeNull()
    })

    await waitFor(() => expect(result.current.run).toEqual(waiting))
    expect(result.current.events).toEqual([
      expect.objectContaining({ event_id: 'evt_input_early' }),
    ])
    expect(result.current.messages).toEqual([inputRequest])
    expect(result.current.pendingInput?.pending_input_id).toBe('input_early')
    expect(getAgentRun).toHaveBeenCalledWith('run_1')
    expect(listAgentRunEvents).toHaveBeenCalledWith('run_1', expect.objectContaining({
      afterSequence: 0,
    }))
    expect(listAgentSessionMessages).toHaveBeenCalledWith('sess_1', expect.objectContaining({
      afterSequence: 0,
    }))
  })

  it('creates a new Run for repeated identical text after each successful turn', async () => {
    mocked(createAgentSession).mockResolvedValue(session())
    mocked(createAgentRun)
      .mockResolvedValueOnce(run({ run_id: 'run_1' }))
      .mockResolvedValueOnce(run({ run_id: 'run_2' }))

    const { result } = renderHook(() => useAgentRun({
      workflowName: 'agent_chat',
      workflowVersion: '1',
      workspaceId: 'ws_1',
    }))

    await act(async () => {
      expect(await result.current.submit('重复问题', undefined, configuration)).not.toBeNull()
    })
    await waitFor(() => expect(result.current.run?.run_id).toBe('run_1'))

    await act(async () => {
      expect(await result.current.submit('重复问题', undefined, configuration)).not.toBeNull()
    })

    expect(createAgentSession).toHaveBeenCalledTimes(1)
    expect(createAgentRun).toHaveBeenCalledTimes(2)
    expect(mocked(createAgentRun).mock.calls[0][0]).toBe('sess_1')
    expect(mocked(createAgentRun).mock.calls[1][0]).toBe('sess_1')
    expect(mocked(createAgentRun).mock.calls[0][2]).not.toBe(
      mocked(createAgentRun).mock.calls[1][2],
    )
    expect(result.current.run?.run_id).toBe('run_2')
  })

  it('reuses a control key after a lost response and clears it after success or conflict', async () => {
    const lostResponse = deferred<AgentRun>()
    const running = run({ status: 'running', terminal_reason: null })
    const paused = run({ status: 'paused', revision: 2, terminal_reason: null })
    mocked(getAgentRun).mockResolvedValueOnce(running)
    mocked(pauseAgentRun)
      .mockReturnValueOnce(lostResponse.promise)
      .mockResolvedValueOnce(paused)
      .mockRejectedValueOnce(new ApiRequestError(
        409,
        'AGENT_RUN_STATE_CONFLICT',
        '状态已变化',
      ))
      .mockResolvedValueOnce(run({
        status: 'paused',
        revision: 3,
        terminal_reason: null,
      }))

    const { result } = renderHook(() => useAgentRun({
      workflowName: 'agent_chat',
      workflowVersion: '1',
      workspaceId: 'ws_1',
    }))
    await act(async () => {
      expect(await result.current.restoreRun('run_1')).toBe(true)
    })

    let firstAttempt!: Promise<boolean>
    act(() => {
      firstAttempt = result.current.control('pause', '临时暂停')
    })
    await waitFor(() => expect(pauseAgentRun).toHaveBeenCalledTimes(1))
    await act(async () => {
      expect(await result.current.control('pause', '临时暂停')).toBe(false)
    })
    expect(pauseAgentRun).toHaveBeenCalledTimes(1)
    await act(async () => {
      lostResponse.reject(new TypeError('response lost'))
      expect(await firstAttempt).toBe(false)
    })

    await act(async () => {
      expect(await result.current.control('pause', '临时暂停')).toBe(true)
      expect(await result.current.control('pause', '临时暂停')).toBe(false)
      expect(await result.current.control('pause', '临时暂停')).toBe(true)
    })

    const keys = mocked(pauseAgentRun).mock.calls.map((call) => call[1])
    expect(keys).toHaveLength(4)
    expect(keys[0]).toBe(keys[1])
    expect(keys[2]).not.toBe(keys[1])
    expect(keys[3]).not.toBe(keys[2])
  })

  it('locks Session navigation while a Run submission is in flight', async () => {
    const sessionA = session('ws_1', 'sess_a')
    const sessionB = session('ws_1', 'sess_b')
    const createResponse = deferred<AgentRun>()
    const created = run({
      run_id: 'run_a',
      session_id: 'sess_a',
      status: 'running',
      terminal_reason: null,
    })
    mocked(createAgentRun).mockReturnValueOnce(createResponse.promise)

    const { result } = renderHook(() => useAgentRun({
      workflowName: 'agent_chat',
      workflowVersion: '1',
      workspaceId: 'ws_1',
    }))
    await act(async () => {
      expect(await result.current.selectSession(sessionA)).toBe(true)
    })

    let submission!: Promise<AgentRun | null>
    act(() => {
      submission = result.current.submit('留在会话 A', undefined, configuration)
    })
    await waitFor(() => {
      expect(createAgentRun).toHaveBeenCalledTimes(1)
      expect(result.current.isSubmitting).toBe(true)
    })

    await act(async () => {
      expect(await result.current.restoreRun('run_b')).toBe(false)
      expect(await result.current.selectSession(sessionB)).toBe(false)
      expect(result.current.startNewSession()).toBe(false)
    })
    expect(result.current.session?.session_id).toBe('sess_a')
    expect(getAgentRun).not.toHaveBeenCalled()
    expect(listAgentSessionMessages).toHaveBeenCalledTimes(1)

    mocked(getAgentRun).mockResolvedValueOnce(created)
    await act(async () => {
      createResponse.resolve(created)
      expect(await submission).toEqual(created)
    })

    expect(createAgentRun).toHaveBeenCalledWith(
      'sess_a',
      expect.objectContaining({ user_message: '留在会话 A' }),
      expect.any(String),
    )
    expect(createAgentSession).not.toHaveBeenCalled()
    expect(result.current.session?.session_id).toBe('sess_a')
    expect(result.current.run).toEqual(created)
    expect(result.current.error).toBeNull()
  })

  it('selects a Session without a Run and submits through that same Session', async () => {
    const selected = session('ws_1', 'sess_empty')
    const existing = message('已有消息', 'sess_empty', 'run_old')
    mocked(listAgentSessionMessages).mockResolvedValueOnce({
      items: [existing],
      after_sequence: 0,
      next_after_sequence: 1,
      has_more: false,
    })
    mocked(createAgentRun).mockResolvedValue(run({
      run_id: 'run_new',
      session_id: 'sess_empty',
    }))

    const { result } = renderHook(() => useAgentRun({
      workflowName: 'agent_chat',
      workflowVersion: '1',
      workspaceId: 'ws_1',
    }))

    await act(async () => {
      expect(await result.current.selectSession(selected)).toBe(true)
    })
    expect(result.current.session?.session_id).toBe('sess_empty')
    expect(result.current.run).toBeNull()
    expect(result.current.messages).toEqual([existing])

    await act(async () => {
      expect(await result.current.submit('第一轮', undefined, configuration)).not.toBeNull()
    })
    expect(createAgentSession).not.toHaveBeenCalled()
    expect(createAgentRun).toHaveBeenCalledWith(
      'sess_empty',
      expect.objectContaining({ user_message: '第一轮' }),
      expect.any(String),
    )
  })

  it('leaves a non-terminal Run in background when selecting another Session', async () => {
    const running = run({ status: 'running', terminal_reason: null })
    const selected = session('ws_1', 'sess_other')
    mocked(getAgentRun).mockResolvedValueOnce(running)
    mocked(listAgentSessionMessages)
      .mockResolvedValueOnce({
        items: [],
        after_sequence: 0,
        next_after_sequence: 0,
        has_more: false,
      })
      .mockResolvedValueOnce({
        items: [],
        after_sequence: 0,
        next_after_sequence: 0,
        has_more: false,
      })

    const { result } = renderHook(() => useAgentRun({
      workflowName: 'agent_chat',
      workflowVersion: '1',
      workspaceId: 'ws_1',
    }))
    await act(async () => {
      expect(await result.current.restoreRun(running.run_id)).toBe(true)
    })
    expect(result.current.run?.status).toBe('running')

    await act(async () => {
      expect(await result.current.selectSession(selected)).toBe(true)
    })

    expect(result.current.session?.session_id).toBe('sess_other')
    expect(result.current.run).toBeNull()
    expect(cancelAgentRun).not.toHaveBeenCalled()
    expect(result.current.error).toBeNull()
  })

  it('refreshes the current Run and its Session message tail', async () => {
    const running = run({ status: 'running', terminal_reason: null })
    const completed = run({ status: 'completed', revision: 2 })
    const finalMessage = message('刷新后结论', 'sess_1', 'run_1')
    mocked(getAgentRun)
      .mockResolvedValueOnce(running)
      .mockResolvedValueOnce(completed)
    mocked(listAgentSessionMessages)
      .mockResolvedValueOnce({
        items: [],
        after_sequence: 0,
        next_after_sequence: 0,
        has_more: false,
      })
      .mockResolvedValueOnce({
        items: [finalMessage],
        after_sequence: 0,
        next_after_sequence: 1,
        has_more: false,
      })

    const { result } = renderHook(() => useAgentRun({
      workflowName: 'agent_chat',
      workflowVersion: '1',
      workspaceId: 'ws_1',
    }))
    await act(async () => {
      expect(await result.current.restoreRun('run_1')).toBe(true)
      expect(await result.current.refreshCurrentRun()).toBe(true)
    })

    expect(result.current.run?.revision).toBe(2)
    expect(result.current.messages).toEqual([finalMessage])
  })

  it('does not let an older HTTP snapshot roll back a newer Workspace revision', async () => {
    const lateSnapshot = deferred<AgentRun>()
    mocked(getAgentRun)
      .mockResolvedValueOnce(run({
        status: 'running',
        revision: 1,
        terminal_reason: null,
      }))
      .mockReturnValueOnce(lateSnapshot.promise)

    const { result } = renderHook(() => useAgentRun({
      workflowName: 'agent_chat',
      workflowVersion: '1',
      workspaceId: 'ws_1',
    }))
    await act(async () => {
      expect(await result.current.restoreRun('run_1')).toBe(true)
    })

    let refresh!: Promise<boolean>
    act(() => {
      refresh = result.current.refreshCurrentRun()
    })
    const newerEvent: AgentWorkspaceEvent = {
      event_id: 'evt_newer_revision',
      stream_sequence: 9,
      session_id: 'sess_1',
      run_id: 'run_1',
      run_sequence: 3,
      event_type: 'run.input_requested',
      run: {
        run_id: 'run_1',
        session_id: 'sess_1',
        status: 'waiting_input',
        revision: 3,
        last_event_sequence: 3,
      },
      message: null,
      payload: {},
      occurred_at: '2026-08-31T00:00:02Z',
    }
    act(() => {
      streamHarness.onEvent?.(newerEvent)
    })
    await waitFor(() => expect(result.current.run?.revision).toBe(3))

    await act(async () => {
      lateSnapshot.resolve(run({
        status: 'running',
        revision: 2,
        terminal_reason: null,
      }))
      expect(await refresh).toBe(true)
    })

    expect(result.current.run?.revision).toBe(3)
    expect(result.current.run?.status).toBe('waiting_input')
  })

  it('reuses the pending-input idempotency key after an ambiguous failure', async () => {
    const waitingRun = run({
      status: 'waiting_input',
      terminal_reason: null,
      pending_input_id: 'input_1',
      pending_input_version: 1,
      checkpoint_version: 3,
    })
    const inputRequest: AgentMessage = {
      ...message('追问', 'sess_1', 'run_1'),
      role: 'assistant',
      message_type: 'input_request',
      content: {
        pending_input_version: 1,
        checkpoint_version: 3,
        questions: [{
          question_id: 'scope',
          prompt: '覆盖范围？',
          options: [],
        }],
      },
      pending_input_id: 'input_1',
    }
    mocked(getAgentRun).mockResolvedValueOnce(waitingRun)
    mocked(listAgentSessionMessages).mockResolvedValueOnce({
      items: [inputRequest],
      after_sequence: 0,
      next_after_sequence: 1,
      has_more: false,
    })
    mocked(submitAgentAnswers)
      .mockRejectedValueOnce(new TypeError('response lost'))
      .mockResolvedValueOnce(run({
        status: 'running',
        terminal_reason: null,
        pending_input_id: null,
        pending_input_version: null,
        checkpoint_version: 3,
      }))

    const { result } = renderHook(() => useAgentRun({
      workflowName: 'agent_chat',
      workflowVersion: '1',
      workspaceId: 'ws_1',
    }))
    await act(async () => {
      expect(await result.current.restoreRun('run_1')).toBe(true)
    })
    await waitFor(() => expect(result.current.pendingInput?.pending_input_id).toBe('input_1'))

    await act(async () => {
      expect(await result.current.answer({ scope: '当前岗位' })).toBe(false)
    })
    await act(async () => {
      expect(await result.current.answer({ scope: '当前岗位' })).toBe(true)
    })

    expect(submitAgentAnswers).toHaveBeenCalledTimes(2)
    expect(mocked(submitAgentAnswers).mock.calls[0][2]).toBe(
      mocked(submitAgentAnswers).mock.calls[1][2],
    )
  })
})

describe('useAgentRun Workspace identity', () => {
  it('masks the first switched render and ignores an old Workspace refresh', async () => {
    const first = run({ status: 'running', terminal_reason: null })
    const oldMessage = message('只属于工作区一')
    mocked(getAgentRun).mockResolvedValueOnce(first)
    mocked(listAgentSessionMessages).mockResolvedValueOnce({
      items: [oldMessage],
      after_sequence: 0,
      next_after_sequence: 1,
      has_more: false,
    })

    const renders: Array<{
      workspaceId: string
      runId: string | null
      messageCount: number
    }> = []
    const view = renderHook(({ workspaceId }: { workspaceId: string }) => {
      const value = useAgentRun({
        workflowName: 'agent_chat',
        workflowVersion: '1',
        workspaceId,
      })
      renders.push({
        workspaceId,
        runId: value.run?.run_id ?? null,
        messageCount: value.messages.length,
      })
      return value
    }, { initialProps: { workspaceId: 'ws_1' } })

    await act(async () => {
      expect(await view.result.current.restoreRun('run_1')).toBe(true)
    })
    await waitFor(() => expect(view.result.current.messages).toEqual([oldMessage]))

    const staleRead = deferred<AgentRun>()
    mocked(getAgentRun).mockReturnValueOnce(staleRead.promise)
    let refresh!: Promise<boolean>
    act(() => {
      refresh = view.result.current.refreshCurrentRun()
    })

    const switchedRenderIndex = renders.length
    view.rerender({ workspaceId: 'ws_2' })

    const switchedRenders = renders.slice(switchedRenderIndex)
    expect(switchedRenders.length).toBeGreaterThan(0)
    expect(switchedRenders[0]).toEqual({
      workspaceId: 'ws_2',
      runId: null,
      messageCount: 0,
    })
    expect(view.result.current.run).toBeNull()
    expect(view.result.current.session).toBeNull()
    expect(view.result.current.messages).toEqual([])
    expect(view.result.current.events).toEqual([])
    expect(view.result.current.action).toBeNull()

    await act(async () => {
      staleRead.resolve(run({ revision: 99, status: 'completed' }))
      expect(await refresh).toBe(false)
    })
    expect(view.result.current.run).toBeNull()
    expect(view.result.current.messages).toEqual([])
  })

  it('does not commit a restore that resolves after the Workspace changes', async () => {
    const staleRestore = deferred<AgentRun>()
    mocked(getAgentRun).mockReturnValueOnce(staleRestore.promise)
    const view = renderHook(({ workspaceId }: { workspaceId: string }) => useAgentRun({
      workflowName: 'agent_chat',
      workflowVersion: '1',
      workspaceId,
    }), { initialProps: { workspaceId: 'ws_1' } })

    let restoring!: Promise<boolean>
    act(() => {
      restoring = view.result.current.restoreRun('run_late')
    })
    view.rerender({ workspaceId: 'ws_2' })

    await act(async () => {
      staleRestore.resolve(run({ run_id: 'run_late' }))
      expect(await restoring).toBe(false)
    })
    expect(view.result.current.run).toBeNull()
    expect(view.result.current.session).toBeNull()
  })

  it('drops a conflict-recovery Action read that resolves in another Workspace', async () => {
    const waitingRun = run({
      status: 'waiting_decision',
      terminal_reason: null,
      pending_action_id: 'action_1',
      pending_action_version: 1,
    })
    const waitingAction = action()
    const staleActionRead = deferred<AgentAction>()
    mocked(getAgentRun)
      .mockResolvedValueOnce(waitingRun)
      .mockResolvedValueOnce(waitingRun)
    mocked(getAgentAction)
      .mockResolvedValueOnce(waitingAction)
      .mockReturnValueOnce(staleActionRead.promise)
    mocked(decideAgentAction).mockRejectedValueOnce(new ApiRequestError(
      409,
      'AGENT_ACTION_STATE_CONFLICT',
      '审批状态已经变化',
    ))

    const view = renderHook(({ workspaceId }: { workspaceId: string }) => useAgentRun({
      workflowName: 'agent_chat',
      workflowVersion: '1',
      workspaceId,
    }), { initialProps: { workspaceId: 'ws_1' } })

    await act(async () => {
      expect(await view.result.current.restoreRun('run_1')).toBe(true)
    })
    await waitFor(() => expect(view.result.current.action).toEqual(waitingAction))

    let decision!: Promise<boolean>
    act(() => {
      decision = view.result.current.decideAction('approve')
    })
    await waitFor(() => expect(getAgentAction).toHaveBeenCalledTimes(2))
    view.rerender({ workspaceId: 'ws_2' })

    await act(async () => {
      staleActionRead.resolve(waitingAction)
      expect(await decision).toBe(false)
    })
    expect(view.result.current.run).toBeNull()
    expect(view.result.current.action).toBeNull()
  })
})

describe('useAgentRun streaming response', () => {
  function deltaEvent(
    eventId: string,
    deltaIndex: number,
    text: string,
    streamSequence: number,
  ): AgentWorkspaceEvent {
    return {
      event_id: eventId,
      stream_sequence: streamSequence,
      session_id: 'sess_1',
      run_id: 'run_1',
      run_sequence: streamSequence,
      event_type: 'run.message_delta',
      run: null,
      message: null,
      payload: { text, delta_index: deltaIndex },
      occurred_at: '2026-08-31T00:00:02Z',
    }
  }

  async function submitRunningRun(): Promise<void> {
    mocked(createAgentSession).mockResolvedValue(session())
    mocked(createAgentRun).mockResolvedValue(
      run({ status: 'running', revision: 2, terminal_reason: null }),
    )
    mocked(getAgentRun).mockResolvedValue(
      run({ status: 'running', revision: 2, terminal_reason: null }),
    )
  }

  it('paints deltas for the live run and clears them once the answer lands', async () => {
    await submitRunningRun()
    const { result } = renderHook(() => useAgentRun({
      workflowName: 'agent_chat',
      workflowVersion: '1',
      workspaceId: 'ws_1',
    }))

    await act(async () => {
      await result.current.submit('开始流式', undefined, configuration)
    })

    act(() => {
      streamHarness.onEvent?.(deltaEvent('evt_delta_0', 0, '你好，', 10))
      streamHarness.onEvent?.(deltaEvent('evt_delta_1', 1, '正在流式。', 11))
    })
    expect(result.current.streamingText).toBe('你好，正在流式。')
    // 增量不进入时间线，避免轨迹被逐段刷屏。
    expect(result.current.events).toEqual([])

    const completedEvent: AgentWorkspaceEvent = {
      event_id: 'evt_completed',
      stream_sequence: 12,
      session_id: 'sess_1',
      run_id: 'run_1',
      run_sequence: 12,
      event_type: 'run.completed',
      run: {
        run_id: 'run_1',
        session_id: 'sess_1',
        status: 'completed',
        revision: 3,
        last_event_sequence: 12,
      },
      message: {
        ...message('你好，正在流式。', 'sess_1', 'run_1'),
        message_id: 'msg_assistant_1',
        sequence: 2,
        role: 'assistant',
        message_type: 'assistant_message',
      },
      payload: {},
      occurred_at: '2026-08-31T00:00:03Z',
    }
    act(() => {
      streamHarness.onEvent?.(completedEvent)
    })

    expect(result.current.streamingText).toBeNull()
    expect(result.current.messages.some((item) => (
      item.message_id === 'msg_assistant_1'
    ))).toBe(true)
  })

  it('replaces the buffer after a restart and stops painting on a gap', async () => {
    await submitRunningRun()
    const { result } = renderHook(() => useAgentRun({
      workflowName: 'agent_chat',
      workflowVersion: '1',
      workspaceId: 'ws_1',
    }))

    await act(async () => {
      await result.current.submit('开始流式', undefined, configuration)
    })

    act(() => {
      // 第一段尝试的部分文本 → index 0 重启替换 → 序号缺口失联。
      streamHarness.onEvent?.(deltaEvent('evt_stale_0', 0, '作废文本', 10))
      streamHarness.onEvent?.(deltaEvent('evt_stale_1', 1, '继续作废', 11))
      streamHarness.onEvent?.(deltaEvent('evt_retry_0', 0, '重试后的', 12))
      streamHarness.onEvent?.(deltaEvent('evt_retry_2', 2, '缺口', 13))
    })
    expect(result.current.streamingText).toBeNull()

    act(() => {
      // 下一次 index 0 的重启重新接管缓冲。
      streamHarness.onEvent?.(deltaEvent('evt_retry_3', 0, '恢复回答', 14))
    })
    expect(result.current.streamingText).toBe('恢复回答')
  })
})
