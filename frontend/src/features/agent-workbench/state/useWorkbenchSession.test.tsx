import { act, renderHook } from '@testing-library/react'
import { beforeEach, describe, expect, it, vi } from 'vitest'

import { useAgentRun } from '../../agent/useAgentRun'
import type {
  AgentMessage,
  AgentSessionConfigurationInput,
  AgentSessionSummary,
} from '../../agent/types'
import { useWorkbenchSession } from './useWorkbenchSession'

vi.mock('../../agent/useAgentRun', () => ({
  useAgentRun: vi.fn(),
}))

const configuration: AgentSessionConfigurationInput = {
  model: 'deepseek-chat',
  reasoning_effort: 'high',
  permission_mode: 'ask_me',
  approval_policy: 'always_ask',
}

const transcript: AgentMessage[] = [{
  message_id: 'msg_1',
  session_id: 'sess_1',
  run_id: 'run_1',
  sequence: 1,
  role: 'user',
  message_type: 'user_message',
  content_schema_version: '1',
  content: { text: '保留整段会话' },
  pending_input_id: null,
  created_at: '2026-08-31T00:00:00Z',
}]

const submit = vi.fn()
const restoreRun = vi.fn()
const selectSession = vi.fn()
const startNewSession = vi.fn()
const dismissError = vi.fn()

function controller() {
  return {
    session: null,
    run: null,
    events: [],
    messages: transcript,
    pendingInput: null,
    action: null,
    answerErrors: {},
    actionError: null,
    streamStatus: 'open' as const,
    isSubmitting: false,
    isRestoring: false,
    isControlPending: false,
    isAnswering: false,
    isActionLoading: false,
    isDecidingAction: false,
    error: null,
    submit,
    restoreRun,
    selectSession,
    refreshCurrentRun: vi.fn(),
    control: vi.fn(),
    answer: vi.fn(),
    decideAction: vi.fn(),
    startNewSession,
    reset: startNewSession,
    dismissError,
    dismissActionError: vi.fn(),
  }
}

beforeEach(() => {
  submit.mockResolvedValue(null)
  restoreRun.mockResolvedValue(true)
  selectSession.mockResolvedValue(true)
  startNewSession.mockReturnValue(true)
  vi.mocked(useAgentRun).mockReturnValue(controller())
})

describe('useWorkbenchSession adapter', () => {
  it('delegates configured sends and exposes Agent messages as the transcript', async () => {
    const { result } = renderHook(() => useWorkbenchSession({
      workflowName: 'agent_chat',
      workflowVersion: '1',
      workspaceId: 'ws_1',
    }))

    expect(result.current.transcript).toBe(transcript)
    await act(async () => {
      await result.current.send('同一条消息', configuration)
    })
    expect(submit).toHaveBeenCalledWith('同一条消息', undefined, configuration)
  })

  it('uses selectSession for a Session that has never created a Run', async () => {
    const summary: AgentSessionSummary = {
      session_id: 'sess_empty',
      workspace_id: 'ws_1',
      created_by_actor_id: 'usr_1',
      title: '空会话',
      run_count: 0,
      active_run_count: 0,
      latest_run: null,
      created_at: '2026-08-31T00:00:00Z',
      updated_at: '2026-08-31T00:00:00Z',
    }
    const { result } = renderHook(() => useWorkbenchSession({
      workflowName: 'agent_chat',
      workflowVersion: '1',
      workspaceId: 'ws_1',
    }))

    await act(async () => {
      expect(await result.current.openSession(summary)).toBe(true)
    })
    expect(selectSession).toHaveBeenCalledWith({
      session_id: 'sess_empty',
      workspace_id: 'ws_1',
      created_by_actor_id: 'usr_1',
      title: '空会话',
      created_at: '2026-08-31T00:00:00Z',
      updated_at: '2026-08-31T00:00:00Z',
    })
    expect(restoreRun).not.toHaveBeenCalled()
  })
})
