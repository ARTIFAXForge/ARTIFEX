import {
  Archive,
  ArrowLeft,
  ArrowRight,
  BriefcaseBusiness,
  Check,
  ChevronLeft,
  ChevronRight,
  CircleAlert,
  Clock3,
  FileSearch,
  FileText,
  Info,
  Layers3,
  ListFilter,
  LoaderCircle,
  PanelRightClose,
  PanelRightOpen,
  Plus,
  RefreshCw,
  RotateCcw,
  Search,
  Sparkles,
  Trash2,
  Upload,
  X,
} from 'lucide-react'
import {
  useCallback,
  useEffect,
  useMemo,
  useRef,
  useState,
  type DragEvent,
  type FormEvent,
  type ReactNode,
} from 'react'
import { ApiRequestError } from '../../api/client.ts'
import type { DevelopmentPlanView } from '../../components/navigation/workspaceLocation.ts'
import type { JobDetail, JobSummary } from '../jobs/api.ts'
import {
  archiveMatch,
  archiveResume,
  createLearningPath,
  createMatch,
  createRecommendation,
  deleteResume,
  getJob,
  getLearningPath,
  getMatch,
  getMatchLearningPath,
  getMatchRecommendation,
  getMatches,
  getPublishedJobs,
  getRecommendation,
  getResume,
  getResumes,
  parseResume,
  unarchiveMatch,
  unarchiveResume,
} from './api.ts'
import type {
  ArtifactView,
  CandidateResumeSkill,
  CandidateSkillInput,
  CreateLearningPathInput,
  CreateRecommendationInput,
  EvidenceMatchReport,
  GrowthDimension,
  InterviewRecommendation,
  LearningPath,
  LearningPhaseType,
  MatchDetail,
  MatchListItem,
  MatchStatus,
  Recommendation,
  RequirementAssessment,
  ResumeDetail,
  ResumeParseStatus,
  ResumeSummary,
} from './types.ts'
import './CandidateWorkflowPage.css'

type CandidateWorkflowPageProps = {
  surface: 'resumes' | 'matching'
  initialResumeId?: string
  initialMatchId?: string
  initialNewAnalysis?: boolean
  initialRecommendationId?: string
  initialLearningPathId?: string
  initialDevelopmentView?: DevelopmentPlanView
  canManageResumes?: boolean
  canAnalyze?: boolean
  isSessionTransitionPending?: boolean
  onResumeSelected: (resumeId: string) => void
  onResumeClosed: () => void
  onStartMatch: (resumeId?: string) => void
  onUploadPendingChange?: (pending: boolean) => void
  onMatchSelected: (matchId: string) => void
  onMatchClosed: () => void
  onOpenResume?: (resumeId: string) => void
  onOpenArtifact?: (view: ArtifactView, artifactId: string) => void
  onOpenMatch?: (matchId: string) => void
  onStartMatching?: () => void
  onViewChange?: (view: DevelopmentPlanView) => void
}

type MobilePane = 'records' | 'work' | 'inspector'
type ResumeDisposition = 'unknown' | 'active' | 'archived'
type MatchWorkspaceView = 'diagnosis' | 'recommendations' | 'learning-path'

const inspectorCollapsedStorageKey =
  'artifex.candidate-workflow.inspector-collapsed.v1'

function readInspectorCollapsedPreference(): boolean {
  if (typeof window === 'undefined') return false
  try {
    return window.localStorage.getItem(inspectorCollapsedStorageKey) === 'true'
  } catch {
    return false
  }
}

function writeInspectorCollapsedPreference(collapsed: boolean): void {
  if (typeof window === 'undefined') return
  try {
    if (collapsed) {
      window.localStorage.setItem(inspectorCollapsedStorageKey, 'true')
    } else {
      window.localStorage.removeItem(inspectorCollapsedStorageKey)
    }
  } catch {
    // Local display preferences are optional and never affect business state.
  }
}

const terminalResumeStatuses = new Set<ResumeParseStatus>([
  'succeeded',
  'failed',
  'cancelled',
])

const activeMatchStatuses = new Set<MatchStatus>(['pending', 'running'])

const statusLabels: Record<ResumeParseStatus | MatchStatus, string> = {
  pending: '排队中',
  running: '处理中',
  succeeded: '已完成',
  failed: '失败',
  cancelled: '已取消',
}

function formatDate(value: string | null | undefined): string {
  if (!value) return '暂无时间'
  const date = new Date(value)
  if (Number.isNaN(date.getTime())) return value
  return new Intl.DateTimeFormat('zh-CN', {
    month: '2-digit',
    day: '2-digit',
    hour: '2-digit',
    minute: '2-digit',
    hour12: false,
  }).format(date)
}

function formatScore(value: number | null | undefined): string {
  if (typeof value !== 'number' || !Number.isFinite(value)) return '暂无'
  return `${Math.round(value * 100)}%`
}

function formatPercent(value: number | null | undefined): string {
  if (typeof value !== 'number' || !Number.isFinite(value)) return '暂无'
  return `${Math.round(value * 100)}%`
}

function formatMonths(value: number | null | undefined): string {
  if (typeof value !== 'number' || !Number.isFinite(value)) return '未提供'
  if (value < 12) return `${value} 个月`
  const years = Math.floor(value / 12)
  const months = value % 12
  return months ? `${years} 年 ${months} 个月` : `${years} 年`
}

function shortId(value: string): string {
  return value.length > 18 ? `${value.slice(0, 8)}…${value.slice(-6)}` : value
}

function errorText(error: unknown): string {
  if (error instanceof ApiRequestError) {
    return error.message || `${error.code}（${error.status}）`
  }
  if (error instanceof Error) return error.message
  return '服务暂时不可用，请稍后重试。'
}

function isAbortError(error: unknown): boolean {
  return error instanceof DOMException && error.name === 'AbortError'
}

function statusTone(status: ResumeParseStatus | MatchStatus): string {
  if (status === 'succeeded') return 'success'
  if (status === 'failed') return 'danger'
  if (status === 'running') return 'warning'
  return 'muted'
}

function StatusBadge({ status }: { status: ResumeParseStatus | MatchStatus }) {
  return (
    <span className={`cw-status cw-status--${statusTone(status)}`}>
      <span className="cw-status__dot" aria-hidden="true" />
      {statusLabels[status]}
    </span>
  )
}

function Button({
  children,
  variant = 'secondary',
  type = 'button',
  disabled = false,
  onClick,
  title,
}: {
  children: ReactNode
  variant?: 'primary' | 'secondary' | 'quiet' | 'danger'
  type?: 'button' | 'submit'
  disabled?: boolean
  onClick?: () => void
  title?: string
}) {
  return (
    <button
      className={`cw-button cw-button--${variant}`}
      type={type}
      disabled={disabled}
      onClick={onClick}
      title={title}
    >
      {children}
    </button>
  )
}

function LoadingLine({ label }: { label: string }) {
  return (
    <div className="cw-loading" role="status">
      <LoaderCircle className="cw-spin" size={15} aria-hidden="true" />
      <span>{label}</span>
    </div>
  )
}

function Notice({
  children,
  tone = 'neutral',
  action,
}: {
  children: ReactNode
  tone?: 'neutral' | 'warning' | 'danger' | 'success'
  action?: ReactNode
}) {
  return (
    <div className={`cw-notice cw-notice--${tone}`} role={tone === 'danger' ? 'alert' : 'status'}>
      <span className="cw-notice__icon" aria-hidden="true">
        {tone === 'danger' || tone === 'warning' ? <CircleAlert size={14} /> : <Info size={14} />}
      </span>
      <div className="cw-notice__body">{children}</div>
      {action ? <div className="cw-notice__action">{action}</div> : null}
    </div>
  )
}

function EmptyPanel({
  icon,
  title,
  description,
  action,
}: {
  icon?: ReactNode
  title: string
  description: string
  action?: ReactNode
}) {
  return (
    <div className="cw-empty">
      <span className="cw-empty__icon" aria-hidden="true">{icon ?? <Layers3 size={18} />}</span>
      <h2>{title}</h2>
      <p>{description}</p>
      {action}
    </div>
  )
}

function CandidateWorkspaceFrame({
  records,
  children,
  inspector,
  status,
  mobilePane,
  onMobilePaneChange,
}: {
  records: ReactNode
  children: ReactNode
  inspector: ReactNode
  status: ReactNode
  mobilePane: MobilePane
  onMobilePaneChange: (pane: MobilePane) => void
}) {
  const [inspectorCollapsed, setInspectorCollapsed] = useState(
    readInspectorCollapsedPreference,
  )

  useEffect(() => {
    writeInspectorCollapsedPreference(inspectorCollapsed)
  }, [inspectorCollapsed])

  const toggleInspector = () => {
    setInspectorCollapsed((current) => !current)
  }

  const inspectorToggleLabel = inspectorCollapsed
    ? '展开详情检查器'
    : '收起详情检查器'

  return (
    <div
      className="cw-workbench"
      data-mobile-pane={mobilePane}
      data-inspector-collapsed={inspectorCollapsed ? 'true' : 'false'}
    >
      <nav className="cw-mobile-switch" aria-label="工作区面板">
        <button type="button" className={mobilePane === 'records' ? 'is-active' : undefined} onClick={() => onMobilePaneChange('records')}><ListFilter size={15} />记录</button>
        <button type="button" className={mobilePane === 'work' ? 'is-active' : undefined} onClick={() => onMobilePaneChange('work')}><Layers3 size={15} />工作区</button>
        <button type="button" className={mobilePane === 'inspector' ? 'is-active' : undefined} onClick={() => onMobilePaneChange('inspector')}><PanelRightOpen size={15} />检查器</button>
      </nav>
      <aside className="cw-record-rail" aria-label="记录列表">{records}</aside>
      <main className="cw-canvas">{children}</main>
      <aside className="cw-inspector" aria-label="详情检查器">
        <button
          type="button"
          className="cw-inspector-toggle"
          aria-controls="candidate-workflow-inspector-content"
          aria-expanded={!inspectorCollapsed}
          aria-label={inspectorToggleLabel}
          title={inspectorToggleLabel}
          onClick={toggleInspector}
        >
          {inspectorCollapsed ? (
            <PanelRightOpen size={16} />
          ) : (
            <PanelRightClose size={16} />
          )}
        </button>
        <div
          id="candidate-workflow-inspector-content"
          className="cw-inspector-content"
        >
          {inspector}
        </div>
        {inspectorCollapsed ? (
          <span className="cw-inspector-collapsed-label" aria-hidden="true">
            检查器
          </span>
        ) : null}
      </aside>
      <footer className="cw-statusbar">{status}</footer>
    </div>
  )
}

function RailHeader({
  eyebrow,
  title,
  count,
  action,
}: {
  eyebrow: string
  title: string
  count: number | null
  action: ReactNode
}) {
  return (
    <div className="cw-rail-header">
      <span>{eyebrow}</span>
      <div><h1>{title}</h1><small>{count === null ? '正在读取' : `${count} 条`}</small></div>
      {action}
    </div>
  )
}

function InspectorHeader({ eyebrow, title }: { eyebrow: string; title: string }) {
  return <header className="cw-inspector-header"><span>{eyebrow}</span><h2>{title}</h2></header>
}

function SegmentedTabs<T extends string>({
  value,
  items,
  onChange,
  label,
}: {
  value: T
  items: Array<{ value: T; label: string }>
  onChange: (value: T) => void
  label: string
}) {
  return (
    <div className="cw-tabs" role="tablist" aria-label={label}>
      {items.map((item) => (
        <button key={item.value} type="button" role="tab" aria-selected={value === item.value} className={value === item.value ? 'is-active' : undefined} onClick={() => onChange(item.value)}>{item.label}</button>
      ))}
    </div>
  )
}

function RecordPager({ page, hasNext, onChange }: { page: number; hasNext: boolean; onChange: (page: number) => void }) {
  if (page === 1 && !hasNext) return null
  return (
    <div className="cw-rail-pager">
      <button type="button" disabled={page <= 1} onClick={() => onChange(page - 1)} aria-label="上一页"><ChevronLeft size={14} /></button>
      <span>第 {page} 页</span>
      <button type="button" disabled={!hasNext} onClick={() => onChange(page + 1)} aria-label="下一页"><ChevronRight size={14} /></button>
    </div>
  )
}

function ResumeWorkspace({
  initialResumeId,
  canManageResumes,
  canAnalyze,
  isSessionTransitionPending,
  onResumeSelected,
  onResumeClosed,
  onStartMatch,
  onUploadPendingChange,
}: {
  initialResumeId?: string
  canManageResumes: boolean
  canAnalyze: boolean
  isSessionTransitionPending: boolean
  onResumeSelected: (resumeId: string) => void
  onResumeClosed: () => void
  onStartMatch: (resumeId?: string) => void
  onUploadPendingChange?: (pending: boolean) => void
}) {
  const [mobilePane, setMobilePane] = useState<MobilePane>('work')
  const [view, setView] = useState<'upload' | 'detail' | 'empty'>(initialResumeId ? 'detail' : 'upload')
  const [items, setItems] = useState<ResumeSummary[]>([])
  const [page, setPage] = useState(1)
  const [total, setTotal] = useState<number | null>(null)
  const [hasNext, setHasNext] = useState(false)
  const [keyword, setKeyword] = useState('')
  const [statusFilter, setStatusFilter] = useState<ResumeParseStatus | ''>('')
  const [listLoading, setListLoading] = useState(true)
  const [listError, setListError] = useState<unknown>(null)
  const [listVersion, setListVersion] = useState(0)
  const [detail, setDetail] = useState<ResumeDetail | null>(null)
  const [detailLoading, setDetailLoading] = useState(Boolean(initialResumeId))
  const [detailError, setDetailError] = useState<unknown>(null)
  const [detailVersion, setDetailVersion] = useState(0)
  const [selectedSkillId, setSelectedSkillId] = useState<string | null>(null)
  const [inspectorTab, setInspectorTab] = useState<'evidence' | 'structure' | 'file'>('evidence')
  const [disposition, setDisposition] = useState<ResumeDisposition>('unknown')
  const [mutation, setMutation] = useState<'archive' | 'restore' | 'delete' | null>(null)
  const [confirmDelete, setConfirmDelete] = useState(false)

  useEffect(() => {
    if (!initialResumeId) return
    const timer = window.setTimeout(() => {
      setView('detail')
      setDisposition('unknown')
      setConfirmDelete(false)
    }, 0)
    return () => window.clearTimeout(timer)
  }, [initialResumeId])

  useEffect(() => {
    const controller = new AbortController()
    const timer = window.setTimeout(() => {
      setListLoading(true)
      setListError(null)
      void getResumes({ page, pageSize: 30, keyword, status: statusFilter || undefined, signal: controller.signal })
        .then((result) => {
          setItems(result.items)
          setTotal(result.total)
          setHasNext(result.has_next)
        })
        .catch((error) => { if (!isAbortError(error)) setListError(error) })
        .finally(() => { if (!controller.signal.aborted) setListLoading(false) })
    }, 220)
    return () => { window.clearTimeout(timer); controller.abort() }
  }, [keyword, listVersion, page, statusFilter])

  useEffect(() => {
    if (!initialResumeId) {
      const timer = window.setTimeout(() => {
        setDetail(null)
        setDetailError(null)
        setDetailLoading(false)
      }, 0)
      return () => window.clearTimeout(timer)
    }
    let cancelled = false
    let pollTimer: number | undefined
    const controller = new AbortController()
    async function load() {
      setDetailLoading(true)
      setDetailError(null)
      try {
        const result = await getResume(initialResumeId as string, controller.signal)
        if (cancelled) return
        setDetail(result)
        setSelectedSkillId((current) => {
          if (current && result.candidate_profile?.skills.some((skill) => (skill.resume_skill_id ?? skill.skill_name) === current)) return current
          return result.candidate_profile?.skills[0]?.resume_skill_id ?? result.candidate_profile?.skills[0]?.skill_name ?? null
        })
        if (!terminalResumeStatuses.has(result.parse_status)) pollTimer = window.setTimeout(load, 1600)
      } catch (error) {
        if (!cancelled && !isAbortError(error)) setDetailError(error)
      } finally {
        if (!cancelled) setDetailLoading(false)
      }
    }
    void load()
    return () => { cancelled = true; controller.abort(); if (pollTimer) window.clearTimeout(pollTimer) }
  }, [detailVersion, initialResumeId])

  const selectedSkill = useMemo(() => {
    const skills = detail?.candidate_profile?.skills ?? []
    return skills.find((skill) => (skill.resume_skill_id ?? skill.skill_name) === selectedSkillId) ?? skills[0] ?? null
  }, [detail, selectedSkillId])

  const selectResume = useCallback((resumeId: string) => {
    setView('detail')
    setMobilePane('work')
    onResumeSelected(resumeId)
  }, [onResumeSelected])

  const openUpload = useCallback(() => {
    setView('upload')
    setMobilePane('work')
    onResumeClosed()
  }, [onResumeClosed])

  const handleDisposition = useCallback(async (next: 'archive' | 'restore') => {
    if (!initialResumeId || mutation) return
    setMutation(next)
    setDetailError(null)
    try {
      if (next === 'archive') {
        await archiveResume(initialResumeId)
        setDisposition('archived')
      } else {
        await unarchiveResume(initialResumeId)
        setDisposition('active')
      }
      setListVersion((value) => value + 1)
    } catch (error) {
      setDetailError(error)
    } finally {
      setMutation(null)
    }
  }, [initialResumeId, mutation])

  const handleDelete = useCallback(async () => {
    if (!initialResumeId || mutation) return
    setMutation('delete')
    setDetailError(null)
    try {
      await deleteResume(initialResumeId)
      setConfirmDelete(false)
      setDetail(null)
      setView('upload')
      setListVersion((value) => value + 1)
      onResumeClosed()
    } catch (error) {
      setDetailError(error)
    } finally {
      setMutation(null)
    }
  }, [initialResumeId, mutation, onResumeClosed])

  const records = (
    <>
      <RailHeader eyebrow="候选人材料" title="解析记录" count={total} action={<button type="button" className="cw-rail-add" onClick={openUpload} disabled={!canManageResumes}><Plus size={15} />上传</button>} />
      <div className="cw-rail-filters">
        <label className="cw-search-field"><Search size={14} aria-hidden="true" /><input value={keyword} onChange={(event) => { setKeyword(event.target.value); setPage(1) }} placeholder="文件名或编号" aria-label="搜索简历记录" /></label>
        <select value={statusFilter} onChange={(event) => { setStatusFilter(event.target.value as ResumeParseStatus | ''); setPage(1) }} aria-label="筛选解析状态">
          <option value="">全部状态</option><option value="pending">排队中</option><option value="running">处理中</option><option value="succeeded">已完成</option><option value="failed">失败</option><option value="cancelled">已取消</option>
        </select>
      </div>
      {listError ? <Notice tone="warning" action={<button type="button" onClick={() => setListVersion((value) => value + 1)}>重试</button>}>列表读取失败：{errorText(listError)}</Notice> : null}
      <div className="cw-record-list" aria-busy={listLoading || undefined}>
        {items.map((item) => (
          <button type="button" key={item.resume_id} className={`cw-record${initialResumeId === item.resume_id && view === 'detail' ? ' is-selected' : ''}`} onClick={() => selectResume(item.resume_id)}>
            <span className="cw-record__topline"><StatusBadge status={item.parse_status} /><time dateTime={item.updated_at}>{formatDate(item.updated_at)}</time></span>
            <strong>{item.file_name}</strong><code>{shortId(item.resume_id)}</code>
          </button>
        ))}
        {listLoading && !items.length ? <LoadingLine label="读取解析记录" /> : null}
        {!listLoading && !items.length && !listError ? <p className="cw-rail-empty">还没有符合条件的解析记录。</p> : null}
      </div>
      <RecordPager page={page} hasNext={hasNext} onChange={setPage} />
    </>
  )

  const canvas = view === 'upload' || !initialResumeId ? (
    <ResumeUploadCanvas canManageResumes={canManageResumes} isSessionTransitionPending={isSessionTransitionPending} onAccepted={(resumeId) => { setView('detail'); setListVersion((value) => value + 1); onResumeSelected(resumeId) }} onPendingChange={onUploadPendingChange} onCancel={() => { setView('empty'); onResumeClosed() }} />
  ) : detailError && !detail ? (
    <div className="cw-canvas-state"><EmptyPanel icon={<CircleAlert size={19} />} title="无法打开解析记录" description={errorText(detailError)} action={<Button onClick={() => setDetailVersion((value) => value + 1)}>重新读取</Button>} /></div>
  ) : detailLoading && !detail ? (
    <div className="cw-canvas-state"><LoadingLine label="读取解析结果" /></div>
  ) : detail ? (
    <ResumeDetailCanvas
      detail={detail} error={detailError} disposition={disposition} mutation={mutation} confirmDelete={confirmDelete} canManageResumes={canManageResumes} canAnalyze={canAnalyze} selectedSkillId={selectedSkillId}
      onSelectSkill={(skillId) => { setSelectedSkillId(skillId); setInspectorTab('evidence'); setMobilePane('inspector') }}
      onRefresh={() => setDetailVersion((value) => value + 1)} onArchive={() => void handleDisposition('archive')} onRestore={() => void handleDisposition('restore')} onRequestDelete={() => setConfirmDelete(true)} onCancelDelete={() => setConfirmDelete(false)} onDelete={() => void handleDelete()} onStartMatch={() => onStartMatch(detail.resume_id)}
    />
  ) : (
    <div className="cw-canvas-state"><EmptyPanel icon={<FileSearch size={19} />} title="选择一条解析记录" description="从左侧打开已有记录，或上传一份新简历开始解析。" action={<Button variant="primary" disabled={!canManageResumes} onClick={openUpload}><Upload size={14} />上传简历</Button>} /></div>
  )

  return (
    <CandidateWorkspaceFrame records={records} mobilePane={mobilePane} onMobilePaneChange={setMobilePane} inspector={<ResumeInspector detail={detail} selectedSkill={selectedSkill} tab={inspectorTab} disposition={disposition} mutation={mutation} canManageResumes={canManageResumes} onTabChange={setInspectorTab} onArchive={() => void handleDisposition('archive')} onRestore={() => void handleDisposition('restore')} />} status={<><span><span className="cw-live-dot" />真实 API · /resumes</span><span>{detail && !terminalResumeStatuses.has(detail.parse_status) ? '每 1.6 秒刷新当前状态' : '按服务端返回值展示'}</span></>}>
      {canvas}
    </CandidateWorkspaceFrame>
  )
}

function ResumeUploadCanvas({
  canManageResumes,
  isSessionTransitionPending,
  onAccepted,
  onPendingChange,
  onCancel,
}: {
  canManageResumes: boolean
  isSessionTransitionPending: boolean
  onAccepted: (resumeId: string) => void
  onPendingChange?: (pending: boolean) => void
  onCancel: () => void
}) {
  const inputRef = useRef<HTMLInputElement>(null)
  const [file, setFile] = useState<File | null>(null)
  const [dragging, setDragging] = useState(false)
  const [uploading, setUploading] = useState(false)
  const [error, setError] = useState<string | null>(null)

  function stageFile(nextFile: File | null) {
    setError(null)
    if (!nextFile) { setFile(null); return }
    if (nextFile.size > 10 * 1024 * 1024) { setFile(null); setError('文件超过 10 MB，服务端不会接受该文件。'); return }
    setFile(nextFile)
  }

  function handleDrop(event: DragEvent<HTMLDivElement>) {
    event.preventDefault(); setDragging(false); stageFile(event.dataTransfer.files[0] ?? null)
  }

  async function handleSubmit(event: FormEvent) {
    event.preventDefault()
    if (!file || !canManageResumes || uploading) return
    setUploading(true); setError(null); onPendingChange?.(true)
    try { const accepted = await parseResume(file); onAccepted(accepted.resume_id) }
    catch (nextError) { setError(errorText(nextError)) }
    finally { setUploading(false); onPendingChange?.(false) }
  }

  return (
    <form className="cw-upload" onSubmit={handleSubmit}>
      <header className="cw-canvas-header cw-canvas-header--upload"><div><span className="cw-eyebrow">新建解析</span><h1>上传一份简历</h1><p>文件会提交到真实解析接口，受理后自动进入状态跟踪。</p></div><button type="button" className="cw-icon-button" onClick={onCancel} aria-label="关闭上传"><X size={16} /></button></header>
      <div className={`cw-dropzone${dragging ? ' is-dragging' : ''}${file ? ' has-file' : ''}`} onDragEnter={(event) => { event.preventDefault(); setDragging(true) }} onDragOver={(event) => event.preventDefault()} onDragLeave={() => setDragging(false)} onDrop={handleDrop}>
        <input ref={inputRef} type="file" accept=".pdf,.docx,.txt,.md,.jpg,.jpeg,.png,.tif,.tiff,.webp" onChange={(event) => stageFile(event.target.files?.[0] ?? null)} aria-label="选择简历文件" />
        <span className="cw-dropzone__icon" aria-hidden="true"><Upload size={21} /></span>
        {file ? <><strong>{file.name}</strong><p>{Math.max(1, Math.round(file.size / 1024))} KB · 已在本地暂存，尚未上传</p><button type="button" onClick={() => inputRef.current?.click()}>更换文件</button></> : <><strong>拖放文件到这里，或点击选择</strong><p>PDF、DOCX、TXT、Markdown 与常见图片格式</p><button type="button" onClick={() => inputRef.current?.click()}>选择文件</button></>}
        <small>单个文件不超过 10 MB</small>
      </div>
      {error ? <Notice tone="danger">{error}</Notice> : null}
      <section className="cw-upload-notes" aria-label="解析说明">
        <div><span>01</span><strong>解析会做什么</strong><p>提取候选人结构、技能、证据文本与技能映射。</p></div>
        <div><span>02</span><strong>扫描件</strong><p>图片与扫描 PDF 由服务端识别，准确度取决于原始清晰度。</p></div>
        <div><span>03</span><strong>个人数据</strong><p>文件直接进入当前工作区，不在浏览器端生成虚构预览。</p></div>
        <div><span>04</span><strong>解析中</strong><p>受理后按真实状态轮询；当前接口没有取消解析能力。</p></div>
      </section>
      <footer className="cw-form-footer"><span>{canManageResumes ? '上传前不会创建服务端记录。' : '当前角色没有 data.manage 权限。'}</span><div><Button variant="quiet" onClick={onCancel}>取消</Button><Button type="submit" variant="primary" disabled={!file || !canManageResumes || uploading || isSessionTransitionPending}>{uploading ? <><LoaderCircle className="cw-spin" size={14} />正在上传</> : <>开始解析<ArrowRight size={14} /></>}</Button></div></footer>
    </form>
  )
}

function ResumeDetailCanvas({
  detail, error, disposition, mutation, confirmDelete, canManageResumes, canAnalyze, selectedSkillId, onSelectSkill, onRefresh, onArchive, onRestore, onRequestDelete, onCancelDelete, onDelete, onStartMatch,
}: {
  detail: ResumeDetail
  error: unknown
  disposition: ResumeDisposition
  mutation: 'archive' | 'restore' | 'delete' | null
  confirmDelete: boolean
  canManageResumes: boolean
  canAnalyze: boolean
  selectedSkillId: string | null
  onSelectSkill: (skillId: string) => void
  onRefresh: () => void
  onArchive: () => void
  onRestore: () => void
  onRequestDelete: () => void
  onCancelDelete: () => void
  onDelete: () => void
  onStartMatch: () => void
}) {
  const profile = detail.candidate_profile
  const skills = profile?.skills ?? []
  const warnings = [...detail.warnings, ...(profile?.warnings ?? [])]
  const stageState = detail.parse_status
  return (
    <div className="cw-detail-canvas">
      <header className="cw-canvas-header"><div><div className="cw-kicker-line"><StatusBadge status={detail.parse_status} /><code>{detail.resume_id}</code>{disposition !== 'unknown' ? <span>{disposition === 'archived' ? '已归档' : '活跃'}</span> : null}</div><h1>{detail.file_name}</h1><p>解析结果仅展示服务端返回的结构与证据。</p></div><div className="cw-header-actions"><Button variant="quiet" onClick={onRefresh}><RefreshCw size={14} />刷新</Button><Button variant="secondary" disabled={!canManageResumes || mutation !== null || disposition === 'archived'} onClick={onArchive}><Archive size={14} />{mutation === 'archive' ? '归档中' : '归档'}</Button><Button variant="primary" disabled={!canAnalyze || detail.parse_status !== 'succeeded'} onClick={onStartMatch}>开始匹配<ArrowRight size={14} /></Button></div></header>
      {error ? <Notice tone="danger">{errorText(error)}</Notice> : null}
      {confirmDelete ? <Notice tone="danger" action={<div className="cw-inline-actions"><button type="button" onClick={onCancelDelete}>取消</button><button type="button" onClick={onDelete} disabled={mutation === 'delete'}>{mutation === 'delete' ? '删除中' : '确认删除'}</button></div>}>删除后这条解析记录无法从当前界面恢复。确认删除“{detail.file_name}”？</Notice> : null}
      <section className="cw-metric-row" aria-label="解析摘要"><div><span>技能</span><strong>{skills.length}</strong><small>服务端提取</small></div><div><span>工作年限</span><strong>{profile ? profile.work_experience_years.toFixed(1) : '暂无'}</strong><small>年</small></div><div><span>项目</span><strong>{profile?.project_experiences.length ?? '暂无'}</strong><small>条经历</small></div><div><span>整体置信度</span><strong>{formatScore(profile?.overall_confidence)}</strong><small>结构化提取</small></div><div><span>警告</span><strong>{warnings.length}</strong><small>需关注</small></div></section>
      <section className="cw-process-band">
        <div className="cw-section-title"><div><span>处理状态</span><h2>解析管线</h2></div><small>接口未返回步骤事件与耗时</small></div>
        <div className="cw-stages"><div className="is-complete"><span><Check size={13} /></span><strong>上传受理</strong><small>已获得解析编号</small></div><div className={stageState === 'pending' ? 'is-pending' : stageState === 'failed' || stageState === 'cancelled' ? 'is-error' : 'is-complete'}><span>{stageState === 'pending' ? '2' : stageState === 'failed' || stageState === 'cancelled' ? '!' : <Check size={13} />}</span><strong>结构提取</strong><small>未返回独立耗时</small></div><div className={stageState === 'succeeded' ? 'is-complete' : stageState === 'running' ? 'is-current' : stageState === 'failed' || stageState === 'cancelled' ? 'is-error' : 'is-pending'}><span>{stageState === 'succeeded' ? <Check size={13} /> : '3'}</span><strong>技能解析</strong><small>{stageState === 'running' ? '服务端处理中' : '未返回独立耗时'}</small></div></div>
        <div className="cw-runtime-note"><Clock3 size={14} /><p>当前详情接口只提供总状态、候选结构、技能证据、警告和失败信息，因此这里不补写 v2 示例中的事件名称或时间线。</p></div>
      </section>
      <section className="cw-data-section"><div className="cw-section-title"><div><span>技能与证据</span><h2>解析技能表</h2></div><small>点击一行查看右侧证据</small></div>
        {skills.length ? <div className="cw-table-wrap"><table className="cw-data-table"><thead><tr><th>技能</th><th>分类</th><th>水平</th><th>经验</th><th>解析状态</th><th>置信度</th></tr></thead><tbody>{skills.map((skill) => { const key = skill.resume_skill_id ?? skill.skill_name; return <tr key={key} className={selectedSkillId === key ? 'is-selected' : undefined} onClick={() => onSelectSkill(key)}><td><button type="button" onClick={() => onSelectSkill(key)}><strong>{skill.skill_name}</strong><small>{skill.resume_skill_id ?? '未返回技能编号'}</small></button></td><td>{skill.category ?? '未分类'}</td><td>{skill.level ?? '未提供'}</td><td>{formatMonths(skill.experience_months)}</td><td><span className={`cw-resolution cw-resolution--${skill.resolution_status}`}>{skill.resolution_status}</span></td><td><strong>{formatScore(skill.confidence)}</strong></td></tr>})}</tbody></table></div> : <EmptyPanel icon={<FileSearch size={18} />} title={detail.parse_status === 'succeeded' ? '没有提取到技能' : '等待解析结果'} description={detail.parse_status === 'succeeded' ? '服务端已完成解析，但没有返回技能条目。' : '解析完成后，服务端技能条目会显示在这里。'} />}
      </section>
      {profile?.evidence_profile?.episodes.length ? <section className="cw-data-section"><div className="cw-section-title"><div><span>项目、实习与工作经历</span><h2>真实交付经历与能力声明</h2></div><small>{profile.evidence_profile.capability_claims.length} 条证据支持的能力声明</small></div><div className="cw-table-wrap"><table className="cw-data-table"><thead><tr><th>经历</th><th>个人动作与责任</th><th>技术使用方式</th><th>证据片段</th></tr></thead><tbody>{profile.evidence_profile.episodes.map((episode) => <tr key={episode.episode_id}><td><strong>{episode.title}</strong><small>{episode.episode_type} · {episode.ownership}</small></td><td>{episode.actions.length ? episode.actions.join('；') : '材料未明确说明个人动作'}</td><td>{episode.technology_usage.length ? episode.technology_usage.map((item) => `${item.technology}（${item.usage_mode}）`).join('；') : '未识别到可核实的技术使用方式'}</td><td><div className="cw-id-list">{episode.evidence_segment_ids.map((id) => <code key={id}>{id}</code>)}</div></td></tr>)}</tbody></table></div></section> : null}
      <footer className="cw-detail-actions"><span>文件管理操作直接调用服务端，不在浏览器内伪造状态。</span><div><Button variant="quiet" disabled={!canManageResumes || mutation !== null || disposition === 'active'} onClick={onRestore}><RotateCcw size={14} />恢复</Button><Button variant="danger" disabled={!canManageResumes || mutation !== null} onClick={onRequestDelete}><Trash2 size={14} />删除</Button></div></footer>
    </div>
  )
}

function ResumeInspector({ detail, selectedSkill, tab, disposition, mutation, canManageResumes, onTabChange, onArchive, onRestore }: {
  detail: ResumeDetail | null
  selectedSkill: CandidateResumeSkill | null
  tab: 'evidence' | 'structure' | 'file'
  disposition: ResumeDisposition
  mutation: 'archive' | 'restore' | 'delete' | null
  canManageResumes: boolean
  onTabChange: (tab: 'evidence' | 'structure' | 'file') => void
  onArchive: () => void
  onRestore: () => void
}) {
  if (!detail) return <><InspectorHeader eyebrow="检查器" title="解析证据" /><EmptyPanel title="没有选中记录" description="选择解析记录后，这里显示真实证据与文件信息。" /></>
  const profile = detail.candidate_profile
  return (
    <><InspectorHeader eyebrow={shortId(detail.resume_id)} title={selectedSkill?.skill_name ?? detail.file_name} /><SegmentedTabs value={tab} onChange={onTabChange} label="简历检查器" items={[{ value: 'evidence', label: '证据' }, { value: 'structure', label: '结构' }, { value: 'file', label: '文件' }]} /><div className="cw-inspector-scroll">
      {tab === 'evidence' ? selectedSkill ? <><dl className="cw-inspector-facts"><div><dt>解析状态</dt><dd>{selectedSkill.resolution_status}</dd></div><div><dt>解析方法</dt><dd>{selectedSkill.resolution_method ?? '未返回'}</dd></div><div><dt>置信度</dt><dd>{formatScore(selectedSkill.confidence)}</dd></div><div><dt>岗位映射</dt><dd>{selectedSkill.mapped_job_skills.length} 条</dd></div></dl><section className="cw-evidence-block"><span>候选原文证据</span><p>{selectedSkill.evidence_text || '接口没有返回这项技能的证据文本。'}</p></section><section className="cw-evidence-block"><span>证据分段编号</span>{selectedSkill.evidence_segment_ids.length ? <div className="cw-id-list">{selectedSkill.evidence_segment_ids.map((id) => <code key={id}>{id}</code>)}</div> : <p>接口没有返回分段编号。</p>}</section><Notice>详情接口没有返回完整原文分段正文，仅显示技能项自带的 evidence_text。</Notice></> : <EmptyPanel title="没有技能证据" description="这条解析记录暂未返回技能项。" /> : null}
      {tab === 'structure' ? <><dl className="cw-inspector-facts"><div><dt>Schema</dt><dd>{profile?.schema_version ?? '未返回'}</dd></div><div><dt>教育经历</dt><dd>{profile?.education.length ?? 0} 条</dd></div><div><dt>工作经历</dt><dd>{profile?.work_experiences.length ?? 0} 条</dd></div><div><dt>项目经历</dt><dd>{profile?.project_experiences.length ?? 0} 条</dd></div><div><dt>可核验经历</dt><dd>{profile?.evidence_profile?.episodes.length ?? 0} 条</dd></div><div><dt>能力声明</dt><dd>{profile?.evidence_profile?.capability_claims.length ?? 0} 条</dd></div><div><dt>技能</dt><dd>{profile?.skills.length ?? 0} 条</dd></div></dl><Notice>只展示具备原文证据编号的真实经历；未说明的责任、成果和生产规模保持未知。</Notice></> : null}
      {tab === 'file' ? <><dl className="cw-inspector-facts"><div><dt>文件名</dt><dd>{detail.file_name}</dd></div><div><dt>解析编号</dt><dd><code>{detail.resume_id}</code></dd></div><div><dt>服务状态</dt><dd>{statusLabels[detail.parse_status]}</dd></div><div><dt>归档状态</dt><dd>{disposition === 'unknown' ? '详情接口未返回' : disposition === 'archived' ? '已归档' : '活跃'}</dd></div></dl>{detail.failure ? <Notice tone="danger">{detail.failure.code}：{detail.failure.message}</Notice> : null}{detail.warnings.map((warning, index) => <Notice key={`${warning}-${index}`} tone="warning">{warning}</Notice>)}<div className="cw-inspector-actions"><Button disabled={!canManageResumes || mutation !== null || disposition === 'archived'} onClick={onArchive}><Archive size={14} />归档</Button><Button variant="quiet" disabled={!canManageResumes || mutation !== null || disposition === 'active'} onClick={onRestore}><RotateCcw size={14} />恢复</Button></div></> : null}
    </div></>
  )
}

function MatchingWorkspace({
  initialMatchId, initialNewAnalysis, initialResumeId, initialRecommendationId, initialLearningPathId, initialDevelopmentView, canManageResumes, canAnalyze, onMatchSelected, onMatchClosed, onOpenResume, onOpenArtifact, onStartMatching, onViewChange,
}: {
  initialMatchId?: string
  initialNewAnalysis?: boolean
  initialResumeId?: string
  initialRecommendationId?: string
  initialLearningPathId?: string
  initialDevelopmentView?: DevelopmentPlanView
  canManageResumes: boolean
  canAnalyze: boolean
  onMatchSelected: (matchId: string) => void
  onMatchClosed: () => void
  onOpenResume?: (resumeId: string) => void
  onOpenArtifact?: (view: ArtifactView, artifactId: string) => void
  onStartMatching?: () => void
  onViewChange?: (view: DevelopmentPlanView) => void
}) {
  const [items, setItems] = useState<MatchListItem[]>([])
  const [page, setPage] = useState(1)
  const [total, setTotal] = useState<number | null>(canAnalyze ? null : 0)
  const [hasNext, setHasNext] = useState(false)
  const [keyword, setKeyword] = useState('')
  const [statusFilter, setStatusFilter] = useState<MatchStatus | ''>('')
  const [archiveView, setArchiveView] = useState(false)
  const [historyExpanded, setHistoryExpanded] = useState(!initialMatchId)
  const [listLoading, setListLoading] = useState(canAnalyze)
  const [listError, setListError] = useState<unknown>(null)
  const [listVersion, setListVersion] = useState(0)
  const [match, setMatch] = useState<MatchDetail | null>(null)
  const [job, setJob] = useState<JobDetail | null>(null)
  const [resume, setResume] = useState<ResumeDetail | null>(null)
  const [detailLoading, setDetailLoading] = useState(Boolean(initialMatchId))
  const [detailError, setDetailError] = useState<unknown>(null)
  const [detailVersion, setDetailVersion] = useState(0)
  const [mutationId, setMutationId] = useState<string | null>(null)
  const [mutationError, setMutationError] = useState<unknown>(null)
  const autoSelectedRef = useRef(false)

  useEffect(() => {
    if (!canAnalyze) return
    const controller = new AbortController()
    const timer = window.setTimeout(() => {
      setListLoading(true)
      setListError(null)
      void getMatches({
        page,
        pageSize: 20,
        status: statusFilter || undefined,
        archived: archiveView,
        signal: controller.signal,
      }).then((result) => {
        setItems(result.items)
        setTotal(result.total)
        setHasNext(result.has_next)
      }).catch((error) => {
        if (!isAbortError(error)) setListError(error)
      }).finally(() => {
        if (!controller.signal.aborted) setListLoading(false)
      })
    }, 0)
    return () => { window.clearTimeout(timer); controller.abort() }
  }, [archiveView, canAnalyze, listVersion, page, statusFilter])

  const visibleItems = useMemo(() => {
    const term = keyword.trim().toLowerCase()
    if (!term) return items
    return items.filter((item) => [item.match_id, item.target_job_id, item.target_job_title ?? '', item.resume_id ?? '', item.candidate_name ?? ''].some((value) => value.toLowerCase().includes(term)))
  }, [items, keyword])

  useEffect(() => {
    if (!autoSelectedRef.current && !archiveView && !initialMatchId && !initialNewAnalysis && !listLoading && visibleItems.length) {
      autoSelectedRef.current = true
      onMatchSelected(visibleItems[0].match_id)
    }
  }, [archiveView, initialMatchId, initialNewAnalysis, listLoading, onMatchSelected, visibleItems])

  useEffect(() => {
    if (!canAnalyze || !initialMatchId) {
      const timer = window.setTimeout(() => {
        setMatch(null)
        setJob(null)
        setResume(null)
        setDetailError(null)
        setDetailLoading(false)
      }, 0)
      return () => window.clearTimeout(timer)
    }
    let cancelled = false
    let pollTimer: number | undefined
    const controller = new AbortController()
    async function load() {
      setDetailLoading(true); setDetailError(null)
      try {
        const result = await getMatch(initialMatchId as string, controller.signal)
        if (cancelled) return
        setMatch(result)
        const [jobResult, resumeResult] = await Promise.all([getJob(result.target_job_id, controller.signal).catch(() => null), result.resume_id && canManageResumes ? getResume(result.resume_id, controller.signal).catch(() => null) : Promise.resolve(null)])
        if (cancelled) return
        setJob(jobResult); setResume(resumeResult)
        if (activeMatchStatuses.has(result.status)) pollTimer = window.setTimeout(load, 1600)
      } catch (error) { if (!cancelled && !isAbortError(error)) setDetailError(error) }
      finally { if (!cancelled) setDetailLoading(false) }
    }
    void load()
    return () => { cancelled = true; controller.abort(); if (pollTimer) window.clearTimeout(pollTimer) }
  }, [canAnalyze, canManageResumes, detailVersion, initialMatchId])

  const activeView: MatchWorkspaceView = initialRecommendationId || initialDevelopmentView === 'recommendations' ? 'recommendations' : initialLearningPathId || initialDevelopmentView === 'learning-path' ? 'learning-path' : 'diagnosis'
  const startNew = useCallback(() => {
    if (onStartMatching) onStartMatching()
    else onMatchClosed()
  }, [onMatchClosed, onStartMatching])

  function changeView(next: MatchWorkspaceView) {
    if (!initialMatchId) return
    if (next === 'diagnosis') onMatchSelected(initialMatchId)
    else onViewChange?.(next)
  }

  async function changeArchiveState(item: MatchListItem | MatchDetail) {
    setMutationId(item.match_id)
    setMutationError(null)
    try {
      if (item.archived_at || archiveView) await unarchiveMatch(item.match_id)
      else await archiveMatch(item.match_id)
      if (initialMatchId === item.match_id) onMatchClosed()
      setPage(1)
      setListVersion((value) => value + 1)
    } catch (error) {
      setMutationError(error)
    } finally {
      setMutationId(null)
    }
  }

  let content: ReactNode
  if (!canAnalyze) {
    content = <EmptyPanel icon={<CircleAlert size={19} />} title="没有人岗匹配权限" description="当前角色没有 analysis.run 权限，无法读取或创建匹配记录。" />
  } else if (initialNewAnalysis) {
    content = <NewMatchCanvas initialResumeId={initialResumeId} canManageResumes={canManageResumes} canAnalyze={canAnalyze} onCancel={onMatchClosed} onCreated={(matchId) => { setListVersion((value) => value + 1); onMatchSelected(matchId) }} />
  } else if (detailError && !match) {
    content = <EmptyPanel icon={<CircleAlert size={19} />} title="无法读取匹配报告" description={errorText(detailError)} action={<Button onClick={() => setDetailVersion((value) => value + 1)}>重新读取</Button>} />
  } else if (detailLoading && !match) {
    content = <LoadingLine label="正在整理候选人与岗位的证据报告" />
  } else if (!match || !initialMatchId) {
    content = <EmptyPanel icon={<BriefcaseBusiness size={19} />} title={archiveView ? '选择一条已归档记录' : '还没有打开匹配报告'} description={archiveView ? '归档记录保留原始结论，可以随时恢复。' : '选择上方已有分析，或使用真实简历和已发布岗位创建一次匹配。'} action={archiveView ? undefined : <Button variant="primary" disabled={!canAnalyze} onClick={startNew}><Plus size={14} />创建人岗匹配</Button>} />
  } else if (activeView === 'diagnosis') {
    content = <MatchDiagnosisCanvas
      match={match}
      job={job}
      resume={resume}
      error={detailError}
      canAnalyze={canAnalyze}
      archivePending={mutationId === match.match_id}
      onRefresh={() => setDetailVersion((value) => value + 1)}
      onArchive={() => void changeArchiveState(match)}
      onOpenResume={onOpenResume}
      onViewChange={changeView}
    />
  } else {
    content = <ArtifactCanvas view={activeView} match={match} knownArtifactId={activeView === 'recommendations' ? initialRecommendationId : initialLearningPathId} canAnalyze={canAnalyze} onViewChange={changeView} onOpenArtifact={onOpenArtifact} />
  }

  const focusedDevelopment = activeView !== 'diagnosis' && Boolean(match && initialMatchId)

  return <section className={`match-workspace${focusedDevelopment ? ' match-workspace--development' : ''}`} aria-label="人岗匹配工作台">
    <div className="match-workspace__content">
      {!focusedDevelopment ? <header className="match-page-header">
        <div><h1>人岗匹配</h1><p>从真实经历判断岗位胜任力，明确优势、风险和下一步面试问题。</p></div>
        <Button variant="primary" disabled={!canAnalyze} onClick={startNew}><Plus size={15} />新建匹配</Button>
      </header> : null}

      {!focusedDevelopment ? <section className="match-history" aria-label="匹配记录">
        <div className="match-history__heading">
          <div className="match-history__title"><h2>{archiveView ? '已归档记录' : '最近分析'}</h2><span>{total === null ? '正在读取' : `${total} 条`}</span></div>
          <div className="match-history__actions">
            <button type="button" className={`match-inline-action${archiveView ? ' is-active' : ''}`} onClick={() => { setArchiveView((current) => !current); setHistoryExpanded(true); setPage(1) }}><Archive size={14} />{archiveView ? '返回当前记录' : '归档箱'}</button>
            <button type="button" className="match-inline-action" aria-expanded={historyExpanded} onClick={() => setHistoryExpanded((current) => !current)}>{historyExpanded ? '收起记录' : '查看记录'}</button>
          </div>
        </div>
        {historyExpanded ? <>
          <div className="match-history__filters"><label className="match-search"><Search size={15} aria-hidden="true" /><input value={keyword} onChange={(event) => setKeyword(event.target.value)} placeholder="搜索岗位或候选人" aria-label="搜索匹配记录" /></label><select value={statusFilter} onChange={(event) => { setStatusFilter(event.target.value as MatchStatus | ''); setPage(1) }} aria-label="筛选匹配状态"><option value="">全部状态</option><option value="succeeded">已完成</option><option value="failed">失败</option><option value="running">处理中</option><option value="pending">排队中</option></select></div>
          {listError ? <Notice tone="warning" action={<button type="button" onClick={() => setListVersion((value) => value + 1)}>重试</button>}>匹配记录暂时无法读取：{errorText(listError)}</Notice> : null}
          <div className="match-history__list" role="list" aria-busy={listLoading || undefined}>
            {visibleItems.map((item) => <article key={item.match_id} role="listitem" className={`match-history-row${initialMatchId === item.match_id && !initialNewAnalysis ? ' is-selected' : ''}`}>
              <button type="button" className="match-history-row__open" onClick={() => { setHistoryExpanded(false); onMatchSelected(item.match_id) }}>
                <span className="match-history-row__identity"><strong>{item.target_job_title ?? '岗位名称暂未返回'}</strong><small>{item.candidate_name ?? '已解析候选材料'} · {formatDate(item.created_at)}</small></span>
                <span className="match-history-row__outcome">{item.status === 'succeeded' ? <strong>{formatPercent(item.overall_score)}</strong> : null}<StatusBadge status={item.status} /></span>
              </button>
              <button type="button" className="match-history-row__archive" disabled={!canAnalyze || mutationId !== null || activeMatchStatuses.has(item.status)} aria-label={`${archiveView ? '恢复' : '归档'}${item.target_job_title ?? item.match_id}`} title={archiveView ? '恢复记录' : '归档记录'} onClick={() => void changeArchiveState(item)}>{archiveView ? <RotateCcw size={15} /> : <Archive size={15} />}</button>
            </article>)}
            {listLoading && !items.length ? <LoadingLine label="读取匹配记录" /> : null}
            {!listLoading && !visibleItems.length && !listError ? <p className="match-history__empty">{archiveView ? '目前没有已归档的匹配记录。' : '还没有符合条件的匹配记录。'}</p> : null}
          </div>
          <RecordPager page={page} hasNext={hasNext} onChange={setPage} />
        </> : null}
      </section> : null}

      {mutationError ? <Notice tone="danger">记录操作失败：{errorText(mutationError)}</Notice> : null}
      <section className="match-report" aria-live="polite">{content}</section>
    </div>
  </section>
}

function WorkspaceTabs({ value, onChange }: { value: MatchWorkspaceView; onChange: (value: MatchWorkspaceView) => void }) {
  return <SegmentedTabs value={value} onChange={onChange} label="匹配结果视图" items={[{ value: 'diagnosis', label: '诊断' }, { value: 'recommendations', label: '改进建议' }, { value: 'learning-path', label: '学习路径' }]} />
}

function MatchDiagnosisCanvas({ match, job, resume, error, canAnalyze, archivePending, onRefresh, onArchive, onOpenResume, onViewChange }: {
  match: MatchDetail
  job: JobDetail | null
  resume: ResumeDetail | null
  error: unknown
  canAnalyze: boolean
  archivePending: boolean
  onRefresh: () => void
  onArchive: () => void
  onOpenResume?: (resumeId: string) => void
  onViewChange: (value: MatchWorkspaceView) => void
}) {
  const report = match.evidence_report
  const successful = match.status === 'succeeded'
  const recommendation = report?.recommendation ?? match.interview_recommendation
  const supported = report?.assessments.filter((item) => ['direct', 'equivalent', 'transferable'].includes(item.verdict)) ?? []
  const core = report?.assessments.filter((item) => item.category !== 'skill' && ['hard_gate', 'core', 'required'].includes(item.necessity)) ?? []
  const supportedCore = core.filter((item) => ['direct', 'equivalent', 'transferable'].includes(item.verdict))
  const episodes = resume?.candidate_profile?.evidence_profile?.episodes ?? []

  return <div className="match-diagnosis">
    <header className="match-report-heading">
      <div className="match-report-heading__identity"><StatusBadge status={match.status} /><h2>{job?.job_name ?? report?.job_profile.job_title ?? '岗位匹配报告'}</h2><p>{resume?.file_name ?? match.candidate_name ?? '手动候选材料'}<span aria-hidden="true"> · </span>{formatDate(match.created_at)}</p></div>
      <div className="match-report-heading__actions"><Button variant="quiet" onClick={onRefresh}><RefreshCw size={14} />刷新</Button><Button variant="quiet" disabled={!canAnalyze || archivePending || activeMatchStatuses.has(match.status)} onClick={onArchive}>{match.archived_at ? <RotateCcw size={14} /> : <Archive size={14} />}{archivePending ? '处理中' : match.archived_at ? '恢复' : '归档'}</Button></div>
    </header>

    {error ? <Notice tone="warning">关联材料暂时无法完整读取：{errorText(error)}</Notice> : null}
    {match.status === 'failed' ? <section className="match-failure" role="alert"><CircleAlert size={18} /><div><h3>这次匹配没有生成有效结论</h3><p>{match.error_message?.trim() || '服务端未记录具体失败原因。请检查模型调用日志后重新创建匹配。'}</p><small>失败记录不会显示成 0% 匹配，也不代表候选人不符合岗位。</small></div></section> : null}
    {activeMatchStatuses.has(match.status) ? <Notice>正在等待真实模型分析结果，当前页面每 1.6 秒刷新一次。</Notice> : null}

    {successful ? <>
      <section className={`match-decision match-decision--${recommendation ?? 'pending'}`} aria-label="匹配结论">
        <div className="match-decision__copy"><span>面试判断</span><h3>{recommendation ? recommendationLabel(recommendation) : '等待服务端给出判断'}</h3><p>{report?.decision_reasons[0] ?? '请结合实际经历、岗位职责和待核实信息进行判断。'}</p></div>
        <div className="match-decision__score"><strong>{formatPercent(match.overall_score)}</strong><span>岗位综合证据覆盖</span></div>
      </section>

      <div className="match-fact-strip" aria-label="匹配摘要"><div><span>核心职责</span><strong>{supportedCore.length} / {core.length}</strong><small>有真实经历支撑</small></div><div><span>可核验经历</span><strong>{episodes.length}</strong><small>项目、科研或工作</small></div><div><span>已验证能力</span><strong>{supported.length}</strong><small>直接、等价或可迁移</small></div><div><span>待核实事项</span><strong>{report?.critical_gaps.length ?? match.missing_skills.length}</strong><small>不能直接当成不会</small></div></div>

      {report?.job_profile.mission ? <p className="match-role-mission"><strong>岗位使命</strong>{report.job_profile.mission}</p> : null}
      <WorkspaceTabs value="diagnosis" onChange={onViewChange} />
      {report ? <EvidenceReviewSection report={report} match={match} resume={resume} onOpenResume={onOpenResume} /> : <Notice tone="warning">这条历史记录没有结构化经历证据报告，建议重新创建匹配。</Notice>}

      <details className="match-run-details"><summary>查看分析依据与运行信息</summary><dl><div><dt>模型</dt><dd>{report?.model_name ?? '未返回'}</dd></div><div><dt>算法</dt><dd>{report?.algorithm_version ?? '未返回'}</dd></div><div><dt>记录编号</dt><dd><code>{match.match_id}</code></dd></div><div><dt>分析时间</dt><dd>{formatDate(match.created_at)}</dd></div></dl></details>
    </> : null}
  </div>
}

function recommendationLabel(value: InterviewRecommendation): string {
  const labels: Record<InterviewRecommendation, string> = {
    strong_interview_recommendation: '强烈建议面试',
    interview_recommendation: '建议面试',
    conditional_review: '建议带着具体问题复核',
    insufficient_evidence: '材料证据不足',
    not_recommended: '暂不建议推进',
    ineligible: '明确不符合硬性要求',
  }
  return labels[value]
}

function assessmentVerdictLabel(value: RequirementAssessment['verdict']): string {
  const labels: Record<RequirementAssessment['verdict'], string> = {
    direct: '直接胜任',
    equivalent: '等价经验',
    transferable: '可迁移',
    potential: '存在潜力',
    mention_only: '仅有提及',
    no_evidence: '缺少证据',
    contradicted: '明确矛盾',
  }
  return labels[value]
}

function EvidenceReviewSection({ report, match, resume, onOpenResume }: {
  report: EvidenceMatchReport
  match: MatchDetail
  resume: ResumeDetail | null
  onOpenResume?: (resumeId: string) => void
}) {
  const categoryLabels: Record<RequirementAssessment['category'], string> = {
    mission: '岗位定义',
    responsibility: '核心职责',
    scenario: '应用场景',
    capability: '交付能力',
    skill: '技术能力',
    eligibility: '硬性要求',
  }
  const supportedVerdicts = new Set(['direct', 'equivalent', 'transferable'])
  const keyEvidence = report.assessments.filter((item) =>
    item.category !== 'skill' && supportedVerdicts.has(item.verdict),
  ).slice(0, 6)
  const unsupportedCore = report.assessments.filter((item) =>
    ['hard_gate', 'core', 'required'].includes(item.necessity) && !supportedVerdicts.has(item.verdict),
  )
  const strongestIds = new Set(report.strongest_episode_ids)
  const episodes = (resume?.candidate_profile?.evidence_profile?.episodes ?? [])
    .filter((episode) => strongestIds.has(episode.episode_id))
    .slice(0, 3)
  const coreGaps = Array.from(new Set([
    ...report.critical_gaps,
    ...unsupportedCore.map((item) => item.statement),
  ])).slice(0, 7)
  const prioritizedMissingSkills = [...match.missing_skills].sort(
    (left, right) => right.importance - left.importance,
  )

  return <>
    <section className="match-section" aria-label="关键职责与真实证据"><div className="match-section__heading"><div><h3>为什么值得关注</h3><p>优先核对候选人真正完成过的工作，而不是重复技能关键词。</p></div><span>{keyEvidence.length} 项职责证据</span></div>
      {keyEvidence.length ? <div className="match-evidence-list">{keyEvidence.map((assessment) => <article key={assessment.requirement_id} className="match-evidence-item"><div className="match-evidence-item__heading"><span>{categoryLabels[assessment.category]}</span><span className={`match-verdict match-verdict--${assessment.verdict}`}>{assessmentVerdictLabel(assessment.verdict)}</span><span>{formatPercent(assessment.confidence)}</span></div><h4>{assessment.statement}</h4>{assessment.proven_facts.length ? <ul>{assessment.proven_facts.slice(0, 3).map((fact) => <li key={fact}>{fact}</li>)}</ul> : null}{assessment.transfer_reason ? <p className="match-transfer"><Sparkles size={14} />{assessment.transfer_reason}</p> : null}{assessment.unknowns.length ? <p className="match-evidence-note">仍需确认：{assessment.unknowns[0]}</p> : null}</article>)}</div> : <Notice tone="warning">现有材料还没有提供可直接验证的核心职责交付经历。</Notice>}
    </section>

    {episodes.length ? <section className="match-section" aria-label="候选人相关经历"><div className="match-section__heading"><div><h3>最相关的候选人经历</h3><p>{resume?.candidate_profile?.work_experience_years ? `${resume.candidate_profile.work_experience_years} 年正式工作经历` : '简历未提供正式工作经历；以下结论来自真实项目或科研。'}</p></div>{resume && onOpenResume ? <button type="button" className="match-inline-action" onClick={() => onOpenResume(resume.resume_id)}><FileText size={14} />打开简历</button> : null}</div><div className="match-episode-list">{episodes.map((episode) => <article key={episode.episode_id}><h4>{episode.title}</h4><p>{episode.actions.slice(0, 3).join('；') || '原始材料没有明确记录个人交付动作。'}</p>{episode.technology_usage.length ? <div className="match-skill-chips">{episode.technology_usage.map((technology) => <span key={`${episode.episode_id}-${technology.technology}`}>{technology.technology}</span>)}</div> : null}</article>)}</div></section> : null}

    <section className="match-section match-capability-section" aria-label="能力覆盖"><div className="match-section__heading"><div><h3>能力覆盖与未验证项</h3><p>直接使用、等价经验和可迁移能力分别计分，缺少材料保持待核实。</p></div><span>{formatPercent(match.dimension_scores.required_skills)} 必备能力覆盖</span></div><div className="match-capability-groups"><div><h4><Check size={15} />已有经历支持</h4>{match.matched_skills.length ? <div className="match-skill-chips match-skill-chips--verified">{match.matched_skills.map((skill) => <span key={skill.skill_id} title={skill.candidate_evidence}>{skill.skill_name}<small>{skill.match_type === 'related' ? '可迁移 · ' : skill.match_type === 'equivalent' ? '等价 · ' : ''}{formatPercent(skill.score)}</small></span>)}</div> : <p>当前没有可核验的岗位技能经历。</p>}</div><div><h4><CircleAlert size={15} />优先核实的岗位能力</h4>{prioritizedMissingSkills.length ? <div className="match-skill-chips match-skill-chips--unknown">{prioritizedMissingSkills.slice(0, 8).map((skill) => <span key={skill.skill_id}>{skill.skill_name}</span>)}</div> : <p>没有发现尚待核实的必要技能。</p>}</div></div></section>

    <div className="match-review-grid"><section className="match-section" aria-label="关键风险"><div className="match-section__heading"><div><h3>面试前需要确认</h3><p>{report.eligibility === 'unknown' ? '硬性条件待核实，不代表候选人不符合。' : report.eligibility === 'fail' ? '存在已证实的硬性条件冲突。' : '没有发现已证实的硬性条件冲突。'}</p></div></div>{coreGaps.length ? <ul className="match-risk-list">{coreGaps.map((gap) => <li key={gap}>{gap.replace(/^必需能力：/, '')}</li>)}</ul> : <p className="match-section__empty">现有核心要求均有真实经历支持。</p>}</section>
      <section className="match-section" aria-label="面试追问"><div className="match-section__heading"><div><h3>建议这样追问</h3><p>问题直接围绕职责边界、迁移条件和缺失证据。</p></div></div>{report.interview_questions.length ? <ol className="match-question-list">{report.interview_questions.slice(0, 6).map((question) => <li key={question}>{question}</li>)}</ol> : <p className="match-section__empty">当前没有额外的定向追问。</p>}</section></div>

    {report.warnings.map((warning) => <Notice key={warning} tone="warning">{warning}</Notice>)}
    <details className="match-all-assessments"><summary>查看全部 {report.assessments.length} 项要求及证据编号</summary><div className="match-assessment-list">{report.assessments.map((assessment) => <article key={assessment.requirement_id}><div><span>{categoryLabels[assessment.category]}</span><span className={`match-verdict match-verdict--${assessment.verdict}`}>{assessmentVerdictLabel(assessment.verdict)}</span><span>{formatPercent(assessment.confidence)}</span></div><h4>{assessment.statement}</h4><p>{assessment.proven_facts.join('；') || assessment.unknowns.join('；') || '材料没有提供可核验的经历证据。'}</p>{assessment.transfer_reason ? <p>{assessment.transfer_reason}</p> : null}{assessment.evidence_segment_ids.length ? <details><summary>查看 {assessment.evidence_segment_ids.length} 条来源编号</summary><div className="cw-id-list">{assessment.evidence_segment_ids.map((id) => <code key={id}>{id}</code>)}</div></details> : null}</article>)}</div></details>
  </>
}

function NewMatchCanvas({ initialResumeId, canManageResumes, canAnalyze, onCancel, onCreated }: {
  initialResumeId?: string
  canManageResumes: boolean
  canAnalyze: boolean
  onCancel: () => void
  onCreated: (matchId: string) => void
}) {
  const [source, setSource] = useState<'resume' | 'manual'>(canManageResumes ? 'resume' : 'manual')
  const [resumes, setResumes] = useState<ResumeSummary[]>([])
  const [selectedResumeId, setSelectedResumeId] = useState(initialResumeId ?? '')
  const [initialResume, setInitialResume] = useState<ResumeDetail | null>(null)
  const [resumeError, setResumeError] = useState<unknown>(null)
  const [jobs, setJobs] = useState<JobSummary[]>([])
  const [selectedJob, setSelectedJob] = useState<JobDetail | null>(null)
  const [jobKeyword, setJobKeyword] = useState('')
  const [loading, setLoading] = useState(true)
  const [jobLoading, setJobLoading] = useState(false)
  const [candidateName, setCandidateName] = useState('')
  const [manualSkills, setManualSkills] = useState('')
  const [creating, setCreating] = useState(false)
  const [error, setError] = useState<unknown>(null)
  const searchedJobs = useRef(false)

  useEffect(() => {
    const controller = new AbortController()
    const timer = window.setTimeout(() => {
      setLoading(true)
      void Promise.all([
        getPublishedJobs(controller.signal).then((result) => setJobs(result.items)),
        canManageResumes ? getResumes({ page: 1, pageSize: 50, status: 'succeeded', signal: controller.signal }).then((result) => setResumes(result.items)).catch((nextError) => { if (!isAbortError(nextError)) setResumeError(nextError) }) : Promise.resolve(),
        initialResumeId ? getResume(initialResumeId, controller.signal).then(setInitialResume).catch((nextError) => { if (!isAbortError(nextError)) setResumeError(nextError) }) : Promise.resolve(),
      ]).catch((nextError) => { if (!isAbortError(nextError)) setError(nextError) }).finally(() => { if (!controller.signal.aborted) setLoading(false) })
    }, 0)
    return () => { window.clearTimeout(timer); controller.abort() }
  }, [canManageResumes, initialResumeId])

  useEffect(() => {
    const term = jobKeyword.trim()
    if (!term && !searchedJobs.current) return
    searchedJobs.current = true
    const controller = new AbortController()
    const timer = window.setTimeout(() => {
      setJobLoading(true)
      void getPublishedJobs(controller.signal, term)
        .then((result) => setJobs(result.items))
        .catch((nextError) => {
          if (!isAbortError(nextError)) setError(nextError)
        })
        .finally(() => {
          if (!controller.signal.aborted) setJobLoading(false)
        })
    }, 260)
    return () => {
      window.clearTimeout(timer)
      controller.abort()
    }
  }, [jobKeyword])

  const visibleJobs = useMemo(() => { const term = jobKeyword.trim().toLowerCase(); if (!term) return jobs; return jobs.filter((item) => [item.job_name, item.job_number, item.job_id].some((value) => value.toLowerCase().includes(term))) }, [jobKeyword, jobs])
  const selectedResume = resumes.find((item) => item.resume_id === selectedResumeId)
  const resumeReady = selectedResume?.parse_status === 'succeeded' || (initialResume?.resume_id === selectedResumeId && initialResume.parse_status === 'succeeded')

  async function selectJob(jobId: string) { setJobLoading(true); setError(null); try { setSelectedJob(await getJob(jobId)) } catch (nextError) { setError(nextError) } finally { setJobLoading(false) } }
  async function handleSubmit(event: FormEvent) {
    event.preventDefault()
    if (!canAnalyze || creating || !selectedJob) return
    const skillNames = manualSkills.split(/[\n,，]/).map((value) => value.trim()).filter(Boolean)
    if (source === 'resume' && (!selectedResumeId || !resumeReady)) { setError(new Error('请选择一份解析完成的简历。')); return }
    if (source === 'manual' && !skillNames.length) { setError(new Error('至少填写一项候选技能。')); return }
    setCreating(true); setError(null)
    try {
      const result = await createMatch({ target_job_id: selectedJob.job_id, ...(source === 'resume' ? { resume_id: selectedResumeId } : { candidate_name: candidateName.trim() || null, candidate_skills: skillNames.map<CandidateSkillInput>((skill_name) => ({ skill_name, source: 'skills' })) }) })
      onCreated(result.match_id)
    } catch (nextError) {
      if (nextError instanceof ApiRequestError && nextError.code.startsWith('MATCH_MODEL_')) {
        const failedMatchId = nextError.details.find((detail) => detail.field === 'match_id')?.reason
        if (failedMatchId) {
          onCreated(failedMatchId)
          return
        }
      }
      setError(nextError)
    } finally { setCreating(false) }
  }

  return <form className="cw-new-match" onSubmit={handleSubmit}><header className="cw-canvas-header"><div><span className="cw-eyebrow">新建分析</span><h1>创建人岗匹配</h1><p>绑定一个候选来源和一个已发布岗位，生成新的只读结论。</p></div><Button variant="quiet" onClick={onCancel}><ArrowLeft size={14} />返回</Button></header>{error ? <Notice tone="danger">{errorText(error)}</Notice> : null}{loading ? <LoadingLine label="读取候选材料与已发布岗位" /> : null}<div className="cw-new-match__grid">
    <section className="cw-form-section"><div className="cw-step-title"><span>01</span><div><h2>候选来源</h2><small>Resume or manual skills</small></div></div><div className="cw-source-toggle" role="tablist" aria-label="候选来源"><button type="button" className={source === 'resume' ? 'is-active' : undefined} disabled={!canManageResumes} onClick={() => setSource('resume')}>解析简历</button><button type="button" className={source === 'manual' ? 'is-active' : undefined} onClick={() => setSource('manual')}>手动技能</button></div>{source === 'resume' ? <><label className="cw-field"><span>解析完成的简历</span><select value={selectedResumeId} onChange={(event) => setSelectedResumeId(event.target.value)}><option value="">选择简历</option>{initialResume && !resumes.some((item) => item.resume_id === initialResume.resume_id) ? <option value={initialResume.resume_id}>{initialResume.file_name}</option> : null}{resumes.map((item) => <option key={item.resume_id} value={item.resume_id}>{item.file_name} · {shortId(item.resume_id)}</option>)}</select></label>{resumeError ? <Notice tone="warning">简历列表不可用：{errorText(resumeError)}。仍可切换到手动技能。</Notice> : null}{selectedResumeId ? <div className="cw-selection-summary"><FileText size={16} /><div><strong>{selectedResume?.file_name ?? initialResume?.file_name ?? selectedResumeId}</strong><small>{selectedResumeId}</small></div><span>{resumeReady ? '可匹配' : '状态不可用'}</span></div> : null}</> : <><label className="cw-field"><span>候选人姓名 <small>可选</small></span><input value={candidateName} onChange={(event) => setCandidateName(event.target.value)} placeholder="例如：候选人 01" /></label><label className="cw-field"><span>候选技能</span><textarea rows={8} value={manualSkills} onChange={(event) => setManualSkills(event.target.value)} placeholder={'每行一项，例如：\nPython\n数据建模\nFlink'} /></label><small className="cw-field-help">这些内容作为 candidate_skills 提交，不会被描述成简历原文证据。</small></>}</section>
    <section className="cw-form-section"><div className="cw-step-title"><span>02</span><div><h2>目标岗位</h2><small>Published job</small></div></div><label className="cw-search-field cw-search-field--large"><Search size={14} /><input value={jobKeyword} onChange={(event) => setJobKeyword(event.target.value)} placeholder="检索已发布岗位" /></label><div className="cw-job-picker">{visibleJobs.map((item) => <button type="button" key={item.job_id} className={selectedJob?.job_id === item.job_id ? 'is-selected' : undefined} onClick={() => void selectJob(item.job_id)}><div><strong>{item.job_name}</strong><small>{item.job_number} · {item.level}</small></div><ChevronRight size={15} /></button>)}{!loading && !visibleJobs.length ? <p>当前接口没有返回可选的已发布岗位。</p> : null}</div>{jobLoading ? <LoadingLine label="读取岗位详情" /> : null}{selectedJob ? <div className="cw-job-summary"><div><strong>{selectedJob.job_name}</strong><code>{selectedJob.job_id}</code></div><span>v{selectedJob.version}</span><p>{selectedJob.definition || '岗位没有返回定义文本。'}</p><small>必备 {selectedJob.required_skills.length} 项 · 加分 {selectedJob.preferred_skills.length} 项</small></div> : null}</section>
  </div><footer className="cw-form-footer"><span>{selectedJob ? `将绑定岗位版本 v${selectedJob.version} 创建新结论。` : '先选择一个已发布岗位。'}</span><div><Button variant="quiet" onClick={onCancel}>取消</Button><Button type="submit" variant="primary" disabled={!canAnalyze || creating || !selectedJob || (source === 'resume' && !resumeReady)}>{creating ? <><LoaderCircle className="cw-spin" size={14} />正在计算</> : <>创建匹配<ArrowRight size={14} /></>}</Button></div></footer></form>
}

function ArtifactCanvas({ view, match, knownArtifactId, canAnalyze, onViewChange, onOpenArtifact }: {
  view: 'recommendations' | 'learning-path'
  match: MatchDetail
  knownArtifactId?: string
  canAnalyze: boolean
  onViewChange: (value: MatchWorkspaceView) => void
  onOpenArtifact?: (view: ArtifactView, artifactId: string) => void
}) {
  const [artifactState, setArtifactState] = useState<{
    view: 'recommendations' | 'learning-path'
    value: Recommendation | LearningPath
  } | null>(null)
  const [loading, setLoading] = useState(true)
  const [generating, setGenerating] = useState(false)
  const [error, setError] = useState<unknown>(null)
  const [maxItems, setMaxItems] = useState(5)
  const [weeks, setWeeks] = useState(8)
  const [hours, setHours] = useState(10)
  const artifact = artifactState?.view === view ? artifactState.value : null
  const jobTitle = match.evidence_report?.job_profile.job_title ?? '目标岗位'

  useEffect(() => {
    const controller = new AbortController()
    const timer = window.setTimeout(() => {
      setArtifactState(null)
      setError(null)
      setLoading(true)
      const request: Promise<Recommendation | LearningPath> = view === 'recommendations' ? knownArtifactId ? getRecommendation(knownArtifactId, controller.signal) : getMatchRecommendation(match.match_id, controller.signal) : knownArtifactId ? getLearningPath(knownArtifactId, controller.signal) : getMatchLearningPath(match.match_id, controller.signal)
      void request.then((value) => setArtifactState({ view, value })).catch((nextError) => { if (isAbortError(nextError)) return; if (nextError instanceof ApiRequestError && ['RECOMMENDATION_NOT_FOUND', 'LEARNING_PATH_NOT_FOUND'].includes(nextError.code)) return; setError(nextError) }).finally(() => { if (!controller.signal.aborted) setLoading(false) })
    }, 0)
    return () => { window.clearTimeout(timer); controller.abort() }
  }, [knownArtifactId, match.match_id, view])

  async function generate() {
    if (!canAnalyze || generating) return
    setGenerating(true); setError(null)
    try {
      if (view === 'recommendations') { const input: CreateRecommendationInput = { match_id: match.match_id, target_job_id: match.target_job_id, max_items: maxItems }; const result = await createRecommendation(input); setArtifactState({ view, value: result }); onOpenArtifact?.('recommendations', result.recommendation_id) }
      else { const input: CreateLearningPathInput = { match_id: match.match_id, target_job_id: match.target_job_id, time_budget_weeks: weeks, weekly_hours: hours }; const result = await createLearningPath(input); setArtifactState({ view, value: result }); onOpenArtifact?.('learning-path', result.learning_path_id) }
    } catch (nextError) { setError(nextError) } finally { setGenerating(false) }
  }

  const controls = <div className="growth-generation__controls">{view === 'recommendations' ? <label className="cw-field"><span>建议数量</span><input type="number" min={1} max={20} value={maxItems} onChange={(event) => setMaxItems(Math.min(20, Math.max(1, Number(event.target.value) || 1)))} /></label> : <><label className="cw-field"><span>学习周期</span><div className="growth-input-unit"><input type="number" min={1} max={52} value={weeks} onChange={(event) => setWeeks(Math.min(52, Math.max(1, Number(event.target.value) || 1)))} /><span>周</span></div></label><label className="cw-field"><span>每周投入</span><div className="growth-input-unit"><input type="number" min={1} max={60} value={hours} onChange={(event) => setHours(Math.min(60, Math.max(1, Number(event.target.value) || 1)))} /><span>小时</span></div></label></>}</div>

  return <div className="cw-detail-canvas growth-workspace"><header className="growth-page-header"><div><h1>{view === 'recommendations' ? '改进建议' : '学习路径'}</h1><p>{jobTitle}</p></div>{artifact ? <Button variant="quiet" disabled={!canAnalyze || generating} onClick={() => void generate()}>{generating ? <><LoaderCircle className="cw-spin" size={14} />生成中</> : <><RefreshCw size={14} />重新生成</>}</Button> : null}</header><WorkspaceTabs value={view} onChange={onViewChange} />{error ? <Notice tone="danger">{errorText(error)}</Notice> : null}{loading ? <LoadingLine label="正在读取规划" /> : null}{generating ? <div className="growth-generation-status" role="status"><LoaderCircle size={17} className="cw-spin" /><strong>正在分析岗位要求和已有经历</strong></div> : null}{!loading && !artifact ? <section className="growth-empty"><div className="growth-empty__mark"><Sparkles size={22} /></div><h2>{view === 'recommendations' ? '生成岗位改进建议' : '生成分阶段学习计划'}</h2><p>{view === 'recommendations' ? '根据岗位缺口和已有经历给出具体行动与验收标准。' : '按投入时间安排学习、实践、交付和验收。'}</p>{controls}<Button variant="primary" disabled={!canAnalyze || generating} onClick={() => void generate()}>{generating ? <><LoaderCircle className="cw-spin" size={14} />正在生成</> : <><Sparkles size={14} />生成{view === 'recommendations' ? '改进建议' : '学习路径'}</>}</Button></section> : null}{artifact && view === 'learning-path' ? <details className="growth-budget-adjust"><summary>调整周期</summary>{controls}</details> : null}{artifact && view === 'recommendations' ? <RecommendationResult recommendation={artifact as Recommendation} /> : null}{artifact && view === 'learning-path' ? <LearningPathResult path={artifact as LearningPath} /> : null}</div>
}

const growthDimensionLabels: Record<GrowthDimension, string> = {
  technical_foundation: '核心技术',
  hands_on_delivery: '项目交付',
  domain_context: '业务场景',
  evidence_strength: '经历证据',
  interview_readiness: '面试准备',
  career_positioning: '岗位定位',
}

const learningPhaseLabels: Record<LearningPhaseType, string> = {
  foundation: '建立基础',
  practice: '动手实践',
  integration: '项目整合',
  validation: '验证复盘',
  presentation: '成果表达',
}

function GenerationBadge({ generator }: { generator: Recommendation['generator'] }) {
  return <span className={`growth-generator${generator === 'structured_llm' ? ' is-ai' : ''}`}><Sparkles size={13} />{generator === 'structured_llm' ? 'AI 岗位规划' : '证据分析'}</span>
}

function GrowthInsight({ title, values, tone = 'neutral' }: { title: string; values: string[]; tone?: 'neutral' | 'strength' | 'risk' }) {
  if (!values.length) return null
  return <section className={`growth-insight growth-insight--${tone}`}><h3>{title}</h3><ul>{values.map((value) => <li key={value}>{value}</li>)}</ul></section>
}

function RecommendationResult({ recommendation }: { recommendation: Recommendation }) {
  const highPriorityCount = recommendation.items.filter((item) => item.priority === 'high').length
  return <section className="growth-result" aria-label="岗位改进建议"><section className="growth-overview"><div className="growth-overview__heading"><h2>岗位定位</h2><GenerationBadge generator={recommendation.generator} /></div><p className="growth-overview__summary">{recommendation.positioning_summary || recommendation.summary || '围绕岗位关键差距安排下一步。'}</p><div className="growth-overview__metrics"><div><span>岗位证据覆盖</span><strong>{formatPercent(recommendation.overall_score)}</strong></div><div><span>优先处理</span><strong>{highPriorityCount} 项</strong></div><div><span>行动建议</span><strong>{recommendation.items.length} 项</strong></div></div></section>{recommendation.generation_warning ? <Notice tone="warning">{recommendation.generation_warning}</Notice> : null}<div className="growth-insight-grid"><GrowthInsight tone="strength" title="已有经历" values={recommendation.strengths ?? []} /><GrowthInsight tone="risk" title="关键风险" values={recommendation.risk_flags ?? []} /></div><section className="growth-action-section"><div className="growth-section-heading"><h2>行动清单</h2></div><div className="growth-action-list">{recommendation.items.map((item, index) => <article key={item.item_id} className={`growth-action-card growth-action-card--${item.priority}`}><div className="growth-action-card__heading"><div><span className="growth-action-index">{String(index + 1).padStart(2, '0')}</span><span className="growth-dimension">{growthDimensionLabels[item.dimension] ?? '岗位能力'}</span></div><div><span className={`growth-priority growth-priority--${item.priority}`}>{item.priority === 'high' ? '优先处理' : item.priority === 'medium' ? '值得跟进' : '后续完善'}</span>{item.estimated_hours ? <span className="growth-effort"><Clock3 size={13} />约 {item.estimated_hours} 小时</span> : null}</div></div><h3>{item.title}</h3>{item.current_state || item.target_state ? <div className="growth-state-transition"><div><span>当前情况</span><p>{item.current_state || '现有材料尚未证明'}</p></div><ArrowRight size={16} /><div><span>目标状态</span><p>{item.target_state || '完成岗位相关验证'}</p></div></div> : null}<div className="growth-action-content"><div><h4>具体行动</h4><ol>{item.suggested_actions.map((action) => <li key={action}>{action}</li>)}</ol></div>{item.success_criteria?.length ? <div><h4>验收标准</h4><ul className="growth-check-list">{item.success_criteria.map((criterion) => <li key={criterion}><Check size={14} />{criterion}</li>)}</ul></div> : null}</div>{item.evidence_ids.length || item.related_requirement_ids?.length ? <details className="growth-evidence-details"><summary>关联依据</summary>{item.evidence_ids.length ? <p>经历片段：{item.evidence_ids.join('、')}</p> : null}{item.related_requirement_ids?.length ? <p>岗位要求：{item.related_requirement_ids.join('、')}</p> : null}</details> : null}</article>)}</div></section>{recommendation.interview_focus?.length ? <section className="growth-interview-focus"><h2>面试追问</h2><ol>{recommendation.interview_focus.map((question) => <li key={question}>{question}</li>)}</ol></section> : null}</section>
}

function LearningPathResult({ path }: { path: LearningPath }) {
  return <section className="growth-result" aria-label="分阶段学习路径"><section className="growth-overview growth-overview--path"><div className="growth-overview__heading"><h2>{path.total_weeks} 周学习计划</h2><GenerationBadge generator={path.generator} /></div>{path.target_outcome ? <p className="growth-overview__summary">{path.target_outcome}</p> : null}<div className="growth-overview__metrics"><div><span>学习周期</span><strong>{path.total_weeks} 周</strong></div><div><span>每周投入</span><strong>{path.weekly_hours} 小时</strong></div><div><span>预计总投入</span><strong>{path.total_hours} 小时</strong></div><div><span>学习阶段</span><strong>{path.steps.length} 段</strong></div></div></section>{path.generation_warning ? <Notice tone="warning">{path.generation_warning}</Notice> : null}{path.starting_point ? <section className="growth-starting-point"><span className="growth-eyebrow">已有基础</span><p>{path.starting_point}</p></section> : null}<section className="growth-roadmap"><div className="growth-section-heading"><h2>阶段安排</h2></div><ol className="growth-roadmap__list">{path.steps.map((step) => <li key={`${step.order}-${step.title}`} className="growth-phase"><div className="growth-phase__timeline"><span className="growth-phase__number">{String(step.order).padStart(2, '0')}</span><span className="growth-phase__line" /></div><article className="growth-phase__card"><div className="growth-phase__heading"><span className="growth-dimension">{learningPhaseLabels[step.phase_type] ?? '阶段实践'}</span><span className="growth-phase__weeks">{step.start_week === step.end_week ? `第 ${step.start_week} 周` : `第 ${step.start_week}—${step.end_week} 周`}</span></div><h3>{step.title}</h3>{step.objective ? <p className="growth-phase__objective">{step.objective}</p> : null}{step.target_skills.length ? <div className="growth-skill-tags">{step.target_skills.map((skill) => <span key={skill}>{skill}</span>)}</div> : null}<div className="growth-phase__tasks">{step.learning_tasks?.length ? <div><h4>学习重点</h4><ul>{step.learning_tasks.map((task) => <li key={task}>{task}</li>)}</ul></div> : null}{step.practice_tasks?.length ? <div><h4>实践任务</h4><ul>{step.practice_tasks.map((task) => <li key={task}>{task}</li>)}</ul></div> : null}</div><div className="growth-deliverable"><span>阶段交付物</span><strong>{step.deliverable}</strong></div>{step.checkpoints?.length ? <div className="growth-phase__checks"><h4>验收标准</h4><ul className="growth-check-list">{step.checkpoints.map((checkpoint) => <li key={checkpoint}><Check size={14} />{checkpoint}</li>)}</ul></div> : null}{step.evidence_to_collect?.length ? <p className="growth-phase__evidence"><FileSearch size={14} />留存证据：{step.evidence_to_collect.join('；')}</p> : null}{step.resources.length ? <details className="growth-evidence-details"><summary>参考资料</summary><ul>{step.resources.map((resource) => <li key={resource}>{resource}</li>)}</ul></details> : null}</article></li>)}</ol></section><div className="growth-insight-grid"><GrowthInsight tone="strength" title="可用优势" values={path.strengths_to_leverage ?? []} /><GrowthInsight tone="risk" title="关键风险" values={path.risk_flags ?? []} /></div></section>
}

export function CandidateWorkflowPage({
  surface, initialResumeId, initialMatchId, initialNewAnalysis = false, initialRecommendationId, initialLearningPathId, initialDevelopmentView, canManageResumes = false, canAnalyze = false, isSessionTransitionPending = false, onResumeSelected, onResumeClosed, onStartMatch, onUploadPendingChange, onMatchSelected, onMatchClosed, onOpenResume, onOpenArtifact, onStartMatching, onViewChange,
}: CandidateWorkflowPageProps) {
  if (surface === 'resumes') return <ResumeWorkspace initialResumeId={initialResumeId} canManageResumes={canManageResumes} canAnalyze={canAnalyze} isSessionTransitionPending={isSessionTransitionPending} onResumeSelected={onResumeSelected} onResumeClosed={onResumeClosed} onStartMatch={onStartMatch} onUploadPendingChange={onUploadPendingChange} />
  return <MatchingWorkspace initialMatchId={initialMatchId} initialNewAnalysis={initialNewAnalysis} initialResumeId={initialResumeId} initialRecommendationId={initialRecommendationId} initialLearningPathId={initialLearningPathId} initialDevelopmentView={initialDevelopmentView} canManageResumes={canManageResumes} canAnalyze={canAnalyze} onMatchSelected={onMatchSelected} onMatchClosed={onMatchClosed} onOpenResume={onOpenResume} onOpenArtifact={onOpenArtifact} onStartMatching={onStartMatching} onViewChange={onViewChange} />
}
