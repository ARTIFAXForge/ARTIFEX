import { render, screen, waitFor, within } from '@testing-library/react'
import userEvent from '@testing-library/user-event'
import { beforeEach, describe, expect, it, vi } from 'vitest'
import { ApiRequestError } from '../../api/client'
import {
  createEvaluationRun,
  getEvaluationRun,
  listEvaluationDatasets,
  listEvaluationFailures,
  type EvaluationDatasetPage,
  type EvaluationFailurePage,
  type EvaluationRun,
} from './api'
import { EvaluationPage } from './EvaluationPage'

vi.mock('./api', async () => {
  const actual = await vi.importActual<typeof import('./api')>('./api')
  return {
    ...actual,
    createEvaluationRun: vi.fn(),
    getEvaluationRun: vi.fn(),
    listEvaluationDatasets: vi.fn(),
    listEvaluationFailures: vi.fn(),
  }
})

const datasetPage: EvaluationDatasetPage = {
  items: [
    {
      dataset_id: 'evalset_matching',
      dataset_name: '人岗匹配验收集',
      evaluation_type: 'matching',
      dataset_version: '2026.08.1',
      prediction_model_version: 'evidence-grounded/2.2.0',
      description: '冻结的 100 个人岗对。',
      sample_count: 100,
      status: 'ready',
      content_sha256: 'a'.repeat(64),
      created_at: '2026-08-20T10:00:00Z',
    },
  ],
  page: 1,
  page_size: 20,
  total: 1,
  has_next: false,
}

const run: EvaluationRun = {
  run_id: 'evalrun_1',
  evaluation_type: 'matching',
  dataset_id: 'evalset_matching',
  model_version: 'evidence-grounded/2.2.0',
  status: 'succeeded',
  // accuracy 未达标、gap_precision 达标、coverage 没有阈值——三种判定各一。
  metrics: { accuracy: 0.881, gap_precision: 0.902, coverage: 0.97 },
  thresholds: { accuracy: 0.9, gap_precision: 0.9 },
  primary_metric: 'accuracy',
  metric_policy_version: 'metric-policy/1.0',
  sample_count: 100,
  passed: false,
  error_message: null,
  failed_cases_url: '/api/v1/evaluation/runs/evalrun_1/failures',
  started_at: '2026-08-30T02:00:00Z',
  finished_at: '2026-08-30T02:00:05Z',
  created_at: '2026-08-30T02:00:00Z',
}

const failurePage: EvaluationFailurePage = {
  items: [
    {
      failure_id: 'fail_1',
      run_id: 'evalrun_1',
      case_id: 'case_001',
      input_summary: '高级算法工程师 × 候选人 A',
      expected: { label: 'match' },
      actual: { label: 'partial' },
      error_type: 'label_mismatch',
      note: '证据不足导致置信度下降',
      created_at: '2026-08-30T02:00:05Z',
    },
  ],
  page: 1,
  page_size: 10,
  total: 1,
  has_next: false,
}

describe('EvaluationPage', () => {
  beforeEach(() => {
    vi.clearAllMocks()
    vi.mocked(listEvaluationDatasets).mockResolvedValue(datasetPage)
    vi.mocked(getEvaluationRun).mockResolvedValue(run)
    vi.mocked(listEvaluationFailures).mockResolvedValue(failurePage)
    vi.mocked(createEvaluationRun).mockResolvedValue({
      runId: 'evalrun_1',
      status: 'running',
    })
  })

  it('lines the datasets up as a table so样本数与版本可以对列比较', async () => {
    render(<EvaluationPage onOpenRun={vi.fn()} />)

    const table = await screen.findByRole('table', { name: '评测集' })
    const row = within(table).getByRole('row', { name: /人岗匹配验收集/ })

    expect(within(row).getAllByRole('cell').map((cell) => cell.textContent)).toEqual([
      '人岗匹配验收集',
      '人岗匹配',
      '100',
      '2026.08.1',
      'evidence-grounded/2.2.0',
      // 数据集不可变，sha256 是「同一份语料」的唯一凭据，必须露出来。
      'aaaaaaaaaaaa…',
    ])
  })

  it('starts a run and hands the run id back to the route', async () => {
    const user = userEvent.setup()
    const onOpenRun = vi.fn()
    render(<EvaluationPage canRun onOpenRun={onOpenRun} />)

    await user.click(await screen.findByRole('button', { name: /人岗匹配验收集/ }))
    await user.click(screen.getByRole('button', { name: '运行评测' }))

    await waitFor(() => expect(createEvaluationRun).toHaveBeenCalledWith({
      datasetId: 'evalset_matching',
      evaluationType: 'matching',
      // 留空时沿用数据集登记的默认模型版本。
      modelVersion: 'evidence-grounded/2.2.0',
    }))
    // 契约没有运行列表接口，run id 不回到路由就等于刷新即丢。
    expect(onOpenRun).toHaveBeenCalledWith('evalrun_1')
  })

  it('opens an evaluation result deep link even when no dataset is registered', async () => {
    vi.mocked(listEvaluationDatasets).mockResolvedValue({ ...datasetPage, items: [], total: 0 })
    render(<EvaluationPage runId="evalrun_1" onOpenRun={vi.fn()} />)

    // 全新部署（评测集为空）也必须能打开结果深链，此前结果面板嵌在「列表非空」分支里。
    expect(await screen.findByRole('table', { name: '评测指标' })).toBeInTheDocument()
    expect(screen.getByText('没有已注册的评测集')).toBeInTheDocument()
  })

  it('judges each metric against its own threshold and refuses to judge without one', async () => {
    render(<EvaluationPage runId="evalrun_1" onOpenRun={vi.fn()} />)

    const table = await screen.findByRole('table', { name: '评测指标' })
    const rows = within(table).getAllByRole('row')
    const cells = (label: string) => within(
      rows.find((row) => within(row).queryByText(label)) as HTMLElement,
    ).getAllByRole('cell').map((cell) => cell.textContent)

    expect(cells('accuracy')).toEqual(['accuracy主指标', '88.10%', '90.00%', '未达标'])
    expect(cells('gap_precision')).toEqual(['gap_precision', '90.20%', '90.00%', '达标'])
    // 没有阈值就不判定——把「没有标准」显示成「通过」是撒谎。
    expect(cells('coverage')).toEqual(['coverage', '97.00%', '未设阈值', '不判定'])
    expect(screen.getByText('有指标未达到阈值')).toBeVisible()
  })

  it('shows the failed cases with expected against actual', async () => {
    render(<EvaluationPage runId="evalrun_1" onOpenRun={vi.fn()} />)

    expect(await screen.findByText('case_001')).toBeVisible()
    expect(screen.getByText('高级算法工程师 × 候选人 A')).toBeVisible()
    expect(screen.getByText(/"label": "match"/)).toBeVisible()
    expect(screen.getByText(/"label": "partial"/)).toBeVisible()
  })

  it('keeps polling until the run reaches a terminal status', async () => {
    vi.mocked(getEvaluationRun)
      .mockResolvedValueOnce({ ...run, status: 'running', passed: null, metrics: {} })
      .mockResolvedValue(run)

    render(<EvaluationPage runId="evalrun_1" onOpenRun={vi.fn()} />)

    expect(await screen.findByText('运行中')).toBeVisible()
    await waitFor(
      () => expect(screen.getByText('已完成')).toBeVisible(),
      { timeout: 5000 },
    )
    expect(vi.mocked(getEvaluationRun).mock.calls.length).toBeGreaterThan(1)
  })

  it('hides the run controls when the role cannot run analyses', async () => {
    const user = userEvent.setup()
    render(<EvaluationPage onOpenRun={vi.fn()} />)

    await user.click(await screen.findByRole('button', { name: /人岗匹配验收集/ }))
    expect(screen.queryByRole('button', { name: '运行评测' })).not.toBeInTheDocument()
    expect(screen.getByText(/发起评测需要分析运行权限/)).toBeVisible()
  })

  it('explains a 403 instead of leaking the transport error', async () => {
    const user = userEvent.setup()
    vi.mocked(createEvaluationRun).mockRejectedValue(
      new ApiRequestError(403, 'FORBIDDEN', 'forbidden'),
    )
    render(<EvaluationPage canRun onOpenRun={vi.fn()} />)

    await user.click(await screen.findByRole('button', { name: /人岗匹配验收集/ }))
    await user.click(screen.getByRole('button', { name: '运行评测' }))

    expect(await screen.findByText('当前角色没有发起评测的权限。')).toBeVisible()
  })
})
