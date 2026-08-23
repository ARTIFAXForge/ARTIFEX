import {
  useEffect,
  useRef,
  useState,
  type FormEvent,
  type ReactNode,
} from 'react'
import {
  BriefcaseBusiness,
  History,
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
import { getOccupationFields, type OccupationField } from '../fields/api'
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
import { parseJobSkillInputs } from './jobForm'
import { ExtractionRevisionPanel } from './ExtractionRevisionPanel'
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
              <p className="jobs-page__skill-evidence">
                {skill.evidence_ids.length
                  ? `证据 ID：${skill.evidence_ids.join('、')}`
                  : '暂无证据引用'}
              </p>
            </li>
          ))}
        </ul>
      ) : (
        <p>暂无{title}。</p>
      )}
    </section>
  )
}
const statuses = Object.keys(statusLabels) as ReviewStatus[]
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

function splitLines(value: string): string[] {
  return [
    ...new Set(
      value
        .split(/\r?\n/)
        .map((item) => item.trim())
        .filter(Boolean),
    ),
  ]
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
  const [isEditingNote, setIsEditingNote] = useState(false)
  const [isExtractionOpen, setIsExtractionOpen] = useState(false)
  const [feedback, setFeedback] = useState<string | null>(null)
  const [mutationError, setMutationError] = useState<string | null>(null)
  const [mutationConflict, setMutationConflict] = useState(false)
  const [archiveTarget, setArchiveTarget] = useState<ArchiveTarget | null>(null)
  const [archiveError, setArchiveError] = useState<string | null>(null)
  const [isArchiving, setIsArchiving] = useState(false)
  const archiveControllerRef = useRef<AbortController | null>(null)
  const mutationControllerRef = useRef<AbortController | null>(null)

  const displayedDetailState: DetailState | null = selectedJobId
    ? detailState?.jobId === selectedJobId
      ? detailState
      : { status: 'loading', jobId: selectedJobId }
    : null
  const publishedFields = fields.filter((field) => field.status === 'published')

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

  function reload() {
    setListState({ status: 'loading' })
    setRequestVersion((version) => version + 1)
  }

  function refreshAfterJobConflict() {
    setIsEditingNote(false)
    setMutationError(null)
    setMutationConflict(false)
    if (selectedJobId) {
      setDetailState({ status: 'loading', jobId: selectedJobId })
    }
    reload()
  }

  function selectJob(jobId: string) {
    mutationControllerRef.current?.abort()
    setMutationError(null)
    setMutationConflict(false)
    setIsEditingNote(false)
    setIsExtractionOpen(false)
    setDetailState({ status: 'loading', jobId })
    if (isJobSelectionControlled) onJobSelected?.(jobId)
    else setLocalSelectedJobId(jobId)
  }

  function closeDetail() {
    mutationControllerRef.current?.abort()
    setIsEditingNote(false)
    setIsExtractionOpen(false)
    setMutationError(null)
    setMutationConflict(false)
    if (isJobSelectionControlled) onJobClosed?.()
    else setLocalSelectedJobId(null)
  }

  function openEvidenceQuality() {
    if (!selectedJobId || !onOpenEvidenceQuality) return
    mutationControllerRef.current?.abort()
    setIsEditingNote(false)
    setIsExtractionOpen(false)
    setMutationError(null)
    setMutationConflict(false)
    if (!isJobSelectionControlled) setLocalSelectedJobId(null)
    onOpenEvidenceQuality(selectedJobId)
  }

  async function handleCreate(event: FormEvent<HTMLFormElement>) {
    event.preventDefault()
    const form = new FormData(event.currentTarget)
    mutationControllerRef.current?.abort()
    const controller = new AbortController()
    mutationControllerRef.current = controller
    setMutationConflict(false)
    try {
      const result = await createJob({
        job_name: String(form.get('job_name') ?? '').trim(),
        field: String(form.get('field') ?? '').trim(),
        level: (String(form.get('level') ?? '') || undefined) as
          | JobLevel
          | undefined,
        definition: String(form.get('definition') ?? '').trim(),
        note: String(form.get('note') ?? '').trim() || undefined,
        core_responsibilities: splitLines(
          String(form.get('responsibilities') ?? ''),
        ),
        application_scenarios: splitLines(String(form.get('scenarios') ?? '')),
        required_skills: parseJobSkillInputs(
          String(form.get('required_skills') ?? ''),
          '必需技能关系',
        ) ?? [],
        preferred_skills: parseJobSkillInputs(
          String(form.get('preferred_skills') ?? ''),
          '优选技能关系',
        ) ?? [],
      }, controller.signal)
      if (controller.signal.aborted) return
      setIsCreating(false)
      setMutationError(null)
      setMutationConflict(false)
      setFeedback(`岗位已创建，业务编号 ${result.job_number}`)
      reload()
      selectJob(result.job_id)
    } catch (error) {
      if (!controller.signal.aborted) setMutationError(`创建失败：${getJobErrorMessage(error)}`)
    } finally {
      if (mutationControllerRef.current === controller) mutationControllerRef.current = null
    }
  }

  async function handleUpdate(event: FormEvent<HTMLFormElement>) {
    event.preventDefault()
    if (!selectedJobId || displayedDetailState?.status !== 'success') return
    const form = new FormData(event.currentTarget)
    mutationControllerRef.current?.abort()
    const controller = new AbortController()
    mutationControllerRef.current = controller
    setMutationConflict(false)
    try {
      const result = await updateJob(selectedJobId, {
        note: String(form.get('note') ?? '').trim() || null,
      }, controller.signal)
      if (controller.signal.aborted) return
      setIsEditingNote(false)
      setMutationError(null)
      setMutationConflict(false)
      setFeedback(`岗位备注已更新（${result.job_number}）`)
      reload()
    } catch (error) {
      if (!controller.signal.aborted) {
        setMutationConflict(isJobConflict(error))
        setMutationError(`更新失败：${getJobErrorMessage(error)}`)
      }
    } finally {
      if (mutationControllerRef.current === controller) mutationControllerRef.current = null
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
      setFeedback(
        archiveTarget.action === 'archive'
          ? `岗位 ${archiveTarget.jobNumber} 已归档`
          : `岗位 ${archiveTarget.jobNumber} 已恢复发布`,
      )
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
              <Plus size={16} aria-hidden="true" />新建岗位草稿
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
            <option value="">全部状态</option>
            {statuses.map((status) => (
              <option key={status} value={status}>
                {statusLabels[status]}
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
            description={canEdit ? '调整筛选条件，或创建首个岗位草稿。' : '调整筛选条件后重试。'}
            action={canEdit ? <button className="rw-button rw-button--primary" type="button" onClick={() => setIsCreating(true)}><Plus size={16} aria-hidden="true" />新建岗位</button> : undefined}
          />
        ) : (
          <div className="rw-card-grid rw-job-grid">
            {listState.data.items.map((job) => {
              const confidencePercent = Math.round(job.confidence * 100)
              return (
                <article className="rw-job-card" key={job.job_id}>
                  <div className="rw-job-card__top">
                    <div className="rw-job-card__identity">
                      <strong>{job.job_name}</strong>
                      <code>{job.job_number}</code>
                      <code>{job.job_id}</code>
                    </div>
                    <span className={`rw-pill rw-pill--${job.status}`}>{statusLabels[job.status]}</span>
                  </div>
                  <div className="rw-job-card__meta">
                    <span><code>{job.field}</code></span>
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
                    <time dateTime={job.updated_at ?? undefined}>{formatDateTime(job.updated_at)}</time>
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
        <JobDialog labelledBy="create-job-heading" onClose={() => setIsCreating(false)}>
          <header><div><small>岗位草稿</small><h3 id="create-job-heading">新建岗位</h3></div><button type="button" onClick={() => setIsCreating(false)} aria-label="关闭">×</button></header>
          <form onSubmit={handleCreate}>
            {mutationError && <p className="jobs-page__error" role="alert">{mutationError}</p>}
            <label>岗位名称<input name="job_name" autoFocus required /></label>
            <label>已发布领域<select name="field" defaultValue="" required><option value="" disabled>选择领域</option>{publishedFields.map((field) => <option key={field.code} value={field.code}>{field.display_name} · {field.code}</option>)}</select><small>{publishedFields.length ? '候选值来自领域字典中的已发布代码。' : '当前没有可用的已发布领域，请先在领域字典完成治理。'}</small></label>
            <label>岗位层级<select name="level" defaultValue=""><option value="">未指定（后端默认中级）</option>{levels.map((level) => <option key={level} value={level}>{levelLabels[level]}</option>)}</select></label>
            <label>岗位定义<textarea name="definition" rows={4} required /></label>
            <label>岗位备注 <small>选填，最多 2000 个字符</small><textarea name="note" rows={3} maxLength={2000} /></label>
            <label>核心职责（每行一项）<textarea name="responsibilities" rows={4} /></label>
            <label>应用场景（每行一项）<textarea name="scenarios" rows={3} /></label>
            <label>必需技能关系（JSON，可选）<textarea name="required_skills" rows={6} placeholder={'[{"skill_id":"skill_python","weight":0.8,"confidence":0.9,"evidence_ids":["ev_1"]}]'} /></label>
            <label>优选技能关系（JSON，可选）<textarea name="preferred_skills" rows={6} placeholder="每项同样必须携带真实 evidence_ids" /></label>
            <p className="jobs-page__contract-note">技能关系会按运行时契约校验；不填写时不会生成任何伪技能或证据。</p>
            <footer><button type="button" onClick={() => setIsCreating(false)}>取消</button><button type="submit" className="jobs-page__primary" disabled={publishedFields.length === 0}>创建草稿</button></footer>
          </form>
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
              <div className="jobs-page__drawer-actions">
                {onOpenEvidenceQuality && (
                  <button type="button" className="rw-button" onClick={openEvidenceQuality}>
                    <ShieldCheck size={16} aria-hidden="true" />查看 JD 评分
                  </button>
                )}
                <button type="button" className="rw-button" onClick={() => setIsExtractionOpen((value) => !value)}>
                  <History size={16} aria-hidden="true" />{isExtractionOpen ? '收起抽取版本' : '查看抽取版本'}
                </button>
                {canEdit && (
                  <button type="button" className="rw-button" onClick={() => { setMutationError(null); setMutationConflict(false); setIsEditingNote(true) }}>
                    编辑备注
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
                <div><dt>领域</dt><dd>{displayedDetailState.data.field_name} <code>{displayedDetailState.data.field}</code></dd></div>
                <div><dt>层级</dt><dd>{levelLabels[displayedDetailState.data.level]}</dd></div>
                <div><dt>状态</dt><dd>{statusLabels[displayedDetailState.data.status]}</dd></div>
                <div><dt>更新时间</dt><dd>{formatDateTime(displayedDetailState.data.updated_at)}</dd></div>
                <div><dt>备注</dt><dd>{displayedDetailState.data.note ?? '—'}</dd></div>
              </dl>
              {mutationError && !isEditingNote && (
                <ResourceFeedback
                  tone="error"
                  title="岗位备注未保存"
                  action={mutationConflict ? <button className="rw-button" type="button" onClick={refreshAfterJobConflict}>刷新岗位</button> : undefined}
                >
                  {mutationError}
                </ResourceFeedback>
              )}
              {isEditingNote && (
                <form className="jobs-page__note-form" onSubmit={handleUpdate}>
                  {mutationError && (
                    <ResourceFeedback
                      tone="error"
                      title="岗位备注未保存"
                      action={mutationConflict ? <button className="rw-button" type="button" onClick={refreshAfterJobConflict}>刷新岗位</button> : undefined}
                    >
                      {mutationError}
                    </ResourceFeedback>
                  )}
                  <label>岗位备注<textarea name="note" rows={5} maxLength={2000} defaultValue={displayedDetailState.data.note ?? ''} autoFocus /></label>
                  <p className="jobs-page__contract-note">这里只更新人工备注；岗位名称、领域、层级、职责与技能由抽取版本接口管理。</p>
                  <footer><button type="button" onClick={() => { setMutationError(null); setIsEditingNote(false) }}>取消</button><button type="submit" className="jobs-page__primary">保存备注</button></footer>
                </form>
              )}
              <section><h4>岗位定义</h4><p>{displayedDetailState.data.definition}</p></section>
              <section><h4>核心职责</h4>{displayedDetailState.data.core_responsibilities.length ? <ul>{displayedDetailState.data.core_responsibilities.map((item) => <li key={item}>{item}</li>)}</ul> : <p>暂无</p>}</section>
              <section><h4>应用场景</h4>{displayedDetailState.data.application_scenarios.length ? <ul>{displayedDetailState.data.application_scenarios.map((item) => <li key={item}>{item}</li>)}</ul> : <p>暂无</p>}</section>
              <JobSkillGroup title="必备技能" hint="岗位要求必须具备的能力项，对应图谱中的 REQUIRES 关系。" skills={displayedDetailState.data.required_skills} />
              <JobSkillGroup title="加分技能" hint="具备后更有竞争力但非硬性要求，对应图谱中的 PREFERS 关系。" skills={displayedDetailState.data.preferred_skills} />
              <small className="jobs-page__evidence-note">证据 ID 可在证据质量成果中核对来源与引用完整性；引用完整不代表事实正确。权重与置信度均由服务端返回，界面不再自行推算。</small>
              {!canEdit && <p className="jobs-page__contract-note">当前角色为只读，仅数据管理员及以上可以编辑备注、抽取版本或归档岗位。</p>}
              {isExtractionOpen && <ExtractionRevisionPanel key={displayedDetailState.data.job_id} jobId={displayedDetailState.data.job_id} canEdit={canEdit} onChanged={() => reload()} />}
            </div>
          )}
        </ResourceDrawer>
      )}

      {archiveTarget && (
        <ResourceDrawer
          className="jobs-page__archive-drawer"
          eyebrow="确认岗位操作"
          title={archiveTarget.action === 'archive' ? '归档岗位' : '取消归档岗位'}
          labelledBy="job-archive-heading"
          description={archiveTarget.action === 'archive' ? '归档后岗位不再作为当前可用资源，但历史引用会保留。' : '取消归档会将岗位恢复为已发布状态。'}
          onClose={() => { if (!isArchiving) setArchiveTarget(null) }}
        >
          <div className="jobs-page__archive-confirm">
            <p><strong>{archiveTarget.jobName}</strong>（<code>{archiveTarget.jobNumber}</code>）</p>
            {archiveError && <ResourceFeedback tone="error" title="操作失败">{archiveError}</ResourceFeedback>}
            <footer><button className="rw-button" type="button" disabled={isArchiving} onClick={() => setArchiveTarget(null)}>取消</button><button className="rw-button rw-button--primary" type="button" disabled={isArchiving} onClick={() => { void confirmArchive() }}>{isArchiving ? '处理中……' : archiveTarget.action === 'archive' ? '确认归档' : '确认取消归档'}</button></footer>
          </div>
        </ResourceDrawer>
      )}
    </section>
  )
}
