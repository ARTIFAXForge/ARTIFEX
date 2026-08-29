import { act, render, screen, waitFor, within } from '@testing-library/react'
import userEvent from '@testing-library/user-event'
import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest'

import { TaskWorkbenchPage } from './TaskWorkbenchPage'
import {
  cancelAgentRun,
  createAgentRun,
  createAgentSession,
  decideAgentAction,
  getAgentAction,
  getAgentRun,
  listAgentRunEvents,
  listAgentSessionMessages,
  pauseAgentRun,
  submitAgentAnswers,
} from '../agent/api'
import { getHealth } from '../health/api'
import { getImportTasks } from '../imports/api'

vi.mock('../agent/api', async () => {
  const actual = await vi.importActual<typeof import('../agent/api')>('../agent/api')
  return {
    ...actual,
    createAgentSession: vi.fn(),
    createAgentRun: vi.fn(),
    decideAgentAction: vi.fn(),
    getAgentAction: vi.fn(),
    getAgentRun: vi.fn(),
    listAgentRunEvents: vi.fn(),
    listAgentSessionMessages: vi.fn(),
    listAgentWorkspaceEvents: vi.fn(),
    submitAgentAnswers: vi.fn(),
    pauseAgentRun: vi.fn(),
    resumeAgentRun: vi.fn(),
    cancelAgentRun: vi.fn(),
  }
})

vi.mock('../health/api', () => ({ getHealth: vi.fn() }))
vi.mock('../imports/api', () => ({ getImportTasks: vi.fn() }))

/** Stands in for the browser socket so tests can push server frames. */
class MockWebSocket {
  static instances: MockWebSocket[] = []

  onopen: ((event: unknown) => void) | null = null
  onmessage: ((event: { data: unknown }) => void) | null = null
  onclose: ((event: { code: number }) => void) | null = null
  onerror: ((event: unknown) => void) | null = null
  readonly url: string

  constructor(url: string) {
    this.url = url
    MockWebSocket.instances.push(this)
  }

  close(): void {}

  emit(frame: unknown): void {
    act(() => {
      this.onmessage?.({ data: JSON.stringify(frame) })
    })
  }
}

const session = {
  session_id: 'sess_1',
  workspace_id: 'ws_1',
  created_by_actor_id: 'usr_1',
  title: '梳理岗位要求',
  created_at: '2026-08-14T00:00:00Z',
  updated_at: '2026-08-14T00:00:00Z',
}

const run = {
  run_id: 'run_1',
  session_id: 'sess_1',
  supervision_session_id: 'sup_1',
  workspace_id: 'ws_1',
  created_by_actor_id: 'usr_1',
  workflow_name: 'job_research',
  workflow_version: '1',
  purpose: '梳理岗位要求',
  requested_mode: 'ask_me' as const,
  effective_mode: 'ask_me' as const,
  requested_reasoning_effort: null,
  effective_reasoning_effort: null,
  status: 'queued' as const,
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
    turns: 0,
    llm_requests: 0,
    input_tokens: 0,
    output_tokens: 0,
    tool_calls: 0,
  },
  terminal_reason: null,
  error_code: null,
  created_at: '2026-08-14T00:00:00Z',
  updated_at: '2026-08-14T00:00:00Z',
}

const createdEvent = {
  event_id: 'evt_1',
  run_id: 'run_1',
  sequence: 1,
  stream_sequence: 1_001,
  event_type: 'run.created' as const,
  payload: {},
  created_at: '2026-08-14T00:00:00Z',
}

const pendingAction = {
  action_id: 'action_1',
  run_id: 'run_1',
  invocation_id: 'inv_1',
  tool_name: 'matching.create_match',
  tool_version: '1',
  action_version: 1,
  action_digest: 'a'.repeat(64),
  input_digest: 'b'.repeat(64),
  risk_level: 2,
  status: 'waiting_decision' as const,
  summary: { resume_id: 'resume_1', job_id: 'job_1' },
  current_decision_id: null,
  current_decision_source: null,
  current_decision_outcome: null,
  created_at: '2026-08-14T00:02:00Z',
  updated_at: '2026-08-14T00:02:00Z',
}

const actionRequestedFrame = {
  type: 'agent.event',
  schema_version: 'artifex-agent-stream/1.0',
  event: {
    event_id: 'agevt_action_1',
    stream_sequence: 1_003,
    session_id: 'sess_1',
    run_id: 'run_1',
    run_sequence: 3,
    event_type: 'run.action_requested',
    run: {
      run_id: 'run_1',
      session_id: 'sess_1',
      status: 'waiting_decision',
      revision: 3,
      last_event_sequence: 3,
    },
    message: null,
    payload: {
      action_id: 'action_1',
      action_version: 1,
      action_digest: 'a'.repeat(64),
      tool_name: 'matching.create_match',
      tool_version: '1',
      risk_level: 2,
    },
    occurred_at: '2026-08-14T00:02:00Z',
  },
}

const inputRequestMessage = {
  message_id: 'agmsg_2',
  session_id: 'sess_1',
  run_id: 'run_1',
  sequence: 2,
  role: 'assistant' as const,
  message_type: 'input_request' as const,
  content_schema_version: 'artifex-agent-message/1.0',
  content: {
    pending_input_id: 'agin_1',
    pending_input_version: 1,
    checkpoint_version: 4,
    questions: [
      { question_id: 'target_job', prompt: '候选人要匹配哪个岗位？', options: [] },
    ],
  },
  pending_input_id: 'agin_1',
  created_at: '2026-08-14T00:01:00Z',
}

const inputRequestedFrame = {
  type: 'agent.event',
  schema_version: 'artifex-agent-stream/1.0',
  event: {
    event_id: 'agevt_2',
    stream_sequence: 1_002,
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
    message: inputRequestMessage,
    payload: { pending_input_id: 'agin_1' },
    occurred_at: '2026-08-14T00:01:00Z',
  },
}

function renderPage(
  canRunAgent: boolean,
  workspaceId?: string,
  initialRunId?: string,
) {
  return render(
    <TaskWorkbenchPage
      canRunAgent={canRunAgent}
      workspaceId={workspaceId}
      initialRunId={initialRunId}
      onNavigate={vi.fn()}
    />,
  )
}

async function startRun(user: ReturnType<typeof userEvent.setup>) {
  await user.type(screen.getByLabelText('任务描述'), '梳理岗位要求')
  await user.click(screen.getByRole('button', { name: '发起任务' }))
  return screen.findByRole('region', { name: 'Agent 运行' })
}

describe('TaskWorkbenchPage', () => {
  beforeEach(() => {
    MockWebSocket.instances = []
    // Each test is a fresh page: the stream cursor is persisted per workspace,
    // so a leftover one would make the socket skip the frames under test.
    window.localStorage.clear()
    vi.stubGlobal('WebSocket', MockWebSocket)
    vi.mocked(getHealth).mockResolvedValue({ status: 'ok' } as never)
    vi.mocked(getImportTasks).mockResolvedValue({
      items: [],
      page: 1,
      page_size: 3,
      total: 0,
      has_next: false,
    } as never)
    vi.mocked(createAgentSession).mockResolvedValue(session)
    vi.mocked(createAgentRun).mockResolvedValue(run)
    vi.mocked(getAgentRun).mockResolvedValue(run)
    vi.mocked(getAgentAction).mockResolvedValue(pendingAction)
    vi.mocked(listAgentRunEvents).mockResolvedValue({
      items: [createdEvent],
      after_sequence: 0,
      next_after_sequence: 1,
      has_more: false,
    })
    vi.mocked(listAgentSessionMessages).mockResolvedValue({
      items: [],
      after_sequence: 0,
      next_after_sequence: 0,
      has_more: false,
    })
  })

  afterEach(() => {
    vi.unstubAllGlobals()
  })

  it('keeps the composer closed for a role without agent.run', async () => {
    renderPage(false)

    const input = screen.getByLabelText('任务描述')
    expect(input).toBeDisabled()
    expect(input).toHaveAttribute(
      'placeholder',
      expect.stringContaining('没有 Agent 运行权限'),
    )
    expect(
      screen.getByRole('button', { name: '发起任务' }),
    ).toBeDisabled()
    await waitFor(() => expect(getHealth).toHaveBeenCalled())
    expect(createAgentSession).not.toHaveBeenCalled()
  })

  it('opens the composer for a role with agent.run but blocks an empty submit', async () => {
    renderPage(true)

    const input = screen.getByLabelText('任务描述')
    expect(input).toBeEnabled()
    // An empty draft must not reach the server.
    expect(screen.getByRole('button', { name: '发起任务' })).toBeDisabled()
  })

  it('creates a session and a run, then renders the real event timeline', async () => {
    const user = userEvent.setup()
    renderPage(true)

    const timeline = await startRun(user)

    await waitFor(() => expect(createAgentRun).toHaveBeenCalledTimes(1))
    expect(createAgentSession).toHaveBeenCalledTimes(1)

    const [sessionId, input, idempotencyKey] = vi.mocked(createAgentRun).mock.calls[0]
    expect(sessionId).toBe('sess_1')
    expect(input).toMatchObject({
      workflow_name: 'job_research',
      workflow_version: '1',
      purpose: '梳理岗位要求',
      user_message: '梳理岗位要求',
    })
    expect(idempotencyKey).toMatch(/^artifex-run-/)

    expect(within(timeline).getByText('排队中')).toBeInTheDocument()
    expect(await within(timeline).findByText('运行已创建')).toBeInTheDocument()
    // The draft is cleared only after the server accepted the run.
    expect(screen.getByLabelText('任务描述')).toHaveValue('')
    expect(screen.getByLabelText('任务描述')).toBeDisabled()
    expect(screen.getByRole('button', { name: '发起 Agent 任务' })).toBeDisabled()
  })

  it('opens the event stream for the workspace before any run exists', async () => {
    renderPage(true, 'ws_1')

    await waitFor(() => expect(MockWebSocket.instances).toHaveLength(1))
    const url = new URL(MockWebSocket.instances[0].url)
    expect(url.protocol).toBe('ws:')
    expect(url.pathname).toBe('/api/v1/agent/events')
    expect(url.searchParams.get('workspace_id')).toBe('ws_1')
    expect(url.searchParams.get('after_sequence')).toBe('0')
  })

  it('renders the question a stream event asks and submits the answer', async () => {
    const user = userEvent.setup()
    renderPage(true, 'ws_1')
    await waitFor(() => expect(MockWebSocket.instances).toHaveLength(1))

    const timeline = await startRun(user)
    MockWebSocket.instances[0].emit(inputRequestedFrame)

    await waitFor(() =>
      expect(within(timeline).getByText('等待补充信息')).toBeInTheDocument(),
    )
    const form = within(timeline).getByRole('form', { name: 'Agent 追问' })
    expect(within(form).getByText('候选人要匹配哪个岗位？')).toBeInTheDocument()

    vi.mocked(submitAgentAnswers).mockResolvedValue({
      ...run,
      status: 'running',
      revision: 3,
    })
    await user.type(within(form).getByRole('textbox'), '软件工程师')
    await user.click(within(form).getByRole('button', { name: /提交回答/ }))

    await waitFor(() => expect(submitAgentAnswers).toHaveBeenCalledTimes(1))
    const [runId, payload, answerKey] = vi.mocked(submitAgentAnswers).mock.calls[0]
    expect(runId).toBe('run_1')
    expect(payload).toEqual({
      pending_input_id: 'agin_1',
      pending_input_version: 1,
      expected_checkpoint_version: 4,
      answers: { target_job: '软件工程师' },
    })
    expect(answerKey).toMatch(/^artifex-answer-/)
  })

  it('updates the timeline with the current work described by real progress events', async () => {
    const user = userEvent.setup()
    renderPage(true, 'ws_1')
    await waitFor(() => expect(MockWebSocket.instances).toHaveLength(1))

    const timeline = await startRun(user)
    MockWebSocket.instances[0].emit({
      type: 'agent.event',
      schema_version: 'artifex-agent-stream/1.0',
      event: {
        event_id: 'agevt_progress',
        stream_sequence: 1_002,
        session_id: 'sess_1',
        run_id: 'run_1',
        run_sequence: 2,
        event_type: 'run.progress',
        run: {
          run_id: 'run_1',
          session_id: 'sess_1',
          status: 'running',
          revision: 2,
          last_event_sequence: 2,
        },
        message: null,
        payload: {
          phase: 'planning',
          summary: '已找到 1 个匹配的数据源，正在准备岗位描述导入',
        },
        occurred_at: '2026-08-14T00:01:00Z',
      },
    })

    expect(
      await within(timeline).findByText('已找到 1 个匹配的数据源，正在准备岗位描述导入'),
    ).toBeInTheDocument()
    expect(within(timeline).queryByText('运行进度更新')).not.toBeInTheDocument()
  })

  it('restores a deep-linked Run from the real Run, event and message APIs', async () => {
    vi.mocked(getAgentRun).mockResolvedValue({ ...run, status: 'paused' })
    renderPage(true, 'ws_1', 'run_1')

    const timeline = await screen.findByRole('region', { name: 'Agent 运行' })
    expect(within(timeline).getByText('已暂停')).toBeInTheDocument()
    expect(getAgentRun).toHaveBeenCalledWith('run_1', expect.any(AbortSignal))
    expect(listAgentRunEvents).toHaveBeenCalledWith('run_1', expect.objectContaining({
      afterSequence: 0,
      limit: 200,
    }))
    expect(listAgentSessionMessages).toHaveBeenCalledWith(
      'sess_1',
      expect.objectContaining({ afterSequence: 0, limit: 200 }),
    )
    expect(screen.getByLabelText('任务描述')).toBeDisabled()
  })

  it('loads the server-safe Action summary and submits a bound approval', async () => {
    const user = userEvent.setup()
    renderPage(true, 'ws_1')
    await waitFor(() => expect(MockWebSocket.instances).toHaveLength(1))
    const timeline = await startRun(user)

    MockWebSocket.instances[0].emit(actionRequestedFrame)
    expect(await within(timeline).findByText('确认 Agent 即将执行的操作')).toBeInTheDocument()
    expect(within(timeline).getByText('创建人岗匹配分析')).toBeInTheDocument()
    expect(within(timeline).getByText('resume_1')).toBeInTheDocument()

    vi.mocked(decideAgentAction).mockResolvedValue({
      ...pendingAction,
      status: 'approved',
      current_decision_id: 'decision_1',
      current_decision_source: 'human',
      current_decision_outcome: 'approve',
    })
    vi.mocked(getAgentRun).mockResolvedValue({
      ...run,
      status: 'queued',
      revision: 4,
      pending_action_id: null,
      pending_action_version: null,
    })
    await user.type(within(timeline).getByPlaceholderText('记录批准或拒绝的原因'), '摘要正确')
    await user.click(within(timeline).getByRole('button', { name: /批准并继续/ }))

    await waitFor(() => expect(decideAgentAction).toHaveBeenCalledTimes(1))
    const [actionId, payload, idempotencyKey] = vi.mocked(decideAgentAction).mock.calls[0]
    expect(actionId).toBe('action_1')
    expect(payload).toEqual({
      outcome: 'approve',
      expected_action_digest: 'a'.repeat(64),
      expected_action_version: 1,
      reason: '摘要正确',
    })
    expect(idempotencyKey).toMatch(/^artifex-decision-/)
    expect(await within(timeline).findByText(/该操作已批准/)).toBeInTheDocument()
  })

  it('refuses to submit an empty answer', async () => {
    const user = userEvent.setup()
    renderPage(true, 'ws_1')
    await waitFor(() => expect(MockWebSocket.instances).toHaveLength(1))

    const timeline = await startRun(user)
    MockWebSocket.instances[0].emit(inputRequestedFrame)

    const form = await within(timeline).findByRole('form', { name: 'Agent 追问' })
    await user.click(within(form).getByRole('button', { name: /提交回答/ }))

    expect(await within(form).findByText('请先回答该问题')).toBeInTheDocument()
    expect(submitAgentAnswers).not.toHaveBeenCalled()
  })

  it('warns that the page is stale once the stream gives up', async () => {
    const user = userEvent.setup()
    renderPage(true, 'ws_1')
    await waitFor(() => expect(MockWebSocket.instances).toHaveLength(1))

    const timeline = await startRun(user)
    act(() => {
      MockWebSocket.instances[0].onclose?.({ code: 4403 })
    })

    expect(
      await within(timeline).findByText(/当前角色无权订阅该工作区的事件/),
    ).toBeInTheDocument()
  })

  it('surfaces a server refusal instead of pretending the run started', async () => {
    const user = userEvent.setup()
    vi.mocked(createAgentSession).mockRejectedValue(
      Object.assign(new Error('Agent 暂停接收新的 Run'), {
        name: 'ApiRequestError',
        status: 503,
        code: 'AGENT_RUNS_UNAVAILABLE',
      }),
    )

    renderPage(true)
    await user.type(screen.getByLabelText('任务描述'), '梳理岗位要求')
    await user.click(screen.getByRole('button', { name: '发起任务' }))

    expect(await screen.findByRole('alert')).toHaveTextContent(
      'Agent 暂停接收新的 Run',
    )
    expect(
      screen.queryByRole('region', { name: 'Agent 运行' }),
    ).not.toBeInTheDocument()
  })

  it('only offers the controls the run status actually allows', async () => {
    const user = userEvent.setup()
    renderPage(true)

    const timeline = await startRun(user)
    // queued: pause and cancel are live, resume is not.
    expect(within(timeline).getByRole('button', { name: /暂停/ })).toBeEnabled()
    expect(within(timeline).getByRole('button', { name: /恢复/ })).toBeDisabled()
    expect(within(timeline).getByRole('button', { name: /取消/ })).toBeEnabled()

    vi.mocked(pauseAgentRun).mockResolvedValue({ ...run, status: 'paused' })
    await user.click(within(timeline).getByRole('button', { name: /暂停/ }))

    await waitFor(() =>
      expect(within(timeline).getByText('已暂停')).toBeInTheDocument(),
    )
    // The server rejects a control call without an idempotency key.
    expect(vi.mocked(pauseAgentRun).mock.calls[0][1]).toMatch(/^artifex-control-/)
    expect(within(timeline).getByRole('button', { name: /恢复/ })).toBeEnabled()
    expect(within(timeline).getByRole('button', { name: /暂停/ })).toBeDisabled()
  })

  it('reports the terminal reason once the run is cancelled', async () => {
    const user = userEvent.setup()
    renderPage(true)

    const timeline = await startRun(user)
    vi.mocked(cancelAgentRun).mockResolvedValue({
      ...run,
      status: 'cancelled',
      terminal_reason: 'cancelled_by_user',
    })
    await user.click(within(timeline).getByRole('button', { name: /取消/ }))

    await waitFor(() =>
      expect(within(timeline).getByText('已取消')).toBeInTheDocument(),
    )
    expect(
      within(timeline).getByText(/结束原因：cancelled_by_user/),
    ).toBeInTheDocument()
    expect(within(timeline).getByRole('button', { name: /取消/ })).toBeDisabled()
  })
})
