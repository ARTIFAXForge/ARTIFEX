import { act, render, screen, waitFor, within } from '@testing-library/react'
import userEvent from '@testing-library/user-event'
import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest'

import { AgentWorkbenchPage } from './AgentWorkbenchPage'
import { ApiRequestError } from '../../api/client'
import {
  createAgentRun,
  createAgentSession,
  getAgentAction,
  getAgentRun,
  getAgentRuntimeReadiness,
  listAgentRunArtifacts,
  listAgentRunEvents,
  listAgentSessionMessages,
  listAgentSessions,
} from '../agent/api'
import { getDataSources } from '../data-sources/api'
import { getJob } from '../jobs/api'
import { getJobGraph } from '../graphs/api'
import {
  analyzeJobEvolution,
  approveJobEvolution,
  getLatestJobEvolution,
} from './artifactApi'

vi.mock('../agent/api', async () => {
  const actual = await vi.importActual<typeof import('../agent/api')>('../agent/api')
  return {
    ...actual,
    createAgentSession: vi.fn(),
    createAgentRun: vi.fn(),
    decideAgentAction: vi.fn(),
    getAgentAction: vi.fn(),
    getAgentRun: vi.fn(),
    getAgentRuntimeReadiness: vi.fn(),
    listAgentRunArtifacts: vi.fn(),
    listAgentRunEvents: vi.fn(),
    listAgentSessionMessages: vi.fn(),
    listAgentSessions: vi.fn(),
    listAgentWorkspaceEvents: vi.fn(),
    submitAgentAnswers: vi.fn(),
    pauseAgentRun: vi.fn(),
    resumeAgentRun: vi.fn(),
    cancelAgentRun: vi.fn(),
  }
})
vi.mock('../data-sources/api', () => ({ getDataSources: vi.fn() }))
vi.mock('../jobs/api', () => ({ getJob: vi.fn() }))
vi.mock('../graphs/api', () => ({ getJobGraph: vi.fn() }))
vi.mock('../candidate-workflow/api', () => ({ getMatch: vi.fn() }))
vi.mock('./artifactApi', async () => {
  const actual =
    await vi.importActual<typeof import('./artifactApi')>('./artifactApi')
  return {
    ...actual,
    analyzeJobEvolution: vi.fn(),
    approveJobEvolution: vi.fn(),
    getLatestJobEvolution: vi.fn(),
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
  workflow_name: 'job_discovery',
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
  workflow_name: 'job_discovery',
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

const graphArtifact = {
  artifact_kind: 'job_graph' as const,
  artifact_id: 'job_1',
  invocation_id: 'inv_1',
  action_id: 'act_1',
  tool_name: 'graphs.generate_job',
  tool_version: '1',
  attributes: { job_version_id: 'jobver_1', status: 'queued' },
  links: [
    { relation: 'job' as const, target_id: 'job_1' },
    { relation: 'job_version' as const, target_id: 'jobver_1' },
  ],
  produced_at: '2026-08-14T00:00:02Z',
}

const importArtifact = {
  artifact_kind: 'job_posting_import' as const,
  artifact_id: 'task_1',
  invocation_id: 'inv_import',
  action_id: 'act_import',
  tool_name: 'job_postings.import',
  tool_version: '1',
  attributes: {
    status: 'succeeded',
    submitted_count: 3,
    accepted_count: 1,
    rejected_count: 0,
  },
  links: [],
  produced_at: '2026-08-14T00:00:03Z',
}

const dataSourceArtifact = {
  artifact_kind: 'data_source' as const,
  artifact_id: 'src_1',
  invocation_id: 'inv_source',
  action_id: 'act_source',
  tool_name: 'data_sources.create',
  tool_version: '1',
  attributes: {
    name: '招聘站 A',
    source_type: 'job_board',
    trust_level: 'high',
    status: 'active',
  },
  links: [],
  produced_at: '2026-08-14T00:00:04Z',
}

const jobDetail = {
  job_id: 'job_1',
  job_number: 'J-001',
  note: null,
  job_name: '大模型推理优化工程师',
  normalized_name: '大模型推理优化工程师',
  field: 'ai',
  field_name: '人工智能',
  level: 'P6',
  status: 'published',
  confidence: 0.82,
  published_at: '2026-08-14T00:00:00Z',
  updated_at: '2026-08-14T00:00:00Z',
  job_version_id: 'jobver_1',
  version: 3,
  definition: '负责推理链路优化',
  review_status: 'approved',
  change_reason: null,
  core_responsibilities: ['优化推理链路的时延与吞吐'],
  application_scenarios: ['智能座舱端侧推理'],
  sources: [],
  required_skills: [
    {
      skill_id: 'sk_1',
      skill_name: '推理引擎 vLLM',
      category: 'tool',
      category_name: '工具',
      weight: 0.9,
      confidence: 0.9,
      evidence_ids: ['e1', 'e2', 'e3'],
    },
  ],
  preferred_skills: [
    {
      skill_id: 'sk_2',
      skill_name: '编译器 MLIR',
      category: 'tool',
      category_name: '工具',
      weight: 0.4,
      confidence: 0.5,
      evidence_ids: ['e9'],
    },
  ],
  quality_scores: null,
  generated_quality: null,
  created_at: '2026-08-14T00:00:00Z',
}

const evolution = {
  evolution_id: 'evo_1',
  job_id: 'job_1',
  job_name: '大模型推理优化工程师',
  baseline_window: { start: '2026-05-01', end: '2026-05-31' },
  current_window: { start: '2026-08-01', end: '2026-08-28' },
  analysis_version: 'v3',
  profile_hash: null,
  ready: true,
  diagnostics: {},
  events: [
    {
      event_type: 'ITEM_ADDED',
      item_type: 'skill',
      item_id: 'sk_9',
      name: '云原生可观测性',
      before_requirement_level: 'excluded',
      after_requirement_level: 'core',
      before_trend_state: 'stable',
      after_trend_state: 'rising',
      scope: 'exact_role',
      confidence: 0.91,
      reason_codes: ['mention_rate_up'],
    },
  ],
  candidates: [
    {
      candidate_id: 'cand_1',
      item_type: 'skill' as const,
      item_id: 'sk_9',
      name: '云原生可观测性',
      requirement_level: 'core' as const,
      trend_state: 'rising' as const,
      scope: 'exact_role' as const,
      confidence: 0.91,
      publishable: true,
      decision: 'pending' as const,
      details: {},
    },
  ],
  applied_profile_version_id: null,
  status: 'draft',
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
  mockedFn(getDataSources).mockResolvedValue({
    items: [
      {
        source_id: 'src_1',
        name: '招聘站',
        source_type: 'job_board',
        base_url: null,
        license: null,
        trust_level: 'high',
        description: null,
        status: 'active',
        health_score: 90,
        last_success_at: '2026-08-14T00:00:00Z',
      },
    ],
    total: 1,
    page: 1,
    page_size: 50,
  } as never)
  mockedFn(getAgentRuntimeReadiness).mockResolvedValue({
    accepts_runs: true,
    missing_components: [],
  })
  mockedFn(listAgentRunArtifacts).mockResolvedValue({ items: [] })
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
  return render(
    <AgentWorkbenchPage
      canRunAgent
      canDecide
      workspaceId="ws_1"
      reviewer="张三"
      {...overrides}
    />,
  )
}

describe('三栏骨架与任务轨道', () => {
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

  it('把数据源健康度渲染成真实计数，而不是设计稿里的 5 / 5', async () => {
    renderPage()

    expect(await screen.findByText('数据源 1 / 1')).toBeInTheDocument()
  })

  it('任务列表失败时给出可重试的错误态，不静默降级', async () => {
    mockedFn(listAgentSessions).mockRejectedValueOnce(new Error('后端不可用'))
    renderPage()

    expect(await screen.findByText('任务列表读取失败')).toBeInTheDocument()
    expect(screen.getByRole('button', { name: '重试' })).toBeInTheDocument()
  })

  it('没有 agent.run 权限时禁用新建任务与输入框', async () => {
    renderPage({ canRunAgent: false })

    await screen.findByText('数据源 1 / 1')
    expect(screen.getByRole('button', { name: /新建任务/ })).toBeDisabled()
    expect(screen.getByLabelText('指令输入')).toBeDisabled()
  })
})

describe('执行模式与意图', () => {
  it('自动执行按后端约束禁用，逐步确认为选中态', async () => {
    renderPage()
    await screen.findByText('数据源 1 / 1')

    const auto = screen.getByRole('button', { name: '自动执行' })
    expect(auto).toBeDisabled()
    expect(auto).toHaveAttribute(
      'title',
      expect.stringContaining('ask_me'),
    )
    expect(screen.getByText('逐步确认')).toBeInTheDocument()
  })

  it('切换意图会改变 Run 的 workflow_name，而不是伪造工具链', async () => {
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
    await screen.findByText('数据源 1 / 1')

    await user.click(screen.getByRole('button', { name: '匹配诊断' }))
    await user.type(screen.getByLabelText('指令输入'), '比对候选人与算法工程师')
    await user.click(screen.getByRole('button', { name: '发送' }))

    await waitFor(() => expect(createAgentRun).toHaveBeenCalled())
    expect(mockedFn(createAgentRun).mock.calls[0][1]).toMatchObject({
      workflow_name: 'person_job_matching',
      workflow_version: '1',
      purpose: '比对简历与目标岗位能力图谱并给出差距分析',
      user_message: '比对候选人与算法工程师',
    })
  })
})

describe('执行流', () => {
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

    const phases = await screen.findByLabelText('执行阶段')
    expect(within(phases).getByText('0 / 4')).toBeInTheDocument()
    expect(
      within(phases).getByText('规划中 · 正在分析你的请求'),
    ).toBeInTheDocument()
    expect(within(phases).getByText('整理结论')).toBeInTheDocument()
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

describe('工件面板', () => {
  it('没有工件时说明只读运行不产出工件，而不是留空白', async () => {
    mockedFn(getAgentRun).mockResolvedValue(run)
    renderPage({ initialRunId: 'run_1' })

    expect(
      await screen.findByText(/只读工具不写入任何实体/),
    ).toBeInTheDocument()
  })

  it('按工件链接打开真实岗位定义', async () => {
    mockedFn(getAgentRun).mockResolvedValue(run)
    mockedFn(listAgentRunArtifacts).mockResolvedValue({ items: [graphArtifact] })
    mockedFn(getJob).mockResolvedValue(jobDetail as never)
    mockedFn(getJobGraph).mockResolvedValue({
      job: { name: '大模型推理优化工程师' },
      field: null,
      skills: [],
      evidences: [],
    })

    renderPage({ initialRunId: 'run_1' })

    expect(await screen.findByText('大模型推理优化工程师')).toBeInTheDocument()
    expect(screen.getByText('推理引擎 vLLM')).toBeInTheDocument()
    // 单一证据的加分技能按设计标为待确认
    expect(screen.getByText('1 · 待确认')).toBeInTheDocument()
    expect(getJob).toHaveBeenCalledWith('job_1', expect.anything())
  })

  it('尚未选择任务时不渲染标签栏，避免一排灰标签看起来像坏了', async () => {
    renderPage()

    await screen.findByText('数据源 1 / 1')
    expect(screen.queryAllByRole('tab')).toHaveLength(0)
    expect(
      screen.getByText(/选择左侧任务或下达一条指令后/),
    ).toBeInTheDocument()
  })

  it('禁用标签的提示说明缺的是哪一类工件', async () => {
    mockedFn(getAgentRun).mockResolvedValue(run)
    mockedFn(listAgentRunArtifacts).mockResolvedValue({ items: [graphArtifact] })
    mockedFn(getJob).mockResolvedValue(jobDetail as never)

    renderPage({ initialRunId: 'run_1' })

    await screen.findByText('大模型推理优化工程师')
    expect(screen.getByRole('tab', { name: '匹配报告' })).toHaveAttribute(
      'title',
      '本次运行没有产出匹配报告',
    )
    expect(screen.getByRole('tab', { name: '能力图谱' })).not.toHaveAttribute(
      'title',
    )
  })

  it('本次运行没有产出的标签页保持禁用', async () => {
    mockedFn(getAgentRun).mockResolvedValue(run)
    mockedFn(listAgentRunArtifacts).mockResolvedValue({ items: [graphArtifact] })
    mockedFn(getJob).mockResolvedValue(jobDetail as never)

    renderPage({ initialRunId: 'run_1' })

    await screen.findByText('大模型推理优化工程师')
    expect(screen.getByRole('tab', { name: '匹配报告' })).toBeDisabled()
    expect(screen.getByRole('tab', { name: '变更记录' })).toBeEnabled()
  })

  it('逐项裁决只提交操作者显式选中的候选项', async () => {
    const user = userEvent.setup()
    mockedFn(getAgentRun).mockResolvedValue(run)
    mockedFn(listAgentRunArtifacts).mockResolvedValue({ items: [graphArtifact] })
    mockedFn(getJob).mockResolvedValue(jobDetail as never)
    mockedFn(getLatestJobEvolution).mockResolvedValue(evolution)
    mockedFn(approveJobEvolution).mockResolvedValue({})

    renderPage({ initialRunId: 'run_1' })

    await screen.findByText('大模型推理优化工程师')
    await user.click(screen.getByRole('tab', { name: '变更记录' }))

    // 同一能力项同时出现在变更列表与逐项裁决列表里，这是设计要求的双视图
    expect(await screen.findAllByText('云原生可观测性')).toHaveLength(2)
    // 未选择任何候选项前，写入按钮保持禁用
    expect(
      screen.getByRole('button', { name: '采纳并写入图谱' }),
    ).toBeDisabled()

    await user.click(screen.getAllByRole('button', { name: '采纳' })[0])
    await user.click(screen.getByRole('button', { name: '采纳并写入图谱' }))

    await waitFor(() => expect(approveJobEvolution).toHaveBeenCalled())
    const [jobId, evolutionId, payload] = mockedFn(approveJobEvolution).mock
      .calls[0]
    expect(jobId).toBe('job_1')
    expect(evolutionId).toBe('evo_1')
    expect(payload).toMatchObject({
      reviewer: '张三',
      approved_candidate_ids: ['cand_1'],
      rejected_candidate_ids: [],
    })
  })

  it('「驳回所选」绝不把已勾选的采纳项写进图谱', async () => {
    const user = userEvent.setup()
    mockedFn(getAgentRun).mockResolvedValue(run)
    mockedFn(listAgentRunArtifacts).mockResolvedValue({ items: [graphArtifact] })
    mockedFn(getJob).mockResolvedValue(jobDetail as never)
    mockedFn(getLatestJobEvolution).mockResolvedValue(evolution)
    mockedFn(approveJobEvolution).mockResolvedValue({})

    renderPage({ initialRunId: 'run_1' })
    await screen.findByText('大模型推理优化工程师')
    await user.click(screen.getByRole('tab', { name: '变更记录' }))
    await screen.findAllByText('云原生可观测性')

    // 同一个候选项先勾采纳，再改成忽略：提交时不得把它当成采纳写库。
    await user.click(screen.getAllByRole('button', { name: '采纳' })[0])
    await user.click(screen.getAllByRole('button', { name: '忽略' })[0])
    await user.click(screen.getByRole('button', { name: '驳回所选' }))

    await waitFor(() => expect(approveJobEvolution).toHaveBeenCalled())
    const payload = mockedFn(approveJobEvolution).mock.calls[0][2]
    expect(payload.approved_candidate_ids).toEqual([])
    expect(payload.rejected_candidate_ids).toEqual(['cand_1'])
  })

  it('岗位尚无演化分析时渲染空态，而不是红色读取失败', async () => {
    const user = userEvent.setup()
    mockedFn(getAgentRun).mockResolvedValue(run)
    mockedFn(listAgentRunArtifacts).mockResolvedValue({ items: [graphArtifact] })
    mockedFn(getJob).mockResolvedValue(jobDetail as never)
    mockedFn(getLatestJobEvolution).mockRejectedValue(
      new ApiRequestError(404, 'EVOLUTION_NOT_FOUND', '岗位尚无演化分析结果'),
    )

    renderPage({ initialRunId: 'run_1' })
    await screen.findByText('大模型推理优化工程师')
    await user.click(screen.getByRole('tab', { name: '变更记录' }))

    expect(
      await screen.findByText(/该岗位还没有能力演化分析结果/),
    ).toBeInTheDocument()
    expect(screen.queryByText('读取失败')).not.toBeInTheDocument()
  })

  it('没有裁决权限时不能提交写入', async () => {
    const user = userEvent.setup()
    mockedFn(getAgentRun).mockResolvedValue(run)
    mockedFn(listAgentRunArtifacts).mockResolvedValue({ items: [graphArtifact] })
    mockedFn(getJob).mockResolvedValue(jobDetail as never)
    mockedFn(getLatestJobEvolution).mockResolvedValue(evolution)

    renderPage({ initialRunId: 'run_1', canDecide: false })

    await screen.findByText('大模型推理优化工程师')
    await user.click(screen.getByRole('tab', { name: '变更记录' }))
    await screen.findAllByText('云原生可观测性')

    expect(screen.getAllByRole('button', { name: '采纳' })[0]).toBeDisabled()
    expect(screen.getByRole('button', { name: '全部采纳' })).toBeDisabled()
  })

  /*
   * 新兴岗位分析 / 岗位导入任务 / 数据源三种工件没有实体链接。此前它们都被路由
   * 到「岗位定义」，而该 tab 靠 findLinkedJobId 取数——tab 被点亮却永远为空，
   * 后端已下发的计数与状态全被丢弃。
   */
  it('把无实体链接的工件渲染成真实属性，而不是点亮一个永远为空的岗位定义', async () => {
    mockedFn(getAgentRun).mockResolvedValue(run)
    mockedFn(listAgentRunArtifacts).mockResolvedValue({
      items: [importArtifact, dataSourceArtifact],
    })

    renderPage({ initialRunId: 'run_1' })

    expect(await screen.findByText('本次运行产出')).toBeInTheDocument()
    expect(screen.getByRole('tab', { name: '运行产出' })).toBeEnabled()
    // 没有岗位链接，所以岗位定义保持禁用而不是被借用。
    expect(screen.getByRole('tab', { name: '岗位定义' })).toBeDisabled()

    expect(screen.getByText('岗位导入任务')).toBeInTheDocument()
    expect(screen.getByText('提交条数')).toBeInTheDocument()
    expect(screen.getByText('数据源')).toBeInTheDocument()
    expect(screen.getByText('招聘站 A')).toBeInTheDocument()
    expect(screen.getByText('高')).toBeInTheDocument()
  })

  it('新兴岗位分析工件展示服务端下发的计数', async () => {
    mockedFn(getAgentRun).mockResolvedValue(run)
    mockedFn(listAgentRunArtifacts).mockResolvedValue({
      items: [
        {
          ...importArtifact,
          artifact_kind: 'emerging_role_analysis' as const,
          artifact_id: 'disc_1',
          invocation_id: 'inv_disc',
          tool_name: 'emerging_jobs.analyze',
          attributes: {
            analysis_version: 'v3',
            listed_count: 120,
            novel_count: 9,
            cluster_count: 4,
            candidate_count: 4,
          },
        },
      ],
    })

    renderPage({ initialRunId: 'run_1' })

    expect(await screen.findByText('新兴岗位分析')).toBeInTheDocument()
    expect(screen.getByText('在招岗位样本')).toBeInTheDocument()
    expect(screen.getByText('120')).toBeInTheDocument()
    expect(screen.getByText('算法版本')).toBeInTheDocument()
    expect(screen.getByText('v3')).toBeInTheDocument()
  })

  it('岗位链接存在时仍默认落在岗位定义，运行产出作为附加 tab', async () => {
    const user = userEvent.setup()
    mockedFn(getAgentRun).mockResolvedValue(run)
    mockedFn(listAgentRunArtifacts).mockResolvedValue({
      items: [graphArtifact, dataSourceArtifact],
    })
    mockedFn(getJob).mockResolvedValue(jobDetail as never)

    renderPage({ initialRunId: 'run_1' })

    expect(await screen.findByText('大模型推理优化工程师')).toBeInTheDocument()
    await user.click(screen.getByRole('tab', { name: '运行产出' }))
    expect(await screen.findByText('招聘站 A')).toBeInTheDocument()
  })

  it('工件引用读取失败时给出可重试错误，而不是伪造空列表', async () => {
    mockedFn(getAgentRun).mockResolvedValue(run)
    mockedFn(listAgentRunArtifacts).mockRejectedValue(new Error('读取超时'))

    renderPage({ initialRunId: 'run_1' })

    expect(await screen.findByText('工件引用读取失败')).toBeInTheDocument()
  })
})

/**
 * The Action projections the approval-race test replays. `agact_1` is already
 * approved by the time its tool finishes; `agact_2` is what the Run is really
 * waiting on next.
 */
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

describe('能力演化分析入口', () => {
  /*
   * Agent 只带只读的 jobs.evolution.get，产品内没有任何地方调用
   * POST /jobs/{id}/evolution/analyze。于是「能力动态更新」意图默认打开的
   * 「变更记录」在新工作区永远是空态，该意图实质不可用。
   */
  it('空态里提供真实的分析入口，并按契约提交两个不重叠窗口', async () => {
    const user = userEvent.setup()
    mockedFn(getAgentRun).mockResolvedValue(run)
    mockedFn(listAgentRunArtifacts).mockResolvedValue({ items: [graphArtifact] })
    mockedFn(getJob).mockResolvedValue(jobDetail as never)
    mockedFn(getLatestJobEvolution)
      .mockRejectedValueOnce(
        new ApiRequestError(404, 'EVOLUTION_NOT_FOUND', '岗位尚无演化分析结果'),
      )
      .mockResolvedValue(evolution)
    mockedFn(analyzeJobEvolution).mockResolvedValue({
      task_id: 'task_1',
      status: 'accepted',
    })

    renderPage({ initialRunId: 'run_1' })
    await screen.findByText('大模型推理优化工程师')
    await user.click(screen.getByRole('tab', { name: '变更记录' }))
    await screen.findByText(/该岗位还没有能力演化分析结果/)

    await user.click(screen.getByRole('button', { name: '跑一次演化分析' }))

    await waitFor(() => expect(analyzeJobEvolution).toHaveBeenCalled())
    const [jobId, payload] = mockedFn(analyzeJobEvolution).mock.calls[0]
    expect(jobId).toBe('job_1')
    expect(payload.source_ids).toEqual([])
    expect(payload.baseline_window.end < payload.current_window.start).toBe(true)

    // 分析完成后重读 latest，渲染服务端真实结果而不是假设成功。
    // 同一能力项同时出现在变更列表与逐项裁决列表里。
    expect(await screen.findAllByText('云原生可观测性')).toHaveLength(2)
    expect(getLatestJobEvolution).toHaveBeenCalledTimes(2)
  })

  it('分析被拒时说明原因，不留一个点不通的按钮', async () => {
    const user = userEvent.setup()
    mockedFn(getAgentRun).mockResolvedValue(run)
    mockedFn(listAgentRunArtifacts).mockResolvedValue({ items: [graphArtifact] })
    mockedFn(getJob).mockResolvedValue(jobDetail as never)
    mockedFn(getLatestJobEvolution).mockRejectedValue(
      new ApiRequestError(404, 'EVOLUTION_NOT_FOUND', '岗位尚无演化分析结果'),
    )
    mockedFn(analyzeJobEvolution).mockRejectedValue(
      new ApiRequestError(
        409,
        'EVOLUTION_NOT_READY',
        '岗位演化数据尚未达到分析条件',
      ),
    )

    renderPage({ initialRunId: 'run_1' })
    await screen.findByText('大模型推理优化工程师')
    await user.click(screen.getByRole('tab', { name: '变更记录' }))
    await user.click(
      await screen.findByRole('button', { name: '跑一次演化分析' }),
    )

    expect(await screen.findByText('演化分析启动失败')).toBeInTheDocument()
    expect(screen.getByText(/JD 证据还不够/)).toBeInTheDocument()
  })

  it('没有 catalog.edit 权限时按钮禁用并说明原因', async () => {
    const user = userEvent.setup()
    mockedFn(getAgentRun).mockResolvedValue(run)
    mockedFn(listAgentRunArtifacts).mockResolvedValue({ items: [graphArtifact] })
    mockedFn(getJob).mockResolvedValue(jobDetail as never)
    mockedFn(getLatestJobEvolution).mockResolvedValue(evolution)

    renderPage({ initialRunId: 'run_1', canDecide: false })
    await screen.findByText('大模型推理优化工程师')
    await user.click(screen.getByRole('tab', { name: '变更记录' }))

    expect(
      await screen.findByRole('button', { name: '重新跑一次演化分析' }),
    ).toBeDisabled()
    expect(
      screen.getByText('当前角色没有触发能力演化分析的权限。'),
    ).toBeInTheDocument()
    expect(analyzeJobEvolution).not.toHaveBeenCalled()
  })
})

describe('运行时就绪', () => {
  /*
   * `_fail_agent_readiness_on_worker_exit` 会在 worker 中途退出时静默把就绪位
   * 翻回 false。此前工作台照常渲染可用的输入框与「新建任务」，用户敲完指令点
   * 发送才拿到 503。现在读取服务端的就绪证明并直接说明缺哪一项。
   */
  it('运行时未就绪时禁用输入区与新建任务，并说明缺失组件', async () => {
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
    expect(screen.getByRole('button', { name: /新建任务/ })).toBeDisabled()
    expect(screen.getByRole('button', { name: '发送' })).toBeDisabled()
  })

  it('就绪时不渲染任何拦截提示', async () => {
    renderPage()

    await screen.findByText('数据源 1 / 1')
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
    await screen.findByText('数据源 1 / 1')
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
})

const jobGraph = {
  job: { job_id: 'job_1', name: '大模型推理优化工程师', level: 'P6' },
  field: { code: 'ai', display_name: '人工智能' },
  skills: [
    {
      relationship: { edge_id: 'edge_1', type: 'REQUIRES', weight: 0.9 },
      skill: {
        skill_id: 'sk_1',
        name: '推理引擎 vLLM',
        category: 'software_development',
      },
    },
    {
      relationship: { edge_id: 'edge_2', type: 'PREFERS', weight: 0.4 },
      skill: {
        skill_id: 'sk_2',
        name: '编译器 MLIR',
        category: 'software_development',
      },
    },
  ],
  evidences: [],
}

describe('1c 全景图谱', () => {
  /*
   * 此前 GraphTab 只渲染一串纯文本技能行：没有画布、没有筛选器、没有节点详情。
   * 现在直接复用 features/graphs 的 GraphCanvas，节点、筛选与关系表都是真的。
   */
  it('把岗位图谱渲染成可交互画布，而不是一串技能文本', async () => {
    const user = userEvent.setup()
    mockedFn(getAgentRun).mockResolvedValue(run)
    mockedFn(listAgentRunArtifacts).mockResolvedValue({ items: [graphArtifact] })
    mockedFn(getJob).mockResolvedValue(jobDetail as never)
    mockedFn(getJobGraph).mockResolvedValue(jobGraph)

    renderPage({ initialRunId: 'run_1' })
    await screen.findByText('大模型推理优化工程师')
    await user.click(screen.getByRole('tab', { name: '能力图谱' }))

    // 画布把岗位、领域与两个技能都投影成了真实节点。
    // 图形视图现在只有一个 role="application" 容器（旧的假 SVG 已删除），
    // 逐个节点的可读路径由表格视图承担。
    expect(
      await screen.findByRole('application', {
        name: /图谱总览，4 个节点、3 条关系/,
      }),
    ).toBeInTheDocument()
    // 关系表保留必备 / 加分的真实语义，不再靠一行文本表达。
    await user.click(screen.getByRole('button', { name: '表格' }))
    const table = screen.getByRole('table', { name: /关系列表/ })
    expect(within(table).getByText('必备技能')).toBeInTheDocument()
    expect(within(table).getByText('加分技能')).toBeInTheDocument()
    expect(within(table).getByText('推理引擎 vLLM')).toBeInTheDocument()
  })

  it('岗位在图谱里没有任何关系时给空态，而不是一张只有一个点的画布', async () => {
    const user = userEvent.setup()
    mockedFn(getAgentRun).mockResolvedValue(run)
    mockedFn(listAgentRunArtifacts).mockResolvedValue({ items: [graphArtifact] })
    mockedFn(getJob).mockResolvedValue(jobDetail as never)
    mockedFn(getJobGraph).mockResolvedValue({
      job: { job_id: 'job_1', name: '大模型推理优化工程师' },
      field: null,
      skills: [],
      evidences: [],
    })

    renderPage({ initialRunId: 'run_1' })
    await screen.findByText('大模型推理优化工程师')
    await user.click(screen.getByRole('tab', { name: '能力图谱' }))

    expect(
      await screen.findByText(/该岗位在图谱中还没有技能关系/),
    ).toBeInTheDocument()
    expect(screen.queryByRole('application', { name: /图谱总览/ })).toBeNull()
  })
})

describe('对话收起态', () => {
  it('收起执行流后只留下一条可展开的竖排轨道', async () => {
    const user = userEvent.setup()
    mockedFn(getAgentRun).mockResolvedValue(run)

    renderPage({ initialRunId: 'run_1' })
    await screen.findByText('数据源 1 / 1')

    await user.click(screen.getByRole('button', { name: '收起执行流' }))

    expect(screen.getByLabelText('执行流（已收起）')).toBeInTheDocument()
    expect(screen.queryByLabelText('指令输入')).toBeNull()

    await user.click(screen.getByRole('button', { name: '展开执行流' }))
    expect(screen.getByLabelText('指令输入')).toBeInTheDocument()
  })

  /*
   * ask_me 监督模式下，运行只能靠这一栏里的审批卡或追问表单继续。收起它会把
   * 唯一的推进入口藏起来，运行就此卡死。
   */
  it('运行等待人工确认时禁止收起，并强制展开已收起的对话', async () => {
    const user = userEvent.setup()
    mockedFn(getAgentRun).mockResolvedValue(run)
    mockedFn(getAgentAction).mockResolvedValue(
      actionProjection({ action_id: 'agact_9' }) as never,
    )

    renderPage({ initialRunId: 'run_1' })
    await screen.findByText('数据源 1 / 1')
    await user.click(screen.getByRole('button', { name: '收起执行流' }))
    expect(screen.getByLabelText('执行流（已收起）')).toBeInTheDocument()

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
    expect(screen.getByRole('button', { name: '收起执行流' })).toBeDisabled()
  })
})

describe('刷新恢复', () => {
  it('带 runId 深链时从真实后端恢复该 Run', async () => {
    mockedFn(getAgentRun).mockResolvedValue(run)
    renderPage({ initialRunId: 'run_1' })

    await waitFor(() =>
      expect(getAgentRun).toHaveBeenCalledWith('run_1', expect.anything()),
    )
    expect(await screen.findByText('发现新兴岗位')).toBeInTheDocument()
  })
})
