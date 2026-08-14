import { render, screen, waitFor, within } from '@testing-library/react'
import userEvent from '@testing-library/user-event'
import { beforeEach, describe, expect, it, vi } from 'vitest'

import { TaskWorkbenchPage } from './TaskWorkbenchPage'
import {
  cancelAgentRun,
  createAgentRun,
  createAgentSession,
  listAgentRunEvents,
  pauseAgentRun,
} from '../agent/api'
import { getHealth } from '../health/api'
import { getImportTasks } from '../imports/api'

vi.mock('../agent/api', async () => {
  const actual = await vi.importActual<typeof import('../agent/api')>('../agent/api')
  return {
    ...actual,
    createAgentSession: vi.fn(),
    createAgentRun: vi.fn(),
    getAgentRun: vi.fn(),
    listAgentRunEvents: vi.fn(),
    pauseAgentRun: vi.fn(),
    resumeAgentRun: vi.fn(),
    cancelAgentRun: vi.fn(),
  }
})

vi.mock('../health/api', () => ({ getHealth: vi.fn() }))
vi.mock('../imports/api', () => ({ getImportTasks: vi.fn() }))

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
  status: 'queued' as const,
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
  event_type: 'run.created',
  payload: {},
  created_at: '2026-08-14T00:00:00Z',
}

function renderPage(canRunAgent: boolean) {
  return render(
    <TaskWorkbenchPage canRunAgent={canRunAgent} onNavigate={vi.fn()} />,
  )
}

describe('TaskWorkbenchPage', () => {
  beforeEach(() => {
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
    vi.mocked(listAgentRunEvents).mockResolvedValue({
      items: [createdEvent],
      after_sequence: 0,
      next_after_sequence: 1,
      has_more: false,
    })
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

    await user.type(screen.getByLabelText('任务描述'), '梳理岗位要求')
    await user.click(screen.getByRole('button', { name: '发起任务' }))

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

    const timeline = await screen.findByRole('region', { name: 'Agent 运行' })
    expect(within(timeline).getByText('排队中')).toBeInTheDocument()
    expect(await within(timeline).findByText('运行已创建')).toBeInTheDocument()
    // The draft is cleared only after the server accepted the run.
    expect(screen.getByLabelText('任务描述')).toHaveValue('')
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

    await user.type(screen.getByLabelText('任务描述'), '梳理岗位要求')
    await user.click(screen.getByRole('button', { name: '发起任务' }))

    const timeline = await screen.findByRole('region', { name: 'Agent 运行' })
    // queued: pause and cancel are live, resume is not.
    expect(within(timeline).getByRole('button', { name: /暂停/ })).toBeEnabled()
    expect(within(timeline).getByRole('button', { name: /恢复/ })).toBeDisabled()
    expect(within(timeline).getByRole('button', { name: /取消/ })).toBeEnabled()

    vi.mocked(pauseAgentRun).mockResolvedValue({ ...run, status: 'paused' })
    await user.click(within(timeline).getByRole('button', { name: /暂停/ }))

    await waitFor(() =>
      expect(within(timeline).getByText('已暂停')).toBeInTheDocument(),
    )
    expect(within(timeline).getByRole('button', { name: /恢复/ })).toBeEnabled()
    expect(within(timeline).getByRole('button', { name: /暂停/ })).toBeDisabled()
  })

  it('reports the terminal reason once the run is cancelled', async () => {
    const user = userEvent.setup()
    renderPage(true)

    await user.type(screen.getByLabelText('任务描述'), '梳理岗位要求')
    await user.click(screen.getByRole('button', { name: '发起任务' }))

    const timeline = await screen.findByRole('region', { name: 'Agent 运行' })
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
