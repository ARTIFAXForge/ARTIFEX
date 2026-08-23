import {
  useEffect,
  useRef,
  useState,
  type ReactNode,
} from 'react'
import {
  BriefcaseBusiness,
  Plus,
  RefreshCw,
  Search,
  ShieldCheck,
} from 'lucide-react'
import {
  ResourceEmpty,
  ResourceDrawer,
  ResourceFeedback,
  ResourcePageHeader,
  ResourcePagination,
} from '../../components/workspace/ResourceWorkspace'
import { ApiRequestError } from '../../api/client'
import { getOccupationFields, type OccupationField } from '../fields/api'
import { getSkills, type SkillItem } from '../skills/api'
import {
  archiveJob,
  createJob,
  getJob,
  getJobs,
  unarchiveJob,
  updateJob,
  type JobDetail,
  type JobLevel,
  type JobPage,
  type JobSummary,
  type ReviewStatus,
} from './api'
import {
  JobInformationForm,
  type JobFormDraft,
} from './JobInformationForm'
import {
  makeEmptyJobFormDraft,
  makeJobFormDraftFromDetail,
  makeJobFormDraftFromExtraction,
  toCreateJobInput,
  toExtractionPayload,
} from './jobFormModel'
import {
  createIdempotencyKey,
  getCurrentExtraction,
  getCurrentExtractionEvidence,
  updateCurrentExtraction,
} from './extractionApi'
import { getJobErrorMessage, isJobConflict } from './jobErrors'
import './JobsPage.css'

type JobsPageProps = {
  initialJobId?: string
  /** Mirrors the server's catalog.edit guard on POST/PATCH /jobs. */
  canEdit?: boolean
  onJobSelected?: (jobId: string) => void
  onJobClosed?: () => void
  onOpenEvidenceQuality?: (jobId: string) => void
}

type ListState =
  | { status: 'loading' }
  | { status: 'success'; data: JobPage }
  | { status: 'error'; message: string }

type DetailState =
  | { status: 'loading'; jobId: string }
  | { status: 'success'; jobId: string; data: JobDetail }
  | { status: 'error'; jobId: string; message: string }

type JobEditorState =
  | { status: 'loading'; jobId: string; fallback: JobFormDraft }
  | { status: 'ready'; jobId: string; revisionNo: number; draft: JobFormDraft }
  | { status: 'error'; jobId: string; fallback: JobFormDraft; message: string }

type ArchiveTarget = {
  jobId: string
  jobNumber: string
  jobName: string
  action: 'archive' | 'unarchive'
}

type JobSummaryLike = Pick<JobSummary, 'job_id' | 'job_number' | 'job_name' | 'status'>

const levelLabels: Record<JobLevel, string> = {
  intern: '实习',
  junior: '初级',
  intermediate: '中级',
  senior: '高级',
  expert: '专家',
}

const statusLabels: Record<ReviewStatus, string> = {
  draft: '草稿',
  needs_review: '待审核',
  approved: '已批准',
  rejected: '已驳回',
  published: '已发布',
  archived: '已归档',
}

const levels = Object.keys(levelLabels) as JobLevel[]

const percent = (value: number): string => `${Math.round(value * 100)}%`

/**
 * 必备技能与加分技能分开呈现。服务端在 required_skills / preferred_skills 两个数组里
 * 返回它们，把两者合并会丢掉岗位定义中「必备 vs 加分」这一关键区分。
 */
function JobSkillGroup({
  title,
  hint,
  skills,
}: {
  title: string
  hint: string
  skills: JobDetail['required_skills']
}): ReactNode {
  return (
    <section className="jobs-page__skill-group">
      <h4>
        {title}
        <span className="jobs-page__skill-count">{skills.length}</span>
      </h4>
      <p className="jobs-page__skill-hint">{hint}</p>
      {skills.length ? (
        <ul className="jobs-page__skill-list">
          {skills.map((skill) => (
            <li key={skill.skill_id}>
              <div className="jobs-page__skill-head">
                <strong>{skill.skill_name}</strong>
                <span className="jobs-page__skill-category">{skill.category_name}</span>
                <span className="jobs-page__skill-metrics">
                  权重 {percent(skill.weight)} · 置信度 {percent(skill.confidence)}
                </span>
              </div>
              <div
                className="jobs-page__skill-weight"
                role="img"
                aria-label={`${skill.skill_name} 权重 ${percent(skill.weight)}`}
              >
                <span style={{ inlineSize: percent(skill.weight) }} />
              </div>
            </li>
          ))}
        </ul>
      ) : (
        <p>暂无{title}。</p>
      )}
    </section>
  )
}
const statusFilterOptions: Array<{ value: ReviewStatus | ''; label: string }> = [
  { value: '', label: '全部状态' },
  { value: 'published', label: '已发布' },
  { value: 'archived', label: '归档' },
]

function isJobEditorConflict(error: unknown): boolean {
  return (
    isJobConflict(error) ||
    (error instanceof ApiRequestError && (
      error.status === 409 ||
      error.code === 'EXTRACTION_REVISION_CONFLICT' ||
      error.code === 'EXTRACTION_IDEMPOTENCY_CONFLICT'
    ))
  )
}

function getJobEditorErrorMessage(error: unknown): string {
  if (error instanceof ApiRequestError) {
    if (error.code === 'EXTRACTION_REVISION_CONFLICT') {
      return '岗位版本已被其他操作更新，本次修改没有覆盖服务端内容。请刷新后重试。'
    }
    if (error.code === 'EXTRACTION_IDEMPOTENCY_CONFLICT') {
      return '本次修改请求的幂等键已被占用，请重新打开岗位后重试。'
    }
    if (error.code === 'EXTRACTION_VALIDATION_FAILED') {
      return `岗位信息校验失败：${error.message}`
    }
  }
  return getJobErrorMessage(error)
}

function formatDateTime(value: string | null): string {
  if (!value) return '—'
  const date = new Date(value)
  return Number.isNaN(date.getTime())
    ? value
    : new Intl.DateTimeFormat('zh-CN', {
        dateStyle: 'medium',
        timeStyle: 'short',
      }).format(date)
}

function JobDialog({
  className = '',
  labelledBy,
  onClose,
  children,
}: {
  className?: string
  labelledBy: string
  onClose: () => void
  children: ReactNode
}) {
  const dialogRef = useRef<HTMLDialogElement>(null)

  useEffect(() => {
    const dialog = dialogRef.current
    if (dialog && !dialog.open) dialog.showModal()
    return () => {
      if (dialog?.open) dialog.close()
    }
  }, [])

  return (
    <dialog
      ref={dialogRef}
      className={`jobs-page__dialog ${className}`.trim()}
      aria-labelledby={labelledBy}
      onCancel={(event) => {
        event.preventDefault()
        onClose()
      }}
    >
      {children}
    </dialog>
  )
}

export function JobsPage({
  initialJobId,
  canEdit = true,
  onJobSelected,
  onJobClosed,
  onOpenEvidenceQuality,
}: JobsPageProps) {
  const [keywordInput, setKeywordInput] = useState('')
  const [keyword, setKeyword] = useState('')
  const [fieldFilter, setFieldFilter] = useState('')
  const [levelFilter, setLevelFilter] = useState<JobLevel | ''>('')
  const [statusFilter, setStatusFilter] = useState<ReviewStatus | ''>('')
  const [page, setPage] = useState(1)
  const [requestVersion, setRequestVersion] = useState(0)
  const [listState, setListState] = useState<ListState>({ status: 'loading' })
  const [fields, setFields] = useState<OccupationField[]>([])
  const [localSelectedJobId, setLocalSelectedJobId] = useState<string | null>(
    initialJobId ?? null,
  )
  const isJobSelectionControlled =
    onJobSelected !== undefined && onJobClosed !== undefined
  const selectedJobId = isJobSelectionControlled
    ? initialJobId ?? null
    : localSelectedJobId
  const [detailState, setDetailState] = useState<DetailState | null>(() =>
    selectedJobId ? { status: 'loading', jobId: selectedJobId } : null,
  )
  const [isCreating, setIsCreating] = useState(false)
  const [isCreatingBusy, setIsCreatingBusy] = useState(false)
  const [isEditingJob, setIsEditingJob] = useState(false)
  const [isSavingJob, setIsSavingJob] = useState(false)
  const [jobEditorState, setJobEditorState] = useState<JobEditorState | null>(null)
  const [jobEditorError, setJobEditorError] = useState<string | null>(null)
  const [jobEditorConflict, setJobEditorConflict] = useState(false)
  const [feedback, setFeedback] = useState<string | null>(null)
  const [mutationError, setMutationError] = useState<string | null>(null)
  const [archiveTarget, setArchiveTarget] = useState<ArchiveTarget | null>(null)
  const [archiveError, setArchiveError] = useState<string | null>(null)
  const [isArchiving, setIsArchiving] = useState(false)
  const [skillOptions, setSkillOptions] = useState<SkillItem[]>([])
  const archiveControllerRef = useRef<AbortController | null>(null)
  const mutationControllerRef = useRef<AbortController | null>(null)
  const editorControllerRef = useRef<AbortController | null>(null)

  const displayedDetailState: DetailState | null = selectedJobId
    ? detailState?.jobId === selectedJobId
      ? detailState
      : { status: 'loading', jobId: selectedJobId }
    : null
  const publishedFields = fields.filter((field) => field.status === 'published')
  const fieldNamesByCode = new Map(fields.map((field) => [field.code, field.display_name]))

  function resolveFieldName(fieldCode: string, detailName?: string): string {
    const displayName = fieldNamesByCode.get(fieldCode) ?? detailName
    return displayName && displayName !== fieldCode ? displayName : '—'
  }

  useEffect(() => {
    const controller = new AbortController()
    void getOccupationFields({ pageSize: 100, signal: controller.signal })
      .then((data) => {
        if (!controller.signal.aborted) setFields(data.items)
      })
      .catch(() => {
        if (!controller.signal.aborted) setFields([])
      })
    return () => controller.abort()
  }, [])

  useEffect(() => {
    const controller = new AbortController()
    void getSkills({ pageSize: 100, status: 'published', signal: controller.signal })
      .then((data) => {
        if (!controller.signal.aborted) setSkillOptions(data.items)
      })
      .catch(() => {
        if (!controller.signal.aborted) setSkillOptions([])
      })
    return () => controller.abort()
  }, [])

  useEffect(() => {
    const controller = new AbortController()
    void getJobs({
      page,
      keyword: keyword || undefined,
      field: fieldFilter || undefined,
      level: levelFilter || undefined,
      status: statusFilter || undefined,
      signal: controller.signal,
    })
      .then((data) => {
        if (!controller.signal.aborted) setListState({ status: 'success', data })
      })
      .catch((error: unknown) => {
        if (!controller.signal.aborted) {
          setListState({ status: 'error', message: getJobErrorMessage(error) })
        }
      })
    return () => controller.abort()
  }, [fieldFilter, keyword, levelFilter, page, requestVersion, statusFilter])

  useEffect(() => {
    if (!selectedJobId) return
    const controller = new AbortController()
    const requestedJobId = selectedJobId
    void getJob(requestedJobId, controller.signal)
      .then((data) => {
        if (!controller.signal.aborted) {
          setDetailState({ status: 'success', jobId: requestedJobId, data })
        }
      })
      .catch((error: unknown) => {
        if (!controller.signal.aborted) {
          setDetailState({
            status: 'error',
            jobId: requestedJobId,
            message: getJobErrorMessage(error),
          })
        }
      })
    return () => controller.abort()
  }, [selectedJobId, requestVersion])

  useEffect(() => {
    return () => archiveControllerRef.current?.abort()
  }, [])

  useEffect(() => {
    return () => mutationControllerRef.current?.abort()
  }, [])

  useEffect(() => {
    return () => editorControllerRef.current?.abort()
  }, [])

  function reload() {
    setListState({ status: 'loading' })
    setRequestVersion((version) => version + 1)
  }

  function refreshAfterJobConflict() {
    mutationControllerRef.current?.abort()
    editorControllerRef.current?.abort()
    setIsEditingJob(false)
    setJobEditorState(null)
    setJobEditorError(null)
    setJobEditorConflict(false)
    if (selectedJobId) {
      setDetailState({ status: 'loading', jobId: selectedJobId })
    }
    reload()
  }

  function selectJob(jobId: string) {
    mutationControllerRef.current?.abort()
    editorControllerRef.current?.abort()
    setMutationError(null)
    setIsEditingJob(false)
    setJobEditorState(null)
    setJobEditorError(null)
    setJobEditorConflict(false)
    setDetailState({ status: 'loading', jobId })
    if (isJobSelectionControlled) onJobSelected?.(jobId)
    else setLocalSelectedJobId(jobId)
  }

  function closeDetail() {
    mutationControllerRef.current?.abort()
    editorControllerRef.current?.abort()
    setIsEditingJob(false)
    setJobEditorState(null)
    setJobEditorError(null)
    setJobEditorConflict(false)
    if (isJobSelectionControlled) onJobClosed?.()
    else setLocalSelectedJobId(null)
  }

  function openEvidenceQuality() {
    if (!selectedJobId || !onOpenEvidenceQuality) return
    mutationControllerRef.current?.abort()
    editorControllerRef.current?.abort()
    setIsEditingJob(false)
    setJobEditorState(null)
    setJobEditorError(null)
    setJobEditorConflict(false)
    if (!isJobSelectionControlled) setLocalSelectedJobId(null)
    onOpenEvidenceQuality(selectedJobId)
  }

  function closeCreateDialog() {
    if (isCreatingBusy) return
    mutationControllerRef.current?.abort()
    setIsCreating(false)
    setIsCreatingBusy(false)
    setMutationError(null)
  }

  async function handleCreate(draft: JobFormDraft) {
    mutationControllerRef.current?.abort()
    const controller = new AbortController()
    mutationControllerRef.current = controller
    setIsCreatingBusy(true)
    setMutationError(null)
    try {
      const result = await createJob(toCreateJobInput(draft), controller.signal)
      if (controller.signal.aborted) return
      setIsCreating(false)
      setIsCreatingBusy(false)
      setMutationError(null)
      setFeedback(`岗位已创建，业务编号 ${result.job_number}`)
      reload()
      selectJob(result.job_id)
    } catch (error) {
      if (!controller.signal.aborted) setMutationError(`创建失败：${getJobErrorMessage(error)}`)
    } finally {
      if (mutationControllerRef.current === controller) {
        mutationControllerRef.current = null
        setIsCreatingBusy(false)
      }
    }
  }

  function openJobEditor(detail: JobDetail) {
    mutationControllerRef.current?.abort()
    editorControllerRef.current?.abort()
    const fallback = makeJobFormDraftFromDetail(detail)
    const controller = new AbortController()
    editorControllerRef.current = controller
    setIsEditingJob(true)
    setJobEditorError(null)
    setJobEditorConflict(false)
    setJobEditorState({ status: 'loading', jobId: detail.job_id, fallback })
    void getCurrentExtraction(detail.job_id, controller.signal)
      .then(async (current) => {
        if (controller.signal.aborted) return
        const evidenceById = new Map<string, string>()
        try {
          const evidenceData = await getCurrentExtractionEvidence(detail.job_id, controller.signal)
          for (const claim of evidenceData.claims) {
            for (const evidence of claim.evidence) {
              if (evidence.source_text.trim()) {
                evidenceById.set(evidence.evidence_id, evidence.source_text)
              }
            }
          }
        } catch {
          // The structured payload remains editable even when the optional
          // evidence lookup is unavailable.
        }
        if (controller.signal.aborted) return
        setJobEditorState({
          status: 'ready',
          jobId: detail.job_id,
          revisionNo: current.revision_no,
          draft: makeJobFormDraftFromExtraction(
            current.payload,
            detail.note ?? '',
            evidenceById,
          ),
        })
      })
      .catch((error: unknown) => {
        if (controller.signal.aborted) return
        if (error instanceof ApiRequestError && error.status === 404) {
          setJobEditorState({ status: 'ready', jobId: detail.job_id, revisionNo: 0, draft: fallback })
          return
        }
        setJobEditorState({
          status: 'error',
          jobId: detail.job_id,
          fallback,
          message: `读取当前岗位版本失败：${getJobEditorErrorMessage(error)}`,
        })
      })
      .finally(() => {
        if (editorControllerRef.current === controller) editorControllerRef.current = null
      })
  }

  async function handleJobEditorSubmit(draft: JobFormDraft, reason: string) {
    if (!selectedJobId || jobEditorState?.status !== 'ready') return
    const currentDetail = displayedDetailState?.status === 'success'
      ? displayedDetailState.data
      : null
    if (!currentDetail) return
    mutationControllerRef.current?.abort()
    const controller = new AbortController()
    mutationControllerRef.current = controller
    setIsSavingJob(true)
    setJobEditorError(null)
    setJobEditorConflict(false)
    try {
      const result = await updateCurrentExtraction(
        selectedJobId,
        { payload: toExtractionPayload(draft), reason },
        {
          revisionNo: jobEditorState.revisionNo,
          idempotencyKey: createIdempotencyKey(),
          signal: controller.signal,
        },
      )
      if (controller.signal.aborted) return
      const nextNote = draft.note.trim() || null
      const currentNote = currentDetail.note ?? null
      if (nextNote !== currentNote) {
        try {
          await updateJob(selectedJobId, { note: nextNote }, controller.signal)
        } catch (error: unknown) {
          if (controller.signal.aborted) return
          setJobEditorConflict(isJobEditorConflict(error))
          setJobEditorError(`岗位结构已保存，但备注未保存：${getJobEditorErrorMessage(error)}`)
          setJobEditorState({
            status: 'ready',
            jobId: selectedJobId,
            revisionNo: result.current.revision_no,
            draft: { ...draft, note: currentDetail.note ?? '' },
          })
          return
        }
      }
      setIsEditingJob(false)
      setJobEditorState(null)
      setJobEditorError(null)
      setJobEditorConflict(false)
      setFeedback(
        result.changed
          ? `岗位信息已保存，已生成人工修订版本 v${result.current.revision_no}`
          : '岗位信息已保存，结构化内容没有变化',
      )
      setDetailState({ status: 'loading', jobId: selectedJobId })
      reload()
    } catch (error) {
      if (!controller.signal.aborted) {
        setJobEditorConflict(isJobEditorConflict(error))
        setJobEditorError(`保存失败：${getJobEditorErrorMessage(error)}`)
      }
    } finally {
      if (mutationControllerRef.current === controller) {
        mutationControllerRef.current = null
        setIsSavingJob(false)
      }
    }
  }

  function requestArchive(job: Pick<JobSummaryLike, 'job_id' | 'job_number' | 'job_name' | 'status'>) {
    setArchiveError(null)
    setArchiveTarget({
      jobId: job.job_id,
      jobNumber: job.job_number,
      jobName: job.job_name,
      action: job.status === 'archived' ? 'unarchive' : 'archive',
    })
  }

  async function confirmArchive() {
    if (!archiveTarget) return
    archiveControllerRef.current?.abort()
    const controller = new AbortController()
    archiveControllerRef.current = controller
    setIsArchiving(true)
    setArchiveError(null)

    try {
      if (archiveTarget.action === 'archive') {
        await archiveJob(archiveTarget.jobId, controller.signal)
      } else {
        await unarchiveJob(archiveTarget.jobId, controller.signal)
      }

      if (controller.signal.aborted) return
      const nextStatus: ReviewStatus = archiveTarget.action === 'archive'
        ? 'archived'
        : 'published'
      setFeedback(
        archiveTarget.action === 'archive'
          ? `岗位 ${archiveTarget.jobNumber} 已归档`
          : `岗位 ${archiveTarget.jobNumber} 已恢复发布`,
      )
      setPage(1)
      setStatusFilter(nextStatus)
      setArchiveTarget(null)
      if (selectedJobId === archiveTarget.jobId) {
        setDetailState({ status: 'loading', jobId: archiveTarget.jobId })
      }
      reload()
    } catch (error: unknown) {
      if (!controller.signal.aborted) setArchiveError(getJobErrorMessage(error))
    } finally {
      if (archiveControllerRef.current === controller) {
        archiveControllerRef.current = null
        setIsArchiving(false)
      }
    }
  }

  return (
    <section className="resource-page jobs-page" aria-labelledby="jobs-heading">
      <ResourcePageHeader
        icon={BriefcaseBusiness}
        headingId="jobs-heading"
        eyebrow="Occupation knowledge"
        title="岗位库"
        actions={
          canEdit ? (
            <button
              type="button"
              className="rw-button rw-button--primary"
              onClick={() => {
                setMutationError(null)
                setIsCreating(true)
              }}
            >
              <Plus size={16} aria-hidden="true" />新建岗位
            </button>
          ) : undefined
        }
      />

      {feedback && (
        <ResourceFeedback tone="success" title="岗位已更新">{feedback}</ResourceFeedback>
      )}

      <form
        className="rw-commandbar"
        onSubmit={(event) => {
          event.preventDefault()
          setPage(1)
          setKeyword(keywordInput.trim())
        }}
      >
        <div className="rw-commandbar__lead">
          <strong>岗位索引</strong>
        </div>
        <label className="rw-control rw-control--wide">
          <span>关键词</span>
          <input
            value={keywordInput}
            onChange={(event) => setKeywordInput(event.target.value)}
            placeholder="岗位名称"
          />
        </label>
        <label className="rw-control">
          <span>领域</span>
          <select
            value={fieldFilter}
            onChange={(event) => {
              setPage(1)
              setFieldFilter(event.target.value)
            }}
          >
            <option value="">全部领域</option>
            {fields.map((field) => (
              <option key={field.code} value={field.code}>
                {field.display_name}
              </option>
            ))}
          </select>
        </label>
        <label className="rw-control">
          <span>层级</span>
          <select
            value={levelFilter}
            onChange={(event) => {
              setPage(1)
              setLevelFilter(event.target.value as JobLevel | '')
            }}
          >
            <option value="">全部层级</option>
            {levels.map((level) => (
              <option key={level} value={level}>
                {levelLabels[level]}
              </option>
            ))}
          </select>
        </label>
        <label className="rw-control">
          <span>状态</span>
          <select
            value={statusFilter}
            onChange={(event) => {
              setPage(1)
              setStatusFilter(event.target.value as ReviewStatus | '')
            }}
          >
            {statusFilterOptions.map((option) => (
              <option key={option.value || 'all'} value={option.value}>
                {option.label}
              </option>
            ))}
          </select>
        </label>
        <button className="rw-button" type="submit"><Search size={15} aria-hidden="true" />应用筛选</button>
      </form>

      {listState.status === 'loading' && <ResourceFeedback tone="loading">正在读取岗位索引……</ResourceFeedback>}
      {listState.status === 'error' && (
        <ResourceFeedback
          tone="error"
          title="岗位索引不可用"
          action={<button className="rw-button" type="button" onClick={reload}><RefreshCw size={15} aria-hidden="true" />重新加载</button>}
        >
          {listState.message}
        </ResourceFeedback>
      )}
      {listState.status === 'success' &&
        (listState.data.items.length === 0 ? (
          <ResourceEmpty
            title="暂无符合条件的岗位"
            description={canEdit ? '调整筛选条件，或创建首个岗位。' : '调整筛选条件后重试。'}
            action={canEdit ? <button className="rw-button rw-button--primary" type="button" onClick={() => setIsCreating(true)}><Plus size={16} aria-hidden="true" />新建岗位</button> : undefined}
          />
        ) : (
          <div className="rw-card-grid rw-job-grid">
            {listState.data.items.map((job) => {
              const confidencePercent = Math.round(job.confidence * 100)
              return (
                <article
                  className="rw-job-card"
                  key={job.job_id}
                  role="button"
                  tabIndex={0}
                  aria-label={`打开岗位 ${job.job_name}`}
                  onClick={(event) => {
                    if ((event.target as HTMLElement).closest('button, a, input, select, textarea')) return
                    selectJob(job.job_id)
                  }}
                  onKeyDown={(event) => {
                    if (event.target !== event.currentTarget) return
                    if (event.key === 'Enter' || event.key === ' ') {
                      event.preventDefault()
                      selectJob(job.job_id)
                    }
                  }}
                >
                  <div className="rw-job-card__top">
                    <div className="rw-job-card__identity">
                      <strong>{job.job_name}</strong>
                    </div>
                    <span className={`rw-pill rw-pill--${job.status}`}>{statusLabels[job.status]}</span>
                  </div>
                  <div className="rw-job-card__meta">
                    <span>{resolveFieldName(job.field)}</span>
                    <span>{levelLabels[job.level]}</span>
                    {job.normalized_name !== job.job_name && <span>规范名：{job.normalized_name}</span>}
                  </div>
                  {job.note && <p className="jobs-page__job-note">备注：{job.note}</p>}
                  <div className="rw-confidence" aria-label={`置信度 ${confidencePercent}%`}>
                    <span>置信度</span>
                    <div><i style={{ width: `${confidencePercent}%` }} /></div>
                    <strong>{confidencePercent}%</strong>
                  </div>
                  <footer className="rw-job-card__footer">
                    <time dateTime={job.published_at ?? undefined}>发布时间：{formatDateTime(job.published_at)}</time>
                    <div className="jobs-page__card-actions">
                      <button className="rw-button rw-button--quiet" type="button" onClick={() => selectJob(job.job_id)}>打开岗位</button>
                      {canEdit && (
                        <button className="rw-button rw-button--quiet" type="button" onClick={() => requestArchive(job)}>
                          {job.status === 'archived' ? '取消归档' : '归档'}
                        </button>
                      )}
                    </div>
                  </footer>
                </article>
              )
            })}
          </div>
        ))}

      {listState.status === 'success' && listState.data.total > 0 && (
        <ResourcePagination
          page={listState.data.page}
          total={listState.data.total}
          hasNext={listState.data.has_next}
          label="岗位分页"
          onPrevious={() => { setListState({ status: 'loading' }); setPage((value) => Math.max(1, value - 1)) }}
          onNext={() => { setListState({ status: 'loading' }); setPage((value) => value + 1) }}
        />
      )}

      {isCreating && (
        <JobDialog className="jobs-page__dialog--form" labelledBy="create-job-heading" onClose={closeCreateDialog}>
          <header><div><small>新岗位</small><h3 id="create-job-heading">新建岗位</h3></div><button type="button" disabled={isCreatingBusy} onClick={closeCreateDialog} aria-label="关闭">×</button></header>
          <JobInformationForm
            initialValue={makeEmptyJobFormDraft(publishedFields)}
            fields={publishedFields}
            skills={skillOptions}
            mode="create"
            busy={isCreatingBusy}
            error={mutationError}
            onCancel={closeCreateDialog}
            onSubmit={(draft) => { void handleCreate(draft) }}
          />
        </JobDialog>
      )}

      {selectedJobId && (
        <ResourceDrawer
          className="jobs-page__job-drawer"
          eyebrow="岗位详情"
          title={displayedDetailState?.status === 'success' ? displayedDetailState.data.job_name : selectedJobId}
          labelledBy="job-detail-heading"
          onClose={closeDetail}
        >
          {displayedDetailState?.status === 'loading' && <p role="status">正在加载岗位详情……</p>}
          {displayedDetailState?.status === 'error' && <ResourceFeedback tone="error" title="岗位详情不可用">{displayedDetailState.message}</ResourceFeedback>}
          {displayedDetailState?.status === 'success' && (
            <div className="jobs-page__detail">
              {isEditingJob ? (
                jobEditorState?.status === 'loading' ? (
                  <ResourceFeedback tone="loading" title="正在准备编辑表单">读取当前岗位版本……</ResourceFeedback>
                ) : jobEditorState?.status === 'error' ? (
                  <ResourceFeedback
                    tone="error"
                    title="岗位编辑器不可用"
                    action={<button className="rw-button" type="button" onClick={() => openJobEditor(displayedDetailState.data)}>重新读取</button>}
                  >
                    {jobEditorState.message}
                  </ResourceFeedback>
                ) : jobEditorState?.status === 'ready' ? (
                  <>
                    {jobEditorConflict && jobEditorError && (
                      <ResourceFeedback
                        tone="error"
                        title="岗位版本需要刷新"
                        action={<button className="rw-button" type="button" onClick={refreshAfterJobConflict}>刷新岗位</button>}
                      >
                        {jobEditorError}
                      </ResourceFeedback>
                    )}
                    <JobInformationForm
                      key={`${jobEditorState.jobId}-${jobEditorState.revisionNo}`}
                      initialValue={jobEditorState.draft}
                      fields={fields}
                      skills={skillOptions}
                      mode="edit"
                      busy={isSavingJob}
                      error={jobEditorConflict ? null : jobEditorError}
                      onCancel={() => {
                        mutationControllerRef.current?.abort()
                        setIsSavingJob(false)
                        setIsEditingJob(false)
                        setJobEditorState(null)
                        setJobEditorError(null)
                        setJobEditorConflict(false)
                      }}
                      onSubmit={(draft, reason) => { void handleJobEditorSubmit(draft, reason) }}
                    />
                  </>
                ) : null
              ) : (
                <>
                  <div className="jobs-page__drawer-actions">
                    {onOpenEvidenceQuality && (
                      <button type="button" className="rw-button" onClick={openEvidenceQuality}>
                        <ShieldCheck size={16} aria-hidden="true" />查看 JD 评分
                      </button>
                    )}
                    {canEdit && (
                      <button type="button" className="rw-button" onClick={() => openJobEditor(displayedDetailState.data)}>
                        编辑岗位信息
                      </button>
                    )}
                    {canEdit && (
                      <button type="button" className="rw-button" onClick={() => requestArchive(displayedDetailState.data)}>
                        {displayedDetailState.data.status === 'archived' ? '取消归档' : '归档岗位'}
                      </button>
                    )}
                  </div>
                  <dl>
                    <div><dt>业务岗位编号</dt><dd><code>{displayedDetailState.data.job_number}</code></dd></div>
                    <div><dt>岗位 ID</dt><dd><code>{displayedDetailState.data.job_id}</code></dd></div>
                    <div><dt>版本</dt><dd>v{displayedDetailState.data.version}</dd></div>
                    <div><dt>领域</dt><dd>{resolveFieldName(displayedDetailState.data.field, displayedDetailState.data.field_name)}</dd></div>
                    <div><dt>层级</dt><dd>{levelLabels[displayedDetailState.data.level]}</dd></div>
                    <div><dt>状态</dt><dd>{statusLabels[displayedDetailState.data.status]}</dd></div>
                    <div><dt>发布时间</dt><dd>{formatDateTime(displayedDetailState.data.published_at)}</dd></div>
                    <div><dt>更新时间</dt><dd>{formatDateTime(displayedDetailState.data.updated_at)}</dd></div>
                    <div><dt>备注</dt><dd>{displayedDetailState.data.note ?? '—'}</dd></div>
                  </dl>
                  <section><h4>岗位定义</h4><p>{displayedDetailState.data.definition}</p></section>
                  <section><h4>核心职责</h4>{displayedDetailState.data.core_responsibilities.length ? <ul>{displayedDetailState.data.core_responsibilities.map((item) => <li key={item}>{item}</li>)}</ul> : <p>暂无</p>}</section>
                  <section><h4>应用场景</h4>{displayedDetailState.data.application_scenarios.length ? <ul>{displayedDetailState.data.application_scenarios.map((item) => <li key={item}>{item}</li>)}</ul> : <p>暂无</p>}</section>
                  <JobSkillGroup title="必备技能" hint="岗位要求必须具备的能力项，对应图谱中的 REQUIRES 关系。" skills={displayedDetailState.data.required_skills} />
                  <JobSkillGroup title="加分技能" hint="具备后更有竞争力但非硬性要求，对应图谱中的 PREFERS 关系。" skills={displayedDetailState.data.preferred_skills} />
                  <small className="jobs-page__evidence-note">技能权重与置信度均由服务端返回；来源核验请进入 JD 评分。</small>
                  {!canEdit && <p className="jobs-page__contract-note">当前角色为只读，仅数据管理员及以上可以编辑岗位信息或归档岗位。</p>}
                </>
              )}
            </div>
          )}
        </ResourceDrawer>
      )}

      {archiveTarget && (
        <JobDialog
          className="jobs-page__archive-dialog"
          labelledBy="job-archive-heading"
          onClose={() => { if (!isArchiving) setArchiveTarget(null) }}
        >
          <header>
            <div>
              <small>确认岗位操作</small>
              <h3 id="job-archive-heading">{archiveTarget.action === 'archive' ? '归档岗位' : '取消归档岗位'}</h3>
            </div>
            <button type="button" aria-label="关闭" disabled={isArchiving} onClick={() => { if (!isArchiving) setArchiveTarget(null) }}>×</button>
          </header>
          <div className="jobs-page__archive-confirm">
            <p><strong>{archiveTarget.jobName}</strong>（<code>{archiveTarget.jobNumber}</code>）</p>
            <p>{archiveTarget.action === 'archive' ? '归档后岗位不再作为当前可用资源，但历史引用会保留。' : '取消归档会将岗位恢复为已发布状态。'}</p>
            {archiveError && <ResourceFeedback tone="error" title="操作失败">{archiveError}</ResourceFeedback>}
            <footer><button className="rw-button" type="button" disabled={isArchiving} onClick={() => setArchiveTarget(null)}>取消</button><button className="rw-button rw-button--primary" type="button" disabled={isArchiving} onClick={() => { void confirmArchive() }}>{isArchiving ? '处理中……' : archiveTarget.action === 'archive' ? '确认归档' : '确认取消归档'}</button></footer>
          </div>
        </JobDialog>
      )}
    </section>
  )
}
