import { render, screen, waitFor, within } from '@testing-library/react'
import userEvent from '@testing-library/user-event'
import { afterAll, beforeAll, beforeEach, describe, expect, it, vi } from 'vitest'
import { ApiRequestError } from '../../api/client'
import {
  createAcceptanceRun,
  getAcceptanceCapabilities,
  getAcceptanceRun,
  listAcceptanceRuns,
  type AcceptanceCapabilities,
  type AcceptanceRun,
  type AcceptanceRunDetail,
  type AcceptanceRunPage,
} from './api'
import { EvaluationPage } from './EvaluationPage'

vi.mock('./api', async () => {
  const actual = await vi.importActual<typeof import('./api')>('./api')
  return {
    ...actual,
    createAcceptanceRun: vi.fn(),
    getAcceptanceCapabilities: vi.fn(),
    getAcceptanceRun: vi.fn(),
    listAcceptanceRuns: vi.fn(),
  }
})

// jsdom 没有 <dialog> 的 showModal/close；结果抽屉靠它们打开，这里补最小实现。
const showModalDescriptor = Object.getOwnPropertyDescriptor(HTMLDialogElement.prototype, 'showModal')
const closeDescriptor = Object.getOwnPropertyDescriptor(HTMLDialogElement.prototype, 'close')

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

const jdModels = [
  { id: 'kimi-k2.7-code', label: 'Kimi K2.7 Code' },
  { id: 'kimi-k3', label: 'Kimi K3' },
]
const resumeModels = [{ id: 'mimo-v2.5', label: 'MiMo v2.5' }]

const capabilities: AcceptanceCapabilities = {
  dataset_available: true,
  dataset_id: 'xh-202621-acceptance-v1',
  dataset_version: '1.0.2',
  data_nature: 'deterministic_synthetic_anonymized',
  policy_version: 'xh-202621-semantic-acceptance/1.3.0',
  sample_limits: [10, 20, 50],
  max_concurrency: 40,
  unavailable_reason: null,
  phases: [
    {
      phase: 'jd',
      label: 'JD 解析',
      description: '调用生产 JD 抽取器逐条解析冻结的岗位描述。',
      total_cases: 120,
      metric_name: 'jd_semantic_accuracy',
      threshold: 0.9,
      profile_scenario: 'acceptance_jd',
      default_model: 'kimi-k2.7-code',
      default_concurrency: 4,
      available_models: jdModels,
      active_run_id: null,
    },
    {
      phase: 'resume',
      label: '简历解析',
      description: '调用生产简历抽取器逐条解析冻结的简历文本。',
      total_cases: 100,
      metric_name: 'resume_semantic_accuracy',
      threshold: 0.9,
      profile_scenario: 'acceptance_resume',
      default_model: 'mimo-v2.5',
      default_concurrency: 4,
      available_models: resumeModels,
      active_run_id: null,
      dataset_id: 'resume-smoke-v2',
      dataset_version: '1.0.0',
    },
    {
      phase: 'matching',
      label: '人岗匹配',
      description: '先解析样本关联的简历，再按技能锚点命中数分档。',
      total_cases: 100,
      metric_name: 'matching_accuracy',
      threshold: 0.9,
      profile_scenario: 'acceptance_resume',
      default_model: 'mimo-v2.5',
      default_concurrency: 4,
      available_models: resumeModels,
      active_run_id: null,
    },
  ],
}

const finishedRun: AcceptanceRun = {
  run_id: 'eval_acc_1',
  phase: 'jd',
  status: 'succeeded',
  sample_limit: 10,
  concurrency: 8,
  is_sampled: true,
  total_cases: 10,
  completed_cases: 10,
  failed_cases: 1,
  progress: [{ phase: 'jd', finished: 10, total: 10, succeeded: 9, failed: 1 }],
  profile_scenario: 'acceptance_jd',
  requested_model: 'kimi-k3',
  effective_model: 'kimi-k3',
  dataset_id: 'xh-202621-acceptance-v1',
  dataset_version: '1.0.2',
  taxonomy_sha256: 'a'.repeat(64),
  primary_metric: 'jd_semantic_accuracy',
  metric_policy_version: 'xh-202621-semantic-acceptance/1.3.0',
  metrics: { jd_semantic_accuracy: 0.9412, required_skill_micro_f1: 0.97 },
  thresholds: { jd_semantic_accuracy: 0.9 },
  passed: true,
  error_message: null,
  attempt_count: 1,
  requested_by: 'user_1',
  started_at: '2026-09-04T02:00:00Z',
  finished_at: '2026-09-04T02:03:00Z',
  created_at: '2026-09-04T02:00:00Z',
  updated_at: '2026-09-04T02:03:00Z',
}

const runningRun: AcceptanceRun = {
  ...finishedRun,
  run_id: 'eval_acc_2',
  phase: 'matching',
  status: 'running',
  sample_limit: null,
  is_sampled: false,
  total_cases: 200,
  completed_cases: 60,
  failed_cases: 0,
  progress: [
    { phase: 'resume', finished: 60, total: 100, succeeded: 60, failed: 0 },
    { phase: 'matching', finished: 0, total: 100, succeeded: 0, failed: 0 },
  ],
  profile_scenario: 'acceptance_resume',
  requested_model: null,
  effective_model: 'mimo-v2.5',
  primary_metric: 'matching_accuracy',
  metrics: {},
  thresholds: { matching_accuracy: 0.9 },
  passed: null,
  finished_at: null,
}

const detail: AcceptanceRunDetail = {
  ...finishedRun,
  report: {
    semantic_accuracy: 0.9412,
    sample_count: 10,
    component_scores: { required_skills: 0.95 },
  },
  failures: [
    {
      case_id: 'jd_007',
      score: 0.62,
      components: { required_skills: 0.5 },
      missing_prediction: false,
      error_type: null,
      error: null,
    },
    {
      case_id: 'jd_009',
      score: 0,
      components: {},
      missing_prediction: true,
      error_type: 'APITimeoutError',
      error: '上游超时',
    },
  ],
  unmapped_diagnostics: [
    {
      case_id: 'jd_007',
      metric: 'jd',
      field: 'required_skills',
      kind: 'skill',
      surface_form: '容器调度平台',
      normalized_form: '容器调度平台',
      status: 'automatic_unmapped_miss',
    },
  ],
  prediction_sha256: { jd: 'b'.repeat(64) },
  llm_profile: { model: 'kimi-k3' },
}

function page(items: AcceptanceRun[]): AcceptanceRunPage {
  return { items, page: 1, page_size: 20, total: items.length, has_next: false }
}

describe('EvaluationPage', () => {
  beforeEach(() => {
    vi.clearAllMocks()
    vi.mocked(getAcceptanceCapabilities).mockResolvedValue(capabilities)
    vi.mocked(listAcceptanceRuns).mockResolvedValue(page([finishedRun]))
    vi.mocked(getAcceptanceRun).mockResolvedValue(detail)
    vi.mocked(createAcceptanceRun).mockResolvedValue({
      ...finishedRun,
      run_id: 'eval_acc_new',
      status: 'pending',
      passed: null,
      metrics: {},
    })
  })

  it('renders the three phase cards with frozen counts, gates and default models', async () => {
    render(<EvaluationPage canRun onOpenRun={vi.fn()} />)

    const jd = await screen.findByRole('article', { name: 'JD 解析' })
    expect(within(jd).getByText('120 条冻结样本')).toBeVisible()
    expect(within(jd).getByText(/≥ 90\.00%/)).toBeVisible()
    expect(within(jd).getByText('Kimi K2.7 Code（默认）')).toBeVisible()
    const resume = screen.getByRole('article', { name: '简历解析' })
    // 简历解析与人岗匹配走独立的 acceptance_resume 场景，默认模型是 MiMo v2.5。
    expect(within(resume).getByText('MiMo v2.5（默认）')).toBeVisible()
    expect(within(resume).getByText('acceptance_resume')).toBeVisible()
    expect(within(resume).getByText('resume-smoke-v2')).toBeVisible()
    expect(screen.getByRole('article', { name: '人岗匹配' })).toBeVisible()
    expect(screen.getByText('xh-202621-acceptance-v1')).toBeVisible()
    expect(screen.getByText('为保证评测稳定，请不要在评测时使用其他功能')).toBeVisible()
    expect(within(jd).queryByRole('combobox', { name: '样本数' })).not.toBeInTheDocument()
    expect(within(jd).getByRole('spinbutton', { name: /^并发数/ })).toHaveValue(4)
    expect(within(jd).getByRole('spinbutton', { name: /^并发数/ })).toHaveAttribute('max', '40')
  })

  it('starts a full run with the default model and opens it', async () => {
    const user = userEvent.setup()
    const onOpenRun = vi.fn()
    render(<EvaluationPage canRun onOpenRun={onOpenRun} />)

    const resume = await screen.findByRole('article', { name: '简历解析' })
    const concurrency = within(resume).getByRole('spinbutton', { name: /^并发数/ })
    await user.clear(concurrency)
    await user.type(concurrency, '40')
    await user.click(within(resume).getByRole('button', { name: '开始评测' }))

    // 页面固定跑完整冻结集，仍沿用该阶段的默认模型并允许调整并发数。
    await waitFor(() => expect(createAcceptanceRun).toHaveBeenCalledWith({
      phase: 'resume',
      sampleLimit: null,
      model: 'mimo-v2.5',
      concurrency: 40,
    }))
    expect(onOpenRun).toHaveBeenCalledWith('eval_acc_new')
  })

  it('shows each phase its latest run right on the card', async () => {
    vi.mocked(listAcceptanceRuns).mockResolvedValue(page([runningRun, finishedRun]))
    const onOpenRun = vi.fn()
    const user = userEvent.setup()
    render(<EvaluationPage canRun onOpenRun={onOpenRun} />)

    const jd = await screen.findByRole('article', { name: 'JD 解析' })
    const jdLatest = within(jd).getByLabelText('JD 解析最近一次运行')
    await waitFor(() => expect(within(jdLatest).getByText('94.12%')).toBeVisible())
    expect(within(jdLatest).getByText('达标')).toBeVisible()
    expect(within(jdLatest).getByText('抽样 · 前 10 条')).toBeVisible()
    await user.click(within(jdLatest).getByRole('button', { name: '查看结果' }))
    expect(onOpenRun).toHaveBeenCalledWith('eval_acc_1')
    expect(within(jd).getByRole('button', { name: '其他评测运行中' })).toBeDisabled()
    expect(within(jd).getByRole('spinbutton', { name: /^并发数/ })).toBeDisabled()

    const matching = screen.getByRole('article', { name: '人岗匹配' })
    const matchingLatest = within(matching).getByLabelText('人岗匹配最近一次运行')
    expect(within(matchingLatest).getByRole('progressbar')).toHaveAttribute('aria-valuenow', '60')
    expect(within(matching).getByRole('button', { name: '运行中…' })).toBeDisabled()
    await user.click(within(matchingLatest).getByRole('button', { name: '查看进度' }))
    expect(onOpenRun).toHaveBeenCalledWith('eval_acc_2')

    const resume = screen.getByRole('article', { name: '简历解析' })
    expect(within(resume).getByText('还没有运行过')).toBeVisible()
    expect(within(resume).getByRole('button', { name: '其他评测运行中' })).toBeDisabled()
  })

  it('rejects concurrency above the maximum before starting', async () => {
    const user = userEvent.setup()
    render(<EvaluationPage canRun onOpenRun={vi.fn()} />)

    const jd = await screen.findByRole('article', { name: 'JD 解析' })
    const input = within(jd).getByRole('spinbutton', { name: /^并发数/ })
    await user.clear(input)
    await user.type(input, '41')

    expect(within(jd).getByText('请输入 1 到 40 之间的整数。')).toBeVisible()
    expect(within(jd).getByRole('button', { name: '开始评测' })).toBeDisabled()
    expect(createAcceptanceRun).not.toHaveBeenCalled()
  })

  it('keeps the page-one phase cards polling while the table is on page two', async () => {
    const user = userEvent.setup()
    let pageOneCalls = 0
    const finishedMatching: AcceptanceRun = {
      ...runningRun,
      status: 'succeeded',
      completed_cases: runningRun.total_cases,
      passed: true,
      metrics: { matching_accuracy: 0.95 },
      finished_at: '2026-09-04T02:04:00Z',
    }
    vi.mocked(listAcceptanceRuns).mockImplementation(async (options) => {
      if (options?.page === 1) {
        pageOneCalls += 1
        return {
          ...page([pageOneCalls === 1 ? runningRun : finishedMatching]),
          total: 21,
          has_next: true,
        }
      }
      return { ...page([finishedRun]), page: 2, total: 21 }
    })

    render(<EvaluationPage canRun onOpenRun={vi.fn()} />)
    const matching = await screen.findByRole('article', { name: '人岗匹配' })
    expect(within(matching).getByRole('button', { name: '运行中…' })).toBeDisabled()

    await user.click(await screen.findByRole('button', { name: '下一页' }))
    await waitFor(() => expect(
      vi.mocked(listAcceptanceRuns).mock.calls.some(([options]) => options?.page === 2),
    ).toBe(true))

    await waitFor(() => expect(pageOneCalls).toBeGreaterThan(1), { timeout: 5_000 })
    expect(within(matching).getByRole('button', { name: '开始评测' })).toBeEnabled()
    expect(within(matching).getByText('95.00%')).toBeVisible()
  }, 7_000)

  it('lists runs with progress, sample badges and verdicts', async () => {
    vi.mocked(listAcceptanceRuns).mockResolvedValue(page([runningRun, finishedRun]))
    render(<EvaluationPage onOpenRun={vi.fn()} />)

    const table = await screen.findByRole('table', { name: '评测运行列表' })
    const finished = within(table).getByRole('row', { name: /JD 解析/ })
    expect(within(finished).getByText('抽样 · 前 10 条')).toBeVisible()
    expect(within(finished).getByText('94.12%')).toBeVisible()
    expect(within(finished).getByText('达标')).toBeVisible()
    expect(within(finished).getByText('1 失败')).toBeVisible()
    expect(within(finished).getByRole('button', { name: '查看结果' })).toBeVisible()

    const running = within(table).getByRole('row', { name: /人岗匹配/ })
    expect(within(running).getByText('运行中')).toBeVisible()
    expect(within(running).getByText('全量')).toBeVisible()
    const bar = within(running).getByRole('progressbar')
    expect(bar).toHaveAttribute('aria-valuenow', '60')
    expect(bar).toHaveAttribute('aria-valuemax', '200')
    expect(within(running).getByText('未判定')).toBeVisible()
    expect(within(running).getByRole('button', { name: '查看进度' })).toBeVisible()
  })

  it('keeps polling the drawer until the run reaches a terminal status', async () => {
    vi.mocked(getAcceptanceRun)
      .mockResolvedValueOnce({ ...detail, status: 'running', passed: null, metrics: {}, failures: [], unmapped_diagnostics: [], completed_cases: 4 })
      .mockResolvedValue(detail)

    render(<EvaluationPage runId="eval_acc_1" onOpenRun={vi.fn()} />)

    const dialog = await screen.findByRole('dialog')
    await waitFor(() => expect(within(dialog).getByText('运行中')).toBeVisible())
    expect(within(dialog).getByRole('progressbar')).toHaveAttribute('aria-valuenow', '4')
    await waitFor(
      () => expect(within(dialog).getByText('已完成')).toBeVisible(),
      { timeout: 8000 },
    )
    expect(vi.mocked(getAcceptanceRun).mock.calls.length).toBeGreaterThan(1)
  }, 10000)

  it('opens the result in a drawer with sample warning, metrics, failures and diagnostics', async () => {
    const user = userEvent.setup()
    const onOpenRun = vi.fn()
    render(<EvaluationPage runId="eval_acc_1" onOpenRun={onOpenRun} />)

    const dialog = await screen.findByRole('dialog')
    await waitFor(() => expect(within(dialog).getByRole('heading', { name: 'JD 解析 · eval_acc_1' })).toBeVisible())
    expect(within(dialog).getByRole('note')).toHaveTextContent('这是抽样运行（前 10 条）')
    expect(within(dialog).getByText('主指标达到阈值')).toBeVisible()

    const metrics = within(dialog).getByRole('table', { name: '评测指标' })
    const rows = within(metrics).getAllByRole('row')
    const cells = (label: string) => within(
      rows.find((row) => within(row).queryByText(label)) as HTMLElement,
    ).getAllByRole('cell').map((cell) => cell.textContent)
    expect(cells('jd_semantic_accuracy')).toEqual(['jd_semantic_accuracy主指标', '94.12%', '90.00%', '达标'])
    // 没有阈值的指标只报告，不判定——把「没有标准」显示成「通过」是撒谎。
    expect(cells('required_skill_micro_f1')).toEqual(['required_skill_micro_f1', '97.00%', '未设阈值', '不判定'])
    const components = within(dialog).getByRole('table', { name: '分项均分' })
    expect(within(components).getByText('95.00%')).toBeVisible()

    // jd_007 同时出现在失败样例和未映射表述表里，锁定到失败样例的标题。
    expect(within(dialog).getByText('jd_007', { selector: 'strong' })).toBeVisible()
    expect(within(dialog).getByText('得分 62.00%')).toBeVisible()
    expect(within(dialog).getByText('jd_009', { selector: 'strong' })).toBeVisible()
    expect(within(dialog).getByText('没有预测结果')).toBeVisible()
    expect(within(dialog).getByText('APITimeoutError')).toBeVisible()
    expect(within(dialog).getByText('上游超时')).toBeVisible()
    expect(within(dialog).getByText('容器调度平台')).toBeVisible()
    expect(within(dialog).queryByText('数据集声明的局限')).not.toBeInTheDocument()
    expect(within(dialog).getByText('并发数')).toBeVisible()
    expect(within(dialog).getByText('8')).toBeVisible()
    // 请求模型与实际模型各占一行，两处都要如实显示。
    expect(within(dialog).getAllByText('kimi-k3', { selector: 'dd code' })).toHaveLength(2)

    // 关掉抽屉就是把 run id 从路由里拿掉。
    await user.click(within(dialog).getByRole('button', { name: '关闭' }))
    expect(onOpenRun).toHaveBeenCalledWith(null)
  })

  it('surfaces a failed run through its error message', async () => {
    vi.mocked(getAcceptanceRun).mockResolvedValue({
      ...detail,
      status: 'failed',
      passed: null,
      metrics: {},
      failures: [],
      unmapped_diagnostics: [],
      error_message: 'RuntimeError: provider exploded',
    })
    render(<EvaluationPage runId="eval_acc_1" onOpenRun={vi.fn()} />)

    const dialog = await screen.findByRole('dialog')
    expect(await within(dialog).findByText('RuntimeError: provider exploded')).toBeVisible()
    expect(within(dialog).getByText('失败')).toBeVisible()
  })

  it('hides the start controls when the role cannot run analyses', async () => {
    render(<EvaluationPage onOpenRun={vi.fn()} />)

    await screen.findByRole('article', { name: 'JD 解析' })
    expect(screen.queryByRole('button', { name: '开始评测' })).not.toBeInTheDocument()
    expect(screen.getByText(/发起评测需要分析运行权限/)).toBeVisible()
  })

  it('explains a 403 and relays the server message on 409', async () => {
    const user = userEvent.setup()
    vi.mocked(createAcceptanceRun)
      .mockRejectedValueOnce(new ApiRequestError(403, 'FORBIDDEN', 'forbidden'))
      .mockRejectedValueOnce(new ApiRequestError(409, 'EVALUATION_ACCEPTANCE_RUN_ACTIVE', '同一时间只能运行一项评测；简历解析已在排队或运行中'))
    render(<EvaluationPage canRun onOpenRun={vi.fn()} />)

    const resume = await screen.findByRole('article', { name: '简历解析' })
    await user.click(within(resume).getByRole('button', { name: '开始评测' }))
    expect(await screen.findByText('当前角色没有发起评测的权限。')).toBeVisible()

    await user.click(within(resume).getByRole('button', { name: '开始评测' }))
    expect(await screen.findByText('同一时间只能运行一项评测；简历解析已在排队或运行中')).toBeVisible()
  })

  it('reports an unavailable frozen dataset instead of empty cards', async () => {
    vi.mocked(getAcceptanceCapabilities).mockResolvedValue({
      ...capabilities,
      dataset_available: false,
      unavailable_reason: '冻结验收数据集不存在: /srv/missing/manifest.json',
      phases: [],
    })
    vi.mocked(listAcceptanceRuns).mockResolvedValue(page([]))
    render(<EvaluationPage canRun onOpenRun={vi.fn()} />)

    expect(await screen.findByText('冻结验收数据集不存在: /srv/missing/manifest.json')).toBeVisible()
    expect(screen.queryByRole('article', { name: 'JD 解析' })).not.toBeInTheDocument()
    expect(await screen.findByText('还没有评测运行')).toBeVisible()
  })
})
