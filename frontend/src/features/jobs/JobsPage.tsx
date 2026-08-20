import {
  useEffect,
  useRef,
  useState,
  type FormEvent,
  type ReactNode,
} from 'react'
import {
  BriefcaseBusiness,
  Plus,
  RefreshCw,
  Search,
  ShieldCheck,
} from 'lucide-react'
import { ApiRequestError } from '../../api/client'
import {
  ResourceEmpty,
  ResourceFeedback,
  ResourcePageHeader,
  ResourcePagination,
} from '../../components/workspace/ResourceWorkspace'
import { getOccupationFields, type OccupationField } from '../fields/api'
import {
  createJob,
  getJob,
  getJobs,
  updateJob,
  type JobDetail,
  type JobLevel,
  type JobPage,
  type ReviewStatus,
} from './api'
import { parseJobSkillInputs, serializeJobSkillInputs } from './jobForm'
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
const editableStatuses = new Set<ReviewStatus>([
  'draft',
  'rejected',
  'published',
])

function getErrorMessage(error: unknown): string {
  if (error instanceof ApiRequestError) {
    return `${error.message}（${error.code}）`
  }
  if (error instanceof TypeError) return '无法连接岗位服务，请确认后端服务已启动'
  if (error instanceof Error) return error.message
  return '岗位服务发生未知错误'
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
  const [isEditing, setIsEditing] = useState(false)
  const [feedback, setFeedback] = useState<string | null>(null)
  const [mutationError, setMutationError] = useState<string | null>(null)

  const displayedDetailState: DetailState | null = selectedJobId
    ? detailState?.jobId === selectedJobId
      ? detailState
      : { status: 'loading', jobId: selectedJobId }
    : null
  const publishedFields = fields.filter((field) => field.status === 'published')

  useEffect(() => {
    const controller = new AbortController()
    void getOccupationFields({ pageSize: 100, signal: controller.signal })
      .then((data) => setFields(data.items))
      .catch(() => setFields([]))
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
          setListState({ status: 'error', message: getErrorMessage(error) })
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
            message: getErrorMessage(error),
          })
        }
      })
    return () => controller.abort()
  }, [selectedJobId, requestVersion])

  function reload() {
    setListState({ status: 'loading' })
    setRequestVersion((version) => version + 1)
  }

  function selectJob(jobId: string) {
    setMutationError(null)
    setDetailState({ status: 'loading', jobId })
    if (isJobSelectionControlled) onJobSelected?.(jobId)
    else setLocalSelectedJobId(jobId)
  }

  function closeDetail() {
    setIsEditing(false)
    setMutationError(null)
    if (isJobSelectionControlled) onJobClosed?.()
    else setLocalSelectedJobId(null)
  }

  function openEvidenceQuality() {
    if (!selectedJobId || !onOpenEvidenceQuality) return
    setIsEditing(false)
    setMutationError(null)
    if (!isJobSelectionControlled) setLocalSelectedJobId(null)
    onOpenEvidenceQuality(selectedJobId)
  }

  async function handleCreate(event: FormEvent<HTMLFormElement>) {
    event.preventDefault()
    const form = new FormData(event.currentTarget)
    try {
      const result = await createJob({
        job_name: String(form.get('job_name') ?? '').trim(),
        field: String(form.get('field') ?? '').trim(),
        level: (String(form.get('level') ?? '') || undefined) as
          | JobLevel
          | undefined,
        definition: String(form.get('definition') ?? '').trim(),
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
      })
      setIsCreating(false)
      setMutationError(null)
      setFeedback(`岗位草稿已创建，版本 ${result.version}`)
      reload()
      selectJob(result.job_id)
    } catch (error) {
      setMutationError(`创建失败：${getErrorMessage(error)}`)
    }
  }

  async function handleUpdate(event: FormEvent<HTMLFormElement>) {
    event.preventDefault()
    if (!selectedJobId || displayedDetailState?.status !== 'success') return
    const form = new FormData(event.currentTarget)
    try {
      const result = await updateJob(selectedJobId, {
        change_reason: String(form.get('change_reason') ?? '').trim(),
        definition: String(form.get('definition') ?? '').trim(),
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
      })
      setIsEditing(false)
      setMutationError(null)
      setFeedback(`岗位已更新为版本 ${result.version}`)
      reload()
    } catch (error) {
      setMutationError(`更新失败：${getErrorMessage(error)}`)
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
            description={canEdit ? '调整筛选条件，或创建首个岗位。' : '调整筛选条件后重试。'}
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
                      <code>{job.job_id}</code>
                    </div>
                    <span className={`rw-pill rw-pill--${job.status}`}>{statusLabels[job.status]}</span>
                  </div>
                  <div className="rw-job-card__meta">
                    <span><code>{job.field}</code></span>
                    <span>{levelLabels[job.level]}</span>
                    {job.normalized_name !== job.job_name && <span>规范名：{job.normalized_name}</span>}
                  </div>
                  <div className="rw-confidence" aria-label={`置信度 ${confidencePercent}%`}>
                    <span>置信度</span>
                    <div><i style={{ width: `${confidencePercent}%` }} /></div>
                    <strong>{confidencePercent}%</strong>
                  </div>
                  <footer className="rw-job-card__footer">
                    <time dateTime={job.updated_at ?? undefined}>{formatDateTime(job.updated_at)}</time>
                    <button className="rw-button rw-button--quiet" type="button" onClick={() => selectJob(job.job_id)}>打开岗位</button>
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
          <header><div><small>岗位定义</small><h3 id="create-job-heading">新建岗位</h3></div><button type="button" onClick={() => setIsCreating(false)} aria-label="关闭">×</button></header>
          <form onSubmit={handleCreate}>
            {mutationError && <p className="jobs-page__error" role="alert">{mutationError}</p>}
            <label>岗位名称<input name="job_name" autoFocus required /></label>
            <label>已发布领域<select name="field" defaultValue="" required><option value="" disabled>选择领域</option>{publishedFields.map((field) => <option key={field.code} value={field.code}>{field.display_name} · {field.code}</option>)}</select><small>{publishedFields.length ? '候选值来自领域字典中的已发布代码。' : '当前没有可用的已发布领域，请先在领域字典完成治理。'}</small></label>
            <label>岗位层级<select name="level" defaultValue=""><option value="">未指定（后端默认中级）</option>{levels.map((level) => <option key={level} value={level}>{levelLabels[level]}</option>)}</select></label>
            <label>岗位定义<textarea name="definition" rows={4} required /></label>
            <label>核心职责（每行一项）<textarea name="responsibilities" rows={4} /></label>
            <label>应用场景（每行一项）<textarea name="scenarios" rows={3} /></label>
            <label>必需技能关系（JSON，可选）<textarea name="required_skills" rows={6} placeholder={'[{"skill_id":"skill_python","weight":0.8,"confidence":0.9,"evidence_ids":["ev_1"]}]'} /></label>
            <label>优选技能关系（JSON，可选）<textarea name="preferred_skills" rows={6} placeholder="每项同样必须携带真实 evidence_ids" /></label>
            <p className="jobs-page__contract-note">技能关系会按运行时契约校验；不填写时不会生成任何伪技能或证据。</p>
            <footer><button type="button" onClick={() => setIsCreating(false)}>取消</button><button type="submit" className="jobs-page__primary" disabled={publishedFields.length === 0}>创建岗位</button></footer>
          </form>
        </JobDialog>
      )}

      {selectedJobId && (
        <JobDialog
          className="jobs-page__dialog--detail"
          labelledBy="job-detail-heading"
          onClose={closeDetail}
        >
          <header>
            <div><small>岗位详情</small><h3 id="job-detail-heading">{displayedDetailState?.status === 'success' ? displayedDetailState.data.job_name : selectedJobId}</h3></div>
            <div className="jobs-page__dialog-header-actions">
              {displayedDetailState?.status === 'success' && !isEditing && onOpenEvidenceQuality && (
                <button
                  type="button"
                  className="jobs-page__evidence-link"
                  onClick={openEvidenceQuality}
                >
                  <ShieldCheck size={16} aria-hidden="true" />
                  查看证据质量
                </button>
              )}
              <button
                type="button"
                className="jobs-page__dialog-close"
                onClick={closeDetail}
                aria-label="关闭岗位详情"
                title="关闭岗位详情"
              >
                ×
              </button>
            </div>
          </header>
          {displayedDetailState?.status === 'loading' && <p role="status">正在加载岗位详情……</p>}
          {displayedDetailState?.status === 'error' && <p role="alert">{displayedDetailState.message}</p>}
          {displayedDetailState?.status === 'success' && !isEditing && (
            <div className="jobs-page__detail">
              <dl><div><dt>岗位 ID</dt><dd><code>{displayedDetailState.data.job_id}</code></dd></div><div><dt>版本</dt><dd>v{displayedDetailState.data.version}</dd></div><div><dt>领域</dt><dd>{displayedDetailState.data.field_name} <code>{displayedDetailState.data.field}</code></dd></div><div><dt>层级</dt><dd>{levelLabels[displayedDetailState.data.level]}</dd></div><div><dt>状态</dt><dd>{statusLabels[displayedDetailState.data.status]}</dd></div><div><dt>更新时间</dt><dd>{formatDateTime(displayedDetailState.data.updated_at)}</dd></div></dl>
              <section><h4>岗位定义</h4><p>{displayedDetailState.data.definition}</p></section>
              <section><h4>核心职责</h4>{displayedDetailState.data.core_responsibilities.length ? <ul>{displayedDetailState.data.core_responsibilities.map((item) => <li key={item}>{item}</li>)}</ul> : <p>暂无</p>}</section>
              <section><h4>应用场景</h4>{displayedDetailState.data.application_scenarios.length ? <ul>{displayedDetailState.data.application_scenarios.map((item) => <li key={item}>{item}</li>)}</ul> : <p>暂无</p>}</section>
              <JobSkillGroup
                title="必备技能"
                hint="岗位要求必须具备的能力项，对应图谱中的 REQUIRES 关系。"
                skills={displayedDetailState.data.required_skills}
              />
              <JobSkillGroup
                title="加分技能"
                hint="具备后更有竞争力但非硬性要求，对应图谱中的 PREFERS 关系。"
                skills={displayedDetailState.data.preferred_skills}
              />
              <small className="jobs-page__evidence-note">证据 ID 可在证据质量成果中核对来源与引用完整性；引用完整不代表事实正确。权重与置信度均由服务端返回，界面不再自行推算。</small>
              {canEdit && !editableStatuses.has(displayedDetailState.data.status) && <p className="jobs-page__contract-note">当前状态不允许创建新版本；后端只允许草稿、已驳回或已发布岗位更新。</p>}
              {!canEdit && <p className="jobs-page__contract-note">当前角色为只读，仅数据管理员及以上可以创建岗位版本。</p>}
              {canEdit && (
                <footer className="jobs-page__detail-actions">
                  <button type="button" className="jobs-page__primary" disabled={!editableStatuses.has(displayedDetailState.data.status)} onClick={() => { setMutationError(null); setIsEditing(true) }}>更新岗位版本</button>
                </footer>
              )}
            </div>
          )}
          {displayedDetailState?.status === 'success' && isEditing && (
            <form onSubmit={handleUpdate}>
              {mutationError && <p className="jobs-page__error" role="alert">{mutationError}</p>}
              <label>变更原因<input name="change_reason" autoFocus required /></label>
              <label>岗位定义<textarea name="definition" rows={5} defaultValue={displayedDetailState.data.definition} required /></label>
              <label>核心职责（每行一项）<textarea name="responsibilities" rows={4} defaultValue={displayedDetailState.data.core_responsibilities.join('\n')} /></label>
              <label>应用场景（每行一项）<textarea name="scenarios" rows={3} defaultValue={displayedDetailState.data.application_scenarios.join('\n')} /></label>
              <label>必需技能关系（JSON）<textarea name="required_skills" rows={7} defaultValue={serializeJobSkillInputs(displayedDetailState.data.required_skills)} /></label>
              <label>优选技能关系（JSON）<textarea name="preferred_skills" rows={7} defaultValue={serializeJobSkillInputs(displayedDetailState.data.preferred_skills)} /></label>
              <p className="jobs-page__contract-note">后端更新接口不接受岗位名称、领域或层级变更；技能关系中的证据 ID 必须真实存在。</p>
              <footer><button type="button" onClick={() => { setMutationError(null); setIsEditing(false) }}>取消</button><button type="submit" className="jobs-page__primary">保存新版本</button></footer>
            </form>
          )}
        </JobDialog>
      )}
    </section>
  )
}
