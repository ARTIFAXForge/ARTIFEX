import { render, screen, within } from '@testing-library/react'
import userEvent from '@testing-library/user-event'
import { afterAll, beforeAll, beforeEach, describe, expect, it, vi } from 'vitest'

import { getOccupationFields } from '../fields/api'
import { getJob, getJobs } from './api'
import type { JobDetail } from './api'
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
    getJob: vi.fn(),
    getJobs: vi.fn(),
  }
})

const jobDetail: JobDetail = {
  job_id: 'job_ai_application_engineer',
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
  created_at: '2026-07-09T02:30:00Z',
  updated_at: '2026-07-09T02:30:00Z',
}

const mockedGetOccupationFields = vi.mocked(getOccupationFields)
const mockedGetJob = vi.mocked(getJob)
const mockedGetJobs = vi.mocked(getJobs)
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
    items: [],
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
})

describe('JobsPage detail actions', () => {
  it('keeps one close control and places evidence quality beside it in the header', async () => {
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
    const header = dialog.querySelector(':scope > header')
    const footer = dialog.querySelector('.jobs-page__detail-actions')

    expect(header).not.toBeNull()
    expect(footer).not.toBeNull()
    expect(
      within(dialog).getAllByRole('button', { name: /关闭/ }),
    ).toHaveLength(1)
    expect(within(dialog).queryByRole('button', { name: '关闭' })).toBeNull()

    const evidenceAction = within(header as HTMLElement).getByRole('button', {
      name: '查看证据质量',
    })
    const closeAction = within(header as HTMLElement).getByRole('button', {
      name: '关闭岗位详情',
    })
    expect(
      evidenceAction.compareDocumentPosition(closeAction)
      & Node.DOCUMENT_POSITION_FOLLOWING,
    ).toBeTruthy()
    expect(
      within(footer as HTMLElement).getAllByRole('button'),
    ).toHaveLength(1)
    expect(
      within(footer as HTMLElement).getByRole('button', {
        name: '更新岗位版本',
      }),
    ).toBeVisible()

    await user.click(evidenceAction)
    expect(onOpenEvidenceQuality).toHaveBeenCalledWith(jobDetail.job_id)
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
