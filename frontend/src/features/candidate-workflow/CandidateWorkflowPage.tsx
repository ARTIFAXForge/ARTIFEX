import { ThemedSelect } from '../../components/forms/ThemedSelect'
import {
  Archive,
  ArrowLeft,
  ArrowRight,
  BriefcaseBusiness,
  Check,
  ChevronLeft,
  ChevronRight,
  CircleAlert,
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
} from 'lucide-react'
import {
  useCallback,
  useEffect,
  useMemo,
  useRef,
  useState,
  type FormEvent,
  type ReactNode,
} from 'react'
import { ApiRequestError } from '../../api/client.ts'
import { useUiLanguage } from '../../i18n/uiLanguage.ts'
import type { DevelopmentPlanView } from '../../components/navigation/workspaceLocation.ts'
import type { JobDetail, JobSummary } from '../jobs/api.ts'
import { getSkillCategoryLabel } from '../skills/skillPresentation.ts'
import {
  archiveMatch,
  archiveResume,
  createMatch,
  createRecommendation,
  deleteResume,
  getJob,
  getMatch,
  getMatchRecommendation,
  getMatches,
  getPublishedJobs,
  getRecommendation,
  getResume,
  getResumes,
  unarchiveMatch,
  unarchiveResume,
  getResumeVersions,
} from './api.ts'
import type {
  CandidateResumeSkill,
  ResumeVersionSummary,
  CandidateSkillInput,
  CreateRecommendationInput,
  EvidenceMatchReport,
  GrowthDimension,
  InterviewRecommendation,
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
  initialDevelopmentView?: DevelopmentPlanView
  canManageResumes?: boolean
  canAnalyze?: boolean
  onResumeSelected: (resumeId: string) => void
  onResumeClosed: () => void
  /** 解析记录只读；上传与校对都在「简历解析」，这里只提供跳转。 */
  onOpenParse?: () => void
  onMatchSelected: (matchId: string) => void
  onMatchClosed: () => void
  onOpenResume?: (resumeId: string) => void
  onOpenArtifact?: (artifactId: string) => void
  onOpenMatch?: (matchId: string) => void
  onStartMatching?: () => void
  onViewChange?: (view: DevelopmentPlanView) => void
}

type MobilePane = 'records' | 'work' | 'inspector'
type ResumeDisposition = 'unknown' | 'active' | 'archived'
type MatchWorkspaceView = 'diagnosis' | 'recommendations'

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

function formatDate(value: string | null | undefined, english = false): string {
  if (!value) return english ? 'No date' : '暂无时间'
  const date = new Date(value)
  if (Number.isNaN(date.getTime())) return value
  return new Intl.DateTimeFormat(english ? 'en-US' : 'zh-CN', {
    month: '2-digit',
    day: '2-digit',
    hour: '2-digit',
    minute: '2-digit',
    hour12: false,
  }).format(date)
}

function formatScore(value: number | null | undefined, english = false): string {
  if (typeof value !== 'number' || !Number.isFinite(value)) return english ? 'N/A' : '暂无'
  return `${Math.round(value * 100)}%`
}

function formatPercent(value: number | null | undefined, english = false): string {
  if (typeof value !== 'number' || !Number.isFinite(value)) return english ? 'N/A' : '暂无'
  return `${Math.round(value * 100)}%`
}

function formatMonths(value: number | null | undefined, english = false): string {
  if (typeof value !== 'number' || !Number.isFinite(value)) return english ? 'Not provided' : '未提供'
  if (value < 12) return english ? `${value} ${value === 1 ? 'month' : 'months'}` : `${value} 个月`
  const years = Math.floor(value / 12)
  const months = value % 12
  if (english) {
    const yearLabel = `${years} ${years === 1 ? 'year' : 'years'}`
    return months ? `${yearLabel} ${months} ${months === 1 ? 'month' : 'months'}` : yearLabel
  }
  return months ? `${years} 年 ${months} 个月` : `${years} 年`
}

function shortId(value: string): string {
  return value.length > 18 ? `${value.slice(0, 8)}…${value.slice(-6)}` : value
}

function getResumeLabel(resume: ResumeSummary, options: ResumeSummary[]): string {
  const sameName = options.filter((item) => item.file_name === resume.file_name)
  return sameName.length > 1
    ? `${resume.file_name} · ${shortId(resume.resume_id)}`
    : resume.file_name
}

function getJobLabel(job: JobSummary, options: JobSummary[]): string {
  const sameName = options.filter((item) => item.job_name === job.job_name)
  if (sameName.length === 1) return job.job_name

  const sameLevel = sameName.filter((item) => item.level === job.level)
  return sameLevel.length > 1
    ? `${job.job_name} · ${job.level} · ${shortId(job.job_id)}`
    : `${job.job_name} · ${job.level}`
}

const versionTriggerLabels: Record<'upload' | 'retry' | 'reparse', string> = {
  upload: '首次上传',
  retry: '失败重试',
  reparse: '重新解析',
}

const versionTriggerLabelsEn: typeof versionTriggerLabels = {
  upload: 'Initial upload',
  retry: 'Retry after failure',
  reparse: 'Reparse',
}

const resolutionStatusLabels: Record<CandidateResumeSkill['resolution_status'], string> = {
  resolved: '已识别',
  needs_review: '待复核',
  unresolved: '未识别',
  ambiguous: '存在歧义',
}

const resolutionStatusLabelsEn: typeof resolutionStatusLabels = {
  resolved: 'Resolved',
  needs_review: 'Needs review',
  unresolved: 'Unresolved',
  ambiguous: 'Ambiguous',
}

const resolutionMethodLabels: Record<NonNullable<CandidateResumeSkill['resolution_method']>, string> = {
  exact_name: '名称匹配',
  alias: '别名匹配',
  normalized_name: '规范名称匹配',
  fuzzy: '相似匹配',
  manual_review: '人工确认',
  auto_created: '自动创建',
}

const resolutionMethodLabelsEn: typeof resolutionMethodLabels = {
  exact_name: 'Exact name',
  alias: 'Alias',
  normalized_name: 'Normalized name',
  fuzzy: 'Similar name',
  manual_review: 'Manual review',
  auto_created: 'Created automatically',
}

const episodeTypeLabels: Record<string, string> = {
  work: '工作经历',
  internship: '实习经历',
  project: '项目经历',
  research: '研究经历',
  competition: '竞赛经历',
  open_source: '开源经历',
  freelance: '自由职业',
  academic_course: '课程经历',
}

const episodeTypeLabelsEn: Record<string, string> = {
  work: 'Work experience',
  internship: 'Internship',
  project: 'Project',
  research: 'Research',
  competition: 'Competition',
  open_source: 'Open source',
  freelance: 'Freelance',
  academic_course: 'Coursework',
}

function errorText(error: unknown, english = false): string {
  if (error instanceof ApiRequestError) {
    return error.message || (english ? 'Request failed' : '请求失败')
  }
  if (error instanceof Error) return error.message
  return english ? 'The service is temporarily unavailable. Try again later.' : '服务暂时不可用，请稍后重试。'
}

function isAbortError(error: unknown): boolean {
  return error instanceof DOMException && error.name === 'AbortError'
}

async function loadAllSucceededResumes(signal: AbortSignal): Promise<ResumeSummary[]> {
  const items: ResumeSummary[] = []
  let page = await getResumes({ pageSize: 100, status: 'succeeded', signal })
  items.push(...page.items)
  let pageNo = page.page
  while (page.has_next && pageNo < 1_000) {
    pageNo += 1
    page = await getResumes({ page: pageNo, pageSize: 100, status: 'succeeded', signal })
    items.push(...page.items)
  }
  return items
}

function statusTone(status: ResumeParseStatus | MatchStatus): string {
  if (status === 'succeeded') return 'success'
  if (status === 'failed') return 'danger'
  if (status === 'running') return 'warning'
  return 'muted'
}

function StatusBadge({ status }: { status: ResumeParseStatus | MatchStatus }) {
  const { english } = useUiLanguage()
  const visibleLabels: Record<ResumeParseStatus | MatchStatus, string> = english
    ? { pending: 'Queued', running: 'Processing', succeeded: 'Completed', failed: 'Failed', cancelled: 'Cancelled' }
    : statusLabels
  return (
    <span className={`cw-status cw-status--${statusTone(status)}`}>
      <span className="cw-status__dot" aria-hidden="true" />
      {visibleLabels[status]}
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
  const { text } = useUiLanguage()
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
    ? text('展开详情检查器', 'Expand detail inspector')
    : text('收起详情检查器', 'Collapse detail inspector')

  return (
    <div
      className="cw-workbench"
      data-mobile-pane={mobilePane}
      data-inspector-collapsed={inspectorCollapsed ? 'true' : 'false'}
    >
      <nav className="cw-mobile-switch" aria-label={text('工作区面板', 'Workspace panels')}>
        <button type="button" className={mobilePane === 'records' ? 'is-active' : undefined} onClick={() => onMobilePaneChange('records')}><ListFilter size={15} />{text('记录', 'Records')}</button>
        <button type="button" className={mobilePane === 'work' ? 'is-active' : undefined} onClick={() => onMobilePaneChange('work')}><Layers3 size={15} />{text('工作区', 'Workspace')}</button>
        <button type="button" className={mobilePane === 'inspector' ? 'is-active' : undefined} onClick={() => onMobilePaneChange('inspector')}><PanelRightOpen size={15} />{text('检查器', 'Inspector')}</button>
      </nav>
      <aside className="cw-record-rail" aria-label={text('记录列表', 'Record list')}>{records}</aside>
      <main className="cw-canvas">{children}</main>
      <aside className="cw-inspector" aria-label={text('详情检查器', 'Detail inspector')}>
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
            {text('检查器', 'Inspector')}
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
  action?: ReactNode
}) {
  const { text } = useUiLanguage()
  return (
    <div className="cw-rail-header">
      <span>{eyebrow}</span>
      <div><h1>{title}</h1><small>{count === null ? text('正在读取', 'Loading') : text(`${count} 条`, `${count} records`)}</small></div>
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
  const { text } = useUiLanguage()
  if (page === 1 && !hasNext) return null
  return (
    <div className="cw-rail-pager">
      <button type="button" disabled={page <= 1} onClick={() => onChange(page - 1)} aria-label={text('上一页', 'Previous page')}><ChevronLeft size={14} /></button>
      <span>{text(`第 ${page} 页`, `Page ${page}`)}</span>
      <button type="button" disabled={!hasNext} onClick={() => onChange(page + 1)} aria-label={text('下一页', 'Next page')}><ChevronRight size={14} /></button>
    </div>
  )
}

function ResumeWorkspace({
  initialResumeId,
  canManageResumes,
  onResumeSelected,
  onResumeClosed,
  onOpenParse,
}: {
  initialResumeId?: string
  canManageResumes: boolean
  onResumeSelected: (resumeId: string) => void
  onResumeClosed: () => void
  /** 上传与校对都属于「简历解析」，这里只负责把人送过去。 */
  onOpenParse: () => void
}) {
  const { english, text } = useUiLanguage()
  const visibleStatusLabels: Record<ResumeParseStatus | MatchStatus, string> = english
    ? { pending: 'Queued', running: 'Processing', succeeded: 'Completed', failed: 'Failed', cancelled: 'Cancelled' }
    : statusLabels
  const [mobilePane, setMobilePane] = useState<MobilePane>('work')
  const [view, setView] = useState<'detail' | 'empty'>(initialResumeId ? 'detail' : 'empty')
  const [items, setItems] = useState<ResumeSummary[]>([])
  const [page, setPage] = useState(1)
  const [total, setTotal] = useState<number | null>(null)
  const [hasNext, setHasNext] = useState(false)
  const [keyword, setKeyword] = useState('')
  const [statusFilter, setStatusFilter] = useState<ResumeParseStatus | ''>('')
  /**
   * 档案的两侧：活跃与已归档。归档是软删除，服务端两侧互斥，所以这是切换而不是
   * 叠加的筛选项。
   */
  const [archivedOnly, setArchivedOnly] = useState(false)
  /**
   * 历史版本连同它属于哪条记录一起存：换记录时旧结果自然失效，effect 里不需要
   * 再同步清一次 state。
   */
  const [loadedVersions, setLoadedVersions] = useState<{
    resumeId: string
    items: ResumeVersionSummary[]
  } | null>(null)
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
      void getResumes({ page, pageSize: 30, keyword, status: statusFilter || undefined, archived: archivedOnly, signal: controller.signal })
        .then((result) => {
          setItems(result.items)
          setTotal(result.total)
          setHasNext(result.has_next)
        })
        .catch((error) => { if (!isAbortError(error)) setListError(error) })
        .finally(() => { if (!controller.signal.aborted) setListLoading(false) })
    }, 220)
    return () => { window.clearTimeout(timer); controller.abort() }
  }, [archivedOnly, keyword, listVersion, page, statusFilter])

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
    let terminalListSynced = false
    let pollTimer: number | undefined
    const controller = new AbortController()
    async function load() {
      setDetailLoading(true)
      setDetailError(null)
      try {
        const result = await getResume(initialResumeId as string, controller.signal)
        if (cancelled) return
        setDetail(result)
        setItems((current) => {
          let changed = false
          const next = current.map((item) => {
            if (item.resume_id !== result.resume_id || item.parse_status === result.parse_status) return item
            changed = true
            return { ...item, parse_status: result.parse_status }
          })
          return changed ? next : current
        })
        setSelectedSkillId((current) => {
          if (current && result.candidate_profile?.skills.some((skill) => (skill.resume_skill_id ?? skill.skill_name) === current)) return current
          return result.candidate_profile?.skills[0]?.resume_skill_id ?? result.candidate_profile?.skills[0]?.skill_name ?? null
        })
        if (terminalResumeStatuses.has(result.parse_status)) {
          if (!terminalListSynced) {
            terminalListSynced = true
            setListVersion((current) => current + 1)
          }
        } else {
          pollTimer = window.setTimeout(load, 1600)
        }
      } catch (error) {
        if (!cancelled && !isAbortError(error)) setDetailError(error)
      } finally {
        if (!cancelled) setDetailLoading(false)
      }
    }
    void load()
    return () => { cancelled = true; controller.abort(); if (pollTimer) window.clearTimeout(pollTimer) }
  }, [detailVersion, initialResumeId])

  // 历史版本：档案的核心内容之一，归档后依然可读。
  useEffect(() => {
    if (!initialResumeId) return
    const resumeId = initialResumeId
    const controller = new AbortController()
    void getResumeVersions(resumeId, controller.signal)
      .then((result) => setLoadedVersions({ resumeId, items: result.items }))
      // 版本读不到不该挡住整条记录：详情仍然可用，这里安静降级。
      .catch(() => setLoadedVersions({ resumeId, items: [] }))
    return () => controller.abort()
  }, [detailVersion, initialResumeId])

  const versions =
    loadedVersions && loadedVersions.resumeId === initialResumeId
      ? loadedVersions.items
      : []

  const selectedSkill = useMemo(() => {
    const skills = detail?.candidate_profile?.skills ?? []
    return skills.find((skill) => (skill.resume_skill_id ?? skill.skill_name) === selectedSkillId) ?? skills[0] ?? null
  }, [detail, selectedSkillId])

  const selectResume = useCallback((resumeId: string) => {
    setView('detail')
    setMobilePane('work')
    onResumeSelected(resumeId)
  }, [onResumeSelected])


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
      setView('empty')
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
      <RailHeader eyebrow={text('候选人材料', 'Candidate materials')} title={text('解析记录', 'Parsed resumes')} count={total} />
      <div className="cw-rail-filters">
        <label className="cw-search-field"><Search size={14} aria-hidden="true" /><input value={keyword} onChange={(event) => { setKeyword(event.target.value); setPage(1) }} placeholder={text('文件名', 'File name')} aria-label={text('搜索简历记录', 'Search resume records')} /></label>
        <ThemedSelect value={statusFilter} onChange={(event) => { setStatusFilter(event.target.value as ResumeParseStatus | ''); setPage(1) }} aria-label={text('筛选解析状态', 'Filter parsing status')}>
          <option value="">{text('全部状态', 'All statuses')}</option><option value="pending">{visibleStatusLabels.pending}</option><option value="running">{visibleStatusLabels.running}</option><option value="succeeded">{visibleStatusLabels.succeeded}</option><option value="failed">{visibleStatusLabels.failed}</option><option value="cancelled">{visibleStatusLabels.cancelled}</option>
        </ThemedSelect>
      </div>
      {/* 归档是软删除，服务端两侧互斥，所以这里是切换而不是叠加筛选。 */}
      <div className="cw-rail-scope" role="tablist" aria-label={text('档案范围', 'Archive scope')}>
        <button type="button" role="tab" aria-selected={!archivedOnly} className={archivedOnly ? undefined : 'is-active'} onClick={() => { setArchivedOnly(false); setPage(1) }}>{text('活跃', 'Active')}</button>
        <button type="button" role="tab" aria-selected={archivedOnly} className={archivedOnly ? 'is-active' : undefined} onClick={() => { setArchivedOnly(true); setPage(1) }}>{text('已归档', 'Archived')}</button>
      </div>
      {listError ? <Notice tone="warning" action={<button type="button" onClick={() => setListVersion((value) => value + 1)}>{text('重试', 'Retry')}</button>}>{text('列表读取失败：', 'Could not load list: ')}{errorText(listError, english)}</Notice> : null}
      <div className="cw-record-list" aria-busy={listLoading || undefined}>
        {items.map((item) => (
          <button type="button" key={item.resume_id} className={`cw-record${initialResumeId === item.resume_id && view === 'detail' ? ' is-selected' : ''}`} onClick={() => selectResume(item.resume_id)}>
            <span className="cw-record__topline"><StatusBadge status={item.parse_status} /><time dateTime={item.updated_at}>{formatDate(item.updated_at, english)}</time></span>
            <strong>{getResumeLabel(item, items)}</strong>
          </button>
        ))}
        {listLoading && !items.length ? <LoadingLine label={text('读取解析记录', 'Loading parsed resumes')} /> : null}
        {!listLoading && !items.length && !listError ? <p className="cw-rail-empty">{text('还没有符合条件的解析记录。', 'No parsed resumes match the current filters.')}</p> : null}
      </div>
      <RecordPager page={page} hasNext={hasNext} onChange={setPage} />
    </>
  )

  const canvas = !initialResumeId ? (
    <div className="cw-canvas-state">
      <EmptyPanel
        icon={<FileSearch size={19} />}
        title={text('选择一条解析记录', 'Select a parsed resume')}
        description={text('这里是已入库简历的档案：查看历史版本、证据链，以及归档与恢复。要上传新简历或校对解析结果，请到「简历解析」。', 'This archive contains parsed resumes, version history, and evidence chains. Use Resume Parsing to upload or review parsing results.')}
        action={<Button variant="primary" onClick={onOpenParse}><ArrowRight size={14} />{text('前往简历解析', 'Open Resume Parsing')}</Button>}
      />
    </div>
  ) : detailError && !detail ? (
    <div className="cw-canvas-state"><EmptyPanel icon={<CircleAlert size={19} />} title={text('无法打开解析记录', 'Could not open parsed resume')} description={errorText(detailError, english)} action={<Button onClick={() => setDetailVersion((value) => value + 1)}>{text('重新读取', 'Reload')}</Button>} /></div>
  ) : detailLoading && !detail ? (
    <div className="cw-canvas-state"><LoadingLine label={text('读取解析结果', 'Loading parsing result')} /></div>
  ) : detail ? (
    <ResumeDetailCanvas
      detail={detail} error={detailError} disposition={disposition} mutation={mutation} confirmDelete={confirmDelete} canManageResumes={canManageResumes} selectedSkillId={selectedSkillId} versions={versions}
      onSelectSkill={(skillId) => { setSelectedSkillId(skillId); setInspectorTab('evidence'); setMobilePane('inspector') }}
      onRefresh={() => setDetailVersion((value) => value + 1)} onArchive={() => void handleDisposition('archive')} onRestore={() => void handleDisposition('restore')} onRequestDelete={() => setConfirmDelete(true)} onCancelDelete={() => setConfirmDelete(false)} onDelete={() => void handleDelete()}
    />
  ) : (
    <div className="cw-canvas-state"><EmptyPanel icon={<FileSearch size={19} />} title={text('选择一条解析记录', 'Select a parsed resume')} description={text('从左侧打开一条已有记录。', 'Open an existing record from the left rail.')} /></div>
  )

  return (
    <CandidateWorkspaceFrame records={records} mobilePane={mobilePane} onMobilePaneChange={setMobilePane} inspector={<ResumeInspector detail={detail} selectedSkill={selectedSkill} tab={inspectorTab} disposition={disposition} mutation={mutation} canManageResumes={canManageResumes} onTabChange={setInspectorTab} onArchive={() => void handleDisposition('archive')} onRestore={() => void handleDisposition('restore')} />} status={<span>{detail ? visibleStatusLabels[detail.parse_status] : text(`${total} 条记录`, `${total} records`)}</span>}>
      {canvas}
    </CandidateWorkspaceFrame>
  )
}

function ResumeDetailCanvas({
  detail, error, disposition, mutation, confirmDelete, canManageResumes, selectedSkillId, versions, onSelectSkill, onRefresh, onArchive, onRestore, onRequestDelete, onCancelDelete, onDelete,
}: {
  detail: ResumeDetail
  error: unknown
  disposition: ResumeDisposition
  mutation: 'archive' | 'restore' | 'delete' | null
  confirmDelete: boolean
  canManageResumes: boolean
  selectedSkillId: string | null
  versions: ResumeVersionSummary[]
  onSelectSkill: (skillId: string) => void
  onRefresh: () => void
  onArchive: () => void
  onRestore: () => void
  onRequestDelete: () => void
  onCancelDelete: () => void
  onDelete: () => void
}) {
  const { english, language, text } = useUiLanguage()
  const profile = detail.candidate_profile
  const skills = profile?.skills ?? []
  const warnings = [...detail.warnings, ...(profile?.warnings ?? [])]
  const stageState = detail.parse_status
  return (
    <div className="cw-detail-canvas">
      <header className="cw-canvas-header"><div><div className="cw-kicker-line"><StatusBadge status={detail.parse_status} />{disposition !== 'unknown' ? <span>{disposition === 'archived' ? text('已归档', 'Archived') : text('活跃', 'Active')}</span> : null}</div><h1>{detail.file_name}</h1></div><div className="cw-header-actions"><Button variant="quiet" onClick={onRefresh}><RefreshCw size={14} />{text('刷新', 'Refresh')}</Button><Button variant="primary" disabled={!canManageResumes || mutation !== null || disposition === 'archived'} onClick={onArchive}><Archive size={14} />{mutation === 'archive' ? text('归档中', 'Archiving') : text('归档', 'Archive')}</Button><Button variant="quiet" disabled={!canManageResumes || mutation !== null || disposition !== 'archived'} onClick={onRestore}><RotateCcw size={14} />{mutation === 'restore' ? text('恢复中', 'Restoring') : text('恢复', 'Restore')}</Button></div></header>
      {error ? <Notice tone="danger">{errorText(error, english)}</Notice> : null}
      {detail.archived_at ? <Notice tone="warning">{text(`这条记录已于 ${formatDate(detail.archived_at)} 归档，为只读档案。恢复后才会重新出现在「简历解析」队列里，也才能继续校对。`, `This record was archived at ${formatDate(detail.archived_at, true)} and is read-only. Restore it to return it to Resume Parsing and continue review.`)}</Notice> : null}
      {confirmDelete ? <Notice tone="danger" action={<div className="cw-inline-actions"><button type="button" onClick={onCancelDelete}>{text('取消', 'Cancel')}</button><button type="button" onClick={onDelete} disabled={mutation === 'delete'}>{mutation === 'delete' ? text('删除中', 'Deleting') : text('确认删除', 'Delete')}</button></div>}>{text(`删除后这条解析记录无法从当前界面恢复。确认删除“${detail.file_name}”？`, `This parsed resume cannot be recovered from this screen after deletion. Delete “${detail.file_name}”?`)}</Notice> : null}
      <section className="cw-metric-row" aria-label={text('解析摘要', 'Parsing summary')}><div><span>{text('技能', 'Skills')}</span><strong>{skills.length}</strong><small>{text('已提取', 'Extracted')}</small></div><div><span>{text('工作年限', 'Experience')}</span><strong>{profile ? profile.work_experience_years.toFixed(1) : text('暂无', 'N/A')}</strong><small>{text('年', 'years')}</small></div><div><span>{text('项目', 'Projects')}</span><strong>{profile?.project_experiences.length ?? text('暂无', 'N/A')}</strong><small>{text('条经历', 'entries')}</small></div><div><span>{text('整体置信度', 'Overall confidence')}</span><strong>{formatScore(profile?.overall_confidence, english)}</strong><small>{text('结构化提取', 'Structured extraction')}</small></div><div><span>{text('警告', 'Warnings')}</span><strong>{warnings.length}</strong><small>{text('需关注', 'Needs attention')}</small></div></section>
      <section className="cw-process-band">
        <div className="cw-section-title"><div><span>{text('处理状态', 'Processing status')}</span><h2>{text('解析进度', 'Parsing progress')}</h2></div></div>
        <div className="cw-stages"><div className="is-complete"><span><Check size={13} /></span><strong>{text('上传受理', 'Upload accepted')}</strong><small>{text('已受理', 'Accepted')}</small></div><div className={stageState === 'pending' ? 'is-pending' : stageState === 'failed' || stageState === 'cancelled' ? 'is-error' : 'is-complete'}><span>{stageState === 'pending' ? '2' : stageState === 'failed' || stageState === 'cancelled' ? '!' : <Check size={13} />}</span><strong>{text('结构提取', 'Structure extraction')}</strong><small>{text('提取简历结构', 'Extract resume structure')}</small></div><div className={stageState === 'succeeded' ? 'is-complete' : stageState === 'running' ? 'is-current' : stageState === 'failed' || stageState === 'cancelled' ? 'is-error' : 'is-pending'}><span>{stageState === 'succeeded' ? <Check size={13} /> : '3'}</span><strong>{text('技能解析', 'Skill resolution')}</strong><small>{stageState === 'running' ? text('处理中', 'Processing') : text('识别技能证据', 'Resolve skill evidence')}</small></div></div>
      </section>
      <section className="cw-data-section"><div className="cw-section-title"><div><span>{text('技能与证据', 'Skills and evidence')}</span><h2>{text('解析技能表', 'Parsed skills')}</h2></div><small>{text('点击一行查看右侧证据', 'Select a row to inspect evidence')}</small></div>
        {skills.length ? <div className="cw-table-wrap"><table className="cw-data-table"><thead><tr><th>{text('技能', 'Skill')}</th><th>{text('分类', 'Category')}</th><th>{text('水平', 'Level')}</th><th>{text('经验', 'Experience')}</th><th>{text('解析状态', 'Resolution')}</th><th>{text('置信度', 'Confidence')}</th></tr></thead><tbody>{skills.map((skill) => { const key = skill.resume_skill_id ?? skill.skill_name; return <tr key={key} className={selectedSkillId === key ? 'is-selected' : undefined} onClick={() => onSelectSkill(key)}><td><button type="button" onClick={() => onSelectSkill(key)}><strong>{skill.skill_name}</strong></button></td><td>{skill.category ? getSkillCategoryLabel(skill.category, language) : text('未分类', 'Uncategorized')}</td><td>{skill.level ?? text('未提供', 'Not provided')}</td><td>{formatMonths(skill.experience_months, english)}</td><td><span className={`cw-resolution cw-resolution--${skill.resolution_status}`}>{(english ? resolutionStatusLabelsEn : resolutionStatusLabels)[skill.resolution_status]}</span></td><td><strong>{formatScore(skill.confidence, english)}</strong></td></tr>})}</tbody></table></div> : <EmptyPanel icon={<FileSearch size={18} />} title={detail.parse_status === 'succeeded' ? text('没有提取到技能', 'No skills extracted') : text('等待解析结果', 'Waiting for parsing result')} description={detail.parse_status === 'succeeded' ? text('解析完成，但没有发现技能。', 'Parsing completed but found no skills.') : text('解析完成后显示在这里。', 'Results will appear after parsing completes.')} />}
      </section>
      <section className="cw-data-section"><div className="cw-section-title"><div><span>{text('解析历史', 'Parsing history')}</span><h2>{text('历史版本', 'Versions')}</h2></div><small>{text('每次上传、重试与重新解析都会留下一个版本', 'Each upload, retry, and reparse creates a version')}</small></div>
        {versions.length ? <div className="cw-table-wrap"><table className="cw-data-table"><thead><tr><th>{text('版本', 'Version')}</th><th>{text('触发方式', 'Trigger')}</th><th>{text('状态', 'Status')}</th><th>{text('整体置信度', 'Overall confidence')}</th><th>{text('完成时间', 'Completed at')}</th></tr></thead><tbody>{versions.map((version) => <tr key={version.parse_run_id}><td><strong>v{version.run_no}</strong></td><td>{(english ? versionTriggerLabelsEn : versionTriggerLabels)[version.trigger ?? 'upload']}</td><td><StatusBadge status={version.parse_status} /></td><td>{formatScore(version.overall_confidence, english)}</td><td>{version.finished_at ? formatDate(version.finished_at, english) : text('未完成', 'Not completed')}</td></tr>)}</tbody></table></div> : <EmptyPanel icon={<FileSearch size={18} />} title={text('没有可显示的版本', 'No versions to display')} description={text('解析版本读取失败或这条记录尚未产生解析运行。', 'Version history is unavailable or this record has not produced a parsing run.')} />}
      </section>
      {profile?.evidence_profile?.episodes.length ? <section className="cw-data-section"><div className="cw-section-title"><div><span>{text('项目、实习与工作经历', 'Project, internship, and work experience')}</span><h2>{text('真实交付经历与能力声明', 'Delivery experience and capability claims')}</h2></div><small>{profile.evidence_profile.capability_claims.length} {text('条证据支持的能力声明', 'evidence-backed capability claims')}</small></div><div className="cw-table-wrap"><table className="cw-data-table"><thead><tr><th>{text('经历', 'Experience')}</th><th>{text('个人动作与责任', 'Actions and responsibility')}</th><th>{text('技术使用方式', 'Technology usage')}</th><th>{text('证据', 'Evidence')}</th></tr></thead><tbody>{profile.evidence_profile.episodes.map((episode) => <tr key={episode.episode_id}><td><strong>{episode.title}</strong><small>{(english ? episodeTypeLabelsEn : episodeTypeLabels)[episode.episode_type] ?? text('其他经历', 'Other experience')}</small></td><td>{episode.actions.length ? episode.actions.join(text('；', '; ')) : text('材料未明确说明个人动作', 'The material does not clearly state individual actions')}</td><td>{episode.technology_usage.length ? episode.technology_usage.map((item) => item.technology).join(text('、', ', ')) : text('未识别到可核实的技术使用方式', 'No verifiable technology usage identified')}</td><td>{episode.evidence_segment_ids.length} {text('段原文', 'excerpts')}</td></tr>)}</tbody></table></div></section> : null}
      <footer className="cw-detail-actions"><div><Button variant="quiet" disabled={!canManageResumes || mutation !== null || disposition === 'active'} onClick={onRestore}><RotateCcw size={14} />{text('恢复', 'Restore')}</Button><Button variant="danger" disabled={!canManageResumes || mutation !== null} onClick={onRequestDelete}><Trash2 size={14} />{text('删除', 'Delete')}</Button></div></footer>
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
  const { english, text } = useUiLanguage()
  if (!detail) return <><InspectorHeader eyebrow={text('检查器', 'Inspector')} title={text('解析证据', 'Parsing evidence')} /><EmptyPanel title={text('没有选中记录', 'No record selected')} description={text('选择解析记录后，这里显示真实证据与文件信息。', 'Select a parsed resume to view evidence and file details.')} /></>
  const profile = detail.candidate_profile
  return (
    <><InspectorHeader eyebrow={text('简历详情', 'Resume details')} title={selectedSkill?.skill_name ?? detail.file_name} /><SegmentedTabs value={tab} onChange={onTabChange} label={text('简历检查器', 'Resume inspector')} items={[{ value: 'evidence', label: text('证据', 'Evidence') }, { value: 'structure', label: text('结构', 'Structure') }, { value: 'file', label: text('文件', 'File') }]} /><div className="cw-inspector-scroll">
      {tab === 'evidence' ? selectedSkill ? <><dl className="cw-inspector-facts"><div><dt>{text('解析状态', 'Resolution status')}</dt><dd>{(english ? resolutionStatusLabelsEn : resolutionStatusLabels)[selectedSkill.resolution_status]}</dd></div><div><dt>{text('解析方法', 'Resolution method')}</dt><dd>{selectedSkill.resolution_method ? (english ? resolutionMethodLabelsEn : resolutionMethodLabels)[selectedSkill.resolution_method] : text('未返回', 'Not returned')}</dd></div><div><dt>{text('置信度', 'Confidence')}</dt><dd>{formatScore(selectedSkill.confidence, english)}</dd></div><div><dt>{text('岗位映射', 'Job mappings')}</dt><dd>{selectedSkill.mapped_job_skills.length}</dd></div></dl><section className="cw-evidence-block"><span>{text('候选原文证据', 'Candidate source evidence')}</span><p>{selectedSkill.evidence_text || text('未返回这项技能的证据文本。', 'No evidence text was returned for this skill.')}</p></section></> : <EmptyPanel title={text('没有技能证据', 'No skill evidence')} description={text('这条解析记录暂未返回技能项。', 'This record returned no skill items.')} /> : null}
      {tab === 'structure' ? <dl className="cw-inspector-facts"><div><dt>{text('教育经历', 'Education')}</dt><dd>{profile?.education.length ?? 0}</dd></div><div><dt>{text('工作经历', 'Work experience')}</dt><dd>{profile?.work_experiences.length ?? 0}</dd></div><div><dt>{text('项目经历', 'Projects')}</dt><dd>{profile?.project_experiences.length ?? 0}</dd></div><div><dt>{text('可核验经历', 'Verifiable experience')}</dt><dd>{profile?.evidence_profile?.episodes.length ?? 0}</dd></div><div><dt>{text('能力声明', 'Capability claims')}</dt><dd>{profile?.evidence_profile?.capability_claims.length ?? 0}</dd></div><div><dt>{text('技能', 'Skills')}</dt><dd>{profile?.skills.length ?? 0}</dd></div></dl> : null}
      {tab === 'file' ? <><dl className="cw-inspector-facts"><div><dt>{text('文件名', 'File name')}</dt><dd>{detail.file_name}</dd></div><div><dt>{text('服务状态', 'Service status')}</dt><dd>{english ? { pending: 'Queued', running: 'Processing', succeeded: 'Completed', failed: 'Failed', cancelled: 'Cancelled' }[detail.parse_status] : statusLabels[detail.parse_status]}</dd></div><div><dt>{text('归档状态', 'Archive status')}</dt><dd>{disposition === 'unknown' ? text('未返回', 'Not returned') : disposition === 'archived' ? text('已归档', 'Archived') : text('活跃', 'Active')}</dd></div></dl>{detail.failure ? <Notice tone="danger">{detail.failure.message}</Notice> : null}{detail.warnings.map((warning, index) => <Notice key={`${warning}-${index}`} tone="warning">{warning}</Notice>)}<div className="cw-inspector-actions"><Button disabled={!canManageResumes || mutation !== null || disposition === 'archived'} onClick={onArchive}><Archive size={14} />{text('归档', 'Archive')}</Button><Button variant="quiet" disabled={!canManageResumes || mutation !== null || disposition === 'active'} onClick={onRestore}><RotateCcw size={14} />{text('恢复', 'Restore')}</Button></div></> : null}
    </div></>
  )
}

function MatchingWorkspace({
  initialMatchId, initialNewAnalysis, initialResumeId, initialRecommendationId, initialDevelopmentView, canManageResumes, canAnalyze, onMatchSelected, onMatchClosed, onOpenResume, onOpenArtifact, onStartMatching, onViewChange,
}: {
  initialMatchId?: string
  initialNewAnalysis?: boolean
  initialResumeId?: string
  initialRecommendationId?: string
  initialDevelopmentView?: DevelopmentPlanView
  canManageResumes: boolean
  canAnalyze: boolean
  onMatchSelected: (matchId: string) => void
  onMatchClosed: () => void
  onOpenResume?: (resumeId: string) => void
  onOpenArtifact?: (artifactId: string) => void
  onStartMatching?: () => void
  onViewChange?: (view: DevelopmentPlanView) => void
}) {
  const { english, text } = useUiLanguage()
  const visibleStatusLabels: Record<ResumeParseStatus | MatchStatus, string> = english
    ? { pending: 'Queued', running: 'Processing', succeeded: 'Completed', failed: 'Failed', cancelled: 'Cancelled' }
    : statusLabels
  const [items, setItems] = useState<MatchListItem[]>([])
  const [page, setPage] = useState(1)
  const [total, setTotal] = useState<number | null>(canAnalyze ? null : 0)
  const [hasNext, setHasNext] = useState(false)
  const [keyword, setKeyword] = useState('')
  const [statusFilter, setStatusFilter] = useState<MatchStatus | ''>('')
  const [archiveView, setArchiveView] = useState(false)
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
    return items.filter((item) => [item.target_job_title ?? '', item.candidate_name ?? ''].some((value) => value.toLowerCase().includes(term)))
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

  const activeView: MatchWorkspaceView = initialRecommendationId || initialDevelopmentView === 'recommendations' ? 'recommendations' : 'diagnosis'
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
    content = <EmptyPanel icon={<CircleAlert size={19} />} title={text('没有人岗匹配权限', 'No job matching permission')} description={text('当前角色没有 analysis.run 权限，无法读取或创建匹配记录。', 'Your current role lacks analysis.run permission and cannot read or create match records.')} />
  } else if (initialNewAnalysis) {
    content = <NewMatchCanvas initialResumeId={initialResumeId} canManageResumes={canManageResumes} canAnalyze={canAnalyze} onCancel={onMatchClosed} onCreated={(matchId) => { setListVersion((value) => value + 1); onMatchSelected(matchId) }} />
  } else if (detailError && !match) {
    content = <EmptyPanel icon={<CircleAlert size={19} />} title={text('无法读取匹配报告', 'Could not load match report')} description={errorText(detailError, english)} action={<Button onClick={() => setDetailVersion((value) => value + 1)}>{text('重新读取', 'Reload')}</Button>} />
  } else if (detailLoading && !match) {
    content = <LoadingLine label={text('正在整理候选人与岗位的证据报告', 'Preparing the candidate-to-job evidence report')} />
  } else if (!match || !initialMatchId) {
    const isFirstMatch = total === 0 && !statusFilter
    content = <EmptyPanel
      icon={<BriefcaseBusiness size={19} />}
      title={archiveView ? text('选择一条归档记录', 'Select an archived record') : isFirstMatch ? text('创建第一次匹配', 'Create your first match') : text('选择一条分析记录', 'Select an analysis record')}
      description={archiveView ? text('从左侧打开记录，或返回最近分析。', 'Open a record from the left or return to recent analyses.') : isFirstMatch ? text('选择简历和已发布岗位开始分析。', 'Select a resume and a published job to begin analysis.') : text('从左侧打开已有结果。', 'Open an existing result from the left.')}
      action={!archiveView && isFirstMatch ? <Button variant="primary" disabled={!canAnalyze} onClick={startNew}><Plus size={14} />{text('创建人岗匹配', 'Create job match')}</Button> : undefined}
    />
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
    content = <ArtifactCanvas match={match} knownArtifactId={initialRecommendationId} canAnalyze={canAnalyze} onViewChange={changeView} onOpenArtifact={onOpenArtifact} />
  }

  const focusedDevelopment = activeView !== 'diagnosis' && Boolean(match && initialMatchId)

  return <section className={`match-workspace${focusedDevelopment ? ' match-workspace--development' : ''}`} aria-label={text('人岗匹配工作台', 'Job matching workspace')}>
    <div className="match-workspace__content">
      {!focusedDevelopment ? <aside className="match-history" aria-label={text('匹配记录', 'Match records')}>
        <div className="match-history__heading">
          <div className="match-history__title"><h2>{archiveView ? text('已归档记录', 'Archived records') : text('最近分析', 'Recent analyses')}</h2><span>{total === null ? text('正在读取', 'Loading') : text(`${total} 条`, `${total} records`)}</span></div>
          <button type="button" className={`match-inline-action${archiveView ? ' is-active' : ''}`} aria-pressed={archiveView} onClick={() => { setArchiveView((current) => !current); setPage(1) }}>{archiveView ? <RotateCcw size={14} /> : <Archive size={14} />}{archiveView ? text('最近分析', 'Recent analyses') : text('归档', 'Archive')}</button>
        </div>
        <div className="match-history__filters"><label className="match-search"><Search size={15} aria-hidden="true" /><input value={keyword} onChange={(event) => setKeyword(event.target.value)} placeholder={text('岗位或候选人', 'Job or candidate')} aria-label={text('搜索匹配记录', 'Search match records')} /></label><ThemedSelect value={statusFilter} onChange={(event) => { setStatusFilter(event.target.value as MatchStatus | ''); setPage(1) }} aria-label={text('筛选匹配状态', 'Filter match status')}><option value="">{text('全部状态', 'All statuses')}</option><option value="pending">{visibleStatusLabels.pending}</option><option value="running">{visibleStatusLabels.running}</option><option value="succeeded">{visibleStatusLabels.succeeded}</option><option value="failed">{visibleStatusLabels.failed}</option></ThemedSelect></div>
        {listError ? <Notice tone="warning" action={<button type="button" onClick={() => setListVersion((value) => value + 1)}>{text('重试', 'Retry')}</button>}>{text('匹配记录读取失败：', 'Could not load match records: ')}{errorText(listError, english)}</Notice> : null}
        <div className="match-history__list" role="list" aria-busy={listLoading || undefined}>
          {visibleItems.map((item) => <article key={item.match_id} role="listitem" className={`match-history-row${initialMatchId === item.match_id && !initialNewAnalysis ? ' is-selected' : ''}`}>
            <button type="button" className="match-history-row__open" onClick={() => onMatchSelected(item.match_id)}>
              <span className="match-history-row__identity"><strong>{item.target_job_title ?? text('岗位名称暂未返回', 'Job title unavailable')}</strong><small>{item.candidate_name ?? text('已解析候选材料', 'Parsed candidate material')} · {formatDate(item.created_at, english)}</small></span>
              <span className="match-history-row__outcome">{item.status === 'succeeded' ? <strong>{formatPercent(item.overall_score, english)}</strong> : null}<StatusBadge status={item.status} /></span>
            </button>
            <button type="button" className="match-history-row__archive" disabled={!canAnalyze || mutationId !== null || activeMatchStatuses.has(item.status)} aria-label={text(`${archiveView ? '恢复' : '归档'}${item.target_job_title ?? '匹配记录'}`, `${archiveView ? 'Restore' : 'Archive'} ${item.target_job_title ?? 'match record'}`)} title={archiveView ? text('恢复记录', 'Restore record') : text('归档记录', 'Archive record')} onClick={() => void changeArchiveState(item)}>{archiveView ? <RotateCcw size={15} /> : <Archive size={15} />}</button>
          </article>)}
          {listLoading && !items.length ? <LoadingLine label={text('读取匹配记录', 'Loading match records')} /> : null}
          {!listLoading && !visibleItems.length && !listError ? <p className="match-history__empty">{archiveView ? text('暂无归档记录', 'No archived records') : text('暂无匹配记录', 'No match records')}</p> : null}
        </div>
        <RecordPager page={page} hasNext={hasNext} onChange={setPage} />
      </aside> : null}

      <section className="match-workspace__main" aria-label={text('匹配工作区', 'Matching workspace')}>
        <div className="match-workspace__main-inner">
          {!focusedDevelopment ? <header className="match-page-header">
            <div><h1>{text('人岗匹配', 'Job matching')}</h1><p>{text('基于简历证据评估岗位胜任力。', 'Evaluate job fit using resume evidence.')}</p></div>
            <Button variant="primary" disabled={!canAnalyze} onClick={startNew}><Plus size={15} />{text('新建匹配', 'New match')}</Button>
          </header> : null}
          {mutationError ? <Notice tone="danger">{text('记录操作失败：', 'Record action failed: ')}{errorText(mutationError, english)}</Notice> : null}
          <section className="match-report" aria-live="polite">{content}</section>
        </div>
      </section>
    </div>
  </section>
}

function WorkspaceTabs({ value, onChange }: { value: MatchWorkspaceView; onChange: (value: MatchWorkspaceView) => void }) {
  const { text } = useUiLanguage()
  return <SegmentedTabs value={value} onChange={onChange} label={text('匹配结果视图', 'Match result view')} items={[{ value: 'diagnosis', label: text('诊断', 'Diagnosis') }, { value: 'recommendations', label: text('成长方案', 'Development plan') }]} />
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
  const { english, text } = useUiLanguage()
  const report = match.evidence_report
  const successful = match.status === 'succeeded'
  const recommendation = report?.recommendation ?? match.interview_recommendation
  const supported = report?.assessments.filter((item) => ['direct', 'equivalent', 'transferable'].includes(item.verdict)) ?? []
  const core = report?.assessments.filter((item) => item.category !== 'skill' && ['hard_gate', 'core', 'required'].includes(item.necessity)) ?? []
  const supportedCore = core.filter((item) => ['direct', 'equivalent', 'transferable'].includes(item.verdict))
  const episodes = resume?.candidate_profile?.evidence_profile?.episodes ?? []
  const evidenceEpisodeCount = episodes.length || new Set(
    report?.assessments.flatMap((item) => item.episode_ids) ?? [],
  ).size
  const requiredSkillMatched = report?.skill_coverage?.required_skill_matched_count ?? match.matched_skills.length
  const requiredSkillTarget = report?.skill_coverage?.required_skill_target_count

  return <div className="match-diagnosis">
    <header className="match-report-heading">
      <div className="match-report-heading__identity"><StatusBadge status={match.status} /><h2>{job?.job_name ?? report?.job_profile.job_title ?? text('岗位匹配报告', 'Job match report')}</h2><p>{resume?.file_name ?? match.candidate_name ?? text('手动候选材料', 'Manual candidate material')}<span aria-hidden="true"> · </span>{formatDate(match.created_at, english)}</p></div>
      <div className="match-report-heading__actions"><Button variant="quiet" onClick={onRefresh}><RefreshCw size={14} />{text('刷新', 'Refresh')}</Button><Button variant="quiet" disabled={!canAnalyze || archivePending || activeMatchStatuses.has(match.status)} onClick={onArchive}>{match.archived_at ? <RotateCcw size={14} /> : <Archive size={14} />}{archivePending ? text('处理中', 'Processing') : match.archived_at ? text('恢复', 'Restore') : text('归档', 'Archive')}</Button></div>
    </header>

    {error ? <Notice tone="warning">{text('关联材料暂时无法完整读取：', 'Related materials could not be loaded completely: ')}{errorText(error, english)}</Notice> : null}
    {match.status === 'failed' ? <section className="match-failure" role="alert"><CircleAlert size={18} /><div><h3>{text('这次匹配没有生成有效结论', 'This match did not produce a valid conclusion')}</h3><p>{match.error_message?.trim() || text('暂未生成结果，请稍后重试。', 'No result was generated. Try again later.')}</p><small>{text('失败记录不会显示成 0% 匹配，也不代表候选人不符合岗位。', 'A failed run is not shown as a 0% match and does not mean the candidate is unsuitable.')}</small></div></section> : null}
    {activeMatchStatuses.has(match.status) ? <Notice>{text('正在等待真实模型分析结果，当前页面每 1.6 秒刷新一次。', 'Waiting for the model result. This page refreshes every 1.6 seconds.')}</Notice> : null}

    {successful ? <>
      <section className={`match-decision match-decision--${recommendation ?? 'pending'}`} aria-label={text('匹配结论', 'Match conclusion')}>
        <div className="match-decision__copy"><span>{text('面试判断', 'Interview decision')}</span><h3>{recommendation ? recommendationLabel(recommendation, english) : text('等待分析结果', 'Waiting for analysis')}</h3><p>{report?.decision_reasons[0] ?? text('请结合实际经历、岗位职责和待核实信息进行判断。', 'Decide using actual experience, job responsibilities, and outstanding questions.')}</p></div>
        <div className="match-decision__score"><strong>{formatPercent(match.overall_score, english)}</strong><span>{text('岗位综合证据覆盖', 'Overall job evidence coverage')}</span></div>
      </section>

      <div className="match-fact-strip" aria-label={text('匹配摘要', 'Match summary')}><div><span>{text('核心职责', 'Core responsibilities')}</span><strong>{supportedCore.length} / {core.length}</strong><small>{text('有真实经历支撑', 'Supported by actual experience')}</small></div><div><span>{text('可核验经历', 'Verifiable experience')}</span><strong>{evidenceEpisodeCount}</strong><small>{text('项目、科研或工作', 'Project, research, or work')}</small></div><div><span>{text('已满足技能', 'Satisfied skills')}</span><strong>{text(`${requiredSkillMatched} 项`, `${requiredSkillMatched} skills`)}</strong><small>{requiredSkillTarget === undefined ? text(`${supported.length} 项能力有证据`, `${supported.length} capabilities have evidence`) : requiredSkillTarget > 0 ? text(`必需技能最低需 ${requiredSkillTarget} 项`, `At least ${requiredSkillTarget} required skills`) : text('该岗位未设置必需技能', 'No required skills configured')}</small></div><div><span>{text('待核实事项', 'Items to verify')}</span><strong>{report?.critical_gaps.length ?? match.missing_skills.length}</strong><small>{text('不能直接当成不会', 'Missing evidence does not mean missing ability')}</small></div></div>

      {report?.job_profile.mission ? <p className="match-role-mission"><strong>{text('岗位使命', 'Job mission')}</strong>{report.job_profile.mission}</p> : null}
      <WorkspaceTabs value="diagnosis" onChange={onViewChange} />
      {report ? <EvidenceReviewSection report={report} match={match} resume={resume} onOpenResume={onOpenResume} /> : <Notice tone="warning">{text('这条历史记录没有结构化经历证据报告，建议重新创建匹配。', 'This historical record has no structured experience evidence report. Create a new match.')}</Notice>}

      <p className="match-run-details">{text('分析时间：', 'Analyzed at: ')}{formatDate(match.created_at, english)}</p>
    </> : null}
  </div>
}

function recommendationLabel(value: InterviewRecommendation, english = false): string {
  const labels: Record<InterviewRecommendation, string> = {
    strong_interview_recommendation: '强烈建议面试',
    interview_recommendation: '建议面试',
    conditional_review: '建议带着具体问题复核',
    insufficient_evidence: '材料证据不足',
    not_recommended: '暂不建议推进',
    ineligible: '明确不符合硬性要求',
  }
  const labelsEn: Record<InterviewRecommendation, string> = {
    strong_interview_recommendation: 'Strong interview recommendation', interview_recommendation: 'Recommend interview', conditional_review: 'Review with focused questions', insufficient_evidence: 'Insufficient evidence', not_recommended: 'Do not proceed yet', ineligible: 'Confirmed eligibility conflict',
  }
  return (english ? labelsEn : labels)[value]
}

function assessmentVerdictLabel(value: RequirementAssessment['verdict'], english = false): string {
  const labels: Record<RequirementAssessment['verdict'], string> = {
    direct: '直接胜任',
    equivalent: '等价经验',
    transferable: '可迁移',
    potential: '存在潜力',
    mention_only: '仅有提及',
    no_evidence: '缺少证据',
    contradicted: '明确矛盾',
  }
  const labelsEn: Record<RequirementAssessment['verdict'], string> = {
    direct: 'Direct', equivalent: 'Equivalent', transferable: 'Transferable', potential: 'Potential', mention_only: 'Mention only', no_evidence: 'No evidence', contradicted: 'Contradicted',
  }
  return (english ? labelsEn : labels)[value]
}

function EvidenceReviewSection({ report, match, resume, onOpenResume }: {
  report: EvidenceMatchReport
  match: MatchDetail
  resume: ResumeDetail | null
  onOpenResume?: (resumeId: string) => void
}) {
  const { english, text } = useUiLanguage()
  const categoryLabelsZh: Record<RequirementAssessment['category'], string> = {
    mission: '岗位定义',
    responsibility: '核心职责',
    scenario: '应用场景',
    capability: '交付能力',
    skill: '技术能力',
    eligibility: '硬性要求',
  }
  const categoryLabels: Record<RequirementAssessment['category'], string> = english ? {
    mission: 'Job definition', responsibility: 'Core responsibility', scenario: 'Scenario', capability: 'Delivery capability', skill: 'Technical capability', eligibility: 'Eligibility',
  } : categoryLabelsZh
  const supportedVerdicts = new Set(['direct', 'equivalent', 'transferable'])
  const skillGroups = report.job_profile.skill_groups ?? []
  const keyEvidence = report.assessments.filter((item) =>
    item.category !== 'skill' && supportedVerdicts.has(item.verdict),
  ).slice(0, 6)
  const groupedRequirementIds = new Set(
    skillGroups.flatMap((group) => group.member_requirement_ids),
  )
  const groupedSkillIds = new Set(
    skillGroups.flatMap((group) => group.member_skill_ids),
  )
  const unsupportedCore = report.assessments.filter((item) =>
    ['hard_gate', 'core', 'required'].includes(item.necessity)
      && !groupedRequirementIds.has(item.requirement_id)
      && !supportedVerdicts.has(item.verdict),
  )
  const strongestIds = new Set(report.strongest_episode_ids)
  const episodes = (resume?.candidate_profile?.evidence_profile?.episodes ?? [])
    .filter((episode) => strongestIds.has(episode.episode_id))
    .slice(0, 3)
  const coreGaps = Array.from(new Set([
    ...report.critical_gaps,
    ...unsupportedCore.map((item) => item.statement),
  ])).slice(0, 7)
  const prioritizedMissingSkills = match.missing_skills
    .filter((skill) => !groupedSkillIds.has(skill.skill_id))
    .sort((left, right) => right.importance - left.importance)
  const groupAssessments = new Map(
    (report.skill_group_assessments ?? []).map((assessment) => [assessment.skill_group_id, assessment]),
  )
  const jobEvidence = new Map(
    (report.job_profile.job_evidence_catalog ?? []).map((evidence) => [evidence.evidence_id, evidence.text]),
  )

  return <>
    <section className="match-section" aria-label={text('关键职责与真实证据', 'Key responsibilities and evidence')}><div className="match-section__heading"><div><h3>{text('为什么值得关注', 'Why this candidate stands out')}</h3><p>{text('优先核对候选人真正完成过的工作，而不是重复技能关键词。', 'Prioritize work the candidate actually delivered instead of matching repeated skill keywords.')}</p></div><span>{keyEvidence.length} {text('项职责证据', 'responsibility evidence items')}</span></div>
      {keyEvidence.length ? <div className="match-evidence-list">{keyEvidence.map((assessment) => <article key={assessment.requirement_id} className="match-evidence-item"><div className="match-evidence-item__heading"><span>{categoryLabels[assessment.category]}</span><span className={`match-verdict match-verdict--${assessment.verdict}`}>{assessmentVerdictLabel(assessment.verdict, english)}</span><span>{formatPercent(assessment.confidence, english)}</span></div><h4>{assessment.statement}</h4>{assessment.proven_facts.length ? <ul>{assessment.proven_facts.slice(0, 3).map((fact) => <li key={fact}>{fact}</li>)}</ul> : null}{assessment.transfer_reason ? <p className="match-transfer"><Sparkles size={14} />{assessment.transfer_reason}</p> : null}{assessment.unknowns.length ? <p className="match-evidence-note">{text('仍需确认：', 'Still to confirm: ')}{assessment.unknowns[0]}</p> : null}</article>)}</div> : <Notice tone="warning">{text('现有材料还没有提供可直接验证的核心职责交付经历。', 'The current materials do not provide directly verifiable delivery experience for core responsibilities.')}</Notice>}
    </section>

    {episodes.length ? <section className="match-section" aria-label={text('候选人相关经历', 'Relevant candidate experience')}><div className="match-section__heading"><div><h3>{text('最相关的候选人经历', 'Most relevant candidate experience')}</h3><p>{resume?.candidate_profile?.work_experience_years ? text(`${resume.candidate_profile.work_experience_years} 年正式工作经历`, `${resume.candidate_profile.work_experience_years} years of professional experience`) : text('简历未提供正式工作经历；以下结论来自真实项目或科研。', 'The resume provides no formal work history; these findings come from actual projects or research.')}</p></div>{resume && onOpenResume ? <button type="button" className="match-inline-action" onClick={() => onOpenResume(resume.resume_id)}><FileText size={14} />{text('打开简历', 'Open resume')}</button> : null}</div><div className="match-episode-list">{episodes.map((episode) => <article key={episode.episode_id}><h4>{episode.title}</h4><p>{episode.actions.slice(0, 3).join(text('；', '; ')) || text('原始材料没有明确记录个人交付动作。', 'The source material does not clearly record individual delivery actions.')}</p>{episode.technology_usage.length ? <div className="match-skill-chips">{episode.technology_usage.map((technology) => <span key={`${episode.episode_id}-${technology.technology}`}>{technology.technology}</span>)}</div> : null}</article>)}</div></section> : null}

    <section className="match-section match-capability-section" aria-label={text('能力覆盖', 'Capability coverage')}>
      <div className="match-section__heading">
        <div>
          <h3>{text('能力覆盖与未验证项', 'Capability coverage and unverified items')}</h3>
          <p>{text('技能组按岗位原文的最低数量聚合；缺少材料仍保持待核实。', 'Skill groups use the minimum count stated in the job description; missing material remains unverified.')}</p>
        </div>
        <span>{formatPercent(match.dimension_scores.required_skills, english)} {text('必备能力覆盖', 'required capability coverage')}</span>
      </div>

      {skillGroups.length ? <div className="match-skill-group-list" aria-label={text('岗位技能组', 'Job skill groups')}>
        {skillGroups.map((group) => {
          const assessment = groupAssessments.get(group.skill_group_id)
          const supportedSkillIds = new Set(assessment?.supported_skill_ids ?? [])
          const evidenceText = group.job_evidence_ids
            .map((evidenceId) => jobEvidence.get(evidenceId))
            .filter((text): text is string => Boolean(text))
            .join('\n')
          const satisfied = assessment?.satisfied ?? false
          return <article key={group.skill_group_id} className="match-skill-group">
            <div className="match-skill-group__heading">
              <div>
                <strong>{group.member_skill_names.join(' / ')}</strong>
                <p>{group.source_logic}</p>
              </div>
              <span className={satisfied ? 'match-verdict match-verdict--direct' : 'match-verdict'}>{satisfied ? text('已满足', 'Satisfied') : text('待核实', 'To verify')}</span>
            </div>
            <div className="match-skill-group__count" aria-label={text('已满足 ', 'Satisfied ') + (assessment?.matched_skill_count ?? 0) + text(' 项，最低需要 ', ', minimum ') + group.minimum_required}>
              <strong>{text(`已满足 ${assessment?.matched_skill_count ?? 0} 项`, `Satisfied ${assessment?.matched_skill_count ?? 0}`)}</strong>
              <span>{text(`最低需 ${group.minimum_required} 项`, `Minimum ${group.minimum_required}`)}</span>
            </div>
            <div className="match-skill-chips">
              {group.member_skill_names.map((name, index) => <span className={supportedSkillIds.has(group.member_skill_ids[index]) ? 'is-supported' : undefined} key={group.member_skill_ids[index]}>{supportedSkillIds.has(group.member_skill_ids[index]) ? <Check size={13} aria-hidden="true" /> : null}{name}</span>)}
            </div>
            {evidenceText ? <details className="match-skill-group__evidence"><summary>{text('查看 JD 原文依据', 'View JD source evidence')}</summary><p>{evidenceText}</p></details> : null}
          </article>
        })}
      </div> : null}

      <div className="match-capability-groups">
        <div>
          <h4><Check size={15} />{text('已有经历支持', 'Supported by experience')}</h4>
          {match.matched_skills.length ? <div className="match-skill-chips match-skill-chips--verified">{match.matched_skills.map((skill) => <span key={skill.skill_id} title={skill.candidate_evidence}>{skill.skill_name}<small>{skill.match_type === 'related' ? text('可迁移 · ', 'Transferable · ') : skill.match_type === 'equivalent' ? text('等价 · ', 'Equivalent · ') : ''}{formatPercent(skill.score, english)}</small></span>)}</div> : <p>{text('当前没有可核验的岗位技能经历。', 'No verifiable job skill experience is available.')}</p>}
        </div>
        <div>
          <h4><CircleAlert size={15} />{text('优先核实的独立技能', 'Independent skills to verify first')}</h4>
          {prioritizedMissingSkills.length ? <div className="match-skill-chips match-skill-chips--unknown">{prioritizedMissingSkills.slice(0, 8).map((skill) => <span key={skill.skill_id}>{skill.skill_name}</span>)}</div> : <p>{text('没有其他尚待核实的独立技能。', 'No other independent skills need verification.')}</p>}
        </div>
      </div>
    </section>

    <div className="match-review-grid"><section className="match-section" aria-label={text('关键风险', 'Key risks')}><div className="match-section__heading"><div><h3>{text('面试前需要确认', 'Confirm before interview')}</h3><p>{report.eligibility === 'unknown' ? text('硬性条件待核实，不代表候选人不符合。', 'Eligibility remains unverified; this does not mean the candidate is ineligible.') : report.eligibility === 'fail' ? text('存在已证实的硬性条件冲突。', 'A confirmed eligibility conflict exists.') : text('没有发现已证实的硬性条件冲突。', 'No confirmed eligibility conflicts were found.')}</p></div></div>{coreGaps.length ? <ul className="match-risk-list">{coreGaps.map((gap) => <li key={gap}>{gap.replace(/^必需能力：/, '')}</li>)}</ul> : <p className="match-section__empty">{text('现有核心要求均有真实经历支持。', 'All current core requirements are supported by actual experience.')}</p>}</section>
      <section className="match-section" aria-label={text('面试追问', 'Interview follow-ups')}><div className="match-section__heading"><div><h3>{text('建议这样追问', 'Suggested follow-up questions')}</h3><p>{text('问题直接围绕职责边界、迁移条件和缺失证据。', 'Focus questions on responsibility boundaries, transfer conditions, and missing evidence.')}</p></div></div>{report.interview_questions.length ? <ol className="match-question-list">{report.interview_questions.slice(0, 6).map((question) => <li key={question}>{question}</li>)}</ol> : <p className="match-section__empty">{text('当前没有额外的定向追问。', 'No additional targeted questions.')}</p>}</section></div>

    {report.warnings.map((warning) => <Notice key={warning} tone="warning">{warning}</Notice>)}
    <details className="match-all-assessments"><summary>{text('查看全部', 'View all')} {report.assessments.length} {text('项要求与证据', 'requirements and evidence items')}</summary><div className="match-assessment-list">{report.assessments.map((assessment) => <article key={assessment.requirement_id}><div><span>{categoryLabels[assessment.category]}</span><span className={`match-verdict match-verdict--${assessment.verdict}`}>{assessmentVerdictLabel(assessment.verdict, english)}</span><span>{formatPercent(assessment.confidence, english)}</span></div><h4>{assessment.statement}</h4><p>{assessment.proven_facts.join(text('；', '; ')) || assessment.unknowns.join(text('；', '; ')) || text('材料没有提供可核验的经历证据。', 'The material provides no verifiable experience evidence.')}</p>{assessment.transfer_reason ? <p>{assessment.transfer_reason}</p> : null}</article>)}</div></details>
  </>
}

function NewMatchCanvas({ initialResumeId, canManageResumes, canAnalyze, onCancel, onCreated }: {
  initialResumeId?: string
  canManageResumes: boolean
  canAnalyze: boolean
  onCancel: () => void
  onCreated: (matchId: string) => void
}) {
  const { english, text } = useUiLanguage()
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
        canManageResumes ? loadAllSucceededResumes(controller.signal).then(setResumes).catch((nextError) => { if (!isAbortError(nextError)) setResumeError(nextError) }) : Promise.resolve(),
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

  const visibleJobs = useMemo(() => { const term = jobKeyword.trim().toLowerCase(); if (!term) return jobs; return jobs.filter((item) => item.job_name.toLowerCase().includes(term)) }, [jobKeyword, jobs])
  const selectedResume = resumes.find((item) => item.resume_id === selectedResumeId)
  const resumeReady = selectedResume?.parse_status === 'succeeded' || (initialResume?.resume_id === selectedResumeId && initialResume.parse_status === 'succeeded')

  async function selectJob(jobId: string) { setJobLoading(true); setError(null); try { setSelectedJob(await getJob(jobId)) } catch (nextError) { setError(nextError) } finally { setJobLoading(false) } }
  async function handleSubmit(event: FormEvent) {
    event.preventDefault()
    if (!canAnalyze || creating || !selectedJob) return
    const skillNames = manualSkills.split(/[\n,，]/).map((value) => value.trim()).filter(Boolean)
    if (source === 'resume' && (!selectedResumeId || !resumeReady)) { setError(new Error(text('请选择一份解析完成的简历。', 'Select a resume that has finished parsing.'))); return }
    if (source === 'manual' && !skillNames.length) { setError(new Error(text('至少填写一项候选技能。', 'Enter at least one candidate skill.'))); return }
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

  return <form className="cw-new-match" onSubmit={handleSubmit}><header className="cw-canvas-header"><div><span className="cw-eyebrow">{text('新建分析', 'New analysis')}</span><h1>{text('创建人岗匹配', 'Create job match')}</h1><p>{text('绑定一个候选来源和一个已发布岗位，生成新的只读结论。', 'Bind a candidate source to a published job and generate a new read-only conclusion.')}</p></div><Button variant="quiet" onClick={onCancel}><ArrowLeft size={14} />{text('返回', 'Back')}</Button></header>{error ? <Notice tone="danger">{errorText(error, english)}</Notice> : null}{loading ? <LoadingLine label={text('读取候选材料与已发布岗位', 'Loading candidate materials and published jobs')} /> : null}<div className="cw-new-match__grid">
    <section className="cw-form-section"><div className="cw-step-title"><span>01</span><div><h2>{text('候选来源', 'Candidate source')}</h2></div></div><div className="cw-source-toggle" role="tablist" aria-label={text('候选来源', 'Candidate source')}><button type="button" className={source === 'resume' ? 'is-active' : undefined} disabled={!canManageResumes} onClick={() => setSource('resume')}>{text('解析简历', 'Parsed resume')}</button><button type="button" className={source === 'manual' ? 'is-active' : undefined} onClick={() => setSource('manual')}>{text('手动技能', 'Manual skills')}</button></div>{source === 'resume' ? <><label className="cw-field"><span>{text('解析完成的简历', 'Parsed resume')}</span><ThemedSelect value={selectedResumeId} onChange={(event) => setSelectedResumeId(event.target.value)}><option value="">{text('选择简历', 'Select resume')}</option>{initialResume && !resumes.some((item) => item.resume_id === initialResume.resume_id) ? <option value={initialResume.resume_id}>{initialResume.file_name}</option> : null}{resumes.map((item) => <option key={item.resume_id} value={item.resume_id}>{getResumeLabel(item, resumes)}</option>)}</ThemedSelect></label>{resumeError ? <Notice tone="warning">{text('简历列表不可用：', 'Resume list unavailable: ')}{errorText(resumeError, english)}. {text('仍可切换到手动技能。', 'You can still switch to manual skills.')}</Notice> : null}{selectedResumeId ? <div className="cw-selection-summary"><FileText size={16} /><div><strong>{selectedResume ? getResumeLabel(selectedResume, resumes) : initialResume?.file_name ?? text('所选简历', 'Selected resume')}</strong></div><span>{resumeReady ? text('可匹配', 'Ready') : text('状态不可用', 'Unavailable')}</span></div> : null}</> : <><label className="cw-field"><span>{text('候选人姓名', 'Candidate name')} <small>{text('可选', 'Optional')}</small></span><input value={candidateName} onChange={(event) => setCandidateName(event.target.value)} placeholder={text('例如：候选人 01', 'e.g. Candidate 01')} /></label><label className="cw-field"><span>{text('候选技能', 'Candidate skills')}</span><textarea rows={8} value={manualSkills} onChange={(event) => setManualSkills(event.target.value)} placeholder={text('每行一项，例如：\nPython\n数据建模\nFlink', 'One per line, for example:\nPython\nData modeling\nFlink')} /></label></>}</section>
    <section className="cw-form-section"><div className="cw-step-title"><span>02</span><div><h2>{text('目标岗位', 'Target job')}</h2></div></div><label className="cw-search-field cw-search-field--large"><Search size={14} /><input value={jobKeyword} onChange={(event) => setJobKeyword(event.target.value)} placeholder={text('检索已发布岗位', 'Search published jobs')} /></label><div className="cw-job-picker">{visibleJobs.map((item) => <button type="button" key={item.job_id} className={selectedJob?.job_id === item.job_id ? 'is-selected' : undefined} onClick={() => void selectJob(item.job_id)}><div><strong>{getJobLabel(item, jobs)}</strong><small>{item.level}</small></div><ChevronRight size={15} /></button>)}{!loading && !visibleJobs.length ? <p>{text('没有可选的已发布岗位。', 'No published jobs are available.')}</p> : null}</div>{jobLoading ? <LoadingLine label={text('读取岗位详情', 'Loading job details')} /> : null}{selectedJob ? <div className="cw-job-summary"><div><strong>{selectedJob.job_name}</strong></div><span>{text('版本', 'Version')} {selectedJob.version}</span><p>{selectedJob.definition || text('岗位没有返回定义文本。', 'No definition was returned for this job.')}</p><small>{text('必备', 'Required')} {selectedJob.required_skills.length} · {text('加分', 'Preferred')} {selectedJob.preferred_skills.length}</small></div> : null}</section>
  </div><footer className="cw-form-footer"><span>{selectedJob ? text(`将绑定岗位版本 v${selectedJob.version} 创建新结论。`, `A new conclusion will be bound to job version v${selectedJob.version}.`) : text('先选择一个已发布岗位。', 'Select a published job first.')}</span><div><Button variant="quiet" onClick={onCancel}>{text('取消', 'Cancel')}</Button><Button type="submit" variant="primary" disabled={!canAnalyze || creating || !selectedJob || (source === 'resume' && !resumeReady)}>{creating ? <><LoaderCircle className="cw-spin" size={14} />{text('正在计算', 'Calculating')}</> : <>{text('创建匹配', 'Create match')}<ArrowRight size={14} /></>}</Button></div></footer></form>
}

function ArtifactCanvas({ match, knownArtifactId, canAnalyze, onViewChange, onOpenArtifact }: {
  match: MatchDetail
  knownArtifactId?: string
  canAnalyze: boolean
  onViewChange: (value: MatchWorkspaceView) => void
  onOpenArtifact?: (artifactId: string) => void
}) {
  const { english, text } = useUiLanguage()
  const [artifact, setArtifact] = useState<Recommendation | null>(null)
  const [loading, setLoading] = useState(true)
  const [generating, setGenerating] = useState(false)
  const [error, setError] = useState<unknown>(null)
  const jobTitle = match.evidence_report?.job_profile.job_title ?? text('目标岗位', 'Target job')

  useEffect(() => {
    const controller = new AbortController()
    const timer = window.setTimeout(() => {
      setArtifact(null)
      setError(null)
      setLoading(true)
      const request = knownArtifactId
        ? getRecommendation(knownArtifactId, controller.signal)
        : getMatchRecommendation(match.match_id, controller.signal)
      void request
        .then(setArtifact)
        .catch((nextError) => {
          if (isAbortError(nextError)) return
          if (nextError instanceof ApiRequestError && nextError.code === 'RECOMMENDATION_NOT_FOUND') return
          setError(nextError)
        })
        .finally(() => {
          if (!controller.signal.aborted) setLoading(false)
        })
    }, 0)
    return () => { window.clearTimeout(timer); controller.abort() }
  }, [knownArtifactId, match.match_id])

  async function generate() {
    if (!canAnalyze || generating) return
    setGenerating(true); setError(null)
    try {
      const input: CreateRecommendationInput = {
        match_id: match.match_id,
        target_job_id: match.target_job_id,
      }
      const result = await createRecommendation(input)
      setArtifact(result)
      onOpenArtifact?.(result.recommendation_id)
    } catch (nextError) { setError(nextError) } finally { setGenerating(false) }
  }

  return <div className="cw-detail-canvas growth-workspace">
    <header className="growth-page-header">
      <div><h1>{text('成长方案', 'Growth plan')}</h1><p>{jobTitle}</p></div>
      {artifact ? <Button variant="quiet" disabled={!canAnalyze || generating} onClick={() => void generate()}>{generating ? <><LoaderCircle className="cw-spin" size={14} />{text('生成中', 'Generating')}</> : <><RefreshCw size={14} />{text('重新生成', 'Regenerate')}</>}</Button> : null}
    </header>
    <WorkspaceTabs value="recommendations" onChange={onViewChange} />
    {error ? <Notice tone="danger">{errorText(error, english)}</Notice> : null}
    {loading ? <LoadingLine label={text('正在读取成长方案', 'Loading growth plan')} /> : null}
    {generating ? <div className="growth-generation-status" role="status"><LoaderCircle size={17} className="cw-spin" /><strong>{text('正在定位岗位痛点并生成学习与实践内容', 'Identifying job gaps and generating learning and practice content')}</strong></div> : null}
    {!loading && !artifact ? <section className="growth-empty"><div className="growth-empty__mark"><Sparkles size={22} /></div><h2>{text('生成针对岗位痛点的成长方案', 'Generate a growth plan for the target job gaps')}</h2><p>{text('直接给出应该掌握的机制、需要完成的实践、可检查交付物和验收证据。', 'Get the mechanisms to learn, practice tasks to complete, inspectable deliverables, and acceptance evidence.')}</p><Button variant="primary" disabled={!canAnalyze || generating} onClick={() => void generate()}>{generating ? <><LoaderCircle className="cw-spin" size={14} />{text('正在生成', 'Generating')}</> : <><Sparkles size={14} />{text('生成成长方案', 'Generate growth plan')}</>}</Button></section> : null}
    {artifact ? <RecommendationResult recommendation={artifact} /> : null}
  </div>
}

const growthDimensionLabels: Record<GrowthDimension, string> = {
  technical_foundation: '核心技术',
  hands_on_delivery: '项目交付',
  domain_context: '业务场景',
  evidence_strength: '经历证据',
  interview_readiness: '面试准备',
  career_positioning: '岗位定位',
}

function GenerationBadge({ generator }: { generator: Recommendation['generator'] }) {
  const { text } = useUiLanguage()
  return <span className={`growth-generator${generator === 'structured_llm' ? ' is-ai' : ''}`}><Sparkles size={13} />{generator === 'structured_llm' ? text('AI 岗位规划', 'AI job planning') : text('证据分析', 'Evidence analysis')}</span>
}

function GrowthInsight({ title, values, tone = 'neutral' }: { title: string; values: string[]; tone?: 'neutral' | 'strength' | 'risk' }) {
  if (!values.length) return null
  return <section className={`growth-insight growth-insight--${tone}`}><h3>{title}</h3><ul>{values.map((value) => <li key={value}>{value}</li>)}</ul></section>
}

function RecommendationResult({ recommendation }: { recommendation: Recommendation }) {
  const { english, text } = useUiLanguage()
  const visibleDimensionLabels: Record<GrowthDimension, string> = english ? {
    technical_foundation: 'Core technology', hands_on_delivery: 'Project delivery', domain_context: 'Business context', evidence_strength: 'Experience evidence', interview_readiness: 'Interview readiness', career_positioning: 'Job positioning',
  } : growthDimensionLabels
  const highPriorityCount = recommendation.items.filter((item) => item.priority === 'high').length
  return <section className="growth-result" aria-label={text('岗位成长方案', 'Job growth plan')}>
    <section className="growth-overview">
      <div className="growth-overview__heading"><h2>{text('岗位定位', 'Job positioning')}</h2><GenerationBadge generator={recommendation.generator} /></div>
      <p className="growth-overview__summary">{recommendation.positioning_summary || recommendation.summary || text('围绕岗位关键差距安排下一步。', 'Plan the next steps around the key gaps for this job.')}</p>
      <div className="growth-overview__metrics">
        <div><span>{text('岗位证据覆盖', 'Job evidence coverage')}</span><strong>{formatPercent(recommendation.overall_score, english)}</strong></div>
        <div><span>{text('优先处理', 'High priority')}</span><strong>{highPriorityCount}</strong></div>
        <div><span>{text('成长重点', 'Growth priorities')}</span><strong>{recommendation.items.length}</strong></div>
      </div>
    </section>
    {recommendation.generation_warning ? <Notice tone="warning">{recommendation.generation_warning}</Notice> : null}
    <div className="growth-insight-grid">
      <GrowthInsight tone="strength" title={text('已有基础', 'Existing foundation')} values={recommendation.strengths ?? []} />
      <GrowthInsight tone="risk" title={text('关键痛点', 'Key gaps')} values={recommendation.risk_flags ?? []} />
    </div>
    <section className="growth-action-section">
      <div className="growth-section-heading"><h2>{text('针对痛点的成长方案', 'Growth plan for key gaps')}</h2></div>
      <div className="growth-action-list">
        {recommendation.items.map((item, index) => <article key={item.item_id} className={`growth-action-card growth-action-card--${item.priority}`}>
          <div className="growth-action-card__heading">
            <div><span className="growth-action-index">{String(index + 1).padStart(2, '0')}</span><span className="growth-dimension">{visibleDimensionLabels[item.dimension] ?? text('岗位能力', 'Job capability')}</span></div>
            <span className={`growth-priority growth-priority--${item.priority}`}>{item.priority === 'high' ? text('优先处理', 'High priority') : item.priority === 'medium' ? text('重点补齐', 'Important') : text('继续完善', 'Continue improving')}</span>
          </div>
          <h3>{item.title}</h3>
          <div className="growth-pain-point"><span>{text('为什么这是痛点', 'Why this is a gap')}</span><p>{item.reason}</p></div>
          {item.current_state || item.target_state ? <div className="growth-state-transition"><div><span>{text('当前情况', 'Current state')}</span><p>{item.current_state || text('现有材料尚未证明', 'Current evidence does not demonstrate this yet')}</p></div><ArrowRight size={16} /><div><span>{text('需要达到', 'Target state')}</span><p>{item.target_state || text('完成岗位相关验证', 'Complete job-relevant validation')}</p></div></div> : null}
          <div className="growth-action-content">
            <div><h4>{text('应该学什么', 'What to learn')}</h4><ul>{item.learning_topics.map((topic) => <li key={topic}>{topic}</li>)}</ul></div>
            <div><h4>{text('实践任务', 'Practice tasks')}</h4><ul>{item.practice_tasks.map((task) => <li key={task}>{task}</li>)}</ul></div>
          </div>
          {item.deliverable ? <div className="growth-deliverable"><span>{text('必须产出的交付物', 'Required deliverable')}</span><strong>{item.deliverable}</strong></div> : null}
          <div className="growth-validation-grid">
            {item.success_criteria.length ? <div><h4>{text('验收标准', 'Acceptance criteria')}</h4><ul className="growth-check-list">{item.success_criteria.map((criterion) => <li key={criterion}><Check size={14} />{criterion}</li>)}</ul></div> : null}
            {item.evidence_to_collect.length ? <div><h4>{text('需要留存的证据', 'Evidence to retain')}</h4><ul>{item.evidence_to_collect.map((evidence) => <li key={evidence}>{evidence}</li>)}</ul></div> : null}
          </div>
        </article>)}
      </div>
    </section>
    {recommendation.interview_focus?.length ? <section className="growth-interview-focus"><h2>{text('面试追问', 'Interview follow-ups')}</h2><ol>{recommendation.interview_focus.map((question) => <li key={question}>{question}</li>)}</ol></section> : null}
  </section>
}

export function CandidateWorkflowPage({
  surface, initialResumeId, initialMatchId, initialNewAnalysis = false, initialRecommendationId, initialDevelopmentView, canManageResumes = false, canAnalyze = false, onResumeSelected, onResumeClosed, onOpenParse, onMatchSelected, onMatchClosed, onOpenResume, onOpenArtifact, onStartMatching, onViewChange,
}: CandidateWorkflowPageProps) {
  if (surface === 'resumes') return <ResumeWorkspace initialResumeId={initialResumeId} canManageResumes={canManageResumes} onResumeSelected={onResumeSelected} onResumeClosed={onResumeClosed} onOpenParse={onOpenParse ?? (() => {})} />
  return <MatchingWorkspace initialMatchId={initialMatchId} initialNewAnalysis={initialNewAnalysis} initialResumeId={initialResumeId} initialRecommendationId={initialRecommendationId} initialDevelopmentView={initialDevelopmentView} canManageResumes={canManageResumes} canAnalyze={canAnalyze} onMatchSelected={onMatchSelected} onMatchClosed={onMatchClosed} onOpenResume={onOpenResume} onOpenArtifact={onOpenArtifact} onStartMatching={onStartMatching} onViewChange={onViewChange} />
}
