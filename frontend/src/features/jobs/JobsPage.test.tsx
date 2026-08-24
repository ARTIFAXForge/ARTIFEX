import { render, screen, waitFor, within } from '@testing-library/react'
import userEvent from '@testing-library/user-event'
import { afterAll, beforeAll, beforeEach, describe, expect, it, vi } from 'vitest'

import { getOccupationFields } from '../fields/api'
import { getSkills } from '../skills/api'
import { archiveJob, createJob, getJob, getJobs, updateJob } from './api'
import type { JobDetail } from './api'
import {
  getCurrentExtraction,
  getCurrentExtractionEvidence,
  getExtractionRevision,
  getExtractionRevisions,
  restoreExtractionRevision,
  updateCurrentExtraction,
} from './extractionApi'
import type { ExtractionRevisionData, ExtractionRevisionPage } from './extractionApi'
import { JobsPage } from './JobsPage'

vi.mock('../fields/api', async (importOriginal) => {
  const original = await importOriginal<typeof import('../fields/api')>()
  return {
    ...original,
    getOccupationFields: vi.fn(),
  }
})

vi.mock('./api', async (importOriginal) => {
  const original = await importOriginal<typeof import('./api')>()
  return {
    ...original,
    archiveJob: vi.fn(),
    createJob: vi.fn(),
    getJob: vi.fn(),
    getJobs: vi.fn(),
    updateJob: vi.fn(),
  }
})

vi.mock('../skills/api', async (importOriginal) => {
  const original = await importOriginal<typeof import('../skills/api')>()
  return {
    ...original,
    getSkills: vi.fn(),
  }
})

vi.mock('./extractionApi', async (importOriginal) => {
  const original = await importOriginal<typeof import('./extractionApi')>()
  return {
    ...original,
    getCurrentExtraction: vi.fn(),
    getCurrentExtractionEvidence: vi.fn(),
    getExtractionRevision: vi.fn(),
    getExtractionRevisions: vi.fn(),
    restoreExtractionRevision: vi.fn(),
    updateCurrentExtraction: vi.fn(),
  }
})

const jobDetail: JobDetail = {
  job_id: 'job_ai_application_engineer',
  job_number: 'JOB-20260709-0003',
  note: '保留真实证据链。',
  job_version_id: 'job_version_03',
  job_name: 'AI 应用工程师',
  normalized_name: 'ai_application_engineer',
  version: 3,
  field: 'artificial_intelligence',
  field_name: '人工智能',
  level: 'junior',
  status: 'published',
  review_status: 'published',
  confidence: 0.88,
  definition: '面向业务场景设计、开发和集成大模型应用的工程岗位。',
  change_reason: '补充证据质量入口',
  core_responsibilities: ['构建 RAG 应用'],
  application_scenarios: ['企业知识库'],
  required_skills: [{
    skill_id: 'skill_python',
    skill_name: 'Python',
    category: 'software_development',
    category_name: '软件研发',
    weight: 0.8,
    confidence: 0.9,
    evidence_ids: ['ev_001'],
  }],
  preferred_skills: [],
  quality_scores: null,
  created_at: '2026-07-09T02:30:00Z',
  published_at: '2026-07-09T02:00:00Z',
  updated_at: '2026-07-09T02:30:00Z',
}

const mockedGetOccupationFields = vi.mocked(getOccupationFields)
const mockedArchiveJob = vi.mocked(archiveJob)
const mockedCreateJob = vi.mocked(createJob)
const mockedGetJob = vi.mocked(getJob)
const mockedGetJobs = vi.mocked(getJobs)
const mockedGetSkills = vi.mocked(getSkills)
const mockedUpdateJob = vi.mocked(updateJob)
const mockedGetCurrentExtraction = vi.mocked(getCurrentExtraction)
const mockedGetCurrentExtractionEvidence = vi.mocked(getCurrentExtractionEvidence)
const mockedGetExtractionRevision = vi.mocked(getExtractionRevision)
const mockedGetExtractionRevisions = vi.mocked(getExtractionRevisions)
const mockedRestoreExtractionRevision = vi.mocked(restoreExtractionRevision)
const mockedUpdateCurrentExtraction = vi.mocked(updateCurrentExtraction)

const currentExtraction: ExtractionRevisionData = {
  job_id: jobDetail.job_id,
  revision_id: 'revision_03',
  revision_no: 3,
  source: 'ai',
  parent_revision_id: null,
  restored_from_revision_id: null,
  run_id: null,
  created_by: null,
  created_at: jobDetail.updated_at,
  change_reason: null,
  payload: {
    title: jobDetail.job_name,
    field: jobDetail.field,
    level: jobDetail.level,
    definition: { text: jobDetail.definition, confidence: jobDetail.confidence, evidence_ids: [] },
    responsibilities: jobDetail.core_responsibilities.map((text) => ({ text, confidence: jobDetail.confidence, evidence_ids: [] })),
    application_scenarios: jobDetail.application_scenarios.map((text) => ({ text, confidence: jobDetail.confidence, evidence_ids: [] })),
    skills: [{
      skill_id: 'skill_python',
      name: 'Python',
      required: true,
      weight: 0.8,
      confidence: 0.9,
      evidence_ids: ['ev_001'],
      category: 'software_development',
    }],
    overall_confidence: jobDetail.confidence,
    warnings: [],
  },
  schema_version: '1.3.0',
  normalizer_version: 'extraction-normalizer/1.2',
  diff_version: 'extraction-diff/1.0',
  payload_digest: 'a'.repeat(64),
  source_revision_id: null,
  source_content_digest: null,
  diff_from_previous: null,
  diff_summary: 'current',
}

const currentMetadata = { ...currentExtraction } as Partial<ExtractionRevisionData>
delete currentMetadata.payload
const extractionHistory: ExtractionRevisionPage = {
  items: [currentMetadata as Omit<ExtractionRevisionData, 'payload'>],
  page: 1,
  page_size: 50,
  total: 1,
  has_next: false,
}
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
    Object.defineProperty(
      HTMLDialogElement.prototype,
      'showModal',
      showModalDescriptor,
    )
  } else {
    Reflect.deleteProperty(HTMLDialogElement.prototype, 'showModal')
  }
  if (closeDescriptor) {
    Object.defineProperty(
      HTMLDialogElement.prototype,
      'close',
      closeDescriptor,
    )
  } else {
    Reflect.deleteProperty(HTMLDialogElement.prototype, 'close')
  }
})

beforeEach(() => {
  vi.clearAllMocks()
  mockedGetOccupationFields.mockResolvedValue({
    items: [{
      code: 'artificial_intelligence',
      display_name: '人工智能',
      description: null,
      status: 'published',
    }],
    page: 1,
    page_size: 100,
    total: 0,
    has_next: false,
  })
  mockedGetJobs.mockResolvedValue({
    items: [],
    page: 1,
    page_size: 20,
    total: 0,
    has_next: false,
  })
  mockedGetJob.mockResolvedValue(jobDetail)
  mockedArchiveJob.mockResolvedValue({
    resource_type: 'job',
    resource_id: jobDetail.job_id,
    status: 'archived',
  })
  mockedCreateJob.mockResolvedValue({
    job_id: jobDetail.job_id,
    job_number: 'JOB-20260823-0001',
    status: 'published',
    version: 1,
    change_log_id: 'change_log_01',
    note: null,
  })
  mockedUpdateJob.mockResolvedValue({
    job_id: jobDetail.job_id,
    job_number: jobDetail.job_number,
    note: jobDetail.note,
  })
  mockedGetSkills.mockResolvedValue({
    items: [{
      skill_id: 'skill_python',
      skill_name: 'Python',
      normalized_name: 'python',
      category: 'software_development',
      description: null,
      aliases: [],
      status: 'published',
      merged_into_skill_id: null,
    }],
    page: 1,
    page_size: 100,
    total: 1,
    has_next: false,
  })
  mockedGetCurrentExtraction.mockResolvedValue(currentExtraction)
  mockedGetExtractionRevisions.mockResolvedValue(extractionHistory)
  mockedGetExtractionRevision.mockResolvedValue(currentExtraction)
  mockedRestoreExtractionRevision.mockResolvedValue({
    changed: true,
    current: currentExtraction,
    revision: currentExtraction,
  })
  mockedGetCurrentExtractionEvidence.mockResolvedValue({
    claims: [{
      claim_type: 'skill',
      text: 'Python',
      requirement_type: 'required',
      evidence: [{
        evidence_id: 'ev_001',
        segment_id: 'segment_python',
        text_span: 'Python',
        source_text: '熟悉 Python 后端开发。',
      }],
    }],
  })
  mockedUpdateCurrentExtraction.mockResolvedValue({
    changed: true,
    current: currentExtraction,
    revision: null,
  })
})

describe('JobsPage detail actions', () => {
  it('limits the status filter to all, published, and archived', async () => {
    render(<JobsPage onJobSelected={vi.fn()} onJobClosed={vi.fn()} />)

    const statusFilter = await screen.findByRole('combobox', { name: '状态' })
    expect(within(statusFilter).getAllByRole('option').map((option) => option.textContent)).toEqual([
      '全部状态',
      '已发布',
      '归档',
    ])
  })

  it('opens a structured editor from the detail drawer and saves a revision', async () => {
    const user = userEvent.setup()
    render(
      <JobsPage
        initialJobId={jobDetail.job_id}
        onJobSelected={vi.fn()}
        onJobClosed={vi.fn()}
      />,
    )

    const detailDialog = await screen.findByRole('dialog', { name: jobDetail.job_name })
    await user.click(within(detailDialog).getByRole('button', { name: '编辑岗位信息' }))

    expect(await within(detailDialog).findByRole('heading', { name: '修改岗位信息' })).toBeVisible()
    expect(within(detailDialog).queryByPlaceholderText(/\[\{/)).toBeNull()
    expect(mockedGetCurrentExtraction).toHaveBeenCalledWith(jobDetail.job_id, expect.any(AbortSignal))

    const definition = within(detailDialog).getByLabelText(/岗位定义/)
    await user.clear(definition)
    await user.type(definition, '负责构建可落地的大模型应用。')
    const overallConfidence = within(detailDialog).getByLabelText('整体置信度')
    await user.clear(overallConfidence)
    await user.type(overallConfidence, '72')
    const skillConfidence = within(detailDialog).getByLabelText('必备技能1置信度')
    await user.clear(skillConfidence)
    await user.type(skillConfidence, '74')
    expect(within(detailDialog).getAllByText('已关联证据 1 条（只读）').length).toBeGreaterThan(0)
    expect(within(detailDialog).queryByLabelText('必备技能1证据原文1')).toBeNull()
    await user.click(within(detailDialog).getByRole('button', { name: '保存岗位信息' }))

    await waitFor(() => expect(mockedUpdateCurrentExtraction).toHaveBeenCalledWith(
      jobDetail.job_id,
      expect.objectContaining({
        reason: '岗位详情页人工修改',
        payload: expect.objectContaining({
          title: jobDetail.job_name,
          overall_confidence: 0.72,
          definition: expect.objectContaining({ text: '负责构建可落地的大模型应用。' }),
          skills: [expect.objectContaining({
            confidence: 0.74,
            evidence_texts: [],
          })],
        }),
      }),
      expect.objectContaining({ revisionNo: 3, idempotencyKey: expect.any(String) }),
    ))
  })

  it('审计岗位修订并把旧修订恢复为新的岗位版本', async () => {
    const user = userEvent.setup()
    const olderMetadata = {
      ...currentMetadata,
      revision_id: 'revision_02',
      revision_no: 2,
      created_at: '2026-07-08T02:30:00Z',
      diff_summary: '补充岗位定义',
    } as Omit<ExtractionRevisionData, 'payload'>
    mockedGetExtractionRevisions.mockResolvedValueOnce({
      ...extractionHistory,
      items: [currentMetadata as Omit<ExtractionRevisionData, 'payload'>, olderMetadata],
      total: 2,
    })
    mockedGetExtractionRevision.mockResolvedValueOnce({
      ...currentExtraction,
      revision_id: 'revision_02',
      revision_no: 2,
      diff_summary: '补充岗位定义',
    })

    render(
      <JobsPage
        initialJobId={jobDetail.job_id}
        onJobSelected={vi.fn()}
        onJobClosed={vi.fn()}
      />,
    )

    const detailDialog = await screen.findByRole('dialog', { name: jobDetail.job_name })
    expect(await within(detailDialog).findByText('抽取修订 r2')).toBeVisible()
    const revisionActions = within(detailDialog).getAllByRole('button', { name: '查看内容' })
    await user.click(revisionActions[1] as HTMLElement)
    const preview = await within(detailDialog).findByRole('region', { name: '抽取修订 r2 内容' })
    expect(preview).toBeVisible()
    const collapseButton = within(detailDialog).getByRole('button', { name: '收起内容' })
    expect(collapseButton).toHaveAttribute('aria-expanded', 'true')
    await user.click(collapseButton)
    expect(within(detailDialog).queryByRole('region', { name: '抽取修订 r2 内容' })).toBeNull()
    expect(mockedGetExtractionRevision).toHaveBeenCalledWith(
      jobDetail.job_id,
      2,
      expect.any(AbortSignal),
    )

    await user.click(within(detailDialog).getByRole('button', { name: '恢复并发布' }))
    const restoreDialog = await screen.findByRole('dialog', { name: '恢复并发布抽取修订 r2' })
    await user.click(within(restoreDialog).getByRole('button', { name: '确认恢复并发布' }))

    await waitFor(() => expect(mockedRestoreExtractionRevision).toHaveBeenCalledWith(
      jobDetail.job_id,
      2,
      { reason: '恢复抽取修订 r2' },
      expect.objectContaining({ revisionNo: 3, idempotencyKey: expect.any(String) }),
    ))
  })

  it('uses the same structured form when creating a job', async () => {
    const user = userEvent.setup()
    render(<JobsPage onJobSelected={vi.fn()} onJobClosed={vi.fn()} />)

    await user.click(await screen.findByRole('button', { name: '新建岗位' }))
    const createDialog = screen.getByRole('dialog', { name: '新建岗位' })
    expect(within(createDialog).getByRole('heading', { name: '创建岗位信息' })).toBeVisible()
    expect(within(createDialog).queryByPlaceholderText(/\[\{/)).toBeNull()

    await user.type(within(createDialog).getByLabelText('岗位名称'), '数据产品经理')
    await user.type(within(createDialog).getByLabelText(/岗位定义/), '负责数据产品规划与落地。')
    await user.click(within(createDialog).getByRole('button', { name: '创建岗位' }))

    await waitFor(() => expect(mockedCreateJob).toHaveBeenCalledWith(
      expect.objectContaining({
        job_name: '数据产品经理',
        field: 'artificial_intelligence',
        definition: '负责数据产品规划与落地。',
        required_skills: [],
        preferred_skills: [],
        extraction: expect.objectContaining({
          definition: expect.objectContaining({ evidence_texts: [] }),
        }),
      }),
      expect.any(AbortSignal),
    ))
  })

  it('keeps one drawer close control and exposes the JD score action', async () => {
    const user = userEvent.setup()
    const onOpenEvidenceQuality = vi.fn()

    render(
      <JobsPage
        initialJobId={jobDetail.job_id}
        onJobSelected={vi.fn()}
        onJobClosed={vi.fn()}
        onOpenEvidenceQuality={onOpenEvidenceQuality}
      />,
    )

    expect(
      await screen.findByRole('heading', { name: jobDetail.job_name }),
    ).toBeVisible()

    const dialog = screen.getByRole('dialog', { name: jobDetail.job_name })
    const header = dialog.querySelector('.rw-drawer__header')
    const actions = dialog.querySelector('.jobs-page__drawer-actions')

    expect(header).not.toBeNull()
    expect(actions).not.toBeNull()
    expect(
      within(dialog).getAllByRole('button', { name: /关闭/ }),
    ).toHaveLength(1)
    expect(within(dialog).getByRole('button', { name: '关闭' })).toBeVisible()

    const evidenceAction = within(actions as HTMLElement).getByRole('button', {
      name: '查看 JD 评分',
    })
    expect(evidenceAction).toBeVisible()
    expect(within(dialog).getByText(jobDetail.job_number)).toBeVisible()
    expect(within(dialog).getByText(jobDetail.note as string)).toBeVisible()
    expect(within(dialog).getByText('发布时间')).toBeVisible()
    expect(within(dialog).queryByText('artificial_intelligence')).toBeNull()
    expect(within(dialog).queryByText('ev_001')).toBeNull()

    await user.click(evidenceAction)
    expect(onOpenEvidenceQuality).toHaveBeenCalledWith(jobDetail.job_id)
  })

  it('opens a job when the card body is clicked and keeps the explicit button', async () => {
    const user = userEvent.setup()
    const onJobSelected = vi.fn()
    mockedGetJobs.mockResolvedValue({
      items: [jobDetail],
      page: 1,
      page_size: 20,
      total: 1,
      has_next: false,
    })

    render(<JobsPage onJobSelected={onJobSelected} onJobClosed={vi.fn()} />)

    expect(await screen.findByText(jobDetail.job_name)).toBeVisible()
    const card = screen.getByRole('button', { name: `打开岗位 ${jobDetail.job_name}` })
    expect(within(card).queryByText(jobDetail.job_number)).toBeNull()
    expect(within(card).queryByText(jobDetail.job_id)).toBeNull()
    expect(within(card).getByText('人工智能')).toBeVisible()
    expect(within(card).queryByText('artificial_intelligence')).toBeNull()
    expect(within(card).getByText(/发布时间：/)).toBeVisible()
    await user.click(screen.getByText(jobDetail.job_name))

    expect(onJobSelected).toHaveBeenCalledWith(jobDetail.job_id)
    expect(screen.getByRole('button', { name: '打开岗位' })).toBeVisible()
  })

  it('opens the archive confirmation as a modal without changing the archive button', async () => {
    const user = userEvent.setup()
    mockedGetJobs.mockResolvedValue({
      items: [jobDetail],
      page: 1,
      page_size: 20,
      total: 1,
      has_next: false,
    })

    render(<JobsPage onJobSelected={vi.fn()} onJobClosed={vi.fn()} />)

    expect(await screen.findByText(jobDetail.job_name)).toBeVisible()
    await user.click(screen.getByRole('button', { name: '归档' }))

    const archiveDialog = screen.getByRole('dialog', { name: '归档岗位' })
    expect(archiveDialog).toBeVisible()
    expect(within(archiveDialog).getByRole('button', { name: '确认归档' })).toBeVisible()
  })

  it('syncs the status filter with the status after archiving', async () => {
    const user = userEvent.setup()
    mockedGetJobs
      .mockResolvedValueOnce({
        items: [jobDetail],
        page: 1,
        page_size: 20,
        total: 1,
        has_next: false,
      })
      .mockResolvedValue({
        items: [],
        page: 1,
        page_size: 20,
        total: 0,
        has_next: false,
      })

    render(<JobsPage onJobSelected={vi.fn()} onJobClosed={vi.fn()} />)

    expect(await screen.findByText(jobDetail.job_name)).toBeVisible()
    await user.click(screen.getByRole('button', { name: '归档' }))
    await user.click(screen.getByRole('button', { name: '确认归档' }))

    expect(await screen.findByRole('combobox', { name: '状态' })).toHaveValue('archived')
  })

  it('renders required and preferred skills as separate groups with server weights', async () => {
    const detail = {
      ...jobDetail,
      preferred_skills: [{
        skill_id: 'skill_langgraph',
        skill_name: 'LangGraph',
        category: 'data_ai',
        category_name: '数据与人工智能',
        weight: 0.6,
        confidence: 0.86,
        evidence_ids: ['ev_003'],
      }],
    }
    mockedGetJob.mockResolvedValue(detail)

    render(
      <JobsPage
        initialJobId={detail.job_id}
        onJobSelected={vi.fn()}
        onJobClosed={vi.fn()}
        onOpenEvidenceQuality={vi.fn()}
      />,
    )

    expect(
      await screen.findByRole('heading', { name: detail.job_name }),
    ).toBeVisible()
    const dialog = screen.getByRole('dialog', { name: detail.job_name })

    // 合并两个数组会让岗位定义丢掉「必备 vs 加分」的区分，这里钉住分组渲染。
    const requiredGroup = within(dialog)
      .getByRole('heading', { name: /必备技能/ })
      .closest('section') as HTMLElement
    const preferredGroup = within(dialog)
      .getByRole('heading', { name: /加分技能/ })
      .closest('section') as HTMLElement

    expect(within(requiredGroup).getByText('Python')).toBeVisible()
    expect(within(requiredGroup).getByText('软件研发')).toBeVisible()
    expect(within(requiredGroup).queryByText('LangGraph')).toBeNull()
    expect(within(preferredGroup).getByText('LangGraph')).toBeVisible()
    expect(within(preferredGroup).getByText('数据与人工智能')).toBeVisible()
    expect(within(preferredGroup).queryByText('Python')).toBeNull()

    // 权重与置信度由服务端返回，界面必须原样呈现而不是丢弃。
    expect(within(requiredGroup).getByText(/权重 80% · 置信度 90%/)).toBeVisible()
    expect(within(preferredGroup).getByText(/权重 60% · 置信度 86%/)).toBeVisible()
  })
})
