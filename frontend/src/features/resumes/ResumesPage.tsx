import {
  Check,
  ChevronDown,
  CircleCheck,
  Copy,
  FileCheck2,
  FileText,
  FileUser,
  ListRestart,
  LoaderCircle,
  MoreHorizontal,
  RefreshCw,
  ShieldCheck,
  Trash2,
  TriangleAlert,
  UploadCloud,
  UsersRound,
  X,
} from 'lucide-react'
import {
  useEffect,
  useId,
  useLayoutEffect,
  useMemo,
  useRef,
  useState,
  type DragEvent,
  type FormEvent,
  type MouseEvent,
  type ReactNode,
  type RefObject,
} from 'react'
import {
  ResourceFeedback,
  ResourcePageHeader,
} from '../../components/workspace/ResourceWorkspace'
import {
  deleteResume,
  getResume,
  parseResume,
  type CandidateProfile,
  type CandidateResumeSkill,
  type ResumeDetail,
  type ResumeSkillReviewMode,
} from './api'
import {
  collectResumeWarnings,
  formatConfidence,
  formatExperienceMonths,
  getResumeErrorMessage,
  isResumeTerminalStatus,
  resumeMappingTypeLabels,
  resumeParseStatusLabels,
  resumeSkillResolutionMethodLabels,
  resumeSkillResolutionStatusLabels,
  resumeSkillReviewModeLabels,
  sortResumeSkillsForReview,
} from './resumePresentation'
import './ResumesPage.css'

const resumePollIntervalMs = 2_000
const resumePollRetryLimit = 3
const resumePollMaximumRetryMs = 16_000
const supportedResumeExtensions = new Set(['pdf', 'docx', 'txt', 'md'])

type ResumeDetailState =
  | { status: 'idle' }
  | { status: 'loading'; resumeId: string }
  | { status: 'success'; data: ResumeDetail }
  | { status: 'error'; resumeId: string; message: string }

type ActiveResumeDetailState = Exclude<ResumeDetailState, { status: 'idle' }>

type UploadState =
  | { status: 'idle' }
  | { status: 'submitting' }
  | { status: 'error'; message: string }

type ResumeNotice = {
  resumeId: string | null
  message: string
}

type ResumeIdDraft = {
  routeResumeId: string | null
  value: string
}

type ResumeReadNotice = ResumeNotice & {
  title: string
  tone: 'notice' | 'error'
}

type ResumeSkillFilter = 'all' | CandidateResumeSkill['resolution_status']

type CopyState = 'idle' | 'copied' | 'error'

type ResumeDragContext = {
  resumeId: string | null
  isLocked: boolean
}

type ResumeConfidenceTone = 'resolved' | 'review' | 'unresolved'

const resumeParseStatusClasses: Record<ResumeDetail['parse_status'], string> = {
  pending: 'rw-pill--inactive',
  running: 'rw-pill--running',
  succeeded: 'rw-pill--succeeded',
  failed: 'rw-pill--failed',
  cancelled: 'rw-pill--cancelled',
}

const resumeSkillStatusClasses: Record<
  CandidateResumeSkill['resolution_status'],
  string
> = {
  resolved: 'rw-pill--success',
  needs_review: 'rw-pill--warning',
  ambiguous: 'rw-pill--warning',
  unresolved: 'rw-pill--inactive',
}

const resumeSkillFilterLabels: Record<ResumeSkillFilter, string> = {
  all: '全部',
  needs_review: '待审核',
  ambiguous: '有歧义',
  unresolved: '未映射',
  resolved: '已识别',
}

const resumeSkillFilters: ResumeSkillFilter[] = [
  'all',
  'needs_review',
  'ambiguous',
  'unresolved',
  'resolved',
]

type ResumesPageProps = {
  initialResumeId?: string
  canManage: boolean
  isSessionTransitionPending?: boolean
  onResumeSelected: (resumeId: string) => void
  onResumeClosed: () => void
  onStartMatch?: (resumeId: string) => void
  /** Omitted when the current role lacks catalog.read on the review queue. */
  onOpenSkillReviews?: () => void
  onUploadPendingChange?: (isPending: boolean) => void
}

function getResumeFileError(file: File): string | null {
  if (file.size === 0) return '文件内容为空，请重新选择'
  const extension = file.name.split('.').pop()?.toLowerCase() ?? ''
  if (!supportedResumeExtensions.has(extension)) {
    return '仅支持 PDF、DOCX、TXT 和 Markdown 简历'
  }
  return null
}

function formatFileSize(size: number): string {
  if (size < 1024) return `${size} B`
  if (size < 1024 * 1024) return `${Math.ceil(size / 1024)} KB`
  return `${(size / 1024 / 1024).toFixed(1)} MB`
}

function getResumeFileType(fileName: string | null): string | null {
  if (!fileName) return null
  const extension = fileName.split('.').pop()?.toLowerCase() ?? ''
  return supportedResumeExtensions.has(extension) ? extension.toUpperCase() : null
}

function getConfidenceWidth(confidence: number): string {
  const percentage = Math.min(100, Math.max(0, confidence * 100))
  return `${percentage}%`
}

function getResumeConfidenceTone(
  status: CandidateResumeSkill['resolution_status'],
): ResumeConfidenceTone {
  if (status === 'resolved') return 'resolved'
  if (status === 'unresolved') return 'unresolved'
  return 'review'
}

function ResumeHeroMark({ isDragging }: { isDragging: boolean }) {
  return (
    <svg
      className="resume-hero__mark-graphic"
      width="66"
      height="66"
      viewBox="0 0 66 66"
      fill="none"
      focusable="false"
      aria-hidden="true"
    >
      <rect
        className="resume-hero__paper resume-hero__paper--back"
        x="12"
        y="12"
        width="35"
        height="43"
        rx="5"
        transform="rotate(-9 12 12)"
      />
      <rect
        className="resume-hero__paper resume-hero__paper--front"
        x="18"
        y="8"
        width="36"
        height="46"
        rx="5"
      />
      {isDragging ? (
        <>
          <path className="resume-hero__upload-arrow" d="M36 42V22" />
          <path className="resume-hero__upload-arrow" d="m28 30 8-8 8 8" />
          <path className="resume-hero__upload-arrow" d="M28 45h16" />
        </>
      ) : (
        <path className="resume-hero__check" d="m27 32 6 6 11-13" />
      )}
    </svg>
  )
}

function isFileDrag(dataTransfer: DataTransfer): boolean {
  return Array.from(dataTransfer.types ?? []).includes('Files')
    || (dataTransfer.files?.length ?? 0) > 0
}

function formatRecordKey(key: string): { label: string; isRaw: boolean } {
  const labels: Record<string, string> = {
    company: '单位',
    company_name: '单位',
    degree: '学历',
    description: '说明',
    duration: '时间',
    end_date: '结束时间',
    major: '专业',
    name: '名称',
    position: '职位',
    project_name: '项目',
    role: '职责',
    school: '院校',
    skills: '相关技能',
    start_date: '开始时间',
    title: '职位',
  }
  return labels[key]
    ? { label: labels[key], isRaw: false }
    : { label: key, isRaw: true }
}

function isScalarRecordValue(value: unknown): boolean {
  return value === null
    || value === undefined
    || typeof value === 'string'
    || typeof value === 'number'
    || typeof value === 'boolean'
}

function formatScalarRecordValue(value: unknown): string {
  if (value === null || value === undefined || value === '') return '未提取'
  if (typeof value === 'string' || typeof value === 'number') return String(value)
  if (typeof value === 'boolean') return value ? '是' : '否'
  if (Array.isArray(value) && value.every((item) => typeof item !== 'object')) {
    return value.join('、') || '未提取'
  }

  return '结构化内容'
}

function RecordValue({ value }: { value: unknown }) {
  if (
    isScalarRecordValue(value)
    || (Array.isArray(value) && value.every((item) => typeof item !== 'object'))
  ) {
    return <>{formatScalarRecordValue(value)}</>
  }

  const itemCount = Array.isArray(value)
    ? value.length
    : value && typeof value === 'object'
      ? Object.keys(value).length
      : 0

  let formatted: string
  try {
    formatted = JSON.stringify(value, null, 2) ?? '结构化内容暂不可读'
  } catch {
    return <>结构化内容暂不可读</>
  }

  return (
    <details className="resume-record-structured">
      <summary>
        查看结构化内容（{itemCount} 项）
        <ChevronDown size={14} aria-hidden="true" />
      </summary>
      <pre><code>{formatted}</code></pre>
    </details>
  )
}

function ProfileRecordList({
  title,
  records,
  emptyLabel,
}: {
  title: string
  records: Array<Record<string, unknown>>
  emptyLabel: string
}) {
  const hasMultipleRecords = records.length > 1

  return (
    <section className="resume-profile-section">
      <header className={records.length === 0 ? 'is-empty' : undefined}>
        <h3>{title}</h3>
        <span>{records.length === 0 ? emptyLabel : `${records.length} 项`}</span>
      </header>
      {records.length > 0 && (
        <div className="resume-record-list">
          {records.map((record, index) => (
            <article
              key={`${title}-${index}`}
              className={`resume-record${hasMultipleRecords ? '' : ' is-single'}`}
            >
              <h4 className="sr-only">{title} {index + 1}</h4>
              {hasMultipleRecords && (
                <span className="resume-record__index" aria-hidden="true">
                  {String(index + 1).padStart(2, '0')}
                </span>
              )}
              <dl>
                {Object.entries(record).map(([key, value]) => (
                  <div key={key}>
                    {(() => {
                      const field = formatRecordKey(key)
                      return (
                        <>
                          <dt className={field.isRaw ? 'is-raw' : undefined}>
                            {field.isRaw ? <code>{field.label}</code> : field.label}
                            {field.isRaw && <small>原始字段</small>}
                          </dt>
                          <dd><RecordValue value={value} /></dd>
                        </>
                      )
                    })()}
                  </div>
                ))}
              </dl>
            </article>
          ))}
        </div>
      )}
    </section>
  )
}

function ResumeSkillRow({ skill }: { skill: CandidateResumeSkill }) {
  const mappedCount = skill.mapped_job_skills.length
  const confidenceTone = getResumeConfidenceTone(skill.resolution_status)

  return (
    <details className="resume-skill-row">
      <summary>
        <span className="resume-skill-row__identity">
          <strong>{skill.skill_name}</strong>
        </span>
        <small className="resume-skill-row__category">
          {skill.category ?? '未分类'} · {skill.level ?? '未提取级别'}
        </small>
        <span
          className={`rw-pill resume-resolution ${resumeSkillStatusClasses[skill.resolution_status]}`}
        >
          {resumeSkillResolutionStatusLabels[skill.resolution_status]}
        </span>
        <span className={`resume-confidence resume-confidence--${confidenceTone}`}>
          <span>{formatConfidence(skill.confidence)}</span>
          <span className="resume-confidence-bar" aria-hidden="true">
            <i style={{ width: getConfidenceWidth(skill.confidence) }} />
          </span>
        </span>
        <ChevronDown
          className="resume-skill-row__chevron"
          size={16}
          aria-hidden="true"
        />
      </summary>
      <div className="resume-skill-row__body">
        <dl className="resume-skill-metadata">
          <div>
            <dt>相关经验</dt>
            <dd>{formatExperienceMonths(skill.experience_months)}</dd>
          </div>
          <div>
            <dt>映射方式</dt>
            <dd>
              {skill.resolution_method
                ? resumeSkillResolutionMethodLabels[skill.resolution_method]
                : '尚未映射'}
            </dd>
          </div>
          <div>
            <dt>岗位技能映射</dt>
            <dd>{mappedCount > 0 ? `${mappedCount} 项` : '暂无映射'}</dd>
          </div>
        </dl>

        <div className="resume-evidence">
          <span>简历证据</span>
          <blockquote>
            {skill.evidence_text.trim()
              || '这项技能暂时没有可展示的原文证据，请结合解析提醒复核。'}
          </blockquote>
          {skill.evidence_segment_ids.length > 0 && (
            <div className="resume-evidence__segments">
              {skill.evidence_segment_ids.map((segmentId) => (
                <code key={segmentId}>{segmentId}</code>
              ))}
            </div>
          )}
        </div>

        {mappedCount > 0 && (
          <details className="resume-mapping-details">
            <summary>
              <span>查看岗位技能映射详情</span>
              <ChevronDown size={14} aria-hidden="true" />
            </summary>
            <ul>
              {skill.mapped_job_skills.map((mapping) => (
                <li key={`${mapping.skill_id}-${mapping.mapping_type}`}>
                  <code>{mapping.skill_id}</code>
                  <span>{resumeMappingTypeLabels[mapping.mapping_type]}</span>
                  <span>{formatConfidence(mapping.confidence)}</span>
                </li>
              ))}
            </ul>
          </details>
        )}
      </div>
    </details>
  )
}

function CandidateProfileView({ profile, warnings }: {
  profile: CandidateProfile
  warnings: string[]
}) {
  const [skillFilter, setSkillFilter] = useState<ResumeSkillFilter>('all')
  const sortedSkills = useMemo(
    () => sortResumeSkillsForReview(profile.skills),
    [profile.skills],
  )
  const visibleSkills = skillFilter === 'all'
    ? sortedSkills
    : sortedSkills.filter((skill) => skill.resolution_status === skillFilter)
  const skillCounts = useMemo(() => {
    const counts: Record<ResumeSkillFilter, number> = {
      all: profile.skills.length,
      needs_review: 0,
      ambiguous: 0,
      unresolved: 0,
      resolved: 0,
    }
    for (const skill of profile.skills) counts[skill.resolution_status] += 1
    return counts
  }, [profile.skills])

  return (
    <div className="resume-profile">
      {warnings.length > 0 && (
        <section className="resume-warnings" aria-labelledby="resume-warnings-title">
          <TriangleAlert size={17} aria-hidden="true" />
          <header>
            <h3 id="resume-warnings-title">解析提醒</h3>
            <span>{warnings.length} 项</span>
          </header>
          <ul>
            {warnings.map((warning) => <li key={warning}>{warning}</li>)}
          </ul>
        </section>
      )}

      <section className="resume-profile-section resume-profile-section--skills">
        <header>
          <h3>技能与证据</h3>
          <span>{profile.skills.length} 项</span>
        </header>
        {profile.skills.length === 0 ? (
          <p className="resume-profile-section__empty">未从简历中提取到技能</p>
        ) : (
          <>
            <div
              className="resume-skill-filters"
              role="group"
              aria-label="按识别状态筛选技能"
            >
              {resumeSkillFilters.map((filter) => (
                <button
                  key={filter}
                  type="button"
                  aria-pressed={skillFilter === filter}
                  disabled={filter !== 'all' && skillCounts[filter] === 0}
                  onClick={() => setSkillFilter(filter)}
                >
                  <span>{resumeSkillFilterLabels[filter]}</span>
                  <strong>{skillCounts[filter]}</strong>
                </button>
              ))}
            </div>

            {visibleSkills.length === 0 ? (
              <div className="resume-skill-filter-empty">
                <p>当前筛选下没有技能。</p>
                <button type="button" onClick={() => setSkillFilter('all')}>
                  查看全部技能
                </button>
              </div>
            ) : (
              <>
                <div className="resume-skill-head" aria-hidden="true">
                  <span>技能</span>
                  <span>分类与级别</span>
                  <span>识别状态</span>
                  <span>置信度</span>
                  <span />
                </div>
                <div className="resume-skill-list">
                  {visibleSkills.map((skill, index) => (
                    <ResumeSkillRow
                      key={skill.resume_skill_id ?? `${skill.skill_name}-${index}`}
                      skill={skill}
                    />
                  ))}
                </div>
              </>
            )}
          </>
        )}
      </section>

      <ProfileRecordList
        title="教育经历"
        records={profile.education}
        emptyLabel="未提取到教育经历"
      />
      <ProfileRecordList
        title="工作经历"
        records={profile.work_experiences}
        emptyLabel="未提取到工作经历"
      />
      <ProfileRecordList
        title="项目经历"
        records={profile.project_experiences}
        emptyLabel="未提取到项目经历"
      />
    </div>
  )
}

function ResumeProfileSummary({ profile }: { profile: CandidateProfile }) {
  return (
    <dl className="resume-profile-summary" aria-label="解析结果摘要">
      <div className="resume-profile-summary__confidence">
        <dt>整体置信度</dt>
        <dd>{formatConfidence(profile.overall_confidence)}</dd>
        <span className="resume-profile-summary__bar" aria-hidden="true">
          <i style={{ width: getConfidenceWidth(profile.overall_confidence) }} />
        </span>
      </div>
      <div>
        <dt>工作经验</dt>
        <dd>{profile.work_experience_years} 年</dd>
      </div>
      <div>
        <dt>识别技能</dt>
        <dd>{profile.skills.length} 项</dd>
      </div>
      <div>
        <dt>项目经历</dt>
        <dd>{profile.project_experiences.length} 项</dd>
      </div>
    </dl>
  )
}

function ResumeIdCopy({ resumeId }: { resumeId: string }) {
  const [copyState, setCopyState] = useState<CopyState>('idle')
  const feedbackId = useId()

  async function copyResumeId() {
    try {
      if (!navigator.clipboard?.writeText) {
        throw new Error('Clipboard API is unavailable')
      }
      await navigator.clipboard.writeText(resumeId)
      setCopyState('copied')
    } catch {
      setCopyState('error')
    }
  }

  return (
    <div className="resume-id-copy">
      <code>{resumeId}</code>
      <button
        className="rw-button rw-button--quiet"
        type="button"
        aria-describedby={copyState === 'idle' ? undefined : feedbackId}
        onClick={() => void copyResumeId()}
      >
        {copyState === 'copied'
          ? <Check size={14} aria-hidden="true" />
          : <Copy size={14} aria-hidden="true" />}
        复制解析编号
      </button>
      <span
        id={feedbackId}
        className={`resume-id-copy__feedback${copyState === 'error' ? ' is-error' : ''}`}
        role="status"
        aria-live="polite"
      >
        {copyState === 'copied'
          ? '已复制'
          : copyState === 'error'
            ? '复制失败，请手动选择编号'
            : ''}
      </span>
    </div>
  )
}

function ResumeDeleteDialog({
  detail,
  isDeleting,
  error,
  onCancel,
  onConfirm,
}: {
  detail: ResumeDetail
  isDeleting: boolean
  error: string | null
  onCancel: () => void
  onConfirm: () => void
}) {
  const dialogRef = useRef<HTMLDialogElement>(null)
  const cancelButtonRef = useRef<HTMLButtonElement>(null)

  useEffect(() => {
    const dialog = dialogRef.current
    if (dialog && !dialog.open) dialog.showModal()
    const frame = window.requestAnimationFrame(() => {
      cancelButtonRef.current?.focus()
    })
    return () => {
      window.cancelAnimationFrame(frame)
      if (dialog?.open) dialog.close()
    }
  }, [])

  return (
    <dialog
      ref={dialogRef}
      className="resume-delete-dialog"
      aria-labelledby="resume-delete-dialog-title"
      aria-describedby="resume-delete-dialog-description"
      onCancel={(event) => {
        event.preventDefault()
        if (!isDeleting) onCancel()
      }}
      onMouseDown={(event) => {
        if (event.target === event.currentTarget && !isDeleting) onCancel()
      }}
    >
      <form
        className="resume-delete-dialog__form"
        aria-busy={isDeleting || undefined}
        onSubmit={(event) => {
          event.preventDefault()
          if (!isDeleting) onConfirm()
        }}
      >
        <header>
          <span aria-hidden="true"><Trash2 size={18} /></span>
          <div>
            <p>不可恢复的操作</p>
            <h2 id="resume-delete-dialog-title">确认删除简历</h2>
          </div>
        </header>

        <div className="resume-delete-dialog__body">
          <p id="resume-delete-dialog-description">
            删除后，原文件和全部解析结果都会永久移除，无法恢复。
          </p>
          <dl>
            <div>
              <dt>文件</dt>
              <dd>{detail.file_name}</dd>
            </div>
            <div>
              <dt>解析编号</dt>
              <dd><code>{detail.resume_id}</code></dd>
            </div>
          </dl>
          {error && (
            <p className="resume-delete-dialog__error" role="alert">
              {error}
            </p>
          )}
        </div>

        <footer>
          <button
            ref={cancelButtonRef}
            className="rw-button"
            type="button"
            disabled={isDeleting}
            onClick={onCancel}
          >
            取消
          </button>
          <button
            className="rw-button rw-button--danger"
            type="submit"
            disabled={isDeleting}
          >
            {isDeleting && (
              <LoaderCircle className="resume-operation-spinner" aria-hidden="true" />
            )}
            {isDeleting ? '正在删除' : '永久删除'}
          </button>
        </footer>
      </form>
    </dialog>
  )
}

function ResumeMoreMenu({
  detail,
  disabled,
  triggerRef,
  deleteItemRef,
  onDelete,
}: {
  detail: ResumeDetail | null
  disabled: boolean
  triggerRef: RefObject<HTMLButtonElement | null>
  deleteItemRef: RefObject<HTMLButtonElement | null>
  onDelete: (detail: ResumeDetail) => void
}) {
  const [isOpen, setIsOpen] = useState(false)
  const rootRef = useRef<HTMLDivElement>(null)
  const triggerId = useId()
  const menuId = useId()

  const focusDeleteItem = () => {
    window.requestAnimationFrame(() => deleteItemRef.current?.focus())
  }

  const openMenu = () => {
    if (disabled || !detail) return
    setIsOpen(true)
    focusDeleteItem()
  }

  const closeMenu = (restoreFocus = false) => {
    setIsOpen(false)
    if (restoreFocus) {
      window.requestAnimationFrame(() => triggerRef.current?.focus())
    }
  }

  useEffect(() => {
    if (!disabled || !isOpen) return
    queueMicrotask(() => setIsOpen(false))
  }, [disabled, isOpen])

  useEffect(() => {
    if (!isOpen) return

    const handleMouseDown = (event: globalThis.MouseEvent) => {
      const target = event.target
      if (target instanceof Node && !rootRef.current?.contains(target)) {
        setIsOpen(false)
      }
    }
    const handleKeyDown = (event: globalThis.KeyboardEvent) => {
      if (event.key !== 'Escape') return
      event.preventDefault()
      setIsOpen(false)
      window.requestAnimationFrame(() => triggerRef.current?.focus())
    }

    document.addEventListener('mousedown', handleMouseDown)
    document.addEventListener('keydown', handleKeyDown)
    return () => {
      document.removeEventListener('mousedown', handleMouseDown)
      document.removeEventListener('keydown', handleKeyDown)
    }
  }, [isOpen, triggerRef])

  return (
    <div ref={rootRef} className="resume-more-menu">
      <button
        ref={triggerRef}
        id={triggerId}
        className="rw-icon-button"
        type="button"
        aria-label="更多操作"
        aria-haspopup="menu"
        aria-expanded={isOpen}
        aria-controls={isOpen ? menuId : undefined}
        disabled={disabled || !detail}
        onClick={() => {
          if (isOpen) closeMenu()
          else openMenu()
        }}
        onKeyDown={(event) => {
          if (event.key !== 'ArrowDown' && event.key !== 'ArrowUp') return
          event.preventDefault()
          openMenu()
        }}
      >
        <MoreHorizontal size={17} aria-hidden="true" />
      </button>
      {isOpen && detail && (
        <div
          id={menuId}
          className="resume-more-menu__surface"
          role="menu"
          aria-labelledby={triggerId}
          onKeyDown={(event) => {
            if (event.key === 'ArrowDown' || event.key === 'ArrowUp') {
              event.preventDefault()
              deleteItemRef.current?.focus()
            }
            if (event.key === 'Home' || event.key === 'End') {
              event.preventDefault()
              deleteItemRef.current?.focus()
            }
            if (event.key === 'Tab') setIsOpen(false)
          }}
        >
          <button
            ref={deleteItemRef}
            className="resume-more-menu__item"
            type="button"
            role="menuitem"
            disabled={disabled}
            onClick={() => {
              setIsOpen(false)
              onDelete(detail)
            }}
          >
            <Trash2 size={15} aria-hidden="true" />
            删除简历
          </button>
        </div>
      )}
    </div>
  )
}

function ResumeObjectHeader({
  state,
  isDeleting,
  isUploadPending,
  isRefreshing,
  refreshButtonRef,
  moreMenuButtonRef,
  deleteButtonRef,
  onRefresh,
  onDelete,
  onStartMatch,
}: {
  state: ActiveResumeDetailState
  isDeleting: boolean
  isUploadPending: boolean
  isRefreshing: boolean
  refreshButtonRef: RefObject<HTMLButtonElement | null>
  moreMenuButtonRef: RefObject<HTMLButtonElement | null>
  deleteButtonRef: RefObject<HTMLButtonElement | null>
  onRefresh: () => void
  onDelete: (detail: ResumeDetail) => void
  onStartMatch?: (resumeId: string) => void
}) {
  const detail = state.status === 'success' ? state.data : null
  const resumeId = state.status === 'success' ? state.data.resume_id : state.resumeId
  const fileType = getResumeFileType(detail?.file_name ?? null)
  const isLocked = isDeleting || isUploadPending

  return (
    <header className="resume-object-header">
      <div className="resume-object-header__identity">
        <span className="resume-object-header__filetype" aria-hidden="true">
          {fileType ?? <FileText size={19} strokeWidth={1.7} />}
        </span>
        <div className="resume-object-header__copy">
          <div className="resume-object-header__titleline">
            <h1 id="resumes-heading">
              {detail
                ? detail.file_name
                : state.status === 'error'
                  ? state.resumeId
                  : (
                      <>
                        <span className="sr-only">正在读取简历解析结果</span>
                        <span className="resume-object-header__title-skeleton" aria-hidden="true" />
                      </>
                    )}
            </h1>
            {detail && (
              <span
                className={`rw-pill resume-status ${resumeParseStatusClasses[detail.parse_status]}`}
              >
                {resumeParseStatusLabels[detail.parse_status]}
              </span>
            )}
          </div>
          <div className="resume-object-header__meta">
            <ResumeIdCopy key={resumeId} resumeId={resumeId} />
            {detail?.candidate_profile && (
              <span>
                结构版本 <code>{detail.candidate_profile.schema_version}</code>
              </span>
            )}
            {detail && <span>{resumeSkillReviewModeLabels[detail.skill_review_mode]}</span>}
          </div>
          {detail?.parse_status === 'succeeded' && (
            <span className="sr-only" role="status" aria-live="polite">
              当前解析状态：{resumeParseStatusLabels[detail.parse_status]}
            </span>
          )}
        </div>
      </div>

      <div className="resume-object-header__actions">
        {detail?.parse_status === 'succeeded' && onStartMatch && (
          <button
            className="rw-button rw-button--primary resume-object-header__primary"
            type="button"
            onClick={() => onStartMatch(detail.resume_id)}
            disabled={isLocked}
          >
            <UsersRound size={15} aria-hidden="true" />
            发起人岗匹配
          </button>
        )}
        <button
          ref={refreshButtonRef}
          className={`rw-button${isRefreshing ? ' is-busy' : ''}`}
          type="button"
          onClick={onRefresh}
          disabled={isLocked || isRefreshing || state.status === 'loading'}
          aria-busy={isRefreshing || undefined}
        >
          <RefreshCw
            className={isRefreshing ? 'resume-refresh-icon is-spinning' : 'resume-refresh-icon'}
            size={15}
            aria-hidden="true"
          />
          {isRefreshing ? '正在刷新' : '刷新状态'}
        </button>
        <ResumeMoreMenu
          detail={detail}
          disabled={isLocked}
          triggerRef={moreMenuButtonRef}
          deleteItemRef={deleteButtonRef}
          onDelete={onDelete}
        />
      </div>
    </header>
  )
}

function ResumeSummaryContent({ state }: { state: ActiveResumeDetailState }) {
  if (state.status === 'loading') {
    return (
      <div className="resume-side-summary-skeleton" aria-hidden="true">
        <i /><i /><i /><i />
      </div>
    )
  }

  if (state.status === 'success' && state.data.candidate_profile) {
    return <ResumeProfileSummary profile={state.data.candidate_profile} />
  }

  return (
    <p className="resume-side__placeholder">
      解析完成后显示整体置信度、工作经验、识别技能与项目经历。
    </p>
  )
}

function ResumeResultMain({
  state,
  readNotice,
  isRefreshing,
  onRefresh,
}: {
  state: ActiveResumeDetailState
  readNotice: ResumeReadNotice | null
  isRefreshing: boolean
  onRefresh: () => void
}) {
  if (state.status === 'loading') {
    return (
      <div className="resume-result-loading" role="status">
        <span>正在读取简历解析结果……</span>
        <div aria-hidden="true">
          <i /><i /><i /><i />
        </div>
      </div>
    )
  }

  if (state.status === 'error') {
    return (
      <ResourceFeedback
        tone="error"
        title="无法读取解析结果"
        action={(
          <button
            className={`rw-button${isRefreshing ? ' is-busy' : ''}`}
            type="button"
            onClick={onRefresh}
            disabled={isRefreshing}
            aria-busy={isRefreshing || undefined}
          >
            <RefreshCw
              className={isRefreshing ? 'resume-refresh-icon is-spinning' : 'resume-refresh-icon'}
              size={15}
              aria-hidden="true"
            />
            {isRefreshing ? '正在重新读取' : '重新读取'}
          </button>
        )}
      >
        {state.message}
      </ResourceFeedback>
    )
  }

  const detail = state.data
  const warnings = collectResumeWarnings(detail)
  const isProcessing = detail.parse_status === 'pending' || detail.parse_status === 'running'

  return (
    <>
      {readNotice && (
        <ResourceFeedback tone={readNotice.tone} title={readNotice.title}>
          {readNotice.message}
        </ResourceFeedback>
      )}

      {isProcessing && (
        <>
          <ResourceFeedback tone="loading" title={resumeParseStatusLabels[detail.parse_status]}>
            解析仍在进行。请留在此页等待自动刷新；离开后可凭上方解析编号重新打开结果。
          </ResourceFeedback>
          <div className="resume-processing-skeleton" aria-hidden="true">
            <i /><i /><i />
          </div>
        </>
      )}

      {detail.parse_status === 'failed' && (
        <ResourceFeedback tone="error" title="简历解析失败">
          {detail.failure?.message ?? '服务端未返回失败说明'}
          {detail.failure?.code && <code className="resume-failure-code">{detail.failure.code}</code>}
        </ResourceFeedback>
      )}

      {detail.parse_status === 'cancelled' && (
        <ResourceFeedback tone="notice" title="解析已取消">
          当前接口没有重新运行能力。如需继续，请重新上传原文件。
        </ResourceFeedback>
      )}

      {detail.parse_status === 'succeeded' && !detail.candidate_profile && (
        <ResourceFeedback tone="error" title="解析结果不完整">
          解析已结束，但候选人画像暂不可用。请刷新状态；若问题持续，请联系管理员。
        </ResourceFeedback>
      )}

      {detail.parse_status === 'succeeded' && detail.candidate_profile && (
        <CandidateProfileView
          key={detail.resume_id}
          profile={detail.candidate_profile}
          warnings={warnings}
        />
      )}
    </>
  )
}

function ResumeResult({
  state,
  uploadNotice,
  readNotice,
  uploadArea,
  openResumeArea,
  isDeleting,
  isUploadPending,
  isRefreshing,
  refreshButtonRef,
  moreMenuButtonRef,
  deleteButtonRef,
  onRefresh,
  onDelete,
  onStartMatch,
  onOpenSkillReviews,
}: {
  state: ActiveResumeDetailState
  uploadNotice: string | null
  readNotice: ResumeReadNotice | null
  uploadArea: ReactNode
  openResumeArea: ReactNode
  isDeleting: boolean
  isUploadPending: boolean
  isRefreshing: boolean
  refreshButtonRef: RefObject<HTMLButtonElement | null>
  moreMenuButtonRef: RefObject<HTMLButtonElement | null>
  deleteButtonRef: RefObject<HTMLButtonElement | null>
  onRefresh: () => void
  onDelete: (detail: ResumeDetail) => void
  onStartMatch?: (resumeId: string) => void
  onOpenSkillReviews?: () => void
}) {
  const detail = state.status === 'success' ? state.data : null

  return (
    <div className="resume-result-content">
      <ResumeObjectHeader
        state={state}
        isDeleting={isDeleting}
        isUploadPending={isUploadPending}
        isRefreshing={isRefreshing}
        refreshButtonRef={refreshButtonRef}
        moreMenuButtonRef={moreMenuButtonRef}
        deleteButtonRef={deleteButtonRef}
        onRefresh={onRefresh}
        onDelete={onDelete}
        onStartMatch={onStartMatch}
      />

      {uploadNotice && (
        <div className="resume-upload-notice" role="status" aria-live="polite">
          <CircleCheck size={15} aria-hidden="true" />
          {uploadNotice}
        </div>
      )}

      <div className="resume-detail">
        <div className="resume-main">
          <ResumeResultMain
            state={state}
            readNotice={readNotice}
            isRefreshing={isRefreshing}
            onRefresh={onRefresh}
          />
        </div>

        <aside className="resume-side" aria-label="解析与上传信息">
          <section className="resume-side__block resume-side__block--summary">
            <h3>解析摘要</h3>
            <ResumeSummaryContent state={state} />
          </section>

          {detail && (
            <section className="resume-side__block resume-side__block--settings">
              <h3>解析设置</h3>
              <div className="resume-side__setting">
                <ShieldCheck size={15} aria-hidden="true" />
                <strong>{resumeSkillReviewModeLabels[detail.skill_review_mode]}</strong>
              </div>
              <p className="resume-side__copy">
                {detail.skill_review_mode === 'manual'
                  ? '识别为待审核的新技能会进入候选队列，可由具备权限的人员后续复核。'
                  : '本次解析跳过新技能候选的人工复核流程。'}
              </p>
              {detail.skill_review_mode === 'manual' && onOpenSkillReviews && (
                <button
                  className="rw-button rw-button--quiet"
                  type="button"
                  onClick={onOpenSkillReviews}
                >
                  打开技能复核队列
                </button>
              )}
            </section>
          )}

          <section className="resume-side__block resume-side__block--upload">
            <h3>上传新的简历</h3>
            {uploadArea}
          </section>

          <section className="resume-side__block resume-side__block--open-by-id">
            {openResumeArea}
          </section>
        </aside>
      </div>
    </div>
  )
}

export function ResumesPage({
  initialResumeId,
  canManage,
  isSessionTransitionPending = false,
  onResumeSelected,
  onResumeClosed,
  onStartMatch,
  onOpenSkillReviews,
  onUploadPendingChange,
}: ResumesPageProps) {
  const activeResumeId = initialResumeId?.trim() || null
  const [selectedFile, setSelectedFile] = useState<File | null>(null)
  const [skillReviewMode, setSkillReviewMode] =
    useState<ResumeSkillReviewMode>('manual')
  const [uploadState, setUploadState] = useState<UploadState>({ status: 'idle' })
  const [uploadNotice, setUploadNotice] = useState<ResumeNotice | null>(null)
  const [deletedNotice, setDeletedNotice] = useState<ResumeNotice | null>(null)
  const [pendingDelete, setPendingDelete] = useState<ResumeDetail | null>(null)
  const [deleteError, setDeleteError] = useState<string | null>(null)
  const [readNotice, setReadNotice] = useState<ResumeReadNotice | null>(null)
  const [isRefreshing, setIsRefreshing] = useState(false)
  const [dragContextAtStart, setDragContextAtStart] =
    useState<ResumeDragContext | null>(null)
  const [isOpenByIdVisible, setIsOpenByIdVisible] = useState(false)
  const [reviewModeOpenFor, setReviewModeOpenFor] = useState<string | null>(null)
  const [resumeIdDraft, setResumeIdDraft] = useState<ResumeIdDraft | null>(null)
  const [resumeIdInputError, setResumeIdInputError] = useState<ResumeNotice | null>(null)
  const [detailState, setDetailState] = useState<ResumeDetailState>(
    activeResumeId
      ? { status: 'loading', resumeId: activeResumeId }
      : { status: 'idle' },
  )
  const [refreshVersion, setRefreshVersion] = useState(0)
  const [isDeleting, setIsDeleting] = useState(false)
  const fileInputRef = useRef<HTMLInputElement>(null)
  const reviewModeInputRef = useRef<HTMLInputElement>(null)
  const resumeIdInputRef = useRef<HTMLInputElement>(null)
  const resumeIdToggleRef = useRef<HTMLButtonElement>(null)
  const restoreResumeIdToggleFocusRef = useRef(false)
  const uploadAbortRef = useRef<AbortController | null>(null)
  const deleteAbortRef = useRef<AbortController | null>(null)
  const activeResumeIdRef = useRef(activeResumeId)
  const latestDetailByIdRef = useRef(new Map<string, ResumeDetail>())
  const intakeRef = useRef<HTMLDivElement>(null)
  const resultPanelRef = useRef<HTMLElement>(null)
  const refreshButtonRef = useRef<HTMLButtonElement>(null)
  const moreMenuButtonRef = useRef<HTMLButtonElement>(null)
  const deleteButtonRef = useRef<HTMLButtonElement>(null)
  const restoreRefreshFocusRef = useRef(false)
  const focusIntakeAfterDeleteRef = useRef(false)
  const focusHeroPickAfterRemoveRef = useRef(false)
  const focusHeroSubmitAfterPickRef = useRef(false)
  const focusResultAfterUploadRef = useRef(false)
  const focusedResumeIdRef = useRef<string | null>(null)
  const resumeIdInput =
    resumeIdDraft?.routeResumeId === activeResumeId
      ? resumeIdDraft.value
      : activeResumeId ?? ''
  const visibleUploadNotice =
    uploadNotice?.resumeId === activeResumeId ? uploadNotice.message : null
  const visibleDeletedNotice =
    deletedNotice?.resumeId === activeResumeId ? deletedNotice.message : null
  const visibleResumeIdInputError =
    resumeIdInputError?.resumeId === activeResumeId
      ? resumeIdInputError.message
      : null
  const visibleReadNotice =
    readNotice?.resumeId === activeResumeId ? readNotice : null
  const isUploadFormLocked =
    uploadState.status === 'submitting' || isDeleting || isSessionTransitionPending
  const dragContext = useMemo<ResumeDragContext>(
    () => ({ resumeId: activeResumeId, isLocked: isUploadFormLocked }),
    [activeResumeId, isUploadFormLocked],
  )
  const isDragging = dragContextAtStart === dragContext
  const isHeroDragging = isDragging && !isUploadFormLocked
  const heroLead = isHeroDragging
    ? '松开即可上传'
    : uploadState.status === 'submitting'
      ? '正在上传'
      : selectedFile
        ? '准备开始解析'
        : '拖入简历，提取技能证据'
  const heroSub = isHeroDragging
    ? '将读取这份文件并进入解析队列。'
    : uploadState.status === 'submitting'
      ? '上传完成后会自动跳到解析结果，请不要关闭页面。'
      : selectedFile
        ? '解析在服务端进行，完成前可以留在本页等待自动刷新。'
        : '解析完成后在同一页查看技能映射、置信度、教育与项目经历，每条结论都能回到原文。'
  const visiblePendingDelete = pendingDelete && (
    isDeleting || pendingDelete.resume_id === activeResumeId
  )
    ? pendingDelete
    : null

  const visibleDetailState: ActiveResumeDetailState | null = !activeResumeId
    ? null
    : detailState.status === 'success' &&
        detailState.data.resume_id === activeResumeId
      ? detailState
      : (detailState.status === 'loading' || detailState.status === 'error') &&
          detailState.resumeId === activeResumeId
        ? detailState
        : { status: 'loading', resumeId: activeResumeId }

  useLayoutEffect(() => {
    activeResumeIdRef.current = activeResumeId
  }, [activeResumeId])

  useEffect(() => {
    if (
      !pendingDelete
      || isDeleting
      || pendingDelete.resume_id === activeResumeId
    ) return

    queueMicrotask(() => {
      setPendingDelete((current) => current === pendingDelete ? null : current)
      setDeleteError(null)
    })
  }, [activeResumeId, isDeleting, pendingDelete])

  useEffect(() => {
    return () => {
      uploadAbortRef.current?.abort()
      deleteAbortRef.current?.abort()
      onUploadPendingChange?.(false)
    }
  }, [onUploadPendingChange])

  useEffect(() => {
    if (isRefreshing || !restoreRefreshFocusRef.current) return

    const frame = window.requestAnimationFrame(() => {
      refreshButtonRef.current?.focus()
      restoreRefreshFocusRef.current = false
    })
    return () => window.cancelAnimationFrame(frame)
  }, [detailState.status, isRefreshing])

  useEffect(() => {
    if (activeResumeId || !focusIntakeAfterDeleteRef.current) return
    const frame = window.requestAnimationFrame(() => {
      intakeRef.current?.focus()
      focusIntakeAfterDeleteRef.current = false
    })
    return () => window.cancelAnimationFrame(frame)
  }, [activeResumeId, visibleDeletedNotice])

  useEffect(() => {
    if (activeResumeId) {
      restoreResumeIdToggleFocusRef.current = false
      return
    }
    if (isOpenByIdVisible) {
      resumeIdInputRef.current?.focus()
      return
    }
    if (!restoreResumeIdToggleFocusRef.current) return
    resumeIdToggleRef.current?.focus()
    restoreResumeIdToggleFocusRef.current = false
  }, [activeResumeId, isOpenByIdVisible])

  useEffect(() => {
    if (activeResumeId || selectedFile || !focusHeroPickAfterRemoveRef.current) {
      return
    }
    focusHeroPickAfterRemoveRef.current = false
    const frame = window.requestAnimationFrame(() => {
      intakeRef.current
        ?.querySelector<HTMLButtonElement>('.resume-hero__pick')
        ?.focus()
    })
    return () => window.cancelAnimationFrame(frame)
  }, [activeResumeId, selectedFile])

  useEffect(() => {
    if (activeResumeId || !selectedFile || !focusHeroSubmitAfterPickRef.current) {
      return
    }
    focusHeroSubmitAfterPickRef.current = false
    const frame = window.requestAnimationFrame(() => {
      intakeRef.current
        ?.querySelector<HTMLButtonElement>('.resume-upload-submit')
        ?.focus()
    })
    return () => window.cancelAnimationFrame(frame)
  }, [activeResumeId, selectedFile])

  useEffect(() => {
    if (!activeResumeId || !focusResultAfterUploadRef.current) return
    focusResultAfterUploadRef.current = false
    const frame = window.requestAnimationFrame(() => {
      resultPanelRef.current?.focus()
    })
    return () => window.cancelAnimationFrame(frame)
  }, [activeResumeId, detailState.status])

  useEffect(() => {
    if (uploadState.status !== 'submitting') return

    const handleBeforeUnload = (event: BeforeUnloadEvent) => {
      event.preventDefault()
      event.returnValue = ''
    }
    window.addEventListener('beforeunload', handleBeforeUnload)
    return () => window.removeEventListener('beforeunload', handleBeforeUnload)
  }, [uploadState.status])

  useEffect(() => {
    if (!activeResumeId) {
      focusedResumeIdRef.current = null
      return
    }
    if (typeof window.matchMedia !== 'function') return

    const mediaQuery = window.matchMedia('(max-width: 900px)')
    if (!mediaQuery.matches) {
      focusedResumeIdRef.current = null
      return
    }
    if (focusedResumeIdRef.current === activeResumeId) return

    let frame: number | null = null
    focusedResumeIdRef.current = activeResumeId
    frame = window.requestAnimationFrame(() => resultPanelRef.current?.focus())
    return () => {
      if (frame !== null) window.cancelAnimationFrame(frame)
    }
  }, [activeResumeId])

  useEffect(() => {
    if (!activeResumeId || !canManage || isDeleting || isSessionTransitionPending) {
      return
    }

    const controller = new AbortController()
    let timer: number | null = null
    let requestInFlight = false
    let latestStatus: ResumeDetail['parse_status'] | null = null
    let failureCount = 0
    let retryWhenVisible = false

    const clearPollTimer = () => {
      if (timer !== null) {
        window.clearTimeout(timer)
        timer = null
      }
    }

    const loadDetail = async () => {
      if (requestInFlight || controller.signal.aborted) return
      clearPollTimer()
      requestInFlight = true

      try {
        const data = await getResume(activeResumeId, controller.signal)
        if (controller.signal.aborted) return
        failureCount = 0
        retryWhenVisible = false
        latestStatus = data.parse_status
        latestDetailByIdRef.current.set(data.resume_id, data)
        setReadNotice(null)
        setIsRefreshing(false)
        setDetailState({ status: 'success', data })

        if (!isResumeTerminalStatus(data.parse_status) && !document.hidden) {
          timer = window.setTimeout(() => void loadDetail(), resumePollIntervalMs)
        }
      } catch (error) {
        if (controller.signal.aborted) return
        const message = getResumeErrorMessage(error)
        failureCount += 1
        if (failureCount <= resumePollRetryLimit) {
          const retryDelay = Math.min(
            resumePollIntervalMs * 2 ** (failureCount - 1),
            resumePollMaximumRetryMs,
          )
          setReadNotice({
            resumeId: activeResumeId,
            title: '连接正在恢复',
            tone: 'notice',
            message: `${message}。将在 ${retryDelay / 1_000} 秒后自动重试（${failureCount}/${resumePollRetryLimit}）。`,
          })
          if (document.hidden) {
            retryWhenVisible = true
          } else {
            timer = window.setTimeout(() => void loadDetail(), retryDelay)
          }
          return
        }

        setIsRefreshing(false)
        const cachedDetail = latestDetailByIdRef.current.get(activeResumeId)
        if (cachedDetail) {
          setDetailState({ status: 'success', data: cachedDetail })
          setReadNotice({
            resumeId: activeResumeId,
            title: '自动重试已暂停',
            tone: 'error',
            message: `${message}。请使用“刷新状态”继续。`,
          })
        } else {
          setReadNotice(null)
          setDetailState({
            status: 'error',
            resumeId: activeResumeId,
            message,
          })
        }
      } finally {
        requestInFlight = false
      }
    }

    const handleVisibilityChange = () => {
      if (document.hidden) {
        const hadScheduledRetry =
          timer !== null && failureCount > 0 && failureCount <= resumePollRetryLimit
        clearPollTimer()
        if (hadScheduledRetry) retryWhenVisible = true
        return
      }
      if (retryWhenVisible) {
        retryWhenVisible = false
        void loadDetail()
        return
      }
      if (latestStatus && !isResumeTerminalStatus(latestStatus)) {
        void loadDetail()
      }
    }

    document.addEventListener('visibilitychange', handleVisibilityChange)
    void loadDetail()

    return () => {
      clearPollTimer()
      controller.abort()
      document.removeEventListener('visibilitychange', handleVisibilityChange)
    }
  }, [activeResumeId, canManage, isDeleting, isSessionTransitionPending, refreshVersion])

  function openFilePicker() {
    if (isUploadFormLocked || !canManage) return
    fileInputRef.current?.click()
  }

  function handleHeroClick(event: MouseEvent<HTMLDivElement>) {
    if (selectedFile || isUploadFormLocked) return
    const target = event.target
    if (
      target instanceof Element
      && target.closest('button, input, .resume-open-form, .rw-feedback')
    ) return
    openFilePicker()
  }

  function openResumeIdForm() {
    if (isUploadFormLocked) return
    setIsOpenByIdVisible(true)
    setResumeIdInputError(null)
  }

  function closeResumeIdForm() {
    restoreResumeIdToggleFocusRef.current = true
    setIsOpenByIdVisible(false)
    setResumeIdInputError(null)
  }

  function chooseFile(file: File | null, focusHeroSubmit = false) {
    if (uploadAbortRef.current || isDeleting || isSessionTransitionPending) return
    focusHeroSubmitAfterPickRef.current = false
    setUploadNotice(null)
    if (!file) {
      setSelectedFile(null)
      setUploadState({ status: 'idle' })
      if (fileInputRef.current) fileInputRef.current.value = ''
      return
    }

    setDeletedNotice(null)
    const error = getResumeFileError(file)
    if (error) {
      setSelectedFile(null)
      setUploadState({ status: 'error', message: error })
      if (fileInputRef.current) fileInputRef.current.value = ''
      return
    }

    if (!activeResumeId && focusHeroSubmit) {
      focusHeroSubmitAfterPickRef.current = true
    }
    setSelectedFile(file)
    setUploadState({ status: 'idle' })
  }

  function handleDragEnter(event: DragEvent<HTMLElement>) {
    if (!isFileDrag(event.dataTransfer)) return
    event.preventDefault()
    if (isUploadFormLocked) return
    setDragContextAtStart(dragContext)
  }

  function handleDragOver(event: DragEvent<HTMLElement>) {
    if (!isFileDrag(event.dataTransfer)) return
    event.preventDefault()
    event.dataTransfer.dropEffect = isUploadFormLocked ? 'none' : 'copy'
  }

  function handleDragLeave(event: DragEvent<HTMLElement>) {
    const relatedTarget = event.relatedTarget
    if (!(relatedTarget instanceof Node) || !event.currentTarget.contains(relatedTarget)) {
      setDragContextAtStart(null)
    }
  }

  function handleDrop(event: DragEvent<HTMLElement>) {
    if (!isFileDrag(event.dataTransfer)) return
    event.preventDefault()
    setDragContextAtStart(null)
    if (isUploadFormLocked) return
    const file = event.dataTransfer.files[0]
    if (!file) return
    chooseFile(file)
  }

  async function handleUpload(event: FormEvent<HTMLFormElement>) {
    event.preventDefault()
    if (
      !selectedFile ||
      uploadState.status === 'submitting' ||
      uploadAbortRef.current ||
      isDeleting ||
      isSessionTransitionPending ||
      !canManage
    ) return

    const controller = new AbortController()
    uploadAbortRef.current = controller
    setDragContextAtStart(null)
    setUploadState({ status: 'submitting' })
    setUploadNotice(null)
    setDeletedNotice(null)
    setDeleteError(null)
    onUploadPendingChange?.(true)

    try {
      const accepted = await parseResume(
        selectedFile,
        skillReviewMode,
        controller.signal,
      )
      setUploadState({ status: 'idle' })
      setUploadNotice({
        resumeId: accepted.resume_id,
        message: `“${accepted.file_name}”已进入解析队列。`,
      })
      setSelectedFile(null)
      setReviewModeOpenFor(null)
      setIsOpenByIdVisible(false)
      setResumeIdDraft(null)
      if (fileInputRef.current) fileInputRef.current.value = ''
      setDetailState({
        status: 'success',
        data: {
          ...accepted,
          candidate_profile: null,
          warnings: [],
          failure: null,
        },
      })
      focusResultAfterUploadRef.current = true
      onResumeSelected(accepted.resume_id)
    } catch (error) {
      if (controller.signal.aborted) return
      setUploadState({ status: 'error', message: getResumeErrorMessage(error) })
    } finally {
      if (uploadAbortRef.current === controller) {
        uploadAbortRef.current = null
        onUploadPendingChange?.(false)
      }
    }
  }

  function handleOpenResume(event: FormEvent<HTMLFormElement>) {
    event.preventDefault()
    if (isDeleting || isSessionTransitionPending) return
    const resumeId = resumeIdInput.trim()
    if (!resumeId) {
      setResumeIdInputError({
        resumeId: activeResumeId,
        message: '请输入简历解析编号',
      })
      return
    }
    setResumeIdInputError(null)
    setDragContextAtStart(null)
    setReviewModeOpenFor(null)
    setUploadNotice(null)
    setDeletedNotice(null)
    setDeleteError(null)
    setIsOpenByIdVisible(false)
    setResumeIdDraft(null)
    setDetailState({ status: 'loading', resumeId })
    if (!activeResumeId) focusResultAfterUploadRef.current = true
    onResumeSelected(resumeId)
  }

  function openDeleteDialog(detail: ResumeDetail) {
    if (isDeleting || isUploadFormLocked) return
    setDeleteError(null)
    setPendingDelete(detail)
  }

  function closeDeleteDialog() {
    if (isDeleting) return
    const deletedResumeId = pendingDelete?.resume_id
    setDeleteError(null)
    setPendingDelete(null)
    if (deletedResumeId === activeResumeIdRef.current) {
      window.requestAnimationFrame(() => {
        if (deleteButtonRef.current?.isConnected) {
          deleteButtonRef.current.focus()
          return
        }
        moreMenuButtonRef.current?.focus()
      })
    }
  }

  async function handleDelete(detail: ResumeDetail) {
    if (uploadAbortRef.current || deleteAbortRef.current || isSessionTransitionPending) return
    if (isDeleting) return

    const controller = new AbortController()
    deleteAbortRef.current = controller
    setDragContextAtStart(null)
    setIsDeleting(true)
    setDeleteError(null)

    try {
      await deleteResume(detail.resume_id, controller.signal)
      const isCurrentResume = activeResumeIdRef.current === detail.resume_id
      if (isCurrentResume) {
        setDetailState({ status: 'idle' })
        setResumeIdDraft(null)
        focusIntakeAfterDeleteRef.current = true
      }
      if (isCurrentResume || activeResumeIdRef.current === null) {
        setDeletedNotice({
          resumeId: null,
          message: `“${detail.file_name}”及其解析结果已永久删除。`,
        })
      }
      latestDetailByIdRef.current.delete(detail.resume_id)
      setPendingDelete(null)
      if (isCurrentResume) onResumeClosed()
    } catch (error) {
      if (controller.signal.aborted) return
      setDeleteError(getResumeErrorMessage(error))
    } finally {
      if (deleteAbortRef.current === controller) {
        deleteAbortRef.current = null
        setIsDeleting(false)
      }
    }
  }

  function renderFileInput(helpId: string) {
    return (
      <input
        ref={fileInputRef}
        id="resume-file"
        className="resume-file-input"
        type="file"
        accept=".pdf,.docx,.txt,.md"
        aria-label="选择简历文件"
        aria-describedby={helpId}
        tabIndex={-1}
        disabled={isUploadFormLocked}
        onChange={(event) => {
          const file = event.target.files?.item(0) ?? null
          chooseFile(file, Boolean(file))
        }}
      />
    )
  }

  function renderSelectedFile(restoreHeroFocus = false) {
    if (!selectedFile) return null
    return (
      <div
        className="resume-selected-file"
        role="status"
        aria-live="polite"
        aria-atomic="true"
      >
        <FileCheck2 size={18} aria-hidden="true" />
        <span>
          <strong>{selectedFile.name}</strong>
          <small>{formatFileSize(selectedFile.size)}</small>
        </span>
        <button
          type="button"
          aria-label="移除已选文件"
          title="移除已选文件"
          disabled={isUploadFormLocked}
          onClick={() => {
            if (restoreHeroFocus) focusHeroPickAfterRemoveRef.current = true
            chooseFile(null)
          }}
        >
          <X size={16} aria-hidden="true" />
        </button>
      </div>
    )
  }

  function renderReviewMode() {
    return (
      <fieldset className="resume-review-mode">
        <legend>新技能处理</legend>
        <label>
          <input
            type="radio"
            name="skill_review_mode"
            value="manual"
            ref={skillReviewMode === 'manual' ? reviewModeInputRef : undefined}
            checked={skillReviewMode === 'manual'}
            disabled={isUploadFormLocked}
            onChange={() => setSkillReviewMode('manual')}
          />
          <span>
            <strong>人工复核</strong>
            <small>服务端会保留待审核候选；当前页只展示状态，推荐。</small>
          </span>
        </label>
        <label>
          <input
            type="radio"
            name="skill_review_mode"
            value="skip"
            ref={skillReviewMode === 'skip' ? reviewModeInputRef : undefined}
            checked={skillReviewMode === 'skip'}
            disabled={isUploadFormLocked}
            onChange={() => setSkillReviewMode('skip')}
          />
          <span>
            <strong>仅解析</strong>
            <small>跳过新技能候选的人工复核流程。</small>
          </span>
        </label>
      </fieldset>
    )
  }

  function renderReviewToggle() {
    const isSkip = skillReviewMode === 'skip'
    return (
      <p className="resume-hero__opts" aria-live="polite">
        {isSkip
          ? '本次解析将跳过新技能的人工复核'
          : '新技能默认保留为待人工复核候选'}
        <span aria-hidden="true"> · </span>
        <button
          className="resume-hero__text"
          type="button"
          disabled={isUploadFormLocked}
          onClick={() => setSkillReviewMode(isSkip ? 'manual' : 'skip')}
        >
          {isSkip ? '改回人工复核' : '改为仅解析'}
        </button>
      </p>
    )
  }

  function renderUploadError() {
    return uploadState.status === 'error'
      ? <p className="resume-form-error" role="alert">{uploadState.message}</p>
      : null
  }

  function renderUploadSubmit(isTemporarilyDisabled = false) {
    return (
      <button
        className={`rw-button rw-button--primary resume-upload-submit${uploadState.status === 'submitting' ? ' is-busy' : ''}`}
        type="submit"
        disabled={!selectedFile || isUploadFormLocked || isTemporarilyDisabled}
        aria-busy={uploadState.status === 'submitting' || undefined}
      >
        {uploadState.status === 'submitting'
          ? (
              <LoaderCircle
                className="resume-operation-spinner"
                size={16}
                aria-hidden="true"
              />
            )
          : <UploadCloud size={16} aria-hidden="true" />}
        {uploadState.status === 'submitting' ? '正在上传……' : '开始解析'}
      </button>
    )
  }

  function renderPrivacyNote() {
    return (
      <div className="resume-privacy-note">
        <ShieldCheck size={16} aria-hidden="true" />
        <p>简历可能包含个人信息。仅上传已获授权的文件，原文件和结果会保存在当前工作区。</p>
      </div>
    )
  }

  function renderResultUploadArea() {
    return (
      <>
        <form
          className="resume-side-upload"
          aria-busy={uploadState.status === 'submitting' || undefined}
          onSubmit={handleUpload}
        >
          {renderFileInput('resume-side-file-help')}
          {!selectedFile && (
            <button
              className="rw-button resume-side-upload__pick"
              type="button"
              aria-describedby="resume-side-file-help"
              disabled={isUploadFormLocked}
              onClick={openFilePicker}
            >
              <UploadCloud size={15} aria-hidden="true" />
              选择文件
            </button>
          )}
          <p
            id="resume-side-file-help"
            className={selectedFile ? 'sr-only' : 'resume-side-upload__hint'}
          >
            或把文件拖到页面任意位置。
          </p>

          {renderSelectedFile()}
          {renderUploadError()}
          {selectedFile && renderUploadSubmit()}

          {reviewModeOpenFor === activeResumeId
            ? renderReviewMode()
            : (
                <div className="resume-review-summary">
                  <span>
                    新技能处理
                    <strong>{resumeSkillReviewModeLabels[skillReviewMode]}</strong>
                  </span>
                  <button
                    className="rw-button rw-button--quiet"
                    type="button"
                    disabled={isUploadFormLocked}
                    onClick={() => {
                      setReviewModeOpenFor(activeResumeId)
                      window.requestAnimationFrame(() => {
                        reviewModeInputRef.current?.focus()
                      })
                    }}
                  >
                    更改
                  </button>
                </div>
              )}
        </form>
        {renderPrivacyNote()}
      </>
    )
  }

  function renderOpenResumeForm({ compact = false }: { compact?: boolean } = {}) {
    const describedBy = visibleResumeIdInputError
      ? 'resume-id-help resume-id-error'
      : 'resume-id-help'
    return (
      <form
        className="resume-open-form"
        onSubmit={handleOpenResume}
        onKeyDown={(event) => {
          if (!compact || event.key !== 'Escape') return
          event.preventDefault()
          closeResumeIdForm()
        }}
      >
        <label className={compact ? 'sr-only' : undefined} htmlFor="resume-id-input">
          已有解析编号
        </label>
        <p className={compact ? 'sr-only' : undefined} id="resume-id-help">
          当前不提供历史列表，请使用上传后获得的解析编号。
        </p>
        <div>
          <input
            ref={resumeIdInputRef}
            id="resume-id-input"
            value={resumeIdInput}
            placeholder="resume_..."
            spellCheck={false}
            aria-invalid={visibleResumeIdInputError ? true : undefined}
            aria-describedby={describedBy}
            disabled={isUploadFormLocked}
            onChange={(event) => {
              setResumeIdDraft({
                routeResumeId: activeResumeId,
                value: event.target.value,
              })
              setResumeIdInputError(null)
            }}
          />
          <button
            className="rw-button"
            type="submit"
            disabled={isUploadFormLocked}
          >
            打开结果
          </button>
          {compact && (
            <button
              className="resume-hero__idclose"
              type="button"
              aria-label="收起已有编号输入"
              disabled={isUploadFormLocked}
              onClick={closeResumeIdForm}
            >
              <X size={15} aria-hidden="true" />
            </button>
          )}
        </div>
        {visibleResumeIdInputError && (
          <span id="resume-id-error" className="resume-form-error" role="alert">
            {visibleResumeIdInputError}
          </span>
        )}
      </form>
    )
  }

  return (
    <section className="resource-page resumes-page" aria-labelledby="resumes-heading">
      {!canManage && (
        <ResourcePageHeader
          icon={FileUser}
          headingId="resumes-heading"
          eyebrow="Resume evidence"
          title="简历解析"
          description="上传已获授权的简历，查看结构化经历、技能映射和可追溯证据。"
          context={<span>PDF · DOCX · TXT · MD</span>}
        />
      )}

      {!canManage ? (
        <ResourceFeedback tone="notice" title="当前角色没有简历管理权限">
          简历包含个人信息。只有工作区所有者、管理员和数据管理员可以上传、查询或删除。
        </ResourceFeedback>
      ) : (
        <>
          {!activeResumeId ? (
            <div
              ref={intakeRef}
              className={`resume-hero${isHeroDragging ? ' is-dragging' : ''}`}
              tabIndex={-1}
              role="region"
              aria-label="简历上传"
              aria-disabled={isUploadFormLocked || undefined}
              onDragEnter={handleDragEnter}
              onDragOver={handleDragOver}
              onDragLeave={handleDragLeave}
              onDrop={handleDrop}
              onClick={handleHeroClick}
            >
              <header className="resume-hero__topline">
                <h1 id="resumes-heading">简历解析</h1>
                <span className="resume-hero__formats">PDF · DOCX · TXT · MD</span>
                {isOpenByIdVisible ? renderOpenResumeForm({ compact: true }) : (
                  <button
                    ref={resumeIdToggleRef}
                    className="resume-hero__idtoggle"
                    type="button"
                    aria-label="打开已有编号"
                    disabled={isUploadFormLocked}
                    onClick={openResumeIdForm}
                  >
                    <ListRestart size={15} aria-hidden="true" />
                    <span>打开已有编号</span>
                  </button>
                )}
              </header>

              {visibleDeletedNotice && (
                <ResourceFeedback tone="success" title="简历已删除">
                  {visibleDeletedNotice}
                </ResourceFeedback>
              )}

              <form
                className="resume-hero__stage"
                aria-busy={uploadState.status === 'submitting' || undefined}
                onSubmit={handleUpload}
              >
                {renderFileInput('resume-hero-meta')}

                {selectedFile && !isHeroDragging
                  ? renderSelectedFile(true)
                  : (
                      <span className="resume-hero__mark">
                        <ResumeHeroMark isDragging={isHeroDragging} />
                      </span>
                    )}

                <p className="resume-hero__lead">{heroLead}</p>
                <p className="resume-hero__sub">{heroSub}</p>

                <div className="resume-hero__actions">
                  {selectedFile
                    ? renderUploadSubmit(isHeroDragging)
                    : (
                    <button
                      className="resume-hero__pick"
                      type="button"
                      disabled={isUploadFormLocked || isHeroDragging}
                      onClick={openFilePicker}
                    >
                      选择文件
                    </button>
                    )}
                  {selectedFile ? (
                    <button
                      className="resume-hero__text"
                      type="button"
                      disabled={isUploadFormLocked || isHeroDragging}
                      onClick={openFilePicker}
                    >
                      换一个文件
                    </button>
                  ) : (
                    <span className="resume-hero__aside">或把文件拖到页面任意位置</span>
                  )}
                </div>

                {renderUploadError()}
                <p className="resume-hero__meta" id="resume-hero-meta">
                  PDF · DOCX · TXT · MD，文本文件需使用 UTF-8；仅上传已获授权的文件，原文件与结果保存在当前工作区。
                </p>
                {renderReviewToggle()}
              </form>
            </div>
          ) : visibleDetailState ? (
            <div
              className={`resume-result-workspace${isDragging && !isUploadFormLocked ? ' is-dragging' : ''}`}
              onDragEnter={handleDragEnter}
              onDragOver={handleDragOver}
              onDragLeave={handleDragLeave}
              onDrop={handleDrop}
            >
              {isDragging && !isUploadFormLocked && (
                <div className="resume-drop-overlay" aria-hidden="true">
                  松开以上传新简历
                </div>
              )}

              <section
                ref={resultPanelRef}
                className="resume-result-panel"
                aria-label="简历解析结果"
                aria-busy={
                  visibleDetailState.status === 'loading' || isRefreshing || undefined
                }
                tabIndex={-1}
              >
                <ResumeResult
                  state={visibleDetailState}
                  uploadNotice={visibleUploadNotice}
                  readNotice={visibleReadNotice}
                  uploadArea={renderResultUploadArea()}
                  openResumeArea={(
                    <details key={activeResumeId} className="resume-open-form-disclosure">
                      <summary>
                        用编号打开其他结果
                        <ChevronDown size={15} aria-hidden="true" />
                      </summary>
                      {renderOpenResumeForm()}
                    </details>
                  )}
                  isDeleting={isDeleting}
                  isUploadPending={
                    uploadState.status === 'submitting' || isSessionTransitionPending
                  }
                  isRefreshing={isRefreshing}
                  refreshButtonRef={refreshButtonRef}
                  moreMenuButtonRef={moreMenuButtonRef}
                  deleteButtonRef={deleteButtonRef}
                  onRefresh={() => {
                    restoreRefreshFocusRef.current =
                      document.activeElement === refreshButtonRef.current
                    setReadNotice(null)
                    setIsRefreshing(true)
                    setRefreshVersion((version) => version + 1)
                  }}
                  onDelete={openDeleteDialog}
                  onStartMatch={onStartMatch}
                  onOpenSkillReviews={onOpenSkillReviews}
                />
              </section>
            </div>
          ) : null}

          {visiblePendingDelete && (
            <ResumeDeleteDialog
              detail={visiblePendingDelete}
              isDeleting={isDeleting}
              error={deleteError}
              onCancel={closeDeleteDialog}
              onConfirm={() => void handleDelete(visiblePendingDelete)}
            />
          )}
        </>
      )}
    </section>
  )
}
