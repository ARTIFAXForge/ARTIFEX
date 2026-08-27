import { render, screen, waitFor, within } from '@testing-library/react'
import userEvent from '@testing-library/user-event'
import { afterAll, beforeAll, beforeEach, describe, expect, it, vi } from 'vitest'
import { getJob, type JobDetail } from './api.ts'
import {
  getCurrentExtraction,
  getExtractionRevision,
  getExtractionRevisions,
  restoreExtractionRevision,
  type ExtractionRevisionData,
  type ExtractionRevisionMetadata,
} from './extractionApi.ts'
import { JobVersionManagementPage } from './JobVersionManagementPage.tsx'

vi.mock('./api.ts', async (importOriginal) => {
  const original = await importOriginal<typeof import('./api.ts')>()
  return { ...original, getJob: vi.fn() }
})

vi.mock('./extractionApi.ts', async (importOriginal) => {
  const original = await importOriginal<typeof import('./extractionApi.ts')>()
  return {
    ...original,
    getCurrentExtraction: vi.fn(),
    getExtractionRevision: vi.fn(),
    getExtractionRevisions: vi.fn(),
    restoreExtractionRevision: vi.fn(),
  }
})

const job: JobDetail = {
  job_id: 'job_internal_01',
  job_number: 'JOB-000001',
  note: null,
  job_version_id: 'job_version_internal_3',
  job_name: 'AI 应用工程师',
  normalized_name: 'ai_application_engineer',
  field: 'artificial_intelligence',
  field_name: '人工智能',
  level: 'junior',
  status: 'published',
  confidence: 0.91,
  published_at: '2026-08-20T02:00:00Z',
  updated_at: '2026-08-22T02:00:00Z',
  version: 3,
  definition: '构建可落地的大模型应用。',
  review_status: 'published',
  change_reason: null,
  core_responsibilities: ['构建检索增强应用'],
  application_scenarios: ['企业知识库'],
  sources: [{
    source_id: 'source_internal_01',
    source_name: '示例招聘平台',
    source_type: 'job_board',
  }],
  required_skills: [],
  preferred_skills: [],
  quality_scores: null,
  generated_quality: null,
  created_at: '2026-08-20T02:00:00Z',
}

const current: ExtractionRevisionData = {
  job_id: job.job_id,
  revision_id: 'revision_internal_03',
  revision_no: 3,
  source: 'human',
  parent_revision_id: 'revision_internal_02',
  restored_from_revision_id: null,
  run_id: null,
  created_by: 'user_internal_01',
  created_at: '2026-08-22T02:00:00Z',
  change_reason: '补充应用场景',
  payload: {
    title: job.job_name,
    field: job.field,
    level: job.level,
    definition: { text: job.definition, confidence: 0.91, evidence_ids: [] },
    responsibilities: [{ text: '构建检索增强应用', confidence: 0.9, evidence_ids: [] }],
    application_scenarios: [{ text: '企业知识库', confidence: 0.9, evidence_ids: [] }],
    skills: [{
      skill_id: 'skill_internal_python',
      name: 'Python',
      required: true,
      weight: 0.9,
      confidence: 0.92,
      evidence_ids: [],
    }],
    overall_confidence: 0.91,
    warnings: [],
  },
  schema_version: '1.3.0',
  normalizer_version: 'normalizer-internal',
  diff_version: 'diff-internal',
  payload_digest: 'a'.repeat(64),
  source_revision_id: null,
  source_content_digest: null,
  diff_from_previous: { internal: true },
  diff_summary: '补充应用场景',
}

const currentMetadata = { ...current } as Partial<ExtractionRevisionData>
delete currentMetadata.payload

const olderMetadata: ExtractionRevisionMetadata = {
  ...(currentMetadata as ExtractionRevisionMetadata),
  revision_id: 'revision_internal_02',
  revision_no: 2,
  source: 'ai',
  created_at: '2026-08-21T02:00:00Z',
  diff_summary: '完善岗位定义',
}

const olderRevision: ExtractionRevisionData = {
  ...current,
  revision_id: olderMetadata.revision_id,
  revision_no: olderMetadata.revision_no,
  source: olderMetadata.source,
  created_at: olderMetadata.created_at,
  payload: {
    ...current.payload,
    title: 'AI 应用开发工程师',
    application_scenarios: [],
  },
}

const showModalDescriptor = Object.getOwnPropertyDescriptor(HTMLDialogElement.prototype, 'showModal')
const closeDescriptor = Object.getOwnPropertyDescriptor(HTMLDialogElement.prototype, 'close')

beforeAll(() => {
  Object.defineProperty(HTMLDialogElement.prototype, 'showModal', {
    configurable: true,
    value(this: HTMLDialogElement) { this.setAttribute('open', '') },
  })
  Object.defineProperty(HTMLDialogElement.prototype, 'close', {
    configurable: true,
    value(this: HTMLDialogElement) { this.removeAttribute('open') },
  })
})

afterAll(() => {
  if (showModalDescriptor) {
    Object.defineProperty(HTMLDialogElement.prototype, 'showModal', showModalDescriptor)
  } else Reflect.deleteProperty(HTMLDialogElement.prototype, 'showModal')
  if (closeDescriptor) {
    Object.defineProperty(HTMLDialogElement.prototype, 'close', closeDescriptor)
  } else Reflect.deleteProperty(HTMLDialogElement.prototype, 'close')
})

beforeEach(() => {
  vi.clearAllMocks()
  vi.mocked(getJob).mockResolvedValue(job)
  vi.mocked(getCurrentExtraction).mockResolvedValue(current)
  vi.mocked(getExtractionRevisions).mockResolvedValue({
    items: [currentMetadata as ExtractionRevisionMetadata, olderMetadata],
    page: 1,
    page_size: 20,
    total: 2,
    has_next: false,
  })
  vi.mocked(getExtractionRevision).mockResolvedValue(olderRevision)
  vi.mocked(restoreExtractionRevision).mockResolvedValue({
    changed: true,
    current,
    revision: current,
  })
})

describe('JobVersionManagementPage', () => {
  it('shows a readable revision timeline without exposing technical identifiers', async () => {
    const user = userEvent.setup()
    render(<JobVersionManagementPage jobId={job.job_id} onBack={vi.fn()} />)

    expect(await screen.findByRole('heading', { name: '版本管理' })).toBeVisible()
    expect(screen.getByText(`${job.job_name} · 当前岗位版本 3`)).toBeVisible()
    expect(screen.getByText('完善岗位定义')).toBeVisible()

    await user.click(screen.getByRole('button', { name: /修订 2/ }))
    expect(await screen.findByRole('heading', { name: 'AI 应用开发工程师' })).toBeVisible()
    expect(screen.getByText('Python')).toBeVisible()
    expect(screen.queryByText(job.job_id)).not.toBeInTheDocument()
    expect(screen.queryByText(job.job_number)).not.toBeInTheDocument()
    expect(screen.queryByText(job.field)).not.toBeInTheDocument()
    expect(screen.queryByText(olderMetadata.revision_id)).not.toBeInTheDocument()
    expect(screen.queryByText(current.payload_digest)).not.toBeInTheDocument()
  })

  it('restores an older revision through the real optimistic-concurrency contract', async () => {
    const user = userEvent.setup()
    render(<JobVersionManagementPage jobId={job.job_id} onBack={vi.fn()} />)

    await screen.findByRole('heading', { name: '版本管理' })
    await user.click(screen.getByRole('button', { name: '恢复' }))
    const dialog = await screen.findByRole('dialog', { name: '恢复修订 2' })
    await user.click(within(dialog).getByRole('button', { name: '确认恢复' }))

    await waitFor(() => expect(restoreExtractionRevision).toHaveBeenCalledWith(
      job.job_id,
      2,
      { reason: '恢复修订 2' },
      expect.objectContaining({
        revisionNo: 3,
        idempotencyKey: expect.any(String),
        signal: expect.any(AbortSignal),
      }),
    ))
  })
})
