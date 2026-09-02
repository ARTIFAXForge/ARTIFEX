import { fireEvent, render, screen, waitFor, within } from '@testing-library/react'
import { beforeEach, describe, expect, it, vi } from 'vitest'

import { ApiRequestError } from '../../api/client.ts'
import {
  addReviewProfileItem,
  addReviewSkill,
  confirmResume,
  fetchResumePageImage,
  getReviewResume,
  patchReviewItem,
} from './api.ts'
import { ReviewView, type ReviewViewProps } from './ReviewView.tsx'
import type { ReviewResume } from './types.ts'

vi.mock('./api.ts', () => ({
  getReviewResume: vi.fn(),
  patchReviewItem: vi.fn(),
  addReviewProfileItem: vi.fn(),
  addReviewSkill: vi.fn(),
  confirmResume: vi.fn(),
  fetchResumePageImage: vi.fn(),
}))

function makeReviewResume(): ReviewResume {
  return {
    id: 'resume_1024',
    file_name: '王浩_算法实习_2026.docx',
    candidate_name: '王浩',
    overall_confidence: 0.881,
    parse_seconds: 7.1,
    page_count: 2,
    graph_version: 'v2026.08',
    pending_count: 1,
    skills_extracted: 2,
    skills_normalized: 1,
    warnings: ['部分技能名称仍需人工确认'],
    blocks: [],
    pages: [],
    regions: [],
    layout_source: null,
    anchors: [
      {
        id: 'anchor_python',
        label: 'Python',
        snippet: '负责基于 Python 的数据处理与模型训练。',
        skill_id: 'skill_python',
        state: 'high',
      },
      {
        id: 'anchor_spark',
        label: 'Spark',
        snippet: '课程项目中基于 Spark 完成日志批处理作业。',
        skill_id: 'skill_spark',
        state: 'review',
      },
    ],
    basic_fields: [
      { key: 'years', label: '工作年限', value: '1 年', confidence: null, confirmed: true, derived: false, block_id: 'b_basic', evidence_segment_ids: [] },
      { key: 'degree', label: '最高学历', value: '硕士', confidence: null, confirmed: true, derived: false, block_id: 'b_basic', evidence_segment_ids: [] },
    ],
    experiences: [
      {
        id: 'exp_0',
        title: '讯智科技 · 算法实习生',
        period: '2025.06 – 2025.09',
        // 抽取层不产出履历级置信度，真实响应里就是 null。
        confidence: null,
        status: 'confirmed',
        origin: 'extracted',
        warning: null,
        block_id: 'b_exp',
        evidence_segment_ids: ['seg_exp'],
      },
    ],
    educations: [
      {
        id: 'edu_0',
        title: '中国科学技术大学 · 计算机科学与技术 · 硕士',
        period: '2024 – 2027',
        confidence: null,
        status: 'confirmed',
        origin: 'extracted',
        warning: null,
        block_id: 'b_edu',
        evidence_segment_ids: [],
      },
    ],
    projects: [
      {
        id: 'proj_0',
        title: '日志实时分析平台',
        period: '2025.03 – 2025.05',
        confidence: null,
        status: 'pending',
        origin: 'extracted',
        warning: null,
        block_id: 'b_proj',
        evidence_segment_ids: [],
      },
    ],
    unreviewed_count: 1,
    review_revision: 7,
    skill_groups: [
      {
        label: '编程语言 / 框架',
        skills: [
          {
            id: 'skill_python',
            name: 'Python',
            confidence: 0.98,
            state: 'normalized',
            normalized_to: 'Python',
            note: null,
            status: 'confirmed',
            evidence_count: 2,
            evidence_snippet: '负责基于 Python 的数据处理与模型训练。',
            manually_confirmed: false,
            block_id: 'b_skill',
          },
          {
            id: 'skill_spark',
            name: 'Spark',
            confidence: 0.78,
            state: 'low',
            normalized_to: null,
            note: '待归一确认',
            status: 'pending',
            evidence_count: 1,
            evidence_snippet: '课程项目中基于 Spark 完成日志批处理作业。',
            manually_confirmed: false,
            block_id: 'b_skill',
          },
        ],
      },
    ],
    completed: false,
    prev_id: 'resume_prev',
    next_id: 'resume_next',
  }
}

function renderView(overrides: Partial<ReviewViewProps> = {}) {
  const props: ReviewViewProps = {
    resumeId: 'resume_1024',
    canManage: true,
    onBackToQueue: vi.fn(),
    onOpenReview: vi.fn(),
    onOpenTalent: vi.fn(),
    ...overrides,
  }
  return { ...render(<ReviewView {...props} />), props }
}

function pendingSkillButton(): HTMLElement {
  return screen.getByRole('button', {
    name: /Spark，置信度 78%，待确认/,
  })
}

describe('ReviewView（真实后端视图模型）', () => {
  beforeEach(() => {
    vi.clearAllMocks()
    vi.mocked(getReviewResume).mockResolvedValue(makeReviewResume())
    vi.mocked(addReviewSkill).mockResolvedValue({
      skill: {
        id: 'skill_rag',
        name: 'RAG',
        confidence: 1,
        state: 'default',
        normalized_to: null,
        note: null,
        status: 'confirmed',
        evidence_count: 0,
        evidence_snippet: null,
        manually_confirmed: true,
        block_id: 'b_skill',
        level: '熟练',
      },
      pending_count: 1,
      unreviewed_count: 1,
      review_revision: 8,
      review_status: 'pending',
    })
    vi.mocked(addReviewProfileItem).mockResolvedValue({
      pending_count: 1,
      unreviewed_count: 1,
      review_revision: 8,
      review_status: 'pending',
    })
  })

  it('只展示真实结构化字段与技能证据，不伪造原文页面或字段置信度', async () => {
    renderView()

    expect(await screen.findByText('王浩_算法实习_2026.docx')).toBeVisible()
    expect(screen.getByText('整体置信度 88.1%')).toBeVisible()
    expect(screen.getByText('待确认 1 项')).toBeVisible()
    // 这份 fixture 没有版面几何（DOCX），所以左栏退回纯文本证据并如实说明，
    // 既不画空白页也不编坐标。
    expect(screen.getByRole('heading', { name: '原文证据片段' })).toBeVisible()
    expect(
      screen.getByText(/没有恢复出版面坐标.*仅显示技能级原文证据/),
    ).toBeVisible()
    expect(screen.queryByRole('tab', { name: '页面标注' })).toBeNull()
    expect(screen.getByText('工作年限')).toBeVisible()
    expect(screen.getByText('1 年')).toBeVisible()
    expect(screen.getByText('讯智科技 · 算法实习生')).toBeVisible()
    expect(
      screen.getByText('中国科学技术大学 · 计算机科学与技术 · 硕士'),
    ).toBeVisible()
    expect(screen.getByText('部分技能名称仍需人工确认')).toBeVisible()
    expect(screen.getByText('抽取 2 项 · 已归一 1 项')).toBeVisible()

    expect(screen.queryByText(/简历原文渲染区/)).not.toBeInTheDocument()
    expect(screen.queryByText(/页 1/)).not.toBeInTheDocument()
    expect(screen.queryByText(/耗时/)).not.toBeInTheDocument()
    expect(screen.getByRole('button', { name: '确认入库' })).toBeDisabled()
    expect(
      screen.getByText(/确认、修改、移除与人工补充均会写入服务端/),
    ).toBeVisible()
  })

  it('证据锚点与技能双向联动，并默认选中首个待确认技能', async () => {
    renderView()
    await screen.findByText('王浩_算法实习_2026.docx')

    const sparkAnchor = screen.getByRole('button', {
      name: /Spark：课程项目中基于 Spark/,
    })
    expect(sparkAnchor).toHaveAttribute('aria-pressed', 'true')

    const pythonSkill = screen.getByRole('button', {
      name: /Python，置信度 98%/,
    })
    fireEvent.click(pythonSkill)
    expect(
      screen.getByRole('button', { name: /Python：负责基于 Python/ }),
    ).toHaveAttribute('aria-pressed', 'true')

    fireEvent.click(sparkAnchor)
    expect(pendingSkillButton()).toHaveAttribute('aria-pressed', 'true')
  })

  it('字段与经历修改通过 PATCH 写入服务端校对版本', async () => {
    vi.mocked(patchReviewItem).mockResolvedValue({
      pending_count: 1,
      unreviewed_count: 1,
      review_revision: 8,
      review_status: 'pending',
    })
    renderView()
    await screen.findByText('王浩_算法实习_2026.docx')

    const fields = screen.getByRole('region', { name: '基本信息' })
    fireEvent.click(within(fields).getAllByRole('button', { name: '修改' })[0]!)
    fireEvent.change(screen.getByRole('textbox', { name: '修改工作年限' }), {
      target: { value: '2 年' },
    })
    fireEvent.click(within(fields).getByRole('button', { name: '保存' }))

    await waitFor(() => {
      expect(patchReviewItem).toHaveBeenCalledWith('resume_1024', {
        target_type: 'field',
        target_id: 'years',
        action: 'update',
        value: '2 年',
        expected_revision: 7,
      })
    })

    const experiences = screen.getByRole('region', { name: '工作 / 实习经历' })
    await waitFor(() => {
      expect(within(experiences).getByRole('button', { name: '修改' })).toBeEnabled()
    })
    fireEvent.click(within(experiences).getByRole('button', { name: '修改' }))
    fireEvent.change(screen.getByRole('textbox', { name: '修改经历' }), {
      target: { value: '讯智科技 · 算法工程师' },
    })
    fireEvent.click(within(experiences).getByRole('button', { name: '保存' }))

    await waitFor(() => {
      expect(patchReviewItem).toHaveBeenCalledWith('resume_1024', {
        target_type: 'experience',
        target_id: 'exp_0',
        action: 'update',
        value: '讯智科技 · 算法工程师',
        // 上一次写操作回传 review_revision=8：这一次必须用刷新后的版本号。
        expected_revision: 8,
      })
    })
  })

  it('经历和项目段数是派生字段，不提供直接修改或确认入口', async () => {
    const review = makeReviewResume()
    review.basic_fields.push(
      { key: 'experiences', label: '工作经历', value: '1 段', confidence: null, confirmed: true, derived: true, block_id: 'b_basic', evidence_segment_ids: [] },
      { key: 'projects', label: '项目经历', value: '1 段', confidence: null, confirmed: true, derived: true, block_id: 'b_basic', evidence_segment_ids: [] },
    )
    vi.mocked(getReviewResume).mockResolvedValue(review)
    renderView()

    const fields = await screen.findByRole('region', { name: '基本信息' })
    const experienceCount = within(fields)
      .getByText('工作经历')
      .closest<HTMLElement>('.rpx-review__field')
    const projectCount = within(fields)
      .getByText('项目经历')
      .closest<HTMLElement>('.rpx-review__field')

    expect(experienceCount).not.toBeNull()
    expect(projectCount).not.toBeNull()
    expect(within(experienceCount!).queryByRole('button')).not.toBeInTheDocument()
    expect(within(projectCount!).queryByRole('button')).not.toBeInTheDocument()
  })

  it('待确认字段与经历可分别确认并由服务端返回待确认计数', async () => {
    const pending = makeReviewResume()
    pending.pending_count = 3
    pending.basic_fields[0] = { ...pending.basic_fields[0]!, confirmed: false }
    pending.experiences[0] = {
      ...pending.experiences[0]!,
      status: 'pending',
      warning: '结束时间需确认',
    }
    vi.mocked(getReviewResume).mockResolvedValue(pending)
    vi.mocked(patchReviewItem)
      .mockResolvedValueOnce({
        pending_count: 2,
        unreviewed_count: 1,
        review_revision: 8,
        review_status: 'pending',
      })
      .mockResolvedValueOnce({
        pending_count: 1,
        unreviewed_count: 0,
        review_revision: 9,
        review_status: 'pending',
      })
    renderView()
    await screen.findByText('待确认 3 项')

    const fields = screen.getByRole('region', { name: '基本信息' })
    fireEvent.click(within(fields).getByRole('button', { name: '确认' }))
    await waitFor(() => {
      expect(patchReviewItem).toHaveBeenNthCalledWith(1, 'resume_1024', {
        target_type: 'field',
        target_id: 'years',
        action: 'confirm',
        expected_revision: 7,
      })
    })

    const experiences = screen.getByRole('region', { name: '工作 / 实习经历' })
    await waitFor(() => {
      expect(within(experiences).getByRole('button', { name: '确认' })).toBeEnabled()
    })
    fireEvent.click(within(experiences).getByRole('button', { name: '确认' }))
    await waitFor(() => {
      expect(patchReviewItem).toHaveBeenNthCalledWith(2, 'resume_1024', {
        target_type: 'experience',
        target_id: 'exp_0',
        action: 'confirm',
        expected_revision: 8,
      })
    })
    expect(await screen.findByText('待确认 1 项')).toBeVisible()
  })

  it('人工补充技能与熟练度通过 POST 写入服务端后刷新校对版本', async () => {
    renderView()
    await screen.findByText('王浩_算法实习_2026.docx')

    fireEvent.click(screen.getByRole('button', { name: '＋ 添加技能' }))
    fireEvent.change(screen.getByRole('textbox', { name: '添加技能' }), {
      target: { value: 'RAG' },
    })
    fireEvent.click(screen.getByRole('combobox', { name: '技能熟练度' }))
    fireEvent.click(screen.getByRole('option', { name: '熟练' }))
    fireEvent.click(screen.getByRole('button', { name: '添加' }))

    await waitFor(() => {
      expect(addReviewSkill).toHaveBeenCalledWith('resume_1024', {
        name: 'RAG',
        level: '熟练',
        expected_revision: 7,
      })
    })
    await waitFor(() => expect(getReviewResume).toHaveBeenCalledTimes(2))
  })

  it('人工补充工作与教育经历通过真实 profile-items 端口并刷新', async () => {
    renderView()
    await screen.findByText('王浩_算法实习_2026.docx')

    const experiences = screen.getByRole('region', { name: '工作 / 实习经历' })
    fireEvent.click(within(experiences).getByRole('button', { name: '＋ 添加经历' }))
    fireEvent.change(screen.getByRole('textbox', { name: '新增工作或实习经历' }), {
      target: { value: '示例科技 · 平台工程师 · 2025–至今' },
    })
    fireEvent.click(within(experiences).getByRole('button', { name: '添加' }))

    await waitFor(() => {
      expect(addReviewProfileItem).toHaveBeenCalledWith('resume_1024', {
        target_type: 'experience',
        value: '示例科技 · 平台工程师 · 2025–至今',
        expected_revision: 7,
      })
      expect(getReviewResume).toHaveBeenCalledTimes(2)
    })

    const educations = screen.getByRole('region', { name: '教育经历' })
    fireEvent.click(within(educations).getByRole('button', { name: '＋ 添加教育' }))
    fireEvent.change(screen.getByRole('textbox', { name: '新增教育经历' }), {
      target: { value: '示例大学 · 计算机科学 · 硕士' },
    })
    fireEvent.click(within(educations).getByRole('button', { name: '添加' }))

    await waitFor(() => {
      expect(addReviewProfileItem).toHaveBeenLastCalledWith('resume_1024', {
        target_type: 'education',
        value: '示例大学 · 计算机科学 · 硕士',
        // 新增后会重新拉取，版本号回到服务端最新值（fixture 为 7）。
        expected_revision: 7,
      })
      expect(getReviewResume).toHaveBeenCalledTimes(3)
    })
  })

  it('教育经历可通过现有 fields 端口更新和移除', async () => {
    vi.mocked(patchReviewItem).mockResolvedValue({
      pending_count: 1,
      unreviewed_count: 1,
      review_revision: 8,
      review_status: 'pending',
    })
    renderView()
    await screen.findByText('王浩_算法实习_2026.docx')

    const educations = screen.getByRole('region', { name: '教育经历' })
    fireEvent.click(within(educations).getByRole('button', { name: '修改' }))
    fireEvent.change(screen.getByRole('textbox', { name: '修改教育经历' }), {
      target: { value: '中国科学技术大学 · 软件工程 · 硕士' },
    })
    fireEvent.click(within(educations).getByRole('button', { name: '保存' }))

    await waitFor(() => {
      expect(patchReviewItem).toHaveBeenCalledWith('resume_1024', {
        target_type: 'education',
        target_id: 'edu_0',
        action: 'update',
        value: '中国科学技术大学 · 软件工程 · 硕士',
        expected_revision: 7,
      })
    })

    fireEvent.click(within(educations).getByRole('button', { name: '移除' }))
    await waitFor(() => {
      expect(patchReviewItem).toHaveBeenLastCalledWith('resume_1024', {
        target_type: 'education',
        target_id: 'edu_0',
        action: 'remove',
        expected_revision: 8,
      })
    })
  })

  it('确认技能调用 skill confirm，并按返回值同步待确认计数', async () => {
    vi.mocked(patchReviewItem).mockResolvedValue({
      pending_count: 0,
      unreviewed_count: 0,
      review_revision: 8,
      review_status: 'pending',
    })
    renderView()
    await screen.findByText('待确认 1 项')

    fireEvent.click(screen.getByRole('button', { name: '确认技能' }))

    await waitFor(() => {
      expect(patchReviewItem).toHaveBeenCalledWith('resume_1024', {
        target_type: 'skill',
        target_id: 'skill_spark',
        action: 'confirm',
        expected_revision: 7,
      })
    })
    expect(await screen.findByText('待确认 0 项')).toBeVisible()
    expect(screen.getByText('人工确认')).toBeVisible()
    expect(screen.getByRole('button', { name: '确认入库' })).toBeEnabled()
  })

  it('技能改名调用 update，更新右侧技能与左侧证据标签', async () => {
    vi.mocked(patchReviewItem).mockResolvedValue({
      pending_count: 0,
      unreviewed_count: 0,
      review_revision: 8,
      review_status: 'pending',
    })
    renderView()
    await screen.findByText('待确认 1 项')

    fireEvent.click(screen.getByRole('button', { name: '修改名称' }))
    const input = screen.getByRole('textbox', { name: '技能名称' })
    fireEvent.change(input, { target: { value: 'Apache Spark' } })
    fireEvent.click(screen.getByRole('button', { name: '保存' }))

    await waitFor(() => {
      expect(patchReviewItem).toHaveBeenCalledWith('resume_1024', {
        target_type: 'skill',
        target_id: 'skill_spark',
        action: 'update',
        value: 'Apache Spark',
        expected_revision: 7,
      })
    })
    expect(
      await screen.findByRole('button', { name: /Apache Spark，置信度 78%/ }),
    ).toBeVisible()
    expect(
      screen.getByRole('button', { name: /Apache Spark：课程项目中基于 Spark/ }),
    ).toBeVisible()
  })

  it('移除技能调用 remove，并从技能与证据列表同步移除', async () => {
    vi.mocked(patchReviewItem).mockResolvedValue({
      pending_count: 0,
      unreviewed_count: 0,
      review_revision: 8,
      review_status: 'pending',
    })
    renderView()
    await screen.findByText('待确认 1 项')

    fireEvent.click(screen.getByRole('button', { name: '移除技能' }))

    await waitFor(() => {
      expect(patchReviewItem).toHaveBeenCalledWith('resume_1024', {
        target_type: 'skill',
        target_id: 'skill_spark',
        action: 'remove',
        expected_revision: 7,
      })
    })
    expect(screen.queryByRole('button', { name: /Spark，置信度/ })).not.toBeInTheDocument()
    expect(screen.queryByRole('button', { name: /Spark：课程项目/ })).not.toBeInTheDocument()
  })

  it('上一份/下一份保持可用；确认最后一份后打开人才画像', async () => {
    const completed = makeReviewResume()
    completed.pending_count = 0
    completed.next_id = null
    completed.skill_groups[0]!.skills[1] = {
      ...completed.skill_groups[0]!.skills[1]!,
      status: 'confirmed',
      state: 'default',
    }
    vi.mocked(getReviewResume).mockResolvedValue(completed)
    vi.mocked(confirmResume).mockResolvedValue({
      status: 'confirmed',
      talent_id: 'resume_1024',
      version: 'v1',
    })

    const { props } = renderView()
    await screen.findByText('待确认 0 项')

    fireEvent.click(screen.getByRole('button', { name: '‹ 上一份' }))
    expect(props.onOpenReview).toHaveBeenCalledWith('resume_prev')
    expect(screen.getByRole('button', { name: '下一份 ›' })).toBeDisabled()

    fireEvent.click(screen.getByRole('button', { name: '确认入库' }))
    await waitFor(() => {
      expect(confirmResume).toHaveBeenCalledWith('resume_1024', 7)
      expect(props.onOpenTalent).toHaveBeenCalledWith('resume_1024')
    })
  })

  it('无管理权限时禁用所有校对写操作', async () => {
    renderView({ canManage: false })
    await screen.findByText('待确认 1 项')

    const evidence = screen
      .getByText('关联 1 处证据')
      .closest<HTMLElement>('.rpx-review__evidence')
    expect(evidence).not.toBeNull()
    expect(within(evidence!).getByRole('button', { name: '确认技能' })).toBeDisabled()
    expect(within(evidence!).getByRole('button', { name: '修改名称' })).toBeDisabled()
    expect(within(evidence!).getByRole('button', { name: '移除技能' })).toBeDisabled()
    expect(screen.getByRole('button', { name: '确认入库' })).toBeDisabled()
    expect(screen.getByRole('button', { name: '＋ 添加技能' })).toBeDisabled()
  })

  it('服务端校对错误行内展示，失败时不篡改当前数据', async () => {
    vi.mocked(patchReviewItem).mockRejectedValue(
      new ApiRequestError(400, 'INVALID_REVIEW_VALUE', '技能名称不合法'),
    )
    renderView()
    await screen.findByText('待确认 1 项')

    fireEvent.click(screen.getByRole('button', { name: '确认技能' }))

    expect(await screen.findByRole('alert')).toHaveTextContent('技能名称不合法')
    expect(screen.getByText('待确认 1 项')).toBeVisible()
    expect(pendingSkillButton()).toBeVisible()
  })

  it('非版本冲突的 409 原样转述服务端理由，不冒充并发冲突', async () => {
    // /resumes 的 409 还用于 REVIEW_PENDING、MANUAL_ENTRY_INCOMPLETE 等情形；
    // 把它们说成「已被其他操作更新」是在编造原因。
    const completed = makeReviewResume()
    completed.pending_count = 0
    completed.skill_groups[0]!.skills[1] = {
      ...completed.skill_groups[0]!.skills[1]!,
      status: 'confirmed',
      state: 'default',
    }
    vi.mocked(getReviewResume).mockResolvedValue(completed)
    vi.mocked(confirmResume).mockRejectedValue(
      new ApiRequestError(
        409,
        'MANUAL_ENTRY_INCOMPLETE',
        '人工录入至少需要填写姓名，并添加技能、教育、工作或项目资料',
      ),
    )
    renderView()
    await screen.findByText('待确认 0 项')

    fireEvent.click(screen.getByRole('button', { name: '确认入库' }))

    expect(await screen.findByRole('alert')).toHaveTextContent(
      '人工录入至少需要填写姓名',
    )
    expect(screen.queryByText(/已被其他操作更新/)).not.toBeInTheDocument()
    // 不是并发冲突，就不该重新拉取。
    expect(getReviewResume).toHaveBeenCalledTimes(1)
  })

  it('版本冲突时重新拉取最新内容并明确告知数据已被他人更新', async () => {
    // 服务端 409 表示这份简历在编辑期间被别人改过：绝不能把本地状态写回去。
    const refreshed = makeReviewResume()
    refreshed.review_revision = 11
    refreshed.pending_count = 2
    vi.mocked(getReviewResume)
      .mockResolvedValueOnce(makeReviewResume())
      .mockResolvedValue(refreshed)
    vi.mocked(patchReviewItem).mockRejectedValue(
      new ApiRequestError(409, 'REVIEW_CONFLICT', '校对版本已变化'),
    )
    renderView()
    await screen.findByText('待确认 1 项')

    fireEvent.click(screen.getByRole('button', { name: '确认技能' }))

    expect(await screen.findByRole('alert')).toHaveTextContent(
      '这份简历已被其他操作更新',
    )
    // 冲突后重新拉取：界面展示的是服务端最新内容，不是本地乐观结果。
    await waitFor(() => expect(getReviewResume).toHaveBeenCalledTimes(2))
    expect(await screen.findByText('待确认 2 项')).toBeVisible()

    // 重试用的是刷新后的版本号。
    vi.mocked(patchReviewItem).mockResolvedValue({
      pending_count: 1,
      unreviewed_count: 1,
      review_revision: 12,
      review_status: 'pending',
    })
    fireEvent.click(screen.getByRole('button', { name: '确认技能' }))
    await waitFor(() => {
      expect(patchReviewItem).toHaveBeenLastCalledWith('resume_1024', {
        target_type: 'skill',
        target_id: 'skill_spark',
        action: 'confirm',
        expected_revision: 11,
      })
    })
  })

  it('项目经历可通过 project 校对端口确认与移除', async () => {
    vi.mocked(patchReviewItem).mockResolvedValue({
      pending_count: 1,
      unreviewed_count: 0,
      review_revision: 8,
      review_status: 'pending',
    })
    renderView()
    const projects = await screen.findByRole('region', { name: '项目经历' })

    fireEvent.click(within(projects).getByRole('button', { name: '确认' }))
    await waitFor(() => {
      expect(patchReviewItem).toHaveBeenCalledWith('resume_1024', {
        target_type: 'project',
        target_id: 'proj_0',
        action: 'confirm',
        expected_revision: 7,
      })
    })

    fireEvent.click(within(projects).getByRole('button', { name: '移除' }))
    await waitFor(() => {
      expect(patchReviewItem).toHaveBeenLastCalledWith('resume_1024', {
        target_type: 'project',
        target_id: 'proj_0',
        action: 'remove',
        expected_revision: 8,
      })
    })
  })

  it('新增项目经历走 profile-items 端口并带上校对版本号', async () => {
    renderView()
    const projects = await screen.findByRole('region', { name: '项目经历' })

    fireEvent.click(within(projects).getByRole('button', { name: '＋ 添加项目' }))
    fireEvent.change(within(projects).getByLabelText('新增项目经历'), {
      target: { value: '技能图谱平台 · 后端负责人' },
    })
    fireEvent.click(within(projects).getByRole('button', { name: '添加' }))

    await waitFor(() => {
      expect(addReviewProfileItem).toHaveBeenCalledWith('resume_1024', {
        target_type: 'project',
        value: '技能图谱平台 · 后端负责人',
        expected_revision: 7,
      })
    })
  })

  it('左右对照：点击编辑项会在原件上框选对应证据', async () => {
    const review = makeReviewResume()
    review.pages = [{ page_no: 1, width: 595, height: 842, image_available: true }]
    review.layout_source = 'digital_pdf'
    review.regions = [
      {
        segment_id: 'seg_exp',
        page_no: 1,
        rect: { left: 0.1, top: 0.2, width: 0.5, height: 0.05 },
        skill_ids: [],
        item_ids: ['exp_0'],
        state: 'high',
      },
    ]
    vi.mocked(getReviewResume).mockResolvedValue(review)
    vi.mocked(fetchResumePageImage).mockResolvedValue(
      new Blob([new Uint8Array([1, 2])], { type: 'image/webp' }),
    )
    globalThis.URL.createObjectURL = vi.fn(() => 'blob:page-1')
    globalThis.URL.revokeObjectURL = vi.fn()

    renderView()

    expect(await screen.findByRole('region', { name: '简历原件' })).toBeVisible()
    expect(screen.getByRole('region', { name: '编辑简历' })).toBeVisible()

    const box = await screen.findByRole('button', { name: /第 1 页的证据区域/ })
    expect(box).not.toHaveClass('is-active')

    fireEvent.click(screen.getByText('讯智科技 · 算法实习生'))

    expect(box).toHaveClass('is-active')
  })
})
