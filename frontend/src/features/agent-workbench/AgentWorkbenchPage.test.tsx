import {
  act,
  fireEvent,
  render,
  screen,
  waitFor,
  within,
} from '@testing-library/react'
import userEvent from '@testing-library/user-event'
import {
  afterAll,
  afterEach,
  beforeAll,
  beforeEach,
  describe,
  expect,
  it,
  vi,
} from 'vitest'
import { readFileSync } from 'node:fs'

import { AgentWorkbenchPage } from './AgentWorkbenchPage'
import { ApiRequestError } from '../../api/client'
import type {
  AgentConfigurationCapabilities,
  AgentModelOption,
  AgentSessionConfiguration,
  AgentSessionConfigurationInput,
} from '../agent/types'
import {
  archiveAgentSession,
  cancelAgentRun,
  createAgentRun,
  createAgentSession,
  getAgentAction,
  getAgentConfiguration,
  getAgentRun,
  getAgentRuntimeReadiness,
  getAgentNotificationDeliveryCapabilities,
  getAgentWorkbenchPreferences,
  getAgentSessionConfiguration,
  listAgentNotifications,
  listAgentRunEvents,
  listAgentSessionMessages,
  listAgentSessions,
  markAgentNotificationRead,
  pinAgentSession,
  submitAgentAnswers,
  updateAgentSessionConfiguration,
  updateAgentWorkbenchPreferences,
  unarchiveAgentSession,
  unpinAgentSession,
} from '../agent/api'

vi.mock('../agent/api', async () => {
  const actual = await vi.importActual<typeof import('../agent/api')>('../agent/api')
  return {
    ...actual,
    createAgentSession: vi.fn(),
    archiveAgentSession: vi.fn(),
    createAgentRun: vi.fn(),
    decideAgentAction: vi.fn(),
    getAgentAction: vi.fn(),
    getAgentConfiguration: vi.fn(),
    getAgentRun: vi.fn(),
    getAgentRuntimeReadiness: vi.fn(),
    getAgentNotificationDeliveryCapabilities: vi.fn(),
    getAgentWorkbenchPreferences: vi.fn(),
    getAgentSessionConfiguration: vi.fn(),
    listAgentRunEvents: vi.fn(),
    listAgentSessionMessages: vi.fn(),
    listAgentSessions: vi.fn(),
    listAgentNotifications: vi.fn(),
    listAgentWorkspaceEvents: vi.fn(),
    submitAgentAnswers: vi.fn(),
    pauseAgentRun: vi.fn(),
    resumeAgentRun: vi.fn(),
    cancelAgentRun: vi.fn(),
    markAgentNotificationRead: vi.fn(),
    pinAgentSession: vi.fn(),
    unarchiveAgentSession: vi.fn(),
    unpinAgentSession: vi.fn(),
    updateAgentSessionConfiguration: vi.fn(),
    updateAgentWorkbenchPreferences: vi.fn(),
  }
})

const showModalDescriptor = Object.getOwnPropertyDescriptor(
  HTMLDialogElement.prototype,
  'showModal',
)
const closeDescriptor = Object.getOwnPropertyDescriptor(
  HTMLDialogElement.prototype,
  'close',
)

beforeAll(() => {
  Object.defineProperty(HTMLDialogElement.prototype, 'showModal', {
    configurable: true,
    value(this: HTMLDialogElement) {
      this.setAttribute('open', '')
    },
  })
  Object.defineProperty(HTMLDialogElement.prototype, 'close', {
    configurable: true,
    value(this: HTMLDialogElement) {
      this.removeAttribute('open')
    },
  })
})

afterAll(() => {
  if (showModalDescriptor) {
    Object.defineProperty(HTMLDialogElement.prototype, 'showModal', showModalDescriptor)
  } else {
    Reflect.deleteProperty(HTMLDialogElement.prototype, 'showModal')
  }
  if (closeDescriptor) {
    Object.defineProperty(HTMLDialogElement.prototype, 'close', closeDescriptor)
  } else {
    Reflect.deleteProperty(HTMLDialogElement.prototype, 'close')
  }
})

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

const budgetUsage = {
  turns: 1,
  llm_requests: 1,
  input_tokens: 100,
  output_tokens: 20,
  tool_calls: 2,
}

const runSummary = {
  run_id: 'run_1',
  session_id: 'sess_1',
  workflow_name: 'agent_chat',
  workflow_version: '1',
  purpose: '发现新兴岗位',
  status: 'running' as const,
  last_event_sequence: 2,
  budget_usage: budgetUsage,
  terminal_reason: null,
  error_code: null,
  started_at: '2026-08-14T00:00:00Z',
  finished_at: null,
  created_at: '2026-08-14T00:00:00Z',
  updated_at: '2026-08-14T00:00:00Z',
}

const sessionSummary = {
  session_id: 'sess_1',
  workspace_id: 'ws_1',
  created_by_actor_id: 'usr_1',
  title: '发现新兴岗位 · AI 方向',
  run_count: 1,
  active_run_count: 1,
  latest_run: runSummary,
  created_at: '2026-08-14T00:00:00Z',
  updated_at: '2026-08-14T00:00:00Z',
}

const run = {
  run_id: 'run_1',
  session_id: 'sess_1',
  supervision_session_id: 'sup_1',
  workspace_id: 'ws_1',
  created_by_actor_id: 'usr_1',
  workflow_name: 'agent_chat',
  workflow_version: '1',
  purpose: '发现新兴岗位',
  requested_mode: 'ask_me' as const,
  effective_mode: 'ask_me' as const,
  requested_reasoning_effort: null,
  effective_reasoning_effort: null,
  status: 'running' as const,
  revision: 1,
  command_sequence: 0,
  last_event_sequence: 2,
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
  budget_usage: budgetUsage,
  terminal_reason: null,
  error_code: null,
  created_at: '2026-08-14T00:00:00Z',
  updated_at: '2026-08-14T00:00:00Z',
}

const completedRun = {
  ...run,
  status: 'completed' as const,
  terminal_reason: null,
}

const newSession = {
  session_id: 'sess_new',
  workspace_id: 'ws_1',
  created_by_actor_id: 'usr_1',
  title: null,
  created_at: '2026-08-14T00:00:00Z',
  updated_at: '2026-08-14T00:00:00Z',
}

const defaultConfiguration: AgentSessionConfigurationInput = {
  model: 'model_alpha',
  reasoning_effort: null,
  permission_mode: 'ask_me',
  approval_policy: 'always_ask',
}

const availableModels: AgentModelOption[] = [
  {
    id: 'model_alpha',
    label: 'Alpha 模型',
    supported_reasoning_efforts: ['minimal', 'low', 'medium', 'high'],
  },
  {
    id: 'model_beta',
    label: 'Beta 模型',
    supported_reasoning_efforts: ['low'],
  },
]

function workspaceConfiguration(
  configuration: AgentSessionConfigurationInput = defaultConfiguration,
): AgentConfigurationCapabilities {
  return {
    default_configuration: configuration,
    available_models: availableModels,
    permission_modes: ['ask_me'],
    approval_policies: ['always_ask'],
  }
}

function sessionConfiguration(
  revision = 1,
  configuration: AgentSessionConfigurationInput = defaultConfiguration,
): AgentSessionConfiguration {
  return {
    ...workspaceConfiguration(configuration),
    session_id: 'sess_1',
    revision,
    configuration,
    updated_at: '2026-08-14T00:00:00Z',
  }
}

const toolCalledEvent = {
  event_id: 'evt_1',
  run_id: 'run_1',
  sequence: 1,
  stream_sequence: 1001,
  event_type: 'run.tool_called' as const,
  payload: {
    call_id: 'call_1',
    tool_name: 'jobs.search',
    tool_version: '1',
    status: 'started',
    risk_level: 1,
    input_digest: 'a'.repeat(64),
  },
  created_at: '2026-08-14T00:00:00.000Z',
}

const toolResultEvent = {
  event_id: 'evt_2',
  run_id: 'run_1',
  sequence: 2,
  stream_sequence: 1002,
  event_type: 'run.tool_result' as const,
  payload: {
    call_id: 'call_1',
    tool_name: 'jobs.search',
    status: 'succeeded',
    result_keys: ['items', 'total'],
    output_digest: 'b'.repeat(64),
    summary: '检索到 12 条岗位',
  },
  created_at: '2026-08-14T00:00:01.500Z',
}

function userMessage(text: string, overrides: Record<string, unknown> = {}) {
  return {
    message_id: 'msg_1',
    session_id: 'sess_1',
    run_id: 'run_1',
    sequence: 1,
    role: 'user' as const,
    message_type: 'user_message' as const,
    content_schema_version: '1',
    content: { text },
    pending_input_id: null,
    created_at: '2026-08-14T00:00:00Z',
    ...overrides,
  }
}

function assistantMessage(text: string, overrides: Record<string, unknown> = {}) {
  return {
    message_id: 'msg_2',
    session_id: 'sess_1',
    run_id: 'run_1',
    sequence: 2,
    role: 'assistant' as const,
    message_type: 'assistant_message' as const,
    content_schema_version: '1',
    content: { text },
    pending_input_id: null,
    created_at: '2026-08-14T00:00:03Z',
    ...overrides,
  }
}

function inputRequestMessage(
  overrides: Record<string, unknown> = {},
) {
  return {
    message_id: 'msg_q',
    session_id: 'sess_1',
    run_id: 'run_1',
    sequence: 3,
    role: 'assistant' as const,
    message_type: 'input_request' as const,
    content_schema_version: '1',
    content: {
      pending_input_version: 1,
      checkpoint_version: 3,
      questions: [
        {
          question_id: 'q1',
          prompt: '要按哪个城市统计？',
          options: ['北京', '上海'],
        },
      ],
    },
    pending_input_id: 'agin_1',
    created_at: '2026-08-14T00:00:04Z',
    ...overrides,
  }
}

function actionProjection(
  overrides: Partial<Record<string, unknown>> = {},
): Record<string, unknown> {
  return {
    action_id: 'agact_1',
    run_id: 'run_1',
    invocation_id: 'aginv_1',
    tool_name: 'graphs.generate_job',
    tool_version: '1',
    action_version: 1,
    action_digest: 'd'.repeat(64),
    input_digest: 'e'.repeat(64),
    risk_level: 2,
    status: 'waiting_decision',
    summary: {},
    current_decision_id: null,
    current_decision_source: null,
    current_decision_outcome: null,
    created_at: '2026-08-14T00:00:00Z',
    updated_at: '2026-08-14T00:00:00Z',
    ...overrides,
  }
}

function streamFrame(
  eventType: string,
  streamSequence: number,
  payload: Record<string, unknown>,
  runStatus: string,
  message: Record<string, unknown> | null = null,
): Record<string, unknown> {
  return {
    type: 'agent.event',
    event: {
      event_id: `evt_ws_${streamSequence}`,
      stream_sequence: streamSequence,
      session_id: 'sess_1',
      run_id: 'run_1',
      run_sequence: streamSequence,
      event_type: eventType,
      run: {
        run_id: 'run_1',
        session_id: 'sess_1',
        status: runStatus,
        revision: streamSequence,
        last_event_sequence: streamSequence,
      },
      message,
      payload,
      occurred_at: '2026-08-14T00:00:05Z',
    },
  }
}

function mockedFn<T extends (...args: never[]) => unknown>(fn: T) {
  return vi.mocked(fn)
}

function emptyMessagePage() {
  return {
    items: [],
    after_sequence: 0,
    next_after_sequence: 0,
    has_more: false,
  }
}

beforeEach(() => {
  vi.stubGlobal('WebSocket', MockWebSocket as unknown as typeof WebSocket)
  MockWebSocket.instances = []
  window.localStorage.clear()
  mockedFn(listAgentSessions).mockResolvedValue({
    items: [sessionSummary],
    next_cursor: null,
    has_more: false,
  })
  mockedFn(getAgentRuntimeReadiness).mockResolvedValue({
    accepts_runs: true,
    missing_components: [],
    checked_at: '2026-08-14T00:00:00Z',
    backend_version: '0.1.0',
    node: 'test-node',
    components: [
      {
        component: 'agent_worker',
        ready: true,
        checked_at: '2026-08-14T00:00:00Z',
        version: '0.1.0',
        reason_code: null,
        detail: null,
      },
      {
        component: 'postgres_checkpointer',
        ready: true,
        checked_at: '2026-08-14T00:00:00Z',
        version: 'schema-1.0',
        reason_code: null,
        detail: null,
      },
      {
        component: 'run_lease',
        ready: true,
        checked_at: '2026-08-14T00:00:00Z',
        version: 'schema-1.0',
        reason_code: null,
        detail: null,
      },
    ],
  })
  mockedFn(pinAgentSession).mockResolvedValue({
    ...newSession,
    session_id: 'sess_1',
    pinned_at: '2026-09-02T00:00:00Z',
    archived_at: null,
  })
  mockedFn(unpinAgentSession).mockResolvedValue({
    ...newSession,
    session_id: 'sess_1',
    pinned_at: null,
    archived_at: null,
  })
  mockedFn(archiveAgentSession).mockResolvedValue({
    ...newSession,
    session_id: 'sess_1',
    pinned_at: null,
    archived_at: '2026-09-02T00:00:00Z',
  })
  mockedFn(unarchiveAgentSession).mockResolvedValue({
    ...newSession,
    session_id: 'sess_1',
    pinned_at: null,
    archived_at: null,
  })
  mockedFn(getAgentNotificationDeliveryCapabilities).mockResolvedValue({
    web_push_enabled: false,
    web_push_public_key: null,
    email_enabled: false,
  })
  mockedFn(getAgentWorkbenchPreferences).mockResolvedValue({
    revision: 1,
    notifications: {
      desktop: false,
      web_push: false,
      email: false,
      sound: false,
      tab_badge: true,
      waiting_input: true,
      waiting_approval: true,
      completed: true,
      failed: true,
    },
    context: { history_enabled: true, history_retention_days: 90 },
    updated_at: null,
  })
  mockedFn(updateAgentWorkbenchPreferences).mockImplementation(async (input) => ({
    revision: input.expected_revision + 1,
    notifications: input.notifications,
    context: input.context,
    updated_at: '2026-08-14T00:00:01Z',
  }))
  mockedFn(listAgentNotifications).mockResolvedValue({
    items: [],
    unread_count: 0,
  })
  mockedFn(markAgentNotificationRead).mockImplementation(async (notificationId) => ({
    notification_id: notificationId,
    run_id: 'run_1',
    session_id: 'sess_1',
    kind: 'completed',
    source_event_sequence: 3,
    title: '运行已完成',
    body: 'Agent 已完成本次任务。',
    read_at: '2026-08-14T00:00:02Z',
    created_at: '2026-08-14T00:00:01Z',
  }))
  mockedFn(getAgentConfiguration).mockResolvedValue(workspaceConfiguration())
  mockedFn(getAgentSessionConfiguration).mockResolvedValue(
    sessionConfiguration(),
  )
  mockedFn(updateAgentSessionConfiguration).mockResolvedValue(
    sessionConfiguration(2),
  )
  mockedFn(listAgentRunEvents).mockResolvedValue({
    items: [],
    after_sequence: 0,
    next_after_sequence: 0,
    has_more: false,
  })
  mockedFn(listAgentSessionMessages).mockResolvedValue(emptyMessagePage())
})

afterEach(() => {
  vi.unstubAllGlobals()
})

function renderPage(overrides: Record<string, unknown> = {}) {
  return render(<AgentWorkbenchPage canRunAgent workspaceId="ws_1" {...overrides} />)
}

describe('通知轮询', () => {
  it('一轮只呈现最新一条并只把它标记已读，其余留在未读队列', async () => {
    renderPage()
    await screen.findByRole('button', { name: /发现新兴岗位 · AI 方向/ })
    await act(async () => {})

    const base = {
      session_id: 'sess_1',
      kind: 'completed' as const,
      read_at: null,
    }
    mockedFn(listAgentNotifications).mockResolvedValueOnce({
      items: [
        {
          ...base,
          notification_id: 'ntf_2',
          run_id: 'run_9',
          source_event_sequence: 5,
          title: '第二条运行完成',
          body: '最新的一条。',
          created_at: '2026-08-14T00:00:05Z',
        },
        {
          ...base,
          notification_id: 'ntf_1',
          run_id: 'run_8',
          source_event_sequence: 3,
          title: '第一条运行完成',
          body: '更早的一条。',
          created_at: '2026-08-14T00:00:01Z',
        },
      ],
      unread_count: 2,
    })
    // 切回前台立即补一轮，而不是再叠加一条 30 秒定时链
    act(() => {
      document.dispatchEvent(new Event('visibilitychange'))
    })

    await waitFor(() =>
      expect(markAgentNotificationRead).toHaveBeenCalledWith('ntf_2'),
    )
    expect(await screen.findByText(/第二条运行完成/)).toBeInTheDocument()
    // 更早的那条不能被顺手标成已读后丢掉，要留给下一轮呈现。
    expect(markAgentNotificationRead).toHaveBeenCalledTimes(1)
    expect(markAgentNotificationRead).not.toHaveBeenCalledWith('ntf_1')
  })
})

describe('对话列表', () => {
  it('在工作区树中渲染真实会话列表', async () => {
    renderPage()

    expect(
      await screen.findByRole('button', { name: /发现新兴岗位 · AI 方向/ }),
    ).toBeInTheDocument()
    expect(screen.getByRole('treeitem', { expanded: true })).toBeInTheDocument()
    expect(listAgentSessions).toHaveBeenCalledWith(
      expect.objectContaining({ limit: 30 }),
    )
  })

  it('对话列表失败时给出可重试的错误态，不静默降级', async () => {
    mockedFn(listAgentSessions).mockRejectedValueOnce(new Error('后端不可用'))
    renderPage()

    expect(await screen.findByText('对话列表读取失败')).toBeInTheDocument()
    expect(screen.getByRole('button', { name: '重试' })).toBeInTheDocument()
  })

  it('没有 agent.run 权限时禁用新建对话与输入框', async () => {
    renderPage({ canRunAgent: false })

    await screen.findByRole('button', { name: /发现新兴岗位 · AI 方向/ })
    expect(
      screen.getByRole('button', { name: '新建对话', hidden: true }),
    ).toBeDisabled()
    expect(screen.getByLabelText('指令输入')).toBeDisabled()
  })

  it('在会话行旁边置顶聊天，并立即更新按钮状态', async () => {
    const user = userEvent.setup()
    renderPage()

    const pin = await screen.findByRole('button', { name: '置顶聊天' })
    await user.click(pin)

    expect(pinAgentSession).toHaveBeenCalledWith('sess_1')
    expect(await screen.findByRole('button', { name: '取消置顶' })).toBeInTheDocument()
  })

  it('可切换到已归档聊天列表', async () => {
    const user = userEvent.setup()
    renderPage()

    await user.click(await screen.findByRole('button', { name: '查看已归档对话' }))

    await waitFor(() => expect(listAgentSessions).toHaveBeenCalledWith(
      expect.objectContaining({ archived: true, limit: 30 }),
    ))
    expect(screen.getByRole('button', { name: '返回最近对话' })).toBeInTheDocument()
  })

  it('归档已结束的聊天后从当前列表移除', async () => {
    const user = userEvent.setup()
    mockedFn(listAgentSessions).mockResolvedValue({
      items: [{
        ...sessionSummary,
        active_run_count: 0,
        latest_run: { ...runSummary, status: 'completed' },
        pinned_at: null,
        archived_at: null,
      }],
      next_cursor: null,
      has_more: false,
    })
    renderPage()

    await user.click(await screen.findByRole('button', { name: '归档聊天' }))

    expect(archiveAgentSession).toHaveBeenCalledWith('sess_1')
    await waitFor(() => expect(
      screen.queryByRole('button', { name: /发现新兴岗位 · AI 方向/ }),
    ).not.toBeInTheDocument())
  })
})

describe('工作区隔离', () => {
  it('切换 Workspace 后不会保留或误发上一工作区的 Composer 草稿', async () => {
    const user = userEvent.setup()
    const view = renderPage()
    const composer = await screen.findByLabelText('指令输入')
    await waitFor(() => expect(composer).toBeEnabled())
    await user.type(composer, '工作区一的未发送敏感草稿')
    expect(composer).toHaveValue('工作区一的未发送敏感草稿')

    view.rerender(
      <AgentWorkbenchPage
        canRunAgent
        workspaceId="ws_2"
        initialRunId={null}
      />,
    )

    expect(screen.getByLabelText('指令输入')).toHaveValue('')
    expect(createAgentSession).not.toHaveBeenCalled()
    expect(createAgentRun).not.toHaveBeenCalled()
  })

  it('切换 Workspace 当帧清空旧会话、消息与 HITL，迟到响应和旧 socket 均不污染', async () => {
    const waitingRun = {
      ...run,
      status: 'waiting_input' as const,
      pending_input_id: 'agin_1',
      pending_input_version: 1,
      checkpoint_version: 3,
    }
    mockedFn(getAgentRun).mockResolvedValue(waitingRun)

    type MessagePage = Awaited<ReturnType<typeof listAgentSessionMessages>>
    let resolveOldMessages: (value: MessagePage) => void = () => {}
    const oldMessages = new Promise<MessagePage>((resolve) => {
      resolveOldMessages = resolve
    })
    mockedFn(listAgentSessionMessages).mockImplementationOnce(() => oldMessages)

    const view = renderPage({ initialRunId: 'run_1' })
    await screen.findByRole('button', { name: /发现新兴岗位 · AI 方向/ })
    await waitFor(() => expect(MockWebSocket.instances.length).toBeGreaterThan(0))
    const oldSocket = MockWebSocket.instances[0]

    oldSocket.emit(
      streamFrame(
        'run.progress',
        5100,
        { phase: 'planning' },
        'running',
        userMessage('旧工作区消息'),
      ),
    )
    oldSocket.emit(
      streamFrame(
        'run.input_requested',
        5101,
        { pending_input_id: 'agin_1', pending_input_version: 1 },
        'waiting_input',
        inputRequestMessage(),
      ),
    )
    expect(await screen.findByText('旧工作区消息')).toBeInTheDocument()
    expect(await screen.findByLabelText('Agent 追问')).toBeInTheDocument()

    mockedFn(listAgentSessions).mockResolvedValueOnce({
      items: [],
      next_cursor: null,
      has_more: false,
    })
    view.rerender(
      <AgentWorkbenchPage
        canRunAgent
        workspaceId="ws_2"
        initialRunId={null}
      />,
    )

    // Workspace identity changes during render; stale state is masked before
    // cleanup effects and replacement requests have a chance to finish.
    expect(screen.queryByText('旧工作区消息')).toBeNull()
    expect(screen.queryByLabelText('Agent 追问')).toBeNull()
    expect(
      screen.queryByRole('button', { name: /发现新兴岗位 · AI 方向/ }),
    ).toBeNull()

    await act(async () => {
      resolveOldMessages({
        items: [
          userMessage('迟到的旧消息'),
          inputRequestMessage({ message_id: 'msg_q_late' }),
        ],
        after_sequence: 0,
        next_after_sequence: 3,
        has_more: false,
      })
      await oldMessages
    })
    oldSocket.emit(
      streamFrame(
        'run.input_requested',
        5102,
        { pending_input_id: 'agin_late', pending_input_version: 2 },
        'waiting_input',
        inputRequestMessage({
          message_id: 'msg_q_socket_late',
          pending_input_id: 'agin_late',
        }),
      ),
    )

    await waitFor(() => expect(MockWebSocket.instances.length).toBeGreaterThan(1))
    expect(screen.queryByText('迟到的旧消息')).toBeNull()
    expect(screen.queryByLabelText('Agent 追问')).toBeNull()
    expect(screen.queryByText('要按哪个城市统计？')).toBeNull()
  })
})

describe('工作区入口', () => {
  const workspaces = [
    {
      organization_id: 'org_1',
      organization_name: '人才研究院',
      workspace_id: 'ws_1',
      workspace_name: '岗位研究',
      role: 'owner' as const,
    },
    {
      organization_id: 'org_1',
      organization_name: '人才研究院',
      workspace_id: 'ws_2',
      workspace_name: '产品团队',
      role: 'analyst' as const,
    },
  ]

  it('空白页工作区胶囊打开真实列表并调用现有切换动作', async () => {
    const user = userEvent.setup()
    const onSwitchWorkspace = vi.fn(async () => {})
    renderPage({
      workspaceName: '岗位研究',
      workspaces,
      onSwitchWorkspace,
      onWorkspacesChanged: vi.fn(async () => {}),
    })

    await screen.findByText('今天，想从哪个岗位开始探索？')
    await user.click(
      screen.getByRole('button', { name: '切换工作区，当前：岗位研究' }),
    )
    expect(screen.getByRole('dialog', { name: '工作区' })).toBeInTheDocument()

    await user.click(screen.getByRole('button', { name: /产品团队/ }))
    expect(onSwitchWorkspace).toHaveBeenCalledWith('ws_2')
    await waitFor(() => {
      expect(screen.queryByRole('dialog', { name: '工作区' })).toBeNull()
    })
  })

  it('切换弹窗在当前 Organization 下创建工作区，侧栏不再放重复入口', async () => {
    const user = userEvent.setup()
    renderPage({
      workspaceName: '岗位研究',
      workspaces,
      onSwitchWorkspace: vi.fn(async () => {}),
      onWorkspacesChanged: vi.fn(async () => {}),
    })

    await screen.findByText('今天，想从哪个岗位开始探索？')
    expect(screen.queryByRole('button', { name: '添加工作区' })).toBeNull()

    await user.click(
      screen.getByRole('button', { name: '切换工作区，当前：岗位研究' }),
    )
    await user.click(screen.getByRole('button', { name: '创建新工作区' }))

    expect(screen.getByRole('heading', { name: '新建工作区' })).toBeInTheDocument()
    expect(screen.getByLabelText('工作区名称')).toBeInTheDocument()
    expect(screen.getByText(/在「人才研究院」中创建独立工作区/)).toBeInTheDocument()
    expect(screen.queryByText('创建 Organization')).toBeNull()
    expect(screen.queryByRole('button', { name: '创建组织' })).toBeNull()
  })
})

describe('对话外壳', () => {
  /*
   * 这一页曾经是「三栏工作台」：右侧常驻工件面板、输入框上面一排意图标签、
   * 左栏底部挂着数据源健康度、对话上方还有一条「自动执行 / 逐步确认」开关。
   * 现在只剩对话本身。这条测试盯着那四块不要以任何形式回来——它们回来一次，
   * 这一页就又不是对话了。
   */
  it('不再渲染工件面板、意图标签、数据源页脚与执行模式开关', async () => {
    mockedFn(getAgentRun).mockResolvedValue(run)
    renderPage({ initialRunId: 'run_1' })

    await screen.findByRole('button', { name: /发现新兴岗位 · AI 方向/ })

    expect(screen.queryByText('工件面板')).toBeNull()
    expect(screen.queryByRole('button', { name: '采纳并写入图谱' })).toBeNull()
    expect(screen.queryByRole('button', { name: '新岗位发现' })).toBeNull()
    expect(screen.queryByRole('button', { name: '匹配诊断' })).toBeNull()
    expect(screen.queryByRole('button', { name: '自动执行' })).toBeNull()
    expect(screen.queryByText(/^数据源 \d+ \/ \d+$/)).toBeNull()
  })

  it('空态展示 ARTIFEX 的产品标识、欢迎语与工作区选择，不再显示预览标识', async () => {
    renderPage()

    expect(await screen.findByText('今天，想从哪个岗位开始探索？')).toBeInTheDocument()
    expect(screen.queryByText('预览版')).toBeNull()
    expect(document.querySelector('.dsh-hero__workspace')).toHaveTextContent('当前工作区')
  })

  it('切换侧栏后立即关闭旧状态的提示气泡', async () => {
    const user = userEvent.setup()
    renderPage()
    await screen.findByText('今天，想从哪个岗位开始探索？')

    const toggle = screen.getByRole('button', { name: /^(展开|收起)侧栏$/ })
    await user.hover(toggle)
    expect(await screen.findByRole('tooltip')).toHaveTextContent(/^(展开|收起)侧栏$/)

    await user.click(toggle)
    expect(screen.queryByRole('tooltip')).toBeNull()
  })

  it('英语偏好覆盖 Agent 空态、会话操作、输入区和独立设置', async () => {
    window.localStorage.setItem('artifex:language', 'en-US')
    const user = userEvent.setup()

    renderPage({ workspaceName: 'Role Research' })

    expect(
      await screen.findByText('Which role would you like to explore today?'),
    ).toBeInTheDocument()
    expect(screen.getByRole('button', { name: 'New chat', hidden: true })).toBeInTheDocument()
    expect(screen.getByRole('button', { name: 'Search chats' })).toBeInTheDocument()
    expect(screen.getByLabelText('Prompt input')).toHaveAttribute(
      'placeholder',
      'Describe what you want to build…',
    )

    await user.click(screen.getByRole('button', { name: 'Agent settings' }))
    expect(screen.getByRole('dialog', { name: 'Agent settings' })).toBeInTheDocument()
    expect(screen.getByRole('button', { name: 'Workspace' })).toHaveAttribute('aria-current', 'page')
    expect(screen.getByText('Workspace preferences')).toBeInTheDocument()
    expect(screen.queryByRole('group', { name: 'Theme' })).toBeNull()
  })

  it('Agent 的重点交互统一消费账户强调色令牌', () => {
    const root = 'src/features/agent-workbench'
    const agentTokens = readFileSync(`${root}/styles/tokens.css`, 'utf8')
    const shellStyles = readFileSync(`${root}/shell/shell.css`, 'utf8')
    const settingsStyles = readFileSync(`${root}/settings/settings.css`, 'utf8')
    const composerStyles = readFileSync(`${root}/conversation/composer.css`, 'utf8')

    expect(agentTokens).toContain('--dsw-static-accent-500: var(--accent)')
    expect(shellStyles).toContain('var(--dsw-specific-sidebar-nav-item-active-accent)')
    expect(shellStyles).toContain('var(--dsw-alias-state-business-primary)')
    expect(settingsStyles).toContain('background: var(--dsw-specific-sidebar-nav-item-active-accent)')
    expect(composerStyles).toContain('background: var(--dsw-alias-button-info-fill)')
    expect(composerStyles).toContain('border-color: var(--dsw-alias-state-business-primary)')
  })

  it('Agent 主题直接跟随全站根节点，不维护独立主题入口', async () => {
    const agentTokens = readFileSync(
      'src/features/agent-workbench/styles/tokens.css',
      'utf8',
    )
    expect(agentTokens).toContain(":root[data-theme='dark'] .dsh-root")
    expect(agentTokens).toContain(":root:not([data-theme='light']) .dsh-root")

    const user = userEvent.setup()
    renderPage()
    await screen.findByText('今天，想从哪个岗位开始探索？')
    await user.click(
      screen.getByRole('button', { name: 'Agent 设置', hidden: true }),
    )
    expect(screen.queryByRole('group', { name: '主题' })).toBeNull()
  })

  it('会话搜索点击外部后自动收起并清除隐藏筛选条件', async () => {
    const user = userEvent.setup()
    renderPage()
    await screen.findByText('今天，想从哪个岗位开始探索？')

    await user.click(screen.getByRole('button', { name: '搜索会话' }))
    const search = screen.getByLabelText('搜索会话')
    await user.type(search, '发现')
    expect(screen.getByRole('button', { name: '关闭会话搜索' })).toBeInTheDocument()
    expect(search).toHaveValue('发现')

    await user.click(screen.getByText('今天，想从哪个岗位开始探索？'))

    expect(screen.getByRole('button', { name: '搜索会话' })).toBeInTheDocument()
    expect(search).toHaveValue('')
  })

  it('意图没有了，任务目标就是用户自己那句话', async () => {
    const user = userEvent.setup()
    mockedFn(createAgentSession).mockResolvedValue(newSession)
    mockedFn(createAgentRun).mockResolvedValue(run)
    mockedFn(getAgentRun).mockResolvedValue(run)

    renderPage()
    await screen.findByText('今天，想从哪个岗位开始探索？')

    await user.type(screen.getByLabelText('指令输入'), '比对候选人与算法工程师')
    await user.click(screen.getByRole('button', { name: '发送' }))

    // 一旦开始发送首条消息，欢迎空态立即离场；消息回读或运行状态变化
    // 都不能让它重新覆盖到已经开始的会话上。
    expect(screen.queryByText('今天，想从哪个岗位开始探索？')).toBeNull()

    await waitFor(() => expect(createAgentRun).toHaveBeenCalled())
    expect(screen.queryByText('今天，想从哪个岗位开始探索？')).toBeNull()
    const createInput = mockedFn(createAgentRun).mock.calls[0][1]
    expect(createInput).toMatchObject({
      workflow_name: 'agent_chat',
      workflow_version: '1',
      purpose: '比对候选人与算法工程师',
      user_message: '比对候选人与算法工程师',
    })
    expect(createInput).not.toHaveProperty('budget')
  })

  /*
   * 同 Session 续聊：上一次运行结束后再发一句，必须落在**同一个** session 下面
   * （后端的创建接口本来就是 session 作用域的），而不是每句话开一个新会话——
   * 那样侧栏会被一次对话拆成好几条，历史也接不起来。
   */
  it('运行结束后再发一句，在同一个 Session 下开新 Run', async () => {
    const user = userEvent.setup()
    mockedFn(getAgentRun).mockResolvedValue(completedRun)
    mockedFn(createAgentRun).mockResolvedValue({
      ...completedRun,
      run_id: 'run_2',
    })

    renderPage({ initialRunId: 'run_1' })
    await waitFor(() => expect(getAgentRun).toHaveBeenCalled())

    const composer = screen.getByLabelText('指令输入')
    await waitFor(() => expect(composer).not.toHaveAttribute('readonly'))
    await waitFor(() => expect(composer).toBeEnabled())
    await user.type(composer, '再看看数据工程师')
    const sendButton = screen.getByRole('button', { name: '发送' })
    await waitFor(() => expect(sendButton).toBeEnabled())
    await user.click(sendButton)

    await waitFor(() => expect(createAgentRun).toHaveBeenCalled())
    // 会话已经存在，就不该再建一个。
    expect(createAgentSession).not.toHaveBeenCalled()
    expect(mockedFn(createAgentRun).mock.calls[0][0]).toBe('sess_1')
  })

  it('相同文本在同一个 Session 连续发送会创建不同 Run 与幂等键', async () => {
    const user = userEvent.setup()
    mockedFn(getAgentRun).mockResolvedValue(completedRun)
    mockedFn(createAgentRun)
      .mockResolvedValueOnce({ ...completedRun, run_id: 'run_2', revision: 2 })
      .mockResolvedValueOnce({ ...completedRun, run_id: 'run_3', revision: 3 })

    renderPage({ initialRunId: 'run_1' })
    await waitFor(() => expect(getAgentRun).toHaveBeenCalled())
    const field = screen.getByLabelText('指令输入')
    await waitFor(() => expect(field).not.toHaveAttribute('readonly'))

    await user.type(field, '重复检查这个岗位')
    await user.click(screen.getByRole('button', { name: '发送' }))
    await waitFor(() => expect(createAgentRun).toHaveBeenCalledTimes(1))
    await waitFor(() => expect(field).toHaveValue(''))

    await user.type(field, '重复检查这个岗位')
    await user.click(screen.getByRole('button', { name: '发送' }))
    await waitFor(() => expect(createAgentRun).toHaveBeenCalledTimes(2))

    const calls = mockedFn(createAgentRun).mock.calls
    expect(calls[0][0]).toBe('sess_1')
    expect(calls[1][0]).toBe('sess_1')
    expect(calls[0][1].user_message).toBe(calls[1][1].user_message)
    expect(calls[0][2]).not.toBe(calls[1][2])
    expect(createAgentSession).not.toHaveBeenCalled()
  })

  /*
   * 模型档位是这一页真实的后端参数（CreateAgentRunRequest.reasoning_effort），
   * 不是装饰：选了就要出现在创建载荷里，没选就不带这个字段（交给服务端的
   * 模型 profile 决定，而不是前端替它挑一个默认值）。
   */
  it('输入卡上选的推理档位会进入创建载荷', async () => {
    const user = userEvent.setup()
    mockedFn(createAgentSession).mockResolvedValue(newSession)
    mockedFn(createAgentRun).mockResolvedValue(run)
    mockedFn(getAgentRun).mockResolvedValue(run)

    renderPage()
    await screen.findByText('今天，想从哪个岗位开始探索？')

    await user.click(screen.getByRole('button', { name: /推理档位/ }))
    await user.click(await screen.findByRole('menuitemradio', { name: /^高/ }))

    await user.type(screen.getByLabelText('指令输入'), '分析岗位能力变化')
    await user.click(screen.getByRole('button', { name: '发送' }))

    await waitFor(() => expect(createAgentRun).toHaveBeenCalled())
    expect(mockedFn(createAgentRun).mock.calls[0][1]).toMatchObject({
      reasoning_effort: 'high',
    })
  })

  it('模型默认档位以 null 明确交给服务端解析', async () => {
    const user = userEvent.setup()
    mockedFn(createAgentSession).mockResolvedValue(newSession)
    mockedFn(createAgentRun).mockResolvedValue(run)
    mockedFn(getAgentRun).mockResolvedValue(run)

    renderPage()
    await screen.findByText('今天，想从哪个岗位开始探索？')

    await user.type(screen.getByLabelText('指令输入'), '分析岗位能力变化')
    await user.click(screen.getByRole('button', { name: '发送' }))

    await waitFor(() => expect(createAgentRun).toHaveBeenCalled())
    expect(mockedFn(createAgentRun).mock.calls[0][1]).toMatchObject({
      model: 'model_alpha',
      reasoning_effort: null,
    })
  })

  it('用户与 Agent 的消息渲染成两侧对话，而不是两摞卡片', async () => {
    mockedFn(getAgentRun).mockResolvedValue(run)
    mockedFn(listAgentSessionMessages).mockResolvedValue({
      items: [
        userMessage('梳理近 30 天的新兴岗位'),
        assistantMessage('已整理出 3 个候选岗位。'),
      ],
      after_sequence: 0,
      next_after_sequence: 2,
      has_more: false,
    })

    renderPage({ initialRunId: 'run_1' })

    expect(await screen.findByText('梳理近 30 天的新兴岗位')).toBeInTheDocument()
    expect(screen.getByText('已整理出 3 个候选岗位。')).toBeInTheDocument()
  })

  /*
   * 运行中主按钮是停止，不是灰掉的发送——网页版对话就是这样，而且这里
   * 「停止」有真实后端语义（cancel），不是纯装饰。
   */
  it('运行中主按钮变成停止，点它就取消这次运行', async () => {
    const user = userEvent.setup()
    mockedFn(getAgentRun).mockResolvedValue(run)
    mockedFn(cancelAgentRun).mockResolvedValue(run)

    renderPage({ initialRunId: 'run_1' })

    const stop = await screen.findByRole('button', { name: '停止运行' })
    expect(screen.queryByRole('button', { name: '发送' })).toBeNull()

    await user.click(stop)
    await waitFor(() => expect(cancelAgentRun).toHaveBeenCalled())
  })

  it('暂停与恢复只保留头部图标，不再弹出重复的文字胶囊', async () => {
    const user = userEvent.setup()
    mockedFn(getAgentRun).mockResolvedValue({
      ...run,
      status: 'paused',
      terminal_reason: null,
    })

    renderPage({ initialRunId: 'run_1' })

    const resume = await screen.findByRole('button', { name: '恢复运行' })
    await user.hover(resume)

    expect(screen.queryByRole('tooltip', { name: '恢复运行' })).toBeNull()
    expect(screen.getByRole('button', { name: '暂停运行' })).toBeDisabled()
  })

  it('新建对话回到空态', async () => {
    const user = userEvent.setup()
    mockedFn(getAgentRun).mockResolvedValue(completedRun)
    mockedFn(listAgentSessionMessages).mockResolvedValue({
      items: [userMessage('梳理近 30 天的新兴岗位')],
      after_sequence: 0,
      next_after_sequence: 1,
      has_more: false,
    })

    renderPage({ initialRunId: 'run_1' })
    await screen.findByText('梳理近 30 天的新兴岗位')

    await user.click(
      screen.getByRole('button', { name: '新建对话', hidden: true }),
    )

    expect(await screen.findByText('今天，想从哪个岗位开始探索？')).toBeInTheDocument()
    expect(screen.queryByText('梳理近 30 天的新兴岗位')).toBeNull()
  })
})

describe('输入卡键盘', () => {
  it('常用指令会写入 Composer，但不会自动发送', async () => {
    const user = userEvent.setup()
    renderPage()
    await screen.findByText('今天，想从哪个岗位开始探索？')

    await user.click(screen.getByRole('button', { name: '常用指令' }))
    expect(screen.getByRole('dialog', { name: '常用指令' })).toBeInTheDocument()
    await user.click(screen.getByRole('button', { name: /分析岗位要求/ }))

    expect(screen.getByLabelText('指令输入')).toHaveValue(
      '分析以下岗位的核心职责、必备技能、经验要求和能力层级，并说明判断依据：',
    )
    expect(createAgentSession).not.toHaveBeenCalled()
    expect(createAgentRun).not.toHaveBeenCalled()
    expect(screen.queryByRole('dialog', { name: '常用指令' })).toBeNull()
  })

  /*
   * Enter 发送、Shift+Enter 换行。这两条是这套界面里最高频的手势，
   * 任何一条错了都会天天被踩到。
   */
  it('Enter 发送，Shift+Enter 换行', async () => {
    const user = userEvent.setup()
    mockedFn(createAgentSession).mockResolvedValue(newSession)
    mockedFn(createAgentRun).mockResolvedValue(run)
    mockedFn(getAgentRun).mockResolvedValue(run)

    renderPage()
    await screen.findByText('今天，想从哪个岗位开始探索？')
    const field = screen.getByLabelText('指令输入')

    await user.type(field, '第一行{Shift>}{Enter}{/Shift}第二行')
    expect(createAgentRun).not.toHaveBeenCalled()
    expect(field).toHaveValue('第一行\n第二行')

    await user.type(field, '{Enter}')
    await waitFor(() => expect(createAgentRun).toHaveBeenCalled())
    expect(mockedFn(createAgentRun).mock.calls[0][1]).toMatchObject({
      user_message: '第一行\n第二行',
    })
  })

  /*
   * 中文输入法：回车用来选词。组词态下的 Enter 既不能发送也不能换行，
   * 否则中文用户每打一个词就把半句话发出去一次。
   */
  it('输入法组词中的 Enter 不发送', async () => {
    const user = userEvent.setup()
    mockedFn(createAgentSession).mockResolvedValue(newSession)
    mockedFn(createAgentRun).mockResolvedValue(run)

    renderPage()
    await screen.findByText('今天，想从哪个岗位开始探索？')
    const field = screen.getByLabelText('指令输入')

    await user.type(field, '岗位')
    // user-event 造不出 isComposing 的按键，直接给事件初值：keyCode 229 正是
    // 老引擎在组词时发出的那个信号，也是守卫真正读的三个信号之一。
    fireEvent.compositionStart(field)
    fireEvent.keyDown(field, { key: 'Enter', keyCode: 229 })

    expect(createAgentRun).not.toHaveBeenCalled()

    // 组词结束后同一颗键就该发送了。
    fireEvent.compositionEnd(field)
    await waitFor(() => {
      fireEvent.keyDown(field, { key: 'Enter' })
      expect(createAgentRun).toHaveBeenCalled()
    })
  })

  /*
   * 运行中键盘也让位：这套后端没有队列语义，一个会话同时只接受一个 Run。
   * 让 Enter 亮着、按下去再收一句「当前任务还在运行」是更差的交互——
   * 草稿留在框里，停下之后原样可发。
   */
  it('运行中 Enter 不发送，草稿留在框里', async () => {
    const user = userEvent.setup()
    mockedFn(getAgentRun).mockResolvedValue(run)

    renderPage({ initialRunId: 'run_1' })
    await screen.findByRole('button', { name: '停止运行' })

    const field = screen.getByLabelText('指令输入')
    await waitFor(() => expect(field).not.toHaveAttribute('readonly'))
    await user.type(field, '再顺便看看数据工程师{Enter}')

    expect(createAgentRun).not.toHaveBeenCalled()
    expect(field).toHaveValue('再顺便看看数据工程师')
    // 有草稿也不该冒出一个发不出去的「发送」。
    expect(screen.queryByRole('button', { name: '发送' })).toBeNull()
  })

  it('空草稿的 Enter 什么都不做', async () => {
    const user = userEvent.setup()
    renderPage()
    await screen.findByText('今天，想从哪个岗位开始探索？')

    await user.type(screen.getByLabelText('指令输入'), '{Enter}')
    expect(createAgentSession).not.toHaveBeenCalled()
    expect(createAgentRun).not.toHaveBeenCalled()
  })
})

describe('执行过程', () => {
  it('把 tool_called / tool_result 合成一行可展开的工具调用', async () => {
    const user = userEvent.setup()
    mockedFn(getAgentRun).mockResolvedValue(run)
    mockedFn(listAgentRunEvents).mockResolvedValue({
      items: [toolCalledEvent, toolResultEvent],
      after_sequence: 0,
      next_after_sequence: 2,
      has_more: false,
    })

    renderPage({ initialRunId: 'run_1' })

    // 折叠态只用服务端摘要与耗时。
    expect(await screen.findByText('检索到 12 条岗位')).toBeInTheDocument()
    expect(screen.getByText('岗位检索')).toBeInTheDocument()
    expect(screen.getByText('1.5s')).toBeInTheDocument()

    await user.click(screen.getByRole('button', { name: /岗位检索/ }))

    expect(screen.getByText('jobs.search@1')).toBeInTheDocument()
    expect(screen.getByText('items · total')).toBeInTheDocument()
    expect(screen.getByText(/原始入参与结果正文不出库/)).toBeInTheDocument()
  })

  it('执行过程的一句话来自真实 progress 事件，不显示伪造的步数', async () => {
    mockedFn(getAgentRun).mockResolvedValue(run)
    mockedFn(listAgentRunEvents).mockResolvedValue({
      items: [
        {
          event_id: 'evt_p1',
          run_id: 'run_1',
          sequence: 1,
          stream_sequence: 900,
          event_type: 'run.progress' as const,
          payload: { phase: 'planning', summary: '正在分析你的请求' },
          created_at: '2026-08-14T00:00:00Z',
        },
      ],
      after_sequence: 0,
      next_after_sequence: 1,
      has_more: false,
    })

    renderPage({ initialRunId: 'run_1' })

    // 后端没有 step N/M 的概念；只报服务端自己写的那一句和四个固定阶段的进度。
    expect(
      await screen.findByRole('button', { name: /正在分析你的请求 · 已完成 \d\/4 阶段/ }),
    ).toBeInTheDocument()
    expect(screen.queryByText(/第 \d+ 步/)).toBeNull()
  })

  /*
   * 跑着的时候要看得见它到哪一步；跑完了对话里该显眼的是结论。所以默认展开
   * 与否跟着运行状态，但操作者点过之后以他的选择为准。
   */
  it('运行中默认展开执行过程，结束后默认收起', async () => {
    const user = userEvent.setup()
    mockedFn(getAgentRun).mockResolvedValue(completedRun)
    mockedFn(listAgentRunEvents).mockResolvedValue({
      items: [toolCalledEvent, toolResultEvent],
      after_sequence: 0,
      next_after_sequence: 2,
      has_more: false,
    })

    renderPage({ initialRunId: 'run_1' })

    const head = await screen.findByRole('button', { name: /执行过程/ })
    expect(head).toHaveAttribute('aria-expanded', 'false')
    expect(screen.queryByText('检索到 12 条岗位')).toBeNull()

    await user.click(head)
    expect(screen.getByText('检索到 12 条岗位')).toBeInTheDocument()
  })

  it('WebSocket 断开后给出明确降级提示，不静默停止更新', async () => {
    mockedFn(getAgentRun).mockResolvedValue(run)
    renderPage({ initialRunId: 'run_1' })

    await waitFor(() => expect(MockWebSocket.instances.length).toBeGreaterThan(0))
    const socket = MockWebSocket.instances[0]
    act(() => {
      socket.onclose?.({ code: 4403 })
    })

    expect(await screen.findByRole('alert')).toHaveTextContent(
      /恢复连接前，页面上的状态可能不是最新的/,
    )
  })
})

describe('运行轨迹', () => {
  it('按事件顺序逐条列出，并能按类型筛选', async () => {
    const user = userEvent.setup()
    mockedFn(getAgentRun).mockResolvedValue(run)
    mockedFn(listAgentRunEvents).mockResolvedValue({
      items: [toolCalledEvent, toolResultEvent],
      after_sequence: 0,
      next_after_sequence: 2,
      has_more: false,
    })

    renderPage({ initialRunId: 'run_1' })
    await screen.findByText('检索到 12 条岗位')

    await user.click(screen.getByRole('tab', { name: '运行轨迹' }))

    expect(await screen.findByText('共 2 条事件')).toBeInTheDocument()
    expect(screen.getAllByText('工具')).not.toHaveLength(0)

    // 只留「人工」这一类，两条工具事件都该被筛掉，并且明说筛掉了多少。
    await user.click(screen.getByRole('button', { name: '人工' }))
    expect(await screen.findByText('共 2 条事件 · 已按筛选隐藏 2 条')).toBeInTheDocument()
  })

  it('没有事件时说明轨迹为空，而不是渲染一张空表', async () => {
    const user = userEvent.setup()
    mockedFn(getAgentRun).mockResolvedValue(completedRun)
    mockedFn(listAgentSessionMessages).mockResolvedValue({
      items: [userMessage('检查这次运行')],
      after_sequence: 0,
      next_after_sequence: 1,
      has_more: false,
    })

    renderPage({ initialRunId: 'run_1' })
    await waitFor(() => expect(getAgentRun).toHaveBeenCalled())

    await user.click(screen.getByRole('tab', { name: '运行轨迹' }))
    expect(await screen.findByText(/这次运行还没有事件/)).toBeInTheDocument()
  })
})

describe('运行时就绪', () => {
  /*
   * `_fail_agent_readiness_on_worker_exit` 会在 worker 中途退出时静默把就绪位
   * 翻回 false。此前工作台照常渲染可用的输入框与「新建任务」，用户敲完指令点
   * 发送才拿到 503。现在读取服务端的就绪证明并直接说明缺哪一项。
   */
  it('运行时未就绪时禁用输入区与新建对话，并说明缺失组件', async () => {
    mockedFn(getAgentRuntimeReadiness).mockResolvedValue({
      accepts_runs: false,
      missing_components: ['agent_worker', 'run_lease'],
      checked_at: '2026-08-14T00:00:00Z',
      backend_version: '0.1.0',
      node: 'test-node',
      components: [
        {
          component: 'agent_worker',
          ready: false,
          checked_at: '2026-08-14T00:00:00Z',
          version: '0.1.0',
          reason_code: 'WORKER_STOPPED',
          detail: 'Agent worker 未运行',
        },
        {
          component: 'postgres_checkpointer',
          ready: true,
          checked_at: '2026-08-14T00:00:00Z',
          version: 'schema-1.0',
          reason_code: null,
          detail: null,
        },
        {
          component: 'run_lease',
          ready: false,
          checked_at: '2026-08-14T00:00:00Z',
          version: 'schema-1.0',
          reason_code: 'LEASE_UNAVAILABLE',
          detail: '运行租约不可用',
        },
      ],
    })

    renderPage()

    expect(await screen.findByText('Agent 运行时未就绪')).toBeInTheDocument()
    // 提示同时出现在拦截横幅与输入框占位符上。
    expect(
      screen.getAllByText(/缺少 Agent worker \/ Run 租约/).length,
    ).toBeGreaterThanOrEqual(1)
    const field = screen.getByLabelText('指令输入')
    expect(field).toBeDisabled()
    expect(field).toHaveAttribute(
      'placeholder',
      expect.stringContaining('缺少 Agent worker / Run 租约'),
    )
    expect(
      screen.getByRole('button', { name: '新建对话', hidden: true }),
    ).toBeDisabled()
    expect(screen.getByRole('button', { name: '发送' })).toBeDisabled()
  })

  it('就绪时不渲染任何拦截提示', async () => {
    renderPage()

    await screen.findByText('今天，想从哪个岗位开始探索？')
    expect(screen.queryByText('Agent 运行时未就绪')).not.toBeInTheDocument()
    expect(screen.getByLabelText('指令输入')).toBeEnabled()
  })

  it('就绪读取失败时给出可重试错误，且不冒充「未就绪」把输入区锁死', async () => {
    const user = userEvent.setup()
    mockedFn(getAgentRuntimeReadiness)
      .mockRejectedValueOnce(new Error('网关超时'))
      .mockResolvedValue({
        accepts_runs: true,
        missing_components: [],
        checked_at: '2026-08-14T00:00:00Z',
        backend_version: '0.1.0',
        node: 'test-node',
        components: [
          {
            component: 'agent_worker',
            ready: true,
            checked_at: '2026-08-14T00:00:00Z',
            version: '0.1.0',
            reason_code: null,
            detail: null,
          },
          {
            component: 'postgres_checkpointer',
            ready: true,
            checked_at: '2026-08-14T00:00:00Z',
            version: 'schema-1.0',
            reason_code: null,
            detail: null,
          },
          {
            component: 'run_lease',
            ready: true,
            checked_at: '2026-08-14T00:00:00Z',
            version: 'schema-1.0',
            reason_code: null,
            detail: null,
          },
        ],
      })

    renderPage()

    expect(await screen.findByText('运行时状态读取失败')).toBeInTheDocument()
    // 网络失败不是「运行时已停」的证据；服务端仍会用 503 明确拒绝。
    expect(screen.getByLabelText('指令输入')).toBeEnabled()

    await user.click(screen.getByRole('button', { name: '重新检查' }))

    await waitFor(() =>
      expect(screen.queryByText('运行时状态读取失败')).not.toBeInTheDocument(),
    )
    expect(getAgentRuntimeReadiness).toHaveBeenCalledTimes(2)
  })

  it('任务启动被拒后立即重读就绪证明，并把草稿还给用户', async () => {
    const user = userEvent.setup()
    mockedFn(createAgentSession).mockRejectedValue(
      new ApiRequestError(503, 'AGENT_RUNS_UNAVAILABLE', 'Agent 暂停接收请求'),
    )

    renderPage()
    await screen.findByText('今天，想从哪个岗位开始探索？')
    expect(getAgentRuntimeReadiness).toHaveBeenCalledTimes(1)

    await user.type(screen.getByLabelText('指令输入'), '发现新兴岗位')
    await user.click(screen.getByRole('button', { name: '发送' }))

    await waitFor(() =>
      expect(getAgentRuntimeReadiness).toHaveBeenCalledTimes(2),
    )
    // 发送失败不该顺手把用户刚打的那段话吞掉。
    expect(await screen.findByLabelText('指令输入')).toHaveValue('发现新兴岗位')
  })
})

describe('审批竞态', () => {
  /*
   * 三种边界事件都会触发一次「重读 Action」。这些读取没有顺序保证：批准 A1 后
   * tool_succeeded(A1) 的读取可能晚于 action_requested(A2) 才返回。若让它写入
   * state，审批卡会停在 A1 的「已批准」，而 Run 实际停在 waiting_decision 等
   * A2——按钮全部消失，decideAction 也会以「待审批操作已经变化」拒绝，只能刷新
   * 页面才能恢复。
   */
  it('晚到的旧 Action 重读不得覆盖 Run 正在等待的新 Action', async () => {
    mockedFn(getAgentRun).mockResolvedValue(run)

    let resolveStaleRead: (value: unknown) => void = () => {}
    const staleRead = new Promise((resolve) => {
      resolveStaleRead = resolve
    })

    mockedFn(getAgentAction).mockImplementation((actionId: string) => {
      if (actionId === 'agact_1') return staleRead as never
      return Promise.resolve(
        actionProjection({
          action_id: 'agact_2',
          invocation_id: 'aginv_2',
          tool_name: 'matching.create_match',
          action_version: 1,
        }) as never,
      )
    })

    renderPage({ initialRunId: 'run_1' })
    await waitFor(() => expect(MockWebSocket.instances.length).toBeGreaterThan(0))
    const socket = MockWebSocket.instances[0]

    // 已批准的 A1 执行完成：发起重读 #1（此处被挂起，模拟慢响应）。
    socket.emit(
      streamFrame('run.tool_succeeded', 2001, { action_id: 'agact_1' }, 'running'),
    )
    // planner 立刻请求下一个 R2 操作 A2：Run 重新进入 waiting_decision。
    socket.emit(
      streamFrame(
        'run.action_requested',
        2002,
        { action_id: 'agact_2', action_version: 1 },
        'waiting_decision',
      ),
    )

    expect(
      await screen.findByText(/matching\.create_match@1/),
    ).toBeInTheDocument()

    // 重读 #1 现在才返回，带着已经批准完的 A1。
    await act(async () => {
      resolveStaleRead(
        actionProjection({
          status: 'approved',
          current_decision_id: 'agdec_1',
          current_decision_source: 'human',
          current_decision_outcome: 'approve',
          action_version: 2,
        }),
      )
      await staleRead
    })

    // 审批卡仍然是 A2，按钮可用；不得翻成 A1 的「已批准」终态。
    expect(screen.getByText(/matching\.create_match@1/)).toBeInTheDocument()
    expect(screen.getByRole('button', { name: '批准执行' })).toBeEnabled()
  })

  /*
   * ask_me 监督模式下，运行只能靠审批卡或追问卡继续。它们接管输入座位，
   * 必须一直在屏幕上，不能被任何折叠态藏起来。
   */
  it('等待人工确认时审批卡接管输入座位', async () => {
    mockedFn(getAgentRun).mockResolvedValue(run)
    mockedFn(getAgentAction).mockResolvedValue(
      actionProjection({ action_id: 'agact_9' }) as never,
    )

    renderPage({ initialRunId: 'run_1' })
    await waitFor(() => expect(MockWebSocket.instances.length).toBeGreaterThan(0))
    MockWebSocket.instances[0].emit(
      streamFrame(
        'run.action_requested',
        4001,
        { action_id: 'agact_9', action_version: 1 },
        'waiting_decision',
      ),
    )

    expect(await screen.findByLabelText('等待人工审批')).toBeInTheDocument()
    expect(screen.getByRole('button', { name: '批准执行' })).toBeEnabled()
    expect(screen.getByRole('button', { name: '驳回' })).toBeEnabled()
    // 接管意味着输入卡让位，不是叠在它上面。
    expect(screen.queryByLabelText('指令输入')).toBeNull()
  })

  it('waiting_decision 深链恢复后直接取回并显示审批卡', async () => {
    const waitingDecisionRun = {
      ...run,
      status: 'waiting_decision' as const,
      pending_action_id: 'agact_deep',
      pending_action_version: 4,
    }
    mockedFn(getAgentRun).mockResolvedValue(waitingDecisionRun)
    mockedFn(getAgentAction).mockResolvedValue(
      actionProjection({
        action_id: 'agact_deep',
        action_version: 4,
      }) as never,
    )

    renderPage({ initialRunId: 'run_1' })

    expect(await screen.findByLabelText('等待人工审批')).toBeInTheDocument()
    expect(getAgentAction).toHaveBeenCalledWith('agact_deep', expect.anything())
    expect(screen.queryByLabelText('指令输入')).toBeNull()
  })
})

describe('人工追问', () => {
  it('实时 waiting_input 无需刷新就显示追问卡并提交服务端版本', async () => {
    const user = userEvent.setup()
    mockedFn(getAgentRun).mockResolvedValue(run)
    mockedFn(submitAgentAnswers).mockResolvedValue({
      ...run,
      status: 'running',
      revision: 5,
      pending_input_id: null,
      pending_input_version: null,
      checkpoint_version: null,
    })

    renderPage({ initialRunId: 'run_1' })
    await waitFor(() => expect(MockWebSocket.instances.length).toBeGreaterThan(0))
    MockWebSocket.instances[0].emit(
      streamFrame(
        'run.input_requested',
        5001,
        {
          pending_input_id: 'agin_1',
          pending_input_version: 1,
          checkpoint_version: 3,
        },
        'waiting_input',
        inputRequestMessage(),
      ),
    )

    const card = await screen.findByLabelText('Agent 追问')
    await user.click(within(card).getByRole('radio', { name: /北京/ }))
    await user.click(within(card).getByRole('button', { name: '提交回答' }))

    await waitFor(() => expect(submitAgentAnswers).toHaveBeenCalledTimes(1))
    expect(mockedFn(submitAgentAnswers).mock.calls[0][0]).toBe('run_1')
    expect(mockedFn(submitAgentAnswers).mock.calls[0][1]).toEqual({
      answers: { q1: '北京' },
      pending_input_id: 'agin_1',
      pending_input_version: 1,
      expected_checkpoint_version: 3,
    })
    expect(mockedFn(submitAgentAnswers).mock.calls[0][2]).toEqual(
      expect.any(String),
    )
  })

  it('后台会话跨越运行边界时从服务端刷新左侧状态', async () => {
    renderPage()
    await screen.findByRole('button', { name: /发现新兴岗位 · AI 方向/ })
    await waitFor(() => expect(MockWebSocket.instances.length).toBeGreaterThan(0))
    const initialReads = mockedFn(listAgentSessions).mock.calls.length

    MockWebSocket.instances[0].emit({
      type: 'agent.event',
      event: {
        event_id: 'evt_background_completed',
        stream_sequence: 7_001,
        session_id: 'sess_background',
        run_id: 'run_background',
        run_sequence: 12,
        event_type: 'run.completed',
        run: {
          run_id: 'run_background',
          session_id: 'sess_background',
          status: 'completed',
          revision: 12,
          last_event_sequence: 12,
        },
        message: null,
        payload: {},
        occurred_at: '2026-08-14T00:01:00Z',
      },
    })

    await waitFor(() =>
      expect(listAgentSessions).toHaveBeenCalledTimes(initialReads + 1),
    )
  })

  it('waiting_input 深链恢复后追问卡接管输入座位', async () => {
    const user = userEvent.setup()
    const waitingRun = {
      ...run,
      status: 'waiting_input' as const,
      pending_input_id: 'agin_1',
      pending_input_version: 1,
      checkpoint_version: 3,
    }
    mockedFn(getAgentRun).mockResolvedValue(waitingRun)
    mockedFn(listAgentSessionMessages).mockResolvedValue({
      items: [
        {
          message_id: 'msg_q',
          session_id: 'sess_1',
          run_id: 'run_1',
          sequence: 3,
          role: 'assistant' as const,
          message_type: 'input_request' as const,
          content_schema_version: '1',
          content: {
            pending_input_version: 1,
            checkpoint_version: 3,
            questions: [
              {
                question_id: 'q1',
                prompt: '要按哪个城市统计？',
                options: ['北京', '上海'],
              },
            ],
          },
          pending_input_id: 'agin_1',
          created_at: '2026-08-14T00:00:04Z',
        },
      ],
      after_sequence: 0,
      next_after_sequence: 3,
      has_more: false,
    })

    renderPage({ initialRunId: 'run_1' })

    const card = await screen.findByLabelText('Agent 追问')
    expect(within(card).getByText('要按哪个城市统计？')).toBeInTheDocument()
    expect(screen.queryByLabelText('指令输入')).toBeNull()

    await user.click(within(card).getByRole('radio', { name: /北京/ }))
    expect(within(card).getByRole('radio', { name: /北京/ })).toHaveAttribute(
      'aria-checked',
      'true',
    )
  })

  it('没答完就提交时指出还差什么，而不是把请求打到服务端', async () => {
    const user = userEvent.setup()
    const waitingRun = {
      ...run,
      status: 'waiting_input' as const,
      pending_input_id: 'agin_1',
      pending_input_version: 1,
      checkpoint_version: 3,
    }
    mockedFn(getAgentRun).mockResolvedValue(waitingRun)
    mockedFn(listAgentSessionMessages).mockResolvedValue({
      items: [
        {
          message_id: 'msg_q',
          session_id: 'sess_1',
          run_id: 'run_1',
          sequence: 3,
          role: 'assistant' as const,
          message_type: 'input_request' as const,
          content_schema_version: '1',
          content: {
            pending_input_version: 1,
            checkpoint_version: 3,
            questions: [
              { question_id: 'q1', prompt: '要按哪个城市统计？', options: [] },
            ],
          },
          pending_input_id: 'agin_1',
          created_at: '2026-08-14T00:00:04Z',
        },
      ],
      after_sequence: 0,
      next_after_sequence: 3,
      has_more: false,
    })

    renderPage({ initialRunId: 'run_1' })
    const card = await screen.findByLabelText('Agent 追问')

    await user.click(within(card).getByRole('button', { name: '提交回答' }))
    expect(
      within(card).getByText('请先回答所有问题再提交。'),
    ).toBeInTheDocument()
  })
})

describe('Agent 设置', () => {
  it('完整展示服务端设置分区并彻底移除高成本策略入口', async () => {
    const user = userEvent.setup()
    renderPage()
    await screen.findByText('今天，想从哪个岗位开始探索？')

    await user.click(screen.getByRole('button', { name: 'Agent 设置', hidden: true }))
    const dialog = await screen.findByRole('dialog', { name: 'Agent 设置' })
    const navigation = within(dialog).getByRole('navigation', { name: 'Agent 设置分类' })
    for (const label of [
      '工作台',
      '模型与推理',
      '运行通知',
      '运行环境',
      '上下文与记忆',
    ]) {
      expect(within(navigation).getByRole('button', { name: label })).toBeVisible()
    }

    expect(within(navigation).queryByText('权限与审批')).toBeNull()
    expect(within(navigation).queryByText('运行预算')).toBeNull()
    expect(within(dialog).queryByText('工具与数据范围')).toBeNull()
  })

  it('Run 创建载荷不暴露预算覆盖参数', async () => {
    const user = userEvent.setup()
    mockedFn(createAgentSession).mockResolvedValue(newSession)
    mockedFn(createAgentRun).mockResolvedValue(run)
    mockedFn(getAgentRun).mockResolvedValue(run)
    renderPage()
    await screen.findByText('今天，想从哪个岗位开始探索？')

    await user.type(screen.getByLabelText('指令输入'), '检查预算链路')
    await user.click(screen.getByRole('button', { name: '发送' }))
    await waitFor(() => expect(createAgentRun).toHaveBeenCalled())
    expect(mockedFn(createAgentRun).mock.calls[0][1]).not.toHaveProperty('budget')
  })

  it('运行环境支持组件诊断与手动重新检测', async () => {
    const user = userEvent.setup()
    renderPage()
    await screen.findByText('今天，想从哪个岗位开始探索？')
    await waitFor(() => expect(getAgentRuntimeReadiness).toHaveBeenCalledTimes(1))

    await user.click(screen.getByRole('button', { name: 'Agent 设置', hidden: true }))
    const dialog = await screen.findByRole('dialog', { name: 'Agent 设置' })
    await user.click(within(dialog).getByRole('button', { name: '运行环境' }))
    expect(within(dialog).getByText('智能体执行器')).toBeInTheDocument()
    expect(within(dialog).getByText('数据库检查点')).toBeInTheDocument()
    expect(within(dialog).getByText('运行租约')).toBeInTheDocument()
    expect(within(dialog).getAllByText(/^就绪/)).toHaveLength(3)

    await user.click(within(dialog).getByRole('button', { name: '重新检测' }))
    await waitFor(() => expect(getAgentRuntimeReadiness).toHaveBeenCalledTimes(2))
  })

  it('通知开关与历史策略写回服务端，无历史入口仍可新建会话', async () => {
    const user = userEvent.setup()
    renderPage()
    await screen.findByText('今天，想从哪个岗位开始探索？')

    await user.click(screen.getByRole('button', { name: 'Agent 设置', hidden: true }))
    const dialog = await screen.findByRole('dialog', { name: 'Agent 设置' })
    await user.click(within(dialog).getByRole('button', { name: '运行通知' }))
    const sound = within(dialog).getByRole('switch', { name: '提示音' })
    expect(sound).toHaveAttribute('aria-checked', 'false')
    await user.click(sound)
    expect(sound).toHaveAttribute('aria-checked', 'true')

    await waitFor(() => expect(updateAgentWorkbenchPreferences).toHaveBeenCalled())

    await user.click(within(dialog).getByRole('button', { name: '上下文与记忆' }))
    await user.click(within(dialog).getByRole('button', { name: '开始无历史会话' }))
    expect(screen.queryByRole('dialog', { name: 'Agent 设置' })).toBeNull()
    expect(updateAgentSessionConfiguration).not.toHaveBeenCalled()
  })

  it('新会话在服务端 Session 创建前明确提示首条消息时保存配置', async () => {
    const user = userEvent.setup()
    renderPage()
    await screen.findByText('今天，想从哪个岗位开始探索？')

    await user.click(screen.getByRole('button', { name: 'Agent 设置', hidden: true }))
    const dialog = await screen.findByRole('dialog', { name: 'Agent 设置' })
    await user.click(within(dialog).getByRole('button', { name: '模型与推理' }))

    expect(within(dialog).getByRole('status')).toHaveTextContent(
      '本次新会话配置将在发送第一条消息时保存。',
    )
    expect(within(dialog).queryByText('配置已与服务端同步。')).toBeNull()
  })

  it('配置 revision 冲突后同步最新服务端值，并用最新 revision 重试', async () => {
    const user = userEvent.setup()
    const latestConfiguration: AgentSessionConfigurationInput = {
      ...defaultConfiguration,
      reasoning_effort: 'medium',
    }
    const retriedConfiguration: AgentSessionConfigurationInput = {
      ...latestConfiguration,
      model: 'model_beta',
      reasoning_effort: null,
    }
    mockedFn(getAgentRun).mockResolvedValue(completedRun)
    mockedFn(getAgentSessionConfiguration)
      .mockResolvedValueOnce(sessionConfiguration(1))
      .mockResolvedValueOnce(sessionConfiguration(2, latestConfiguration))
    mockedFn(updateAgentSessionConfiguration)
      .mockRejectedValueOnce(
        new ApiRequestError(
          409,
          'AGENT_CONFIGURATION_REVISION_CONFLICT',
          '配置版本冲突',
        ),
      )
      .mockResolvedValueOnce(sessionConfiguration(3, retriedConfiguration))

    renderPage({ initialRunId: 'run_1' })
    await waitFor(() => expect(getAgentSessionConfiguration).toHaveBeenCalled())
    await user.click(screen.getByRole('button', { name: 'Agent 设置', hidden: true }))
    const dialog = await screen.findByRole('dialog', { name: 'Agent 设置' })
    await user.click(within(dialog).getByRole('button', { name: '模型与推理' }))
    const model = within(dialog).getByLabelText('Agent 模型')

    expect(model.tagName).toBe('BUTTON')
    await user.click(model)
    await user.click(
      within(dialog).getByRole('menuitemradio', { name: /Beta 模型/ }),
    )
    await user.click(within(dialog).getByRole('button', { name: '保存配置' }))

    await waitFor(() =>
      expect(updateAgentSessionConfiguration).toHaveBeenCalledTimes(1),
    )
    expect(mockedFn(updateAgentSessionConfiguration).mock.calls[0][2]).toBe(1)
    await waitFor(() =>
      expect(
        screen.getAllByText(
          '配置已在其他页面更新，请重新打开设置后再保存。',
        ).length,
      ).toBeGreaterThan(0),
    )
    const refreshedDialog = screen.getByRole('dialog', {
      name: 'Agent 设置',
    })
    await user.click(within(refreshedDialog).getByRole('button', { name: '模型与推理' }))
    expect(within(refreshedDialog).getByRole('alert')).toHaveTextContent(
      '配置已在其他页面更新，请重新打开设置后再保存。',
    )
    const refreshedModel = within(refreshedDialog).getByLabelText('Agent 模型')
    await waitFor(() => expect(refreshedModel).toHaveTextContent('Alpha 模型'))
    expect(
      within(refreshedDialog).getByLabelText('默认推理档位'),
    ).toHaveTextContent('中')

    await user.click(refreshedModel)
    await user.click(
      within(refreshedDialog).getByRole('menuitemradio', { name: /Beta 模型/ }),
    )
    await user.click(
      within(refreshedDialog).getByRole('button', { name: '保存配置' }),
    )

    await waitFor(() =>
      expect(updateAgentSessionConfiguration).toHaveBeenCalledTimes(2),
    )
    const retry = mockedFn(updateAgentSessionConfiguration).mock.calls[1]
    expect(retry[0]).toBe('sess_1')
    expect(retry[1]).toEqual(retriedConfiguration)
    expect(retry[2]).toBe(2)
  })

  it('设置面板只盖住工作台，不隐藏对话列表以外的逃生口', async () => {
    const user = userEvent.setup()
    renderPage()
    await screen.findByText('今天，想从哪个岗位开始探索？')

    await user.click(screen.getByRole('button', { name: 'Agent 设置', hidden: true }))
    const dialog = await screen.findByRole('dialog', { name: 'Agent 设置' })

    await user.click(within(dialog).getByRole('button', { name: '关闭 Agent 设置' }))
    await waitFor(() =>
      expect(
        screen.queryByRole('dialog', { name: 'Agent 设置' }),
      ).toBeNull(),
    )
  })
})

describe('刷新恢复', () => {
  it('带 runId 深链时从真实后端恢复该 Run', async () => {
    mockedFn(getAgentRun).mockResolvedValue(run)
    renderPage({ initialRunId: 'run_1' })

    await waitFor(() =>
      expect(getAgentRun).toHaveBeenCalledWith('run_1', expect.anything()),
    )
    // 头部标题跟着恢复出来的会话走，和侧栏那一条对得上。
    expect(
      await screen.findByText('发现新兴岗位 · AI 方向', {
        selector: '.dsh-conv__crumb',
      }),
    ).toBeInTheDocument()
  })
})
