import {
  useEffect,
  useRef,
  useState,
  type ReactNode,
} from 'react'
import {
  BriefcaseBusiness,
  ChevronDown,
  ChevronUp,
  History,
  Plus,
  RefreshCw,
  RotateCcw,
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
  getExtractionRevision,
  getExtractionRevisions,
  restoreExtractionRevision,
  updateCurrentExtraction,
} from './extractionApi'
import type {
  ExtractionRevisionData,
  ExtractionRevisionMetadata,
  ExtractionRevisionPage,
  ExtractionPayload,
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

type VersionHistoryState =
  | { status: 'loading'; jobId: string }
  | { status: 'success'; jobId: string; data: ExtractionRevisionPage }
  | { status: 'error'; jobId: string; message: string }

type RevisionPreviewState =
  | { status: 'loading'; jobId: string; revisionNo: number }
  | { status: 'success'; jobId: string; data: ExtractionRevisionData }
  | { status: 'error'; jobId: string; revisionNo: number; message: string }

type RestoreTarget = {
  revisionNo: number
  summary: string
}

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

const revisionSourceLabels: Record<ExtractionRevisionMetadata['source'], string> = {
  ai: 'AI 抽取',
  human: '人工修订',
  import: '导入基线',
  restore: '版本恢复',
}

const qualityStatusLabels: Record<NonNullable<JobDetail['quality_scores']>['score_status'], string> = {
  scored: '已完成',
  partial: '部分完成',
  not_assessed: '未评估',
  expired: '已过期',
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

function revisionEvidenceCount(payload: ExtractionPayload): number {
  return new Set([
    ...payload.definition.evidence_ids,
    ...payload.responsibilities.flatMap((item) => item.evidence_ids),
    ...payload.application_scenarios.flatMap((item) => item.evidence_ids),
    ...payload.skills.flatMap((item) => item.evidence_ids),
  ]).size
}

function RevisionContent({
  revision,
  fieldName,
  panelId,
}: {
  revision: ExtractionRevisionData
  fieldName: string
  panelId: string
}) {
  const requiredSkills = revision.payload.skills.filter((skill) => skill.required)
  const preferredSkills = revision.payload.skills.filter((skill) => !skill.required)
  const evidenceCount = revisionEvidenceCount(revision.payload)

  return (
    <div
      id={panelId}
      className="jobs-page__version-preview"
      role="region"
      aria-label={`抽取修订 r${revision.revision_no} 内容`}
    >
      <div className="jobs-page__version-preview-heading">
        <div>
          <strong>修订内容 r{revision.revision_no}</strong>
          <span>{revisionSourceLabels[revision.source]}</span>
        </div>
        <time dateTime={revision.created_at}>{formatDateTime(revision.created_at)}</time>
      </div>
      <dl className="jobs-page__version-preview-facts">
        <div><dt>岗位名称</dt><dd>{revision.payload.title}</dd></div>
        <div><dt>领域 / 层级</dt><dd>{fieldName} / {levelLabels[revision.payload.level]}</dd></div>
        <div><dt>整体置信度</dt><dd>{percent(revision.payload.overall_confidence)}</dd></div>
        <div><dt>技能</dt><dd>必备 {requiredSkills.length} · 加分 {preferredSkills.length}</dd></div>
        <div><dt>证据引用</dt><dd>{evidenceCount} 条</dd></div>
      </dl>
      <div className="jobs-page__version-preview-block">
        <strong>岗位定义</strong>
        <p>{revision.payload.definition.text}</p>
      </div>
      {revision.payload.responsibilities.length > 0 && (
        <div className="jobs-page__version-preview-block">
          <strong>核心职责</strong>
          <ul>
            {revision.payload.responsibilities.map((item, index) => (
              <li key={`${item.text}-${index}`}>{item.text}</li>
            ))}
          </ul>
        </div>
      )}
      {revision.payload.skills.length > 0 && (
        <div className="jobs-page__version-preview-block">
          <strong>技能构成</strong>
          <ul className="jobs-page__version-preview-skills">
            {revision.payload.skills.map((skill) => (
              <li key={skill.skill_id}>
                <span>{skill.required ? '必备' : '加分'}</span>{skill.name}
              </li>
            ))}
          </ul>
        </div>
      )}
      <p className="jobs-page__version-preview-reason">
        <strong>变更原因</strong>{revision.change_reason ?? '未填写'}
      </p>
    </div>
  )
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
  const [versionHistoryState, setVersionHistoryState] = useState<VersionHistoryState | null>(null)
  const [revisionPreviewState, setRevisionPreviewState] = useState<RevisionPreviewState | null>(null)
  const [restoreTarget, setRestoreTarget] = useState<RestoreTarget | null>(null)
  const [restoreReason, setRestoreReason] = useState('')
  const [restoreError, setRestoreError] = useState<string | null>(null)
  const [isRestoring, setIsRestoring] = useState(false)
  const [feedback, setFeedback] = useState<string | null>(null)
  const [mutationError, setMutationError] = useState<string | null>(null)
  const [archiveTarget, setArchiveTarget] = useState<ArchiveTarget | null>(null)
  const [archiveError, setArchiveError] = useState<string | null>(null)
  const [isArchiving, setIsArchiving] = useState(false)
  const [skillOptions, setSkillOptions] = useState<SkillItem[]>([])
  const archiveControllerRef = useRef<AbortController | null>(null)
  const mutationControllerRef = useRef<AbortController | null>(null)
  const editorControllerRef = useRef<AbortController | null>(null)
  const revisionControllerRef = useRef<AbortController | null>(null)

  const displayedDetailState: DetailState | null = selectedJobId
    ? detailState?.jobId === selectedJobId
      ? detailState
      : { status: 'loading', jobId: selectedJobId }
    : null
  const activeVersionHistoryState = versionHistoryState?.jobId === selectedJobId
    ? versionHistoryState
    : null
  const activeRevisionPreviewState = revisionPreviewState?.jobId === selectedJobId
    ? revisionPreviewState
    : null
  const activeRevisionPreviewNo = activeRevisionPreviewState?.status === 'success'
    ? activeRevisionPreviewState.data.revision_no
    : activeRevisionPreviewState?.revisionNo ?? null
  const publishedFields = fields.filter((field) => field.status === 'published')
  const fieldNamesByCode = new Map(fields.map((field) => [field.code, field.display_name]))

  function resolveFieldName(fieldCode: string, detailName?: string): string {
    const displayName = fieldNamesByCode.get(fieldCode) ?? detailName
    return displayName && displayName !== fieldCode ? displayName : '—'
  }

  const currentRevisionNo = activeVersionHistoryState?.status === 'success'
    ? activeVersionHistoryState.data.items.reduce(
        (max, revision) => Math.max(max, revision.revision_no),
        0,
      )
    : null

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
    if (!selectedJobId) return
    const controller = new AbortController()
    const requestedJobId = selectedJobId
    void getExtractionRevisions(requestedJobId, {
      page: 1,
      pageSize: 50,
      signal: controller.signal,
    })
      .then((data) => {
        if (!controller.signal.aborted) {
          setVersionHistoryState({ status: 'success', jobId: requestedJobId, data })
        }
      })
      .catch((error: unknown) => {
        if (!controller.signal.aborted) {
          if (error instanceof ApiRequestError && error.status === 404) {
            setVersionHistoryState({
              status: 'success',
              jobId: requestedJobId,
              data: { items: [], page: 1, page_size: 50, total: 0, has_next: false },
            })
          } else {
            setVersionHistoryState({
              status: 'error',
              jobId: requestedJobId,
              message: getJobErrorMessage(error),
            })
          }
        }
      })
    return () => controller.abort()
  }, [requestVersion, selectedJobId])

  useEffect(() => {
    return () => archiveControllerRef.current?.abort()
  }, [])

  useEffect(() => {
    return () => mutationControllerRef.current?.abort()
  }, [])

  useEffect(() => {
    return () => editorControllerRef.current?.abort()
  }, [])

  useEffect(() => {
    return () => revisionControllerRef.current?.abort()
  }, [])

  function reload() {
    setListState({ status: 'loading' })
    setRequestVersion((version) => version + 1)
  }

  function refreshAfterJobConflict() {
    mutationControllerRef.current?.abort()
    editorControllerRef.current?.abort()
    revisionControllerRef.current?.abort()
    setIsEditingJob(false)
    setJobEditorState(null)
    setJobEditorError(null)
    setJobEditorConflict(false)
    setVersionHistoryState(null)
    setRevisionPreviewState(null)
    setRestoreTarget(null)
    if (selectedJobId) {
      setDetailState({ status: 'loading', jobId: selectedJobId })
    }
    reload()
  }

  function selectJob(jobId: string) {
    mutationControllerRef.current?.abort()
    editorControllerRef.current?.abort()
    revisionControllerRef.current?.abort()
    setMutationError(null)
    setIsEditingJob(false)
    setJobEditorState(null)
    setJobEditorError(null)
    setJobEditorConflict(false)
    setVersionHistoryState(null)
    setRevisionPreviewState(null)
    setRestoreTarget(null)
    setDetailState({ status: 'loading', jobId })
    if (isJobSelectionControlled) onJobSelected?.(jobId)
    else setLocalSelectedJobId(jobId)
  }

  function closeDetail() {
    mutationControllerRef.current?.abort()
    editorControllerRef.current?.abort()
    revisionControllerRef.current?.abort()
    setIsEditingJob(false)
    setJobEditorState(null)
    setJobEditorError(null)
    setJobEditorConflict(false)
    setVersionHistoryState(null)
    setRevisionPreviewState(null)
    setRestoreTarget(null)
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

  function openRevisionPreview(revisionNo: number) {
    if (!selectedJobId) return
    if (activeRevisionPreviewNo === revisionNo) {
      revisionControllerRef.current?.abort()
      revisionControllerRef.current = null
      setRevisionPreviewState(null)
      return
    }
    revisionControllerRef.current?.abort()
    const controller = new AbortController()
    const requestedJobId = selectedJobId
    revisionControllerRef.current = controller
    setRevisionPreviewState({ status: 'loading', jobId: requestedJobId, revisionNo })
    void getExtractionRevision(requestedJobId, revisionNo, controller.signal)
      .then((data) => {
        if (!controller.signal.aborted) {
          setRevisionPreviewState({ status: 'success', jobId: requestedJobId, data })
        }
      })
      .catch((error: unknown) => {
        if (!controller.signal.aborted) {
          setRevisionPreviewState({
            status: 'error',
            jobId: requestedJobId,
            revisionNo,
            message: getJobErrorMessage(error),
          })
        }
      })
      .finally(() => {
        if (revisionControllerRef.current === controller) revisionControllerRef.current = null
      })
  }

  function requestRestore(revision: ExtractionRevisionMetadata) {
    if (!canEdit) return
    setRestoreError(null)
    setRestoreTarget({
      revisionNo: revision.revision_no,
      summary: revision.diff_summary || '恢复该抽取修订',
    })
    setRestoreReason(`恢复抽取修订 r${revision.revision_no}`)
  }

  async function confirmRestore() {
    if (!selectedJobId || !restoreTarget) return
    mutationControllerRef.current?.abort()
    const controller = new AbortController()
    mutationControllerRef.current = controller
    setIsRestoring(true)
    setRestoreError(null)
    try {
      const current = await getCurrentExtraction(selectedJobId, controller.signal)
      await restoreExtractionRevision(
        selectedJobId,
        restoreTarget.revisionNo,
        { reason: restoreReason.trim() || `恢复抽取修订 r${restoreTarget.revisionNo}` },
        {
          revisionNo: current.revision_no,
          idempotencyKey: createIdempotencyKey(),
          signal: controller.signal,
        },
      )
      if (controller.signal.aborted) return
      setRestoreTarget(null)
      setRestoreReason('')
      setRevisionPreviewState(null)
      setFeedback(
        `已恢复抽取修订 r${restoreTarget.revisionNo}，已发布新的岗位版本；评分已加入后台队列`,
      )
      if (selectedJobId) setDetailState({ status: 'loading', jobId: selectedJobId })
      reload()
    } catch (error: unknown) {
      if (!controller.signal.aborted) {
        setRestoreError(getJobEditorErrorMessage(error))
      }
    } finally {
      if (mutationControllerRef.current === controller) mutationControllerRef.current = null
      setIsRestoring(false)
    }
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
          ? `岗位信息已保存，已发布新的岗位版本（抽取修订 r${result.current.revision_no}）；评分已加入后台队列`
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
                  <section className="jobs-page__version-section" aria-labelledby="job-version-management-heading">
                    <div className="jobs-page__version-heading">
                      <div className="jobs-page__version-title">
                        <span aria-hidden="true"><History size={18} /></span>
                        <div>
                          <h4 id="job-version-management-heading">版本管理</h4>
                          <p>岗位版本是已发布快照；抽取修订记录每次内容变化，可展开核对或恢复发布。</p>
                        </div>
                      </div>
                      <dl className="jobs-page__version-summary">
                        <div><dt>岗位版本</dt><dd>v{displayedDetailState.data.version}</dd></div>
                        <div><dt>当前修订</dt><dd>{currentRevisionNo ? `r${currentRevisionNo}` : '—'}</dd></div>
                        <div>
                          <dt>评分</dt>
                          <dd>
                            {displayedDetailState.data.quality_scores
                              ? qualityStatusLabels[displayedDetailState.data.quality_scores.score_status]
                              : '等待后台任务'}
                          </dd>
                        </div>
                      </dl>
                    </div>
                    {(!activeVersionHistoryState || activeVersionHistoryState.status === 'loading') && (
                      <p className="jobs-page__version-muted" role="status">正在读取抽取修订历史……</p>
                    )}
                    {activeVersionHistoryState?.status === 'error' && (
                      <ResourceFeedback tone="error" title="版本历史不可用">
                        {activeVersionHistoryState.message}
                      </ResourceFeedback>
                    )}
                    {activeVersionHistoryState?.status === 'success' && activeVersionHistoryState.data.items.length === 0 && (
                      <p className="jobs-page__version-muted">当前岗位暂无可审计的抽取修订。</p>
                    )}
                    {activeVersionHistoryState?.status === 'success' && activeVersionHistoryState.data.items.length > 0 && (
                      <ol className="jobs-page__version-list">
                        {activeVersionHistoryState.data.items.map((revision) => {
                          const isCurrent = revision.revision_no === currentRevisionNo
                          const isExpanded = activeRevisionPreviewNo === revision.revision_no
                          const previewState = isExpanded ? activeRevisionPreviewState : null
                          const panelId = `job-revision-${revision.revision_no}-content`
                          return (
                            <li
                              key={revision.revision_id}
                              className={[
                                isCurrent ? 'is-current' : '',
                                isExpanded ? 'is-expanded' : '',
                              ].filter(Boolean).join(' ') || undefined}
                            >
                              <div className="jobs-page__version-item-head">
                                <div>
                                  <strong>抽取修订 r{revision.revision_no}</strong>
                                  {isCurrent && <span className="rw-pill rw-pill--published">当前</span>}
                                  <span>{revisionSourceLabels[revision.source]}</span>
                                </div>
                                <time dateTime={revision.created_at}>{formatDateTime(revision.created_at)}</time>
                              </div>
                              <p className="jobs-page__version-change">
                                {revision.diff_summary || '没有记录字段差异摘要。'}
                              </p>
                              <div className="jobs-page__version-item-actions">
                                <button
                                  className="rw-button rw-button--quiet"
                                  type="button"
                                  aria-expanded={isExpanded}
                                  aria-controls={panelId}
                                  onClick={() => openRevisionPreview(revision.revision_no)}
                                >
                                  {previewState?.status === 'loading'
                                    ? '正在读取'
                                    : isExpanded
                                      ? '收起内容'
                                      : '查看内容'}
                                  {isExpanded
                                    ? <ChevronUp size={15} aria-hidden="true" />
                                    : <ChevronDown size={15} aria-hidden="true" />}
                                </button>
                                {canEdit && !isCurrent && (
                                  <button className="rw-button rw-button--quiet" type="button" onClick={() => requestRestore(revision)}>
                                    <RotateCcw size={15} aria-hidden="true" />恢复并发布
                                  </button>
                                )}
                              </div>
                              {previewState?.status === 'loading' && (
                                <div id={panelId} className="jobs-page__version-preview-state" role="status">
                                  正在读取抽取修订 r{revision.revision_no}……
                                </div>
                              )}
                              {previewState?.status === 'error' && (
                                <div id={panelId} className="jobs-page__version-preview-state">
                                  <ResourceFeedback tone="error" title={`抽取修订 r${previewState.revisionNo} 不可用`}>
                                    {previewState.message}
                                  </ResourceFeedback>
                                </div>
                              )}
                              {previewState?.status === 'success' && (
                                <RevisionContent
                                  revision={previewState.data}
                                  fieldName={resolveFieldName(previewState.data.payload.field)}
                                  panelId={panelId}
                                />
                              )}
                            </li>
                          )
                        })}
                      </ol>
                    )}
                  </section>
                  <dl>
                    <div><dt>业务岗位编号</dt><dd><code>{displayedDetailState.data.job_number}</code></dd></div>
                    <div><dt>岗位 ID</dt><dd><code>{displayedDetailState.data.job_id}</code></dd></div>
                    <div><dt>岗位版本</dt><dd>v{displayedDetailState.data.version}</dd></div>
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

      {restoreTarget && (
        <JobDialog
          className="jobs-page__restore-dialog"
          labelledBy="job-restore-heading"
          onClose={() => {
            if (!isRestoring) {
              setRestoreTarget(null)
              setRestoreError(null)
            }
          }}
        >
          <header>
            <div>
              <small>确认版本操作</small>
              <h3 id="job-restore-heading">恢复并发布抽取修订 r{restoreTarget.revisionNo}</h3>
            </div>
            <button
              type="button"
              aria-label="关闭"
              disabled={isRestoring}
              onClick={() => {
                if (!isRestoring) {
                  setRestoreTarget(null)
                  setRestoreError(null)
                }
              }}
            >×</button>
          </header>
          <div className="jobs-page__restore-confirm">
            <p>{restoreTarget.summary}</p>
            <p>恢复不会覆盖历史记录，而是创建新的抽取修订并发布新的岗位版本；有原始 JD 来源的版本会自动进入后台评分。</p>
            <label>
              <span>变更原因</span>
              <textarea
                value={restoreReason}
                onChange={(event) => setRestoreReason(event.target.value)}
                disabled={isRestoring}
                rows={3}
              />
            </label>
            {restoreError && <ResourceFeedback tone="error" title="恢复失败">{restoreError}</ResourceFeedback>}
            <footer>
              <button className="rw-button" type="button" disabled={isRestoring} onClick={() => setRestoreTarget(null)}>取消</button>
              <button className="rw-button rw-button--primary" type="button" disabled={isRestoring} onClick={() => { void confirmRestore() }}>
                {isRestoring ? '处理中……' : '确认恢复并发布'}
              </button>
            </footer>
          </div>
        </JobDialog>
      )}
    </section>
  )
}
