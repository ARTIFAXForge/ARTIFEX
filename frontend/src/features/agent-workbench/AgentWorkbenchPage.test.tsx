import { act, fireEvent, render, screen, waitFor, within } from '@testing-library/react'
import userEvent from '@testing-library/user-event'
import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest'

import { AgentWorkbenchPage } from './AgentWorkbenchPage'
import { ApiRequestError } from '../../api/client'
import type { AgentConfigurationCapabilities } from '../agent/types'
import {
  cancelAgentRun,
  createAgentRun,
  createAgentSession,
  getAgentConfiguration,
  getAgentAction,
  getAgentRun,
  getAgentRuntimeReadiness,
  getAgentSessionConfiguration,
  listAgentRunEvents,
  listAgentSessionMessages,
  listAgentSessions,
  updateAgentSessionConfiguration,
} from '../agent/api'

vi.mock('../agent/api', async () => {
  const actual = await vi.importActual<typeof import('../agent/api')>('../agent/api')
  return {
    ...actual,
    createAgentSession: vi.fn(),
    createAgentRun: vi.fn(),
    decideAgentAction: vi.fn(),
    getAgentConfiguration: vi.fn(),
    getAgentAction: vi.fn(),
    getAgentRun: vi.fn(),
    getAgentRuntimeReadiness: vi.fn(),
    getAgentSessionConfiguration: vi.fn(),
    listAgentRunEvents: vi.fn(),
    listAgentSessionMessages: vi.fn(),
    listAgentSessions: vi.fn(),
    listAgentWorkspaceEvents: vi.fn(),
    submitAgentAnswers: vi.fn(),
    pauseAgentRun: vi.fn(),
    resumeAgentRun: vi.fn(),
    cancelAgentRun: vi.fn(),
    updateAgentSessionConfiguration: vi.fn(),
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

const configurationCapabilities = {
  default_configuration: {
    model: 'deepseek/deepseek-v4-flash',
    reasoning_effort: 'medium' as const,
    permission_mode: 'ask_me' as const,
    approval_policy: 'always_ask' as const,
  },
  available_models: [
    {
      id: 'deepseek/deepseek-v4-flash',
      label: 'DeepSeek V4 Flash',
      supported_reasoning_efforts: ['low', 'medium', 'high'],
    },
    {
      id: 'local/qwen-agent',
      label: 'Qwen Agent',
      supported_reasoning_efforts: ['off', 'low'],
    },
  ],
  permission_modes: ['ask_me'],
  approval_policies: ['always_ask'],
} satisfies AgentConfigurationCapabilities

const sessionConfiguration = {
  ...configurationCapabilities,
  session_id: 'sess_1',
  revision: 1,
  configuration: configurationCapabilities.default_configuration,
  updated_at: '2026-08-14T00:00:00Z',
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

function userMessage(text: string) {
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
  }
}

function assistantMessage(text: string) {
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
      message: null,
      payload,
      occurred_at: '2026-08-14T00:00:05Z',
    },
  }
}

function mockedFn<T extends (...args: never[]) => unknown>(fn: T) {
  return vi.mocked(fn)
}

beforeEach(() => {
  vi.stubGlobal('WebSocket', MockWebSocket as unknown as typeof WebSocket)
  MockWebSocket.instances = []
  mockedFn(listAgentSessions).mockResolvedValue({
    items: [sessionSummary],
    next_cursor: null,
    has_more: false,
  })
  mockedFn(getAgentRuntimeReadiness).mockResolvedValue({
    accepts_runs: true,
    missing_components: [],
  })
  mockedFn(listAgentRunEvents).mockResolvedValue({
    items: [],
    after_sequence: 0,
    next_after_sequence: 0,
    has_more: false,
  })
  mockedFn(listAgentSessionMessages).mockResolvedValue({
    items: [],
    after_sequence: 0,
    next_after_sequence: 0,
    has_more: false,
  })
})

afterEach(() => {
  vi.unstubAllGlobals()
})

function renderPage(overrides: Record<string, unknown> = {}) {
  return render(<AgentWorkbenchPage canRunAgent workspaceId="ws_1" {...overrides} />)
}

describe('对话列表', () => {
  it('渲染真实会话列表并按运行中分组', async () => {
    renderPage()

    expect(
      await screen.findByRole('button', { name: /发现新兴岗位 · AI 方向/ }),
    ).toBeInTheDocument()
    expect(screen.getByText('运行中 · 1')).toBeInTheDocument()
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

  it('没有 agent.run 权限时禁用新对话与输入框', async () => {
    renderPage({ canRunAgent: false })

    await screen.findByRole('button', { name: /发现新兴岗位 · AI 方向/ })
    expect(screen.getByRole('button', { name: /新对话/ })).toBeDisabled()
    expect(screen.getByLabelText('指令输入')).toBeDisabled()
  })

  it('切换 Workspace 时立即隔离旧会话与旧运行时状态', async () => {
    const firstPage = {
      items: [sessionSummary],
      next_cursor: null,
      has_more: false,
    }
    const secondPage = {
      items: [{
        ...sessionSummary,
        session_id: 'sess_ws_2',
        workspace_id: 'ws_2',
        title: '第二工作区会话',
      }],
      next_cursor: null,
      has_more: false,
    }
    let resolveSecondPage!: (value: typeof secondPage) => void
    let resolveSecondReadiness!: (value: {
      accepts_runs: boolean
      missing_components: []
    }) => void
    mockedFn(listAgentSessions)
      .mockResolvedValueOnce(firstPage)
      .mockReturnValueOnce(new Promise((resolve) => { resolveSecondPage = resolve }))
    mockedFn(getAgentRuntimeReadiness)
      .mockResolvedValueOnce({
        accepts_runs: false,
        missing_components: ['agent_worker'],
      })
      .mockReturnValueOnce(new Promise((resolve) => { resolveSecondReadiness = resolve }))

    const view = renderPage()
    expect(
      await screen.findByRole('button', { name: /发现新兴岗位 · AI 方向/ }),
    ).toBeInTheDocument()
    expect(await screen.findAllByText(/暂不接受新任务/)).not.toHaveLength(0)

    view.rerender(<AgentWorkbenchPage canRunAgent workspaceId="ws_2" />)

    expect(screen.queryByRole('button', { name: /发现新兴岗位 · AI 方向/ })).toBeNull()
    expect(screen.queryAllByText(/暂不接受新任务/)).toHaveLength(0)

    await act(async () => {
      resolveSecondPage(secondPage)
      resolveSecondReadiness({ accepts_runs: true, missing_components: [] })
    })
    expect(
      await screen.findByRole('button', { name: /第二工作区会话/ }),
    ).toBeInTheDocument()
  })
})

describe('对话式外壳', () => {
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
    expect(screen.queryByRole('button', { name: '收起执行流' })).toBeNull()
  })

  it('空态给出对话式引导，并说明高风险操作要人工确认', async () => {
    renderPage()

    expect(await screen.findByText('今天想让 Agent 做什么？')).toBeInTheDocument()
    expect(screen.getByText(/高风险操作会停下来等你确认/)).toBeInTheDocument()
  })

  it('意图没有了，任务目标就是用户自己那句话', async () => {
    const user = userEvent.setup()
    mockedFn(createAgentSession).mockResolvedValue({
      session_id: 'sess_new',
      workspace_id: 'ws_1',
      created_by_actor_id: 'usr_1',
      title: null,
      created_at: '2026-08-14T00:00:00Z',
      updated_at: '2026-08-14T00:00:00Z',
    })
    mockedFn(createAgentRun).mockResolvedValue(run)

    renderPage()
    await screen.findByText('今天想让 Agent 做什么？')
    await waitFor(() => expect(screen.getByRole('combobox', { name: '模型' })).toHaveValue(
      'deepseek/deepseek-v4-flash',
    ))

    await user.type(screen.getByLabelText('指令输入'), '比对候选人与算法工程师')
    await user.click(screen.getByRole('button', { name: '发送' }))

    await waitFor(() => expect(createAgentRun).toHaveBeenCalled())
    expect(mockedFn(createAgentRun).mock.calls[0][1]).toMatchObject({
      workflow_name: 'agent_chat',
      workflow_version: '1',
      purpose: '比对候选人与算法工程师',
      user_message: '比对候选人与算法工程师',
      model: 'deepseek/deepseek-v4-flash',
      reasoning_effort: 'medium',
      approval_policy: 'always_ask',
    })
    expect(createAgentSession).toHaveBeenCalledWith({
      title: '比对候选人与算法工程师',
      configuration: configurationCapabilities.default_configuration,
    })
  })

  it('用户与 Agent 的消息渲染成两侧对话，而不是两摞卡片', async () => {
    mockedFn(getAgentRun).mockResolvedValue(run)
    mockedFn(listAgentSessionMessages).mockResolvedValue({
      items: [userMessage('梳理近 30 天的新兴岗位'), assistantMessage('已整理出 3 个候选岗位。')],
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

    const stop = await screen.findByRole('button', { name: '停止本次运行' })
    expect(screen.queryByRole('button', { name: '发送' })).toBeNull()

    await user.click(stop)
    await waitFor(() => expect(cancelAgentRun).toHaveBeenCalled())
  })

  it('运行结束后 Composer 继续可用，并在同一 Session 创建下一轮', async () => {
    const user = userEvent.setup()
    mockedFn(getAgentRun).mockResolvedValue(completedRun)
    mockedFn(createAgentRun).mockResolvedValue({
      ...run,
      run_id: 'run_2',
      purpose: '继续比较薪资区间',
    })
    mockedFn(listAgentSessionMessages).mockResolvedValue({
      items: [
        userMessage('先找出新兴岗位'),
        assistantMessage('已找到 3 个候选岗位。'),
      ],
      after_sequence: 0,
      next_after_sequence: 2,
      has_more: false,
    })

    renderPage({ initialRunId: 'run_1' })

    const input = await screen.findByLabelText('指令输入')
    await waitFor(() => expect(input).toBeEnabled())
    expect(screen.queryByRole('button', { name: '开始新对话' })).toBeNull()
    expect(screen.getByText('已找到 3 个候选岗位。')).toBeInTheDocument()

    await user.type(input, '继续比较薪资区间')
    await user.click(screen.getByRole('button', { name: '发送' }))

    await waitFor(() => expect(createAgentRun).toHaveBeenCalledWith(
      'sess_1',
      expect.objectContaining({
        purpose: '继续比较薪资区间',
        user_message: '继续比较薪资区间',
      }),
      expect.stringMatching(/^artifex-run-/),
    ))
    expect(createAgentSession).not.toHaveBeenCalled()
  })

  it('创建 Run 失败时保留草稿，并继续跟踪已经创建的 Session', async () => {
    const user = userEvent.setup()
    mockedFn(createAgentSession).mockResolvedValueOnce({
      session_id: 'sess_partial',
      workspace_id: 'ws_1',
      created_by_actor_id: 'usr_1',
      title: '保留这条指令',
      created_at: '2026-08-14T00:00:00Z',
      updated_at: '2026-08-14T00:00:00Z',
    })
    mockedFn(createAgentRun).mockRejectedValueOnce(new Error('Run 创建失败'))

    renderPage()
    const input = await screen.findByLabelText('指令输入')
    await waitFor(() => expect(input).toBeEnabled())
    await user.type(input, '保留这条指令')
    await user.click(screen.getByRole('button', { name: '发送' }))

    expect(await screen.findByText('Run 创建失败')).toBeInTheDocument()
    expect(input).toHaveValue('保留这条指令')
    await waitFor(() => expect(getAgentSessionConfiguration).toHaveBeenCalledWith(
      'sess_partial',
      expect.any(AbortSignal),
    ))
  })

  it('中文输入法确认候选词的 Enter 不会误发送', async () => {
    renderPage()
    const input = await screen.findByLabelText('指令输入')
    await waitFor(() => expect(input).toBeEnabled())
    fireEvent.change(input, { target: { value: '人工智能岗' } })

    fireEvent.keyDown(input, {
      key: 'Enter',
      code: 'Enter',
      isComposing: true,
    })

    expect(createAgentSession).not.toHaveBeenCalled()
    expect(createAgentRun).not.toHaveBeenCalled()
    expect(input).toHaveValue('人工智能岗')
  })

  it('运行中展示本轮固化模型，终态后才展示下一轮会话默认', async () => {
    mockedFn(getAgentRun).mockResolvedValueOnce({
      ...run,
      effective_model: 'local/qwen-agent',
      effective_reasoning_effort: 'low',
    })

    renderPage({ initialRunId: 'run_1' })

    await waitFor(() => expect(screen.getByRole('combobox', { name: '模型' })).toHaveValue(
      'local/qwen-agent',
    ))
    expect(screen.getByText('· low')).toBeInTheDocument()
  })
  mockedFn(getAgentConfiguration).mockResolvedValue(configurationCapabilities)
  mockedFn(getAgentSessionConfiguration).mockResolvedValue(sessionConfiguration)
  mockedFn(updateAgentSessionConfiguration).mockImplementation(
    async (_sessionId, value) => ({
      ...sessionConfiguration,
      revision: 2,
      configuration: {
        ...sessionConfiguration.configuration,
        ...value,
      },
    }),
  )
})

describe('Harness 视图与设置', () => {
  it('在对话与运行轨迹间切换，并检查真实事件的摘要与安全载荷', async () => {
    const user = userEvent.setup()
    mockedFn(getAgentRun).mockResolvedValue(run)
    mockedFn(listAgentRunEvents).mockResolvedValue({
      items: [toolCalledEvent, toolResultEvent],
      after_sequence: 0,
      next_after_sequence: 2,
      has_more: false,
    })

    renderPage({ initialRunId: 'run_1' })

    const chatTab = await screen.findByRole('tab', { name: '对话' })
    const trajectoryTab = screen.getByRole('tab', { name: /运行轨迹/ })
    expect(chatTab).toHaveAttribute('aria-selected', 'true')
    expect(trajectoryTab).toHaveAttribute('aria-selected', 'false')

    await user.click(trajectoryTab)

    expect(trajectoryTab).toHaveAttribute('aria-selected', 'true')
    const trajectory = screen.getByRole('main', { name: '运行轨迹' })
    const eventList = within(trajectory).getByRole('list', { name: '运行事件' })
    expect(within(eventList).getByText('调用工具')).toBeInTheDocument()
    expect(within(eventList).getByText('工具返回')).toBeInTheDocument()

    const inspector = within(trajectory).getByLabelText('事件检查器')
    expect(inspector).toHaveTextContent('检索到 12 条岗位')
    expect(inspector).toHaveTextContent('run.tool_result')

    await user.click(within(inspector).getByRole('tab', { name: '载荷' }))
    expect(inspector.querySelector('pre')).toHaveTextContent('检索到 12 条岗位')
    expect(inspector.querySelector('pre')).toHaveTextContent('result_keys')

    await user.click(chatTab)
    expect(screen.getByRole('main', { name: '对话' })).toBeInTheDocument()
  })

  it('从侧栏编辑并持久化会话模型配置，再切换其他设置分区', async () => {
    const user = userEvent.setup()
    mockedFn(getAgentRun).mockResolvedValue(completedRun)
    renderPage({ initialRunId: 'run_1' })

    await screen.findByRole('button', { name: /发现新兴岗位 · AI 方向/ })
    await user.click(screen.getByRole('button', { name: '设置' }))

    const dialog = screen.getByRole('dialog', { name: 'Agent 运行配置' })
    const closeSettings = within(dialog).getByRole('button', { name: '关闭设置' })
    expect(closeSettings).toHaveFocus()
    expect(await within(dialog).findByText('当前 Agent 预设')).toBeInTheDocument()
    expect(within(dialog).getByRole('combobox', { name: '权限模式' })).toBeDisabled()
    expect(within(dialog).getByRole('combobox', { name: '审批策略' })).toBeDisabled()
    expect(within(dialog).getByRole('button', { name: '浅色' })).toBeDisabled()
    expect(within(dialog).getByRole('button', { name: '深色' })).toBeDisabled()
    expect(within(dialog).getByRole('button', { name: '跟随全局' })).toBeDisabled()

    await user.click(within(dialog).getByRole('button', { name: '模型' }))
    expect(within(dialog).getByText(/凭据仍由后端托管/)).toBeInTheDocument()
    await user.selectOptions(
      within(dialog).getByRole('combobox', { name: '会话模型' }),
      'local/qwen-agent',
    )
    expect(within(dialog).getByRole('combobox', { name: '推理强度' })).toHaveValue('')
    await user.click(within(dialog).getByRole('button', { name: '保存配置' }))

    await waitFor(() => expect(updateAgentSessionConfiguration).toHaveBeenCalledWith(
      'sess_1',
      {
        model: 'local/qwen-agent',
        reasoning_effort: null,
        permission_mode: 'ask_me',
        approval_policy: 'always_ask',
      },
      1,
    ))
    expect(within(dialog).getByText(/配置已保存/)).toBeInTheDocument()

    await user.click(within(dialog).getByRole('button', { name: '工具与权限' }))
    expect(within(dialog).getByText('运行时组件')).toBeInTheDocument()

    await user.click(within(dialog).getByRole('button', { name: 'Agent 预设' }))
    expect(within(dialog).getByText('岗位能力分析 Agent')).toBeInTheDocument()

    await user.click(within(dialog).getByRole('button', { name: '通用设置' }))
    expect(within(dialog).getByText('当前 Agent 预设')).toBeInTheDocument()

    await user.click(closeSettings)
    expect(screen.queryByRole('dialog', { name: 'Agent 运行配置' })).toBeNull()
    expect(screen.getByRole('button', { name: '设置' })).toHaveFocus()
  })

  it('等待审批时从运行轨迹返回可操作的审批卡', async () => {
    const user = userEvent.setup()
    mockedFn(getAgentRun).mockResolvedValue({
      ...run,
      status: 'waiting_decision',
      pending_action_id: 'agact_1',
      pending_action_version: 1,
    })
    mockedFn(getAgentAction).mockResolvedValue(actionProjection() as never)

    renderPage({ initialRunId: 'run_1' })

    expect(await screen.findByLabelText('Agent 操作审批')).toBeInTheDocument()
    await user.click(screen.getByRole('tab', { name: /运行轨迹/ }))

    expect(screen.getByText('Agent 正在等待你审批操作。')).toBeInTheDocument()
    const returnToChat = screen.getByRole('button', { name: '返回对话处理' })
    await user.click(returnToChat)

    expect(screen.getByRole('tab', { name: '对话' })).toHaveAttribute(
      'aria-selected',
      'true',
    )
    expect(await screen.findByLabelText('Agent 操作审批')).toBeInTheDocument()
    expect(screen.getByRole('button', { name: '批准并继续' })).toBeEnabled()
  })

  it('在运行轨迹中仍可取消当前运行', async () => {
    const user = userEvent.setup()
    mockedFn(getAgentRun).mockResolvedValue(run)
    mockedFn(cancelAgentRun).mockResolvedValue({
      ...run,
      status: 'cancelling',
    })

    renderPage({ initialRunId: 'run_1' })

    await user.click(await screen.findByRole('tab', { name: /运行轨迹/ }))
    const cancel = screen.getByRole('button', { name: '取消运行' })
    expect(cancel).toBeEnabled()

    await user.click(cancel)

    await waitFor(() =>
      expect(cancelAgentRun).toHaveBeenCalledWith(
        'run_1',
        expect.stringMatching(/^artifex-control-/),
        undefined,
      ),
    )
  })
})

describe('执行过程', () => {
  it('把 tool_called / tool_result 合成一张可展开的工具卡', async () => {
    const user = userEvent.setup()
    mockedFn(getAgentRun).mockResolvedValue(run)
    mockedFn(listAgentRunEvents).mockResolvedValue({
      items: [toolCalledEvent, toolResultEvent],
      after_sequence: 0,
      next_after_sequence: 2,
      has_more: false,
    })

    renderPage({ initialRunId: 'run_1' })

    expect(await screen.findByText('jobs.search@1')).toBeInTheDocument()
    // 折叠态只用服务端摘要与耗时
    expect(screen.getByText('检索到 12 条岗位')).toBeInTheDocument()
    expect(screen.getByText('1.5s')).toBeInTheDocument()

    await user.click(screen.getByRole('button', { name: /jobs\.search@1/ }))

    expect(screen.getByText('岗位检索')).toBeInTheDocument()
    expect(screen.getByText('items · total')).toBeInTheDocument()
    expect(
      screen.getByText(/原始入参与结果正文不出库/),
    ).toBeInTheDocument()
  })

  it('执行阶段来自真实 phase 事件，不显示伪造的步数', async () => {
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

    const activity = await screen.findByLabelText('Agent 执行过程')
    expect(
      within(activity).getByText('规划中 · 正在分析你的请求'),
    ).toBeInTheDocument()
    // 后端没有 step N/M 的概念；四个阶段是固定词表，未走到的显示为待执行。
    expect(within(activity).getByText('调用工具取证')).toBeInTheDocument()
    expect(within(activity).getByText('整理结论')).toBeInTheDocument()
    expect(within(activity).getByText('工具 2 / 16')).toBeInTheDocument()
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

    const head = await screen.findByRole('button', { name: /已完成/ })
    expect(head).toHaveAttribute('aria-expanded', 'false')
    expect(screen.queryByText('jobs.search@1')).toBeNull()

    await user.click(head)
    expect(screen.getByText('jobs.search@1')).toBeInTheDocument()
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

describe('运行时就绪', () => {
  /*
   * `_fail_agent_readiness_on_worker_exit` 会在 worker 中途退出时静默把就绪位
   * 翻回 false。此前工作台照常渲染可用的输入框与「新建任务」，用户敲完指令点
   * 发送才拿到 503。现在读取服务端的就绪证明并直接说明缺哪一项。
   */
  it('运行时未就绪时禁用输入区与新对话，并说明缺失组件', async () => {
    mockedFn(getAgentRuntimeReadiness).mockResolvedValue({
      accepts_runs: false,
      missing_components: ['agent_worker', 'run_lease'],
    })

    renderPage()

    expect(await screen.findByText('Agent 运行时未就绪')).toBeInTheDocument()
    // 提示同时出现在拦截横幅与输入区脚注上。
    expect(
      screen.getAllByText(/缺少 Agent worker \/ Run 租约/).length,
    ).toBeGreaterThanOrEqual(2)
    expect(screen.getByLabelText('指令输入')).toBeDisabled()
    expect(screen.getByRole('button', { name: /新对话/ })).toBeDisabled()
    expect(screen.getByRole('button', { name: '发送' })).toBeDisabled()
  })

  it('就绪时不渲染任何拦截提示', async () => {
    renderPage()

    await screen.findByText('今天想让 Agent 做什么？')
    expect(screen.queryByText('Agent 运行时未就绪')).not.toBeInTheDocument()
    expect(screen.getByLabelText('指令输入')).toBeEnabled()
  })

  it('就绪读取失败时给出可重试错误，且不冒充「未就绪」把输入区锁死', async () => {
    const user = userEvent.setup()
    mockedFn(getAgentRuntimeReadiness)
      .mockRejectedValueOnce(new Error('网关超时'))
      .mockResolvedValue({ accepts_runs: true, missing_components: [] })

    renderPage()

    expect(await screen.findByText('运行时状态读取失败')).toBeInTheDocument()
    // 网络失败不是「运行时已停」的证据；服务端仍会用 503 明确拒绝。
    expect(screen.getByLabelText('指令输入')).toBeEnabled()

    await user.click(screen.getByRole('button', { name: '重试' }))

    await waitFor(() =>
      expect(screen.queryByText('运行时状态读取失败')).not.toBeInTheDocument(),
    )
    expect(getAgentRuntimeReadiness).toHaveBeenCalledTimes(2)
  })

  it('任务启动被拒后立即重读就绪证明', async () => {
    const user = userEvent.setup()
    mockedFn(createAgentSession).mockRejectedValue(
      new ApiRequestError(503, 'AGENT_RUNS_UNAVAILABLE', 'Agent 暂停接收请求'),
    )

    renderPage()
    await screen.findByText('今天想让 Agent 做什么？')
    expect(getAgentRuntimeReadiness).toHaveBeenCalledTimes(1)

    await user.type(screen.getByLabelText('指令输入'), '发现新兴岗位')
    await user.click(screen.getByRole('button', { name: '发送' }))

    await waitFor(() =>
      expect(getAgentRuntimeReadiness).toHaveBeenCalledTimes(2),
    )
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
    expect(
      screen.queryByText('该操作已批准，运行已交回后端继续执行。'),
    ).not.toBeInTheDocument()
    expect(screen.getByRole('button', { name: '批准并继续' })).toBeEnabled()
  })

  it('没有待审批操作时，边界事件的重读仍可刷新已决策的 Action', async () => {
    mockedFn(getAgentRun).mockResolvedValue(run)
    mockedFn(getAgentAction).mockResolvedValue(
      actionProjection({
        status: 'approved',
        current_decision_id: 'agdec_1',
        current_decision_source: 'human',
        current_decision_outcome: 'approve',
        action_version: 2,
      }) as never,
    )

    renderPage({ initialRunId: 'run_1' })
    await waitFor(() => expect(MockWebSocket.instances.length).toBeGreaterThan(0))

    MockWebSocket.instances[0].emit(
      streamFrame('run.action_decided', 3001, { action_id: 'agact_1' }, 'running'),
    )

    expect(
      await screen.findByText('该操作已批准，运行已交回后端继续执行。'),
    ).toBeInTheDocument()
  })

  /*
   * ask_me 监督模式下，运行只能靠对话里的审批卡或追问表单继续。它们必须
   * 一直留在这条对话里，不能被任何折叠态藏起来。
   */
  it('等待人工确认时审批卡直接出现在对话里', async () => {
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

    expect(await screen.findByLabelText('Agent 操作审批')).toBeInTheDocument()
    expect(screen.getByRole('button', { name: '批准并继续' })).toBeEnabled()
  })
})

describe('刷新恢复', () => {
  it('带 runId 深链时从真实后端恢复该 Run', async () => {
    mockedFn(getAgentRun).mockResolvedValue(run)
    renderPage({ initialRunId: 'run_1' })

    await waitFor(() =>
      expect(getAgentRun).toHaveBeenCalledWith('run_1', expect.anything()),
    )
    // 顶栏标题跟着恢复出来的会话走，和左栏那一条对得上。
    expect(
      await screen.findByText('发现新兴岗位 · AI 方向', {
        selector: '.aw-topbar__title',
      }),
    ).toBeInTheDocument()
  })
})
