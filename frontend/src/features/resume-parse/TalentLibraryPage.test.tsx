import { fireEvent, render, screen, waitFor, within } from '@testing-library/react'
import { beforeEach, describe, expect, it, vi } from 'vitest'

import { getTalentProfile, getTalents } from './api.ts'
import {
  TalentLibraryPage,
  type TalentLibraryPageProps,
} from './TalentLibraryPage.tsx'
import type { TalentPage, TalentProfile } from './types.ts'

vi.mock('./api.ts', () => ({
  getTodayStats: vi.fn(),
  getParseQueue: vi.fn(),
  uploadParseFiles: vi.fn(),
  getReviewResume: vi.fn(),
  patchReviewItem: vi.fn(),
  confirmResume: vi.fn(),
  deleteParseItem: vi.fn(),
  getTalents: vi.fn(),
  getTalentProfile: vi.fn(),
  searchGraphJobs: vi.fn(),
  createMatchReport: vi.fn(),
  getMatchReport: vi.fn(),
  generateLearningPlan: vi.fn(),
}))

/** 真实简历、匹配与岗位资源组合后的人才列表视图样例。 */
const talentPage: TalentPage = {
  items: [
    {
      id: '1024',
      name: '张明',
      target_job: '大模型算法工程师',
      top_skills: ['Python', 'PyTorch', '微调'],
      skill_total: 24,
      confidence: 0.932,
      manual_confirmed: false,
      last_score: 78,
      imported_at: '2026-08-27',
    },
    {
      id: '2048',
      name: '李晓雨',
      target_job: '数据开发工程师',
      top_skills: ['SQL', 'Spark', 'Flink'],
      skill_total: 23,
      confidence: 0.964,
      manual_confirmed: false,
      last_score: 84,
      imported_at: '2026-08-27',
    },
    {
      id: '3072',
      name: '王浩',
      target_job: 'NLP 算法实习',
      top_skills: ['Python', 'LangChain'],
      skill_total: 19,
      confidence: 0.881,
      manual_confirmed: true,
      last_score: null,
      imported_at: '2026-08-26',
    },
    {
      id: '4096',
      name: '陈志远',
      target_job: '机器学习工程师',
      top_skills: ['Python', 'K8s', 'MLOps'],
      skill_total: 22,
      confidence: 0.95,
      manual_confirmed: false,
      last_score: 71,
      imported_at: '2026-08-25',
    },
  ],
  page: 1,
  page_size: 20,
  total: 4,
  has_next: false,
  snapshot_limit: 100,
  snapshot_truncated: false,
  match_snapshot_limit: 500,
  match_snapshot_truncated: false,
}

/** 真实简历详情与匹配资源组合后的人才详情视图样例。 */
const talentProfile: TalentProfile = {
  id: '1024',
  name: '张明',
  status_label: '画像可用',
  confidence: 0.932,
  manual_confirmed: false,
  degree: '硕士',
  years_label: '3 年经验',
  work_experience_years: 3,
  city: '合肥',
  target_job: '大模型算法工程师',
  skill_total: 24,
  skill_groups: [
    {
      label: '编程语言',
      skills: [
        {
          name: 'Python',
          level: 3,
          evidence_count: 6,
          evidence_snippet: '使用 Python 构建训练与评测流水线。',
        },
        { name: 'C++', level: 2, evidence_count: 3, evidence_snippet: null },
      ],
    },
  ],
  versions: [
    {
      version: 'v1',
      date: '2026-08-27T10:24:00+08:00',
      confidence: 0.932,
      current: true,
    },
  ],
  history_reports: [
    {
      report_id: '2088',
      job_name: '大模型算法工程师',
      score: 78,
      date: '2026-08-20',
    },
  ],
  history_truncated: false,
  history_limit: 100,
  latest_report: {
    report_id: '2088',
    score: 78,
    job_name: '大模型算法工程师',
    missing: 4,
    improve: 5,
    owned: 12,
  },
}

function renderPage(overrides: Partial<TalentLibraryPageProps> = {}) {
  const props: TalentLibraryPageProps = {
    onOpenProfile: vi.fn(),
    onOpenReport: vi.fn(),
    onOpenParse: vi.fn(),
    ...overrides,
  }
  return { ...render(<TalentLibraryPage {...props} />), props }
}

function rowOf(name: string): HTMLElement {
  const cell = screen.getByText(name)
  const row = cell.closest('[role="row"]')
  if (!(row instanceof HTMLElement)) {
    throw new Error(`未找到「${name}」所在行`)
  }
  return row
}

function readBlob(blob: Blob): Promise<string> {
  return new Promise((resolve, reject) => {
    const reader = new FileReader()
    reader.onload = () => resolve(String(reader.result))
    reader.onerror = () => reject(reader.error)
    reader.readAsText(blob)
  })
}

describe('TalentLibraryPage（UI-W6 人才库）', () => {
  beforeEach(() => {
    vi.clearAllMocks()
    vi.mocked(getTalents).mockResolvedValue(talentPage)
    vi.mocked(getTalentProfile).mockResolvedValue(talentProfile)
  })

  it('渲染头部计数与 4 行候选人（含人工确认置信度标注）', async () => {
    renderPage()

    expect(await screen.findByText('张明')).toBeVisible()
    expect(screen.getByText('共 4 人 · 画像可用')).toBeVisible()
    expect(screen.getByText('李晓雨')).toBeVisible()
    expect(screen.getByText('王浩')).toBeVisible()
    expect(screen.getByText('陈志远')).toBeVisible()

    // 置信度：绿色纯百分比 vs 琥珀「88.1%*人工确认」。
    expect(screen.getByText('93.2%')).toBeVisible()
    expect(screen.getByText('96.4%')).toBeVisible()
    expect(screen.getByText('95.0%')).toBeVisible()
    expect(screen.getByText('88.1%*人工确认')).toBeVisible()

    // 核心技能：3 枚 chip + mono「+N」（N = 技能总数 − 展示数）。
    expect(screen.getByText('+21')).toBeVisible()
    expect(screen.getByText('+20')).toBeVisible()
    expect(screen.getByText('+17')).toBeVisible()
    expect(screen.getByText('+19')).toBeVisible()

    // 最近匹配空态与导入时间。
    expect(screen.getByText('—')).toBeVisible()
    expect(screen.getAllByText('08-27')).toHaveLength(2)

    // 筛选排下拉 chip。
    expect(screen.getByRole('button', { name: '意向岗位 ▾' })).toBeVisible()
    expect(screen.getByRole('button', { name: '导入时间 ▾' })).toBeVisible()
    expect(screen.getByRole('button', { name: '匹配分区间 ▾' })).toBeVisible()

    // 操作列：无报告的行（王浩）不显示「报告」链接。
    expect(within(rowOf('王浩')).getByRole('button', { name: '画像' })).toBeVisible()
    expect(within(rowOf('王浩')).queryByRole('button', { name: '报告' })).toBeNull()
    expect(screen.getAllByRole('button', { name: '报告' })).toHaveLength(3)
  })

  it('快照超过后端单页上限时不把局部计数冒充全量', async () => {
    vi.mocked(getTalents).mockResolvedValueOnce({
      ...talentPage,
      snapshot_truncated: true,
    })
    renderPage()

    expect(
      await screen.findByText(
        '候选人列表与总数仅覆盖最近 100 条记录，不是全量统计。',
      ),
    ).toBeVisible()
  })

  it('行点击打开快览抽屉并渲染版本与最近诊断', async () => {
    renderPage()
    fireEvent.click(await screen.findByText('张明'))

    expect(await screen.findByText('候选人快览')).toBeVisible()
    expect(getTalentProfile).toHaveBeenCalledWith('1024', expect.anything())

    // 解析版本卡（全角「｜」分隔）。
    expect(
      await screen.findByText('v1 · 2026-08-27 10:24 · 置信度 93.2%'),
    ).toBeVisible()
    expect(screen.queryByText(/可回溯/)).toBeNull()

    // 头像行副行与最近诊断卡。
    expect(screen.getByText('硕士 · 3 年 · 合肥')).toBeVisible()
    expect(screen.getByText('缺失 4 · 待提升 5 · 已具备 12')).toBeVisible()

    // 选中行操作列变为加粗「快览打开 ›」。
    expect(screen.getByText('快览打开 ›')).toBeVisible()

    // 底部按钮组。
    expect(
      screen.getByRole('button', { name: '查看完整画像' }),
    ).toBeVisible()
    expect(
      screen.getByRole('button', { name: '查看诊断报告' }),
    ).toBeEnabled()
    expect(
      screen.getByRole('button', { name: '导入新简历' }),
    ).toBeVisible()

    // ✕ 关闭抽屉。
    fireEvent.click(screen.getByRole('button', { name: '关闭快览' }))
    expect(screen.queryByText('候选人快览')).toBeNull()
  })

  it('抽屉按钮回调：完整画像 / 诊断报告 / 导入新简历', async () => {
    const { props } = renderPage()
    fireEvent.click(await screen.findByText('张明'))
    await screen.findByText('v1 · 2026-08-27 10:24 · 置信度 93.2%')

    fireEvent.click(screen.getByRole('button', { name: '查看完整画像' }))
    expect(props.onOpenProfile).toHaveBeenCalledWith('1024')

    fireEvent.click(screen.getByRole('button', { name: '查看诊断报告' }))
    expect(props.onOpenReport).toHaveBeenCalledWith('2088')

    fireEvent.click(screen.getByRole('button', { name: '导入新简历' }))
    expect(props.onOpenParse).toHaveBeenCalledTimes(1)
  })

  it('点击行内技能 chip 添加黑色技能筛选并重新拉取', async () => {
    renderPage()
    fireEvent.click(await screen.findByRole('button', { name: 'SQL' }))

    expect(
      await screen.findByRole('button', { name: '技能: SQL ✕' }),
    ).toBeVisible()
    await waitFor(() => {
      expect(getTalents).toHaveBeenLastCalledWith(
        expect.objectContaining({ skill: 'SQL' }),
      )
    })
    // 点击技能 chip 不应误开抽屉。
    expect(screen.queryByText('候选人快览')).toBeNull()

    // ✕ 移除筛选。
    fireEvent.click(screen.getByRole('button', { name: '技能: SQL ✕' }))
    await waitFor(() => {
      expect(getTalents).toHaveBeenLastCalledWith(
        expect.objectContaining({ skill: undefined }),
      )
    })
  })

  it('操作列「画像 / 报告」链接直达且不打开抽屉', async () => {
    const { props } = renderPage()
    await screen.findByText('李晓雨')

    fireEvent.click(
      within(rowOf('李晓雨')).getByRole('button', { name: '画像' }),
    )
    expect(props.onOpenProfile).toHaveBeenCalledWith('2048')
    expect(screen.queryByText('候选人快览')).toBeNull()

    fireEvent.click(
      within(rowOf('李晓雨')).getByRole('button', { name: '报告' }),
    )
    await waitFor(() => {
      expect(props.onOpenReport).toHaveBeenCalledWith('2088')
    })
  })

  it('忽略空岗位筛选项，并将空岗位安全导出为空 CSV 单元格', async () => {
    const nullablePage: TalentPage = {
      ...talentPage,
      items: [
        { ...talentPage.items[0], target_job: null },
        ...talentPage.items.slice(1),
      ],
    }
    vi.mocked(getTalents).mockResolvedValueOnce(nullablePage)
    const createObjectUrl = vi.fn((blob: Blob) => `blob:talents-${blob.size}`)
    Object.defineProperty(URL, 'createObjectURL', {
      configurable: true,
      value: createObjectUrl,
    })
    Object.defineProperty(URL, 'revokeObjectURL', {
      configurable: true,
      value: vi.fn(),
    })
    const anchorClick = vi
      .spyOn(HTMLAnchorElement.prototype, 'click')
      .mockImplementation(() => undefined)

    renderPage()
    expect(await screen.findByText('张明')).toBeVisible()
    expect(within(rowOf('张明')).getAllByRole('gridcell')[1]).toHaveTextContent(
      '—',
    )

    fireEvent.click(screen.getByRole('button', { name: '意向岗位 ▾' }))
    expect(
      within(screen.getByRole('menu'))
        .getAllByRole('menuitem')
        .map((item) => item.textContent),
    ).toEqual(['数据开发工程师', 'NLP 算法实习', '机器学习工程师'])

    fireEvent.click(screen.getByRole('button', { name: '导出筛选结果' }))
    const exportedBlob = createObjectUrl.mock.calls[0]?.[0]
    expect(exportedBlob).toBeInstanceOf(Blob)
    const csv = await readBlob(exportedBlob)
    expect(csv).toContain('"张明",""')
    expect(csv).not.toContain('"null"')
    anchorClick.mockRestore()
  })
})
