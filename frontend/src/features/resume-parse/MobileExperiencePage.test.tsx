import { fireEvent, render, screen, waitFor } from '@testing-library/react'
import { beforeEach, describe, expect, it, vi } from 'vitest'

import {
  confirmResume,
  createMatchReport,
  generateLearningPlan,
  getMatchReport,
  getParseQueue,
  getReviewResume,
  patchReviewItem,
  searchGraphJobs,
  uploadParseFiles,
} from './api.ts'
import * as resumeApi from './api.ts'
import {
  MobileExperiencePage,
  type MobileExperiencePageProps,
} from './MobileExperiencePage.tsx'
import type {
  GraphJob,
  MatchReport,
  ParseQueueItem,
  ParseQueuePage,
  ReviewResume,
} from './types.ts'

const addReviewSkill = (
  resumeApi as typeof resumeApi & {
    addReviewSkill: (
      resumeId: string,
      input: { name: string; level?: string | null },
    ) => Promise<unknown>
  }
).addReviewSkill

vi.mock('./api.ts', () => ({
  getParseQueue: vi.fn(),
  uploadParseFiles: vi.fn(),
  getReviewResume: vi.fn(),
  patchReviewItem: vi.fn(),
  addReviewSkill: vi.fn(),
  confirmResume: vi.fn(),
  searchGraphJobs: vi.fn(),
  createMatchReport: vi.fn(),
  getMatchReport: vi.fn(),
  generateLearningPlan: vi.fn(),
}))

const queueItem = {
  id: 'resume_mobile_1',
  file_name: '我的简历_0820.pdf',
  file_type: 'pdf',
  candidate_name: '陈嘉怡',
  status: 'review',
  progress: 1,
  stage: 'normalize',
  stage_label: '解析完成',
  queue_position: null,
  confidence: 0.917,
  low_confidence_count: 2,
  skill_count: 5,
  submitted_at: '2026-08-20T08:30:00+08:00',
  talent_id: null,
  error: null,
} as ParseQueueItem

const queuePage = {
  items: [queueItem],
  counts: { all: 1, parsing: 0, review: 1, confirmed: 0, failed: 0 },
  page: 1,
  page_size: 5,
  total: 1,
  has_next: false,
  snapshot_limit: 100,
  snapshot_truncated: false,
} as ParseQueuePage

const review = {
  id: queueItem.id,
  file_name: queueItem.file_name,
  candidate_name: '陈嘉怡',
  parse_seconds: 9,
  overall_confidence: 0.917,
  pending_count: 2,
  skills_extracted: 5,
  skills_normalized: 1,
  warnings: [],
  anchors: [],
  page_count: 1,
  graph_version: 'v2026.08',
  blocks: [],
    pages: [],
    regions: [],
    layout_source: null,
  unreviewed_count: 1,
  review_revision: 3,
  completed: false,
  basic_fields: [
    {
      key: 'name',
      label: '姓名',
      value: '陈嘉怡',
      // 抽取层没有字段级置信度，真实响应里恒为 null。
      confidence: null,
      confirmed: true,
      derived: false,
      block_id: 'block_name',
    },
    {
      key: 'target',
      label: '求职意向',
      value: '大数据开发工程师',
      confidence: null,
      confirmed: false,
      derived: false,
      block_id: 'block_target',
    },
  ],
  experiences: [
    {
      id: 'exp_1',
      title: '数据平台组 · 实习',
      period: '2025.07–2025.12',
      confidence: null,
      status: 'pending',
      origin: 'extracted',
      warning: null,
      block_id: 'b_exp',
    },
  ],
  educations: [
    {
      id: 'edu_1',
      title: '中国科学技术大学 · 硕士',
      period: '2024–2027',
      confidence: null,
      status: 'confirmed',
      origin: 'extracted',
      warning: null,
      block_id: 'b_edu',
    },
  ],
  projects: [],
  skill_groups: [
    {
      label: '数据与工程',
      skills: [
        {
          id: 'skill_python',
          name: 'Python',
          confidence: 0.98,
          state: 'default',
          normalized_to: null,
          note: null,
          status: 'confirmed',
          evidence_count: 2,
          evidence_snippet: '使用 Python 构建数据任务',
          manually_confirmed: false,
          block_id: 'b_skill',
          level: '熟练',
        },
        {
          id: 'skill_hadoop',
          name: 'Hadoop',
          confidence: 0.76,
          state: 'low',
          normalized_to: null,
          note: '请确认',
          status: 'pending',
          evidence_count: 1,
          evidence_snippet: 'Hadoop 生态',
          manually_confirmed: false,
          block_id: 'b_skill',
          level: '了解',
        },
      ],
    },
  ],
  prev_id: null,
  next_id: null,
} satisfies ReviewResume

const readyReview = {
  ...review,
  pending_count: 0,
  unreviewed_count: 0,
  basic_fields: review.basic_fields.map((field) => ({
    ...field,
    confirmed: true,
  })),
  skill_groups: review.skill_groups.map((group) => ({
    ...group,
    skills: group.skills.map((skill) => ({
      ...skill,
      state: skill.state === 'low' ? ('default' as const) : skill.state,
      status: 'confirmed' as const,
      manually_confirmed: true,
    })),
  })),
  // 确认入库前所有履历项也已逐项确认。
  experiences: review.experiences.map((item) => ({
    ...item,
    status: 'confirmed' as const,
  })),
} satisfies ReviewResume

const graphJob = {
  id: 'job_bigdata',
  name: '大数据开发工程师',
  graph_version: 'v2026.08',
  required_count: 18,
  must_count: 12,
  bonus_count: 6,
  estimated_score: 74,
} as unknown as GraphJob

const matchReport = {
  id: 'report_mobile_1',
  talent_id: 'talent_mobile_1',
  talent_name: '陈嘉怡',
  job_id: graphJob.id,
  job_name: graphJob.name,
  graph_version: graphJob.graph_version,
  created_at: '2026-08-28T09:00:00+08:00',
  total_score: 74,
  verdict: '基本匹配 · 补齐必备技能后可进一步提升',
  dims: [
    { key: 'skill', label: '技能', weight: 0.5, score: 68 },
    { key: 'project', label: '项目', weight: 0.2, score: 70 },
  ],
  gaps: {
    missing: [
      {
        skill: 'Flink 实时计算',
        required: 'must',
        note: '岗位要求实时流处理经验',
        jd_evidence_count: 2,
      },
    ],
    improve: [
      {
        skill: 'Spark 性能调优',
        required: 'bonus',
        note: '建议补充线上调优案例',
      },
    ],
    owned: [{ skill: 'Python', note: '有两个项目证据' }],
  },
  path: null,
} as MatchReport

function renderPage(overrides: Partial<MobileExperiencePageProps> = {}) {
  const props: MobileExperiencePageProps = {
    onExit: vi.fn(),
    ...overrides,
  }
  return { ...render(<MobileExperiencePage {...props} />), props }
}

async function enterConfirmStep() {
  fireEvent.click(await screen.findByRole('button', { name: /我的简历_0820/ }))
  await screen.findByText('02 / 03 · 解析确认')
}

describe('MobileExperiencePage（真实移动端三步流程）', () => {
  beforeEach(() => {
    vi.clearAllMocks()
    vi.mocked(getParseQueue).mockResolvedValue(queuePage)
    vi.mocked(uploadParseFiles).mockResolvedValue({
      accepted: 1,
      rejected: [],
      items: [
        {
          resume_id: queueItem.id,
          file_name: queueItem.file_name,
          parse_status: 'pending',
        },
      ],
    })
    vi.mocked(getReviewResume).mockResolvedValue(review)
    vi.mocked(patchReviewItem).mockResolvedValue({ pending_count: 1 })
    vi.mocked(addReviewSkill).mockResolvedValue({ pending_count: 1 } as never)
    vi.mocked(confirmResume).mockResolvedValue({
      status: 'confirmed',
      talent_id: 'talent_mobile_1',
      version: 'v2',
    })
    vi.mocked(searchGraphJobs).mockResolvedValue({
      items: [graphJob],
      page: 1,
      page_size: 20,
      total: 1,
      has_next: false,
    })
    vi.mocked(createMatchReport).mockResolvedValue({
      report_id: matchReport.id,
    })
    vi.mocked(getMatchReport).mockResolvedValue(matchReport)
    vi.mocked(generateLearningPlan).mockResolvedValue({
      learning_path_id: 'path_mobile_1',
      strategy: '先补必备，再用项目复测',
      stages: [
        {
          label: '阶段一',
          title: '实时计算基础',
          content: '完成 Flink 核心概念和窗口练习',
          resources: '官方文档',
          retest_from: 74,
          retest_to: 82,
        },
      ],
    })
  })

  it('M1 读取真实解析队列并保留上传设计', async () => {
    const { props } = renderPage()

    expect(await screen.findByText('01 / 03 · 上传')).toBeVisible()
    expect(screen.getByText('上传简历，30 秒生成你的技能画像')).toBeVisible()
    expect(screen.getByText('点击上传简历')).toBeVisible()
    expect(screen.getByText('我的简历_0820.pdf')).toBeVisible()
    expect(screen.getByText('待确认')).toBeVisible()
    expect(screen.getByText('08-20 ›')).toBeVisible()
    expect(getParseQueue).toHaveBeenCalledWith(
      expect.objectContaining({ page: 1, pageSize: 5 }),
    )

    fireEvent.click(screen.getByRole('button', { name: '‹ 返回工作台' }))
    expect(props.onExit).toHaveBeenCalledTimes(1)
  })

  it('M1 选择文件后调用真实上传，并用回执中的 resume id 打开校对', async () => {
    renderPage()
    await screen.findByText('我的简历_0820.pdf')

    const file = new File(['resume'], queueItem.file_name, {
      type: 'application/pdf',
    })
    fireEvent.change(screen.getByLabelText('选择简历文件'), {
      target: { files: [file] },
    })

    await screen.findByText('02 / 03 · 解析确认')
    expect(uploadParseFiles).toHaveBeenCalledWith(
      [file],
      expect.objectContaining({
        normalize_skills: true,
        hallucination_guard: true,
        auto_confirm_threshold: 0.85,
      }),
      expect.any(AbortSignal),
    )
    expect(getReviewResume).toHaveBeenCalledWith(
      queueItem.id,
      expect.any(AbortSignal),
    )
  })

  it('M2 字段修改、低置信技能确认和补充技能都写入后端', async () => {
    renderPage()
    await enterConfirmStep()

    fireEvent.click(screen.getByRole('button', { name: '修改求职意向' }))
    fireEvent.change(screen.getByLabelText('修改求职意向'), {
      target: { value: '实时大数据开发工程师' },
    })
    fireEvent.click(screen.getByRole('button', { name: '确认' }))
    await waitFor(() =>
      expect(patchReviewItem).toHaveBeenCalledWith(queueItem.id, {
        target_type: 'field',
        target_id: 'target',
        action: 'update',
        value: '实时大数据开发工程师',
        expected_revision: 3,
      }),
    )

    await waitFor(() =>
      expect(screen.getByRole('button', { name: /Hadoop 76/ })).toBeEnabled(),
    )
    fireEvent.click(screen.getByRole('button', { name: /Hadoop 76/ }))
    await waitFor(() =>
      expect(patchReviewItem).toHaveBeenCalledWith(queueItem.id, {
        target_type: 'skill',
        target_id: 'skill_hadoop',
        action: 'confirm',
        expected_revision: 3,
      }),
    )

    await waitFor(() =>
      expect(screen.getByRole('button', { name: '＋ 补充' })).toBeEnabled(),
    )
    fireEvent.click(screen.getByRole('button', { name: '＋ 补充' }))
    fireEvent.change(screen.getByLabelText('补充技能'), {
      target: { value: 'Flink' },
    })
    fireEvent.submit(screen.getByLabelText('补充技能').closest('form')!)
    await waitFor(() =>
      expect(addReviewSkill).toHaveBeenCalledWith(queueItem.id, {
        name: 'Flink',
        level: '了解',
        expected_revision: 3,
      }),
    )
  })

  it('M2 长按技能选择等级时把等级写入 PATCH，而不是只改本地 chip', async () => {
    renderPage()
    await enterConfirmStep()

    const python = screen.getByRole('button', { name: /Python.*熟练/ })
    fireEvent.pointerDown(python)
    await new Promise((resolve) => window.setTimeout(resolve, 520))
    fireEvent.pointerUp(python)
    fireEvent.click(await screen.findByRole('menuitem', { name: '精通' }))

    await waitFor(() =>
      expect(patchReviewItem).toHaveBeenCalledWith(queueItem.id, {
        target_type: 'skill',
        target_id: 'skill_python',
        action: 'update',
        value: 'Python',
        level: '精通',
        expected_revision: 3,
      }),
    )
  })

  it('M3 先确认入库，再真实选岗、创建报告并生成服务端学习计划', async () => {
    vi.mocked(getReviewResume).mockResolvedValue(readyReview)
    renderPage()
    await enterConfirmStep()

    fireEvent.click(
      screen.getByRole('button', { name: '确认无误，生成画像' }),
    )

    expect(await screen.findByText('03 / 03 · 匹配报告')).toBeVisible()

    // 确认入库只列出候选岗位，绝不顺手拿第一条创建真实匹配记录。
    expect(
      await screen.findByText('选择一个目标岗位后生成匹配报告。'),
    ).toBeVisible()
    expect(confirmResume).toHaveBeenCalledWith(queueItem.id, 3)
    expect(searchGraphJobs).toHaveBeenCalledWith('大数据开发工程师', {
      pageSize: 20,
    })
    expect(createMatchReport).not.toHaveBeenCalled()

    // 用户明确点选岗位后才发起匹配。
    fireEvent.click(screen.getByRole('button', { name: graphJob.name }))

    expect(await screen.findByText('目标：大数据开发工程师')).toBeVisible()
    expect(screen.getByText('74')).toBeVisible()
    expect(screen.getByText('Flink 实时计算')).toBeVisible()
    expect(screen.getByRole('tab', { name: '缺失 1' })).toHaveAttribute(
      'aria-selected',
      'true',
    )
    expect(createMatchReport).toHaveBeenCalledWith(
      'talent_mobile_1',
      graphJob.id,
    )
    expect(getMatchReport).toHaveBeenCalledWith(matchReport.id)

    fireEvent.click(screen.getByRole('button', { name: '生成学习路径 →' }))
    expect(await screen.findByText('学习计划')).toBeVisible()
    expect(screen.getByText('阶段一 · 实时计算基础')).toBeVisible()
    expect(screen.getByText('先补必备，再用项目复测')).toBeVisible()
    expect(generateLearningPlan).toHaveBeenCalledWith(matchReport.id)
  })

  it('前端预校验拦下后端不支持的格式，不发起上传', async () => {
    renderPage()
    await screen.findByText('我的简历_0820.pdf')

    fireEvent.change(screen.getByLabelText('选择简历文件'), {
      target: {
        files: [new File(['bad'], 'bad.exe', { type: 'application/octet-stream' })],
      },
    })

    expect(await screen.findByRole('alert')).toHaveTextContent('不支持的格式')
    // 与 Web 端同一套校验：不合规文件不该浪费一次上传往返。
    expect(uploadParseFiles).not.toHaveBeenCalled()
    expect(screen.getByText('01 / 03 · 上传')).toBeVisible()
    expect(getReviewResume).not.toHaveBeenCalled()
  })

  it('上传被后端拒绝时展示真实原因，不进入演示结果', async () => {
    vi.mocked(uploadParseFiles).mockResolvedValue({
      accepted: 0,
      items: [],
      rejected: [
        { file_name: '我的简历.pdf', reason: '简历内容为空或无法读取' },
      ],
    })
    renderPage()
    await screen.findByText('我的简历_0820.pdf')

    // 格式与大小都合规，前端放行后由后端给出拒绝原因。
    fireEvent.change(screen.getByLabelText('选择简历文件'), {
      target: {
        files: [new File(['pdf'], '我的简历.pdf', { type: 'application/pdf' })],
      },
    })

    expect(await screen.findByRole('alert')).toHaveTextContent('简历内容为空或无法读取')
    expect(uploadParseFiles).toHaveBeenCalledTimes(1)
    expect(screen.getByText('01 / 03 · 上传')).toBeVisible()
    expect(getReviewResume).not.toHaveBeenCalled()
  })
})
