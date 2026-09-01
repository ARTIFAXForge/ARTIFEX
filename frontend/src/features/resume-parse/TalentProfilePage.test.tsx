import { fireEvent, render, screen, waitFor } from '@testing-library/react'
import { beforeEach, describe, expect, it, vi } from 'vitest'

import {
  createMatchReport,
  getTalentProfile,
  reparseResume,
  searchGraphJobs,
} from './api.ts'
import {
  TalentProfilePage,
  type TalentProfilePageProps,
} from './TalentProfilePage.tsx'
import type { GraphJob, TalentProfile } from './types.ts'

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
  reparseResume: vi.fn(),
  searchGraphJobs: vi.fn(),
  createMatchReport: vi.fn(),
  getMatchReport: vi.fn(),
  generateLearningPlan: vi.fn(),
}))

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
    {
      label: '框架 / 平台',
      skills: [
        {
          name: 'PyTorch',
          level: 2,
          evidence_count: 5,
          evidence_snippet: '基于 PyTorch 完成模型微调。',
        },
        {
          name: 'LangChain',
          level: 1,
          evidence_count: 2,
          evidence_snippet: '使用 LangChain 搭建问答原型。',
        },
      ],
    },
    {
      label: '领域能力',
      skills: [
        {
          name: '大模型微调（SFT/LoRA）',
          level: 2,
          evidence_count: 4,
          evidence_snippet: '负责 LoRA 微调实验与效果分析。',
        },
        {
          name: 'RAG 应用',
          level: 1,
          evidence_count: 2,
          evidence_snippet: '参与 RAG 知识库验证。',
        },
      ],
    },
  ],
  versions: [
    {
      version: 'v3',
      date: '2026-08-27T10:24:00+08:00',
      confidence: 0.932,
      current: true,
    },
    {
      version: 'v2',
      date: '2026-08-20T09:10:00+08:00',
      confidence: 0.925,
      current: false,
    },
    {
      version: 'v1',
      date: '2026-07-02T14:05:00+08:00',
      // 该运行没有产出整体置信度：契约允许 null，界面必须降级而不是显示 0.0%。
      confidence: null,
      current: false,
    },
  ],
  history_reports: [
    {
      report_id: '2088',
      job_name: '大模型算法工程师',
      score: 78,
      date: '2026-08-20',
    },
    {
      report_id: 'r_0702',
      job_name: 'NLP 算法工程师',
      score: 82,
      date: '2026-07-02',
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

/** 真实 /jobs 详情适配后的岗位视图样例。 */
const graphJobs: GraphJob[] = [
  {
    id: 'job_llm',
    name: '大模型算法工程师',
    graph_version: 'v2026.08',
    required_count: 21,
    must_count: 12,
    bonus_count: 9,
    estimated_score: null,
  },
  {
    id: 'job_mlp',
    name: '机器学习平台工程师',
    graph_version: 'v2026.08',
    required_count: 18,
    must_count: 10,
    bonus_count: 8,
    estimated_score: null,
  },
]

function renderPage(overrides: Partial<TalentProfilePageProps> = {}) {
  const props: TalentProfilePageProps = {
    talentId: '1024',
    canEdit: true,
    canAnalyze: true,
    onBack: vi.fn(),
    onEdit: vi.fn(),
    onOpenVersions: vi.fn(),
    onOpenReport: vi.fn(),
    ...overrides,
  }
  return { ...render(<TalentProfilePage {...props} />), props }
}

describe('TalentProfilePage（UI-W4 技能画像 + 匹配诊断入口）', () => {
  beforeEach(() => {
    vi.clearAllMocks()
    vi.mocked(getTalentProfile).mockResolvedValue(talentProfile)
    vi.mocked(searchGraphJobs).mockResolvedValue({
      items: graphJobs,
      page: 1,
      page_size: 20,
      total: graphJobs.length,
      has_next: false,
    })
    vi.mocked(createMatchReport).mockResolvedValue({ report_id: 'r_new' })
    vi.mocked(reparseResume).mockResolvedValue({
      resume_id: '1024',
      parse_run_id: 'run_4',
      parse_status: 'pending',
      version: 'v4',
    })
  })

  it('渲染候选人横幅、技能画像与历史诊断', async () => {
    renderPage()

    // 横幅：姓名 + 徽标 + 副行。
    expect(await screen.findByText('张明')).toBeVisible()
    expect(screen.getByText('画像可用')).toBeVisible()
    expect(screen.getByText('解析置信度 93.2%')).toBeVisible()
    expect(
      screen.getByText('硕士 · 3 年经验 · 合肥 · 意向：大模型算法工程师'),
    ).toBeVisible()
    expect(
      screen.getByRole('button', { name: '重新解析（保留版本）' }),
    ).toBeVisible()
    expect(screen.queryByRole('button', { name: '编辑画像' })).toBeNull()
    expect(screen.getByRole('button', { name: '导出 JSON' })).toBeVisible()

    // 技能画像卡：标题注释、图例、组名、等级字与证据链接。
    // 等级只来自简历里写的等级字符串，与证据条数无关。
    expect(
      screen.getByText('24 项 · 等级来自简历自述，未标注按「了解」计'),
    ).toBeVisible()
    expect(screen.getByText('了解 ▪ 熟练 ▪▪ 精通 ▪▪▪')).toBeVisible()
    expect(screen.getByText('编程语言')).toBeVisible()
    expect(screen.getByText('框架 / 平台')).toBeVisible()
    expect(screen.getByText('领域能力')).toBeVisible()
    expect(screen.getByText('Python')).toBeVisible()
    expect(screen.getByText('精通')).toBeVisible()
    expect(screen.getAllByText('熟练')).toHaveLength(3)
    expect(screen.getAllByText('了解')).toHaveLength(2)
    expect(screen.getByRole('button', { name: '证据 6 ›' })).toBeVisible()
    expect(
      screen.getByText('证据卡展示后端返回的简历原文片段与关联证据数量。'),
    ).toBeVisible()

    // 后端不提供预估分，岗位卡只展示真实的技能要求统计。
    expect(
      await screen.findByText('技能要求 21 项 · 必备 12 · 加分 9'),
    ).toBeVisible()
    expect(
      screen.getByText('技能要求 18 项 · 必备 10 · 加分 8'),
    ).toBeVisible()
    expect(screen.queryByText(/预估匹配/)).toBeNull()
    expect(screen.getAllByText('图谱 v2026.08')).toHaveLength(2)

    // 历史诊断：分数、日期与报告链接。
    expect(screen.getByText('历史诊断')).toBeVisible()
    expect(screen.getByText('78')).toBeVisible()
    expect(screen.getByText('82')).toBeVisible()
    // 版本行用「年-月-日 时:分」，历史诊断行用紧凑的「月-日」，各出现一次。
    expect(screen.getByText('2026-08-20 09:10')).toBeVisible()
    expect(screen.getByText('2026-07-02 14:05')).toBeVisible()
    expect(screen.getByText('08-20')).toBeVisible()
    expect(screen.getByText('07-02')).toBeVisible()
    // 没有置信度的版本显示占位符，不显示 0.0%。
    expect(screen.getByText('—')).toBeVisible()
    expect(screen.getAllByRole('button', { name: '报告 ›' })).toHaveLength(2)
  })

  it('重新解析保留旧版本并提交新的服务端解析运行', async () => {
    renderPage()

    fireEvent.click(
      await screen.findByRole('button', { name: '重新解析（保留版本）' }),
    )

    await waitFor(() => {
      expect(reparseResume).toHaveBeenCalledWith('1024')
    })
    expect(
      await screen.findByText('已提交新解析版本，可在解析队列查看进度。'),
    ).toBeVisible()
  })

  it('点击「证据 N ›」只展示后端返回的原文片段与证据数量', async () => {
    renderPage()
    const link = await screen.findByRole('button', { name: '证据 6 ›' })

    fireEvent.click(link)
    expect(screen.getByText('使用 Python 构建训练与评测流水线。')).toBeVisible()
    expect(screen.getByText('共 6 处证据')).toBeVisible()
    expect(screen.queryByText(/出处：/)).toBeNull()
    expect(screen.queryByText(/归一路径：/)).toBeNull()

    // 再次点击收起。
    fireEvent.click(link)
    expect(screen.queryByText('使用 Python 构建训练与评测流水线。')).toBeNull()

    // evidence_snippet 为 null 时不渲染伪造原文，仍展示真实证据数量。
    fireEvent.click(screen.getByRole('button', { name: '证据 3 ›' }))
    expect(screen.getByText('共 3 处证据')).toBeVisible()
    expect(screen.queryByText(/负责基于 C\+\+/)).toBeNull()
  })

  it('候选人可空信息缺失时不显示 null 占位', async () => {
    vi.mocked(getTalentProfile).mockResolvedValueOnce({
      ...talentProfile,
      degree: null,
      city: null,
      target_job: null,
    })
    renderPage()

    expect(await screen.findByText('3 年经验')).toBeVisible()
    expect(screen.queryByText(/意向：/)).toBeNull()
    expect(screen.queryByText(/null/)).toBeNull()
  })

  it('选中岗位后「开始匹配诊断 →」发起诊断并打开报告', async () => {
    const { props } = renderPage()

    const jobCard = await screen.findByRole('radio', {
      name: /大模型算法工程师/,
    })
    const startButton = screen.getByRole('button', {
      name: '开始匹配诊断 →',
    })
    expect(startButton).toBeDisabled()

    fireEvent.click(jobCard)
    expect(jobCard).toBeChecked()
    expect(startButton).toBeEnabled()

    fireEvent.click(startButton)
    await waitFor(() => {
      expect(createMatchReport).toHaveBeenCalledWith('1024', 'job_llm')
    })
    await waitFor(() => {
      expect(props.onOpenReport).toHaveBeenCalledWith('r_new')
    })
  })

  it('无分析权限时诊断按钮禁用', async () => {
    renderPage({ canAnalyze: false })

    fireEvent.click(
      await screen.findByRole('radio', { name: /大模型算法工程师/ }),
    )
    expect(screen.getByRole('button', { name: '开始匹配诊断 →' })).toBeDisabled()
  })

  it('匹配历史截断时显示范围提示', async () => {
    vi.mocked(getTalentProfile).mockResolvedValueOnce({
      ...talentProfile,
      history_truncated: true,
    })
    renderPage()

    expect(
      await screen.findByText('仅展示最近 100 条诊断记录。'),
    ).toBeVisible()
  })

  it('返回链接触发返回回调', async () => {
    const { props } = renderPage()
    await screen.findByText('张明')

    fireEvent.click(screen.getByRole('button', { name: '‹ 人才库' }))
    expect(props.onBack).toHaveBeenCalledTimes(1)
  })
})
