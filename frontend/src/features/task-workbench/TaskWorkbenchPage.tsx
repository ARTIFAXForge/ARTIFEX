import { useEffect, useRef, useState, type ReactNode } from 'react'
import type { LucideIcon } from 'lucide-react'
import {
  ArrowUp,
  BookOpen,
  Bot,
  ChevronDown,
  Clock3,
  ClipboardCheck,
  Database,
  Download,
  FileText,
  FileUser,
  Network,
  PanelLeft,
  PanelRightOpen,
  Plus,
  Radar,
  UsersRound,
  WandSparkles,
  Workflow,
  X,
} from 'lucide-react'
import type { WorkspaceSection } from '../../components/navigation/navigationConfig'
import { AgentRunTimeline } from '../agent/AgentRunTimeline'
import { isAgentRunTerminal } from '../agent/agentLogic'
import { useAgentRun } from '../agent/useAgentRun'
import { getHealth } from '../health/api'
import { getImportTasks, type ImportTaskSummary } from '../imports/api'
import './TaskWorkbenchPage.css'

/**
 * The server validates workflow_name/workflow_version but exposes no registry
 * to discover them, so the workbench pins the one workflow the backend team
 * confirmed. Replace this once an enumeration endpoint exists.
 */
const defaultWorkflowName = 'job_research'
const defaultWorkflowVersion = '1'

type TaskWorkbenchPageProps = {
  onNavigate: (section: WorkspaceSection) => void
  onOpenImportTask?: (taskId: string) => void
  embedded?: boolean
  /** Mirrors the server's agent.run guard on every /agent route. */
  canRunAgent?: boolean
  /**
   * Scopes the Agent event stream. The socket cannot send the workspace
   * header, so the id has to travel with the connection instead.
   */
  workspaceId?: string
  initialRunId?: string
  onRunChange?: (
    runId: string | null,
    options?: { replace?: boolean },
  ) => void
}

type RailGroup =
  | 'workspace'
  | 'recent'
  | 'data'
  | 'knowledge'
  | 'analysis'
  | 'governance'
type ServiceState = 'checking' | 'ready' | 'unavailable'
type RecentImportsState =
  | { status: 'loading' }
  | { status: 'success'; items: ImportTaskSummary[] }
  | { status: 'error' }

type ResourceItem = {
  section: WorkspaceSection
  label: string
  icon: LucideIcon
  badge?: string
}

const isDesktopPreview =
  new URLSearchParams(window.location.search).get('layout') === 'desktop'

const dataItems: ResourceItem[] = [
  { section: 'data-sources', label: '数据源', icon: Database, badge: 'JD' },
  { section: 'imports', label: '导入运行', icon: Download },
  { section: 'resumes', label: '解析记录', icon: FileUser },
]

const knowledgeItems: ResourceItem[] = [
  { section: 'jobs', label: '岗位库', icon: FileText },
  { section: 'fields', label: '领域字典', icon: BookOpen },
  { section: 'skills', label: '技能库', icon: WandSparkles },
  { section: 'graphs', label: '能力图谱', icon: Network },
]

const analysisItems: ResourceItem[] = [
  { section: 'matching', label: '人岗匹配', icon: UsersRound },
]

const governanceItems: ResourceItem[] = [
  { section: 'discovery-records', label: '发现岗位记录', icon: Radar },
  { section: 'extraction-runs', label: '抽取记录', icon: ClipboardCheck },
  { section: 'audit', label: '审计记录', icon: Clock3 },
]

const taskStatusLabels: Record<ImportTaskSummary['status'], string> = {
  pending: '等待处理',
  running: '处理中',
  succeeded: '已完成',
  failed: '失败',
  cancelled: '已取消',
}

function getImportTaskTitle(task: ImportTaskSummary) {
  if (task.origin === 'discovery') {
    return '岗位发现结果'
  }
  const message = task.message?.trim()
  return message && message.length <= 56 ? message : '岗位 JD 导入'
}

function getImportTaskMeta(task: ImportTaskSummary) {
  if (task.origin === 'discovery' && task.review_status === 'pending') {
    return `汇总 ${task.discovery_run_count} 次发现 · 待人工确认 · 默认导入 0 条`
  }
  const total = task.accepted_count + task.rejected_count
  const progress = total > 0 ? `${task.processed_count}/${total} 条` : '等待数据'
  const taskType = task.origin === 'discovery' ? '岗位发现' : '岗位 JD 导入'
  return `${taskType} · ${taskStatusLabels[task.status]} · ${progress}`
}

function RailSection({
  id,
  label,
  isOpen,
  onToggle,
  children,
}: {
  id: RailGroup
  label: string
  isOpen: boolean
  onToggle: (id: RailGroup) => void
  children: ReactNode
}) {
  return (
    <section className={`task-workbench__rail-section${id === 'recent' ? ' task-workbench__rail-section--recent' : ''}`}>
      <button
        className="task-workbench__section-toggle"
        type="button"
        aria-expanded={isOpen}
        aria-controls={`task-workbench-${id}`}
        onClick={() => onToggle(id)}
      >
        <span>{label}</span>
        <ChevronDown
          aria-hidden="true"
          className={isOpen ? '' : 'is-collapsed'}
          size={14}
          strokeWidth={1.7}
        />
      </button>
      {isOpen && (
        <div id={`task-workbench-${id}`} className="task-workbench__section-content">
          {children}
        </div>
      )}
    </section>
  )
}

function ResourceLinks({
  items,
  onNavigate,
}: {
  items: ResourceItem[]
  onNavigate: (section: WorkspaceSection) => void
}) {
  return items.map(({ section, label, icon: Icon, badge }) => (
    <button
      className={`task-workbench__nav-link task-workbench__nav-link--${section}`}
      key={section}
      type="button"
      onClick={() => onNavigate(section)}
    >
      <span className="task-workbench__nav-icon" aria-hidden="true">
        {badge ? (
          <span className="task-workbench__resource-badge">{badge}</span>
        ) : (
          <Icon size={16} strokeWidth={1.65} />
        )}
      </span>
      {label}
    </button>
  ))
}

export function TaskWorkbenchPage({
  onNavigate,
  onOpenImportTask,
  embedded = false,
  canRunAgent = false,
  workspaceId,
  initialRunId,
  onRunChange,
}: TaskWorkbenchPageProps) {
  const [taskDraft, setTaskDraft] = useState('')
  const agent = useAgentRun({
    workflowName: defaultWorkflowName,
    workflowVersion: defaultWorkflowVersion,
    workspaceId,
    initialRunId,
  })
  const [isRailOpen, setIsRailOpen] = useState(false)
  const [isCompactLayout, setIsCompactLayout] = useState(() =>
    window.matchMedia('(max-width: 959px)').matches,
  )
  const [openGroups, setOpenGroups] = useState<Record<RailGroup, boolean>>({
    workspace: true,
    recent: true,
    data: true,
    knowledge: true,
    analysis: true,
    governance: true,
  })
  const [serviceState, setServiceState] = useState<ServiceState>('checking')
  const [recentImports, setRecentImports] = useState<RecentImportsState>({
    status: 'loading',
  })
  const mobileMenuRef = useRef<HTMLButtonElement>(null)
  const railRef = useRef<HTMLElement>(null)

  useEffect(() => {
    if (embedded) return

    const media = window.matchMedia('(max-width: 959px)')
    const handleChange = () => {
      setIsCompactLayout(media.matches)
      if (!media.matches) setIsRailOpen(false)
    }
    media.addEventListener('change', handleChange)
    return () => media.removeEventListener('change', handleChange)
  }, [embedded])

  useEffect(() => {
    if (embedded) return

    if (!isCompactLayout || !isRailOpen) return

    const rail = railRef.current
    const previousOverflow = document.body.style.overflow
    document.body.style.overflow = 'hidden'

    const getFocusable = () =>
      Array.from(
        rail?.querySelectorAll<HTMLButtonElement>('button:not([disabled])') ?? [],
      )
    window.requestAnimationFrame(() => getFocusable()[0]?.focus())

    function handleKeyDown(event: KeyboardEvent) {
      if (event.key === 'Escape') {
        event.preventDefault()
        setIsRailOpen(false)
        window.requestAnimationFrame(() => mobileMenuRef.current?.focus())
        return
      }
      if (event.key !== 'Tab') return
      const focusable = getFocusable()
      if (focusable.length === 0) return
      const first = focusable[0]
      const last = focusable[focusable.length - 1]
      if (event.shiftKey && document.activeElement === first) {
        event.preventDefault()
        last.focus()
      } else if (!event.shiftKey && document.activeElement === last) {
        event.preventDefault()
        first.focus()
      }
    }

    document.addEventListener('keydown', handleKeyDown)
    return () => {
      document.body.style.overflow = previousOverflow
      document.removeEventListener('keydown', handleKeyDown)
    }
  }, [embedded, isCompactLayout, isRailOpen])

  useEffect(() => {
    if (embedded) return

    const controller = new AbortController()
    void getHealth(controller.signal)
      .then(() => {
        if (!controller.signal.aborted) setServiceState('ready')
      })
      .catch(() => {
        if (!controller.signal.aborted) setServiceState('unavailable')
      })
    return () => controller.abort()
  }, [embedded])

  useEffect(() => {
    if (embedded) return

    const controller = new AbortController()
    void getImportTasks({ page: 1, pageSize: 3, signal: controller.signal })
      .then((data) => {
        if (!controller.signal.aborted) {
          setRecentImports({ status: 'success', items: data.items })
        }
      })
      .catch(() => {
        if (!controller.signal.aborted) setRecentImports({ status: 'error' })
      })
    return () => controller.abort()
  }, [embedded])

  function toggleGroup(id: RailGroup) {
    setOpenGroups((current) => ({ ...current, [id]: !current[id] }))
  }

  function handleNavigate(section: WorkspaceSection) {
    setIsRailOpen(false)
    onNavigate(section)
  }

  function handleStartNewTask() {
    if (!agent.startNewSession()) return
    setTaskDraft('')
    setIsRailOpen(false)
    onRunChange?.(null)
    window.requestAnimationFrame(() => {
      document.getElementById('task-workbench-input')?.focus()
    })
  }

  const hasActiveRun = Boolean(
    agent.run && !isAgentRunTerminal(agent.run.status),
  )
  const isComposerLocked = Boolean(agent.run) || agent.isRestoring
  const visibleRunId = agent.run?.run_id

  useEffect(() => {
    if (!visibleRunId || visibleRunId === initialRunId) return
    let active = true
    queueMicrotask(() => {
      if (active) onRunChange?.(visibleRunId, { replace: true })
    })
    return () => {
      active = false
    }
  }, [initialRunId, onRunChange, visibleRunId])

  const serviceLabel =
    serviceState === 'ready'
      ? '服务在线'
      : serviceState === 'unavailable'
        ? '服务不可用'
        : '检查服务状态'

  const workbenchClassName = [
    'task-workbench',
    isDesktopPreview ? 'task-workbench--desktop-preview' : '',
    embedded ? 'task-workbench--embedded' : '',
  ].filter(Boolean).join(' ')
  const MainElement = embedded ? 'div' : 'main'

  return (
    <div className={workbenchClassName}>
      {!embedded && <a className="skip-link" href="#task-workbench-main">跳至主要内容</a>}
      {!embedded && <header className="task-workbench__topbar">
        <div className="task-workbench__topbar-left">
          <button
            ref={mobileMenuRef}
            className="task-workbench__mobile-menu"
            type="button"
            aria-label={isRailOpen ? '关闭工作区导航' : '打开工作区导航'}
            aria-expanded={isRailOpen}
            onClick={() => {
              if (isRailOpen) {
                setIsRailOpen(false)
                window.requestAnimationFrame(() => mobileMenuRef.current?.focus())
              } else {
                setIsRailOpen(true)
              }
            }}
          >
            {isRailOpen ? <X size={18} /> : <PanelLeft size={18} />}
          </button>
          <span className="task-workbench__brand">ARTIFEX</span>
          <span className="task-workbench__workspace-context">岗位研究工作区</span>
          <span
            className={`task-workbench__service task-workbench__service--${serviceState}`}
            role="status"
            title={serviceState === 'unavailable' ? '服务状态暂不可用' : undefined}
          >
            <span aria-hidden="true" />
            {serviceLabel}
          </span>
        </div>

        <button
          className="task-workbench__inspector-trigger"
          type="button"
          disabled
          title="选择对象后查看详情"
          aria-label="检查器：尚未选择对象"
        >
          <PanelRightOpen aria-hidden="true" size={15} strokeWidth={1.8} />
          <span>检查器</span>
        </button>
      </header>}

      <div className="task-workbench__body">
        {!embedded && <aside
          ref={railRef}
          className={`task-workbench__rail${isRailOpen ? ' is-open' : ''}`}
          aria-label="项目与资源导航"
          aria-hidden={isCompactLayout && !isRailOpen ? true : undefined}
          inert={isCompactLayout && !isRailOpen ? true : undefined}
        >
          <div className="task-workbench__rail-head">
            <div className="task-workbench__workspace-switcher">
              <span className="task-workbench__workspace-mark" aria-hidden="true"><img src="/artifex-hammer-mark-transparent.png" alt="" /></span>
              <span className="task-workbench__workspace-name">岗位研究</span>
            </div>
            <div className="task-workbench__rail-tools">
              <button
                className="task-workbench__rail-tool"
                type="button"
                aria-label="快速发起 Agent 任务"
                disabled={!canRunAgent || hasActiveRun}
                title={hasActiveRun
                  ? '当前任务尚未结束，请先取消或等待完成'
                  : canRunAgent ? '开始一项新任务' : '当前角色没有 Agent 运行权限'}
                onClick={handleStartNewTask}
              >
                <Plus aria-hidden="true" size={16} />
              </button>
            </div>
          </div>

          <button
            className="task-workbench__new-task"
            type="button"
            disabled={!canRunAgent || hasActiveRun}
            title={hasActiveRun
              ? '当前任务尚未结束，请先取消或等待完成'
              : canRunAgent ? '开始新任务' : '当前角色没有 Agent 运行权限'}
            onClick={handleStartNewTask}
          >
            <Plus aria-hidden="true" size={16} strokeWidth={1.8} />
            发起 Agent 任务
          </button>

          <nav className="task-workbench__rail-nav" aria-label="工作区资源">
            <RailSection id="workspace" label="工作区" isOpen={openGroups.workspace} onToggle={toggleGroup}>
              <button className="task-workbench__nav-link task-workbench__nav-link--dashboard is-active" type="button" onClick={() => handleNavigate('agent')}>
                <span className="task-workbench__nav-icon task-workbench__nav-icon--sparkles" aria-hidden="true"><Workflow size={16} strokeWidth={1.7} /></span>
                Agent 工作台
              </button>
            </RailSection>

            <RailSection id="data" label="数据与导入" isOpen={openGroups.data} onToggle={toggleGroup}><ResourceLinks items={dataItems} onNavigate={handleNavigate} /></RailSection>
            <RailSection id="knowledge" label="岗位知识" isOpen={openGroups.knowledge} onToggle={toggleGroup}><ResourceLinks items={knowledgeItems} onNavigate={handleNavigate} /></RailSection>
            <RailSection id="analysis" label="分析与提升" isOpen={openGroups.analysis} onToggle={toggleGroup}><ResourceLinks items={analysisItems} onNavigate={handleNavigate} /></RailSection>
            <RailSection id="governance" label="治理" isOpen={openGroups.governance} onToggle={toggleGroup}><ResourceLinks items={governanceItems} onNavigate={handleNavigate} /></RailSection>

            <RailSection id="recent" label="最近导入" isOpen={openGroups.recent} onToggle={toggleGroup}>
              {recentImports.status === 'loading' && <div className="task-workbench__rail-empty"><Clock3 aria-hidden="true" size={15} /><span>正在读取…</span></div>}
              {recentImports.status === 'error' && <div className="task-workbench__rail-empty"><Clock3 aria-hidden="true" size={15} /><span>暂时无法读取</span></div>}
              {recentImports.status === 'success' && recentImports.items.length === 0 && <div className="task-workbench__rail-empty"><Clock3 aria-hidden="true" size={15} /><span>暂无导入运行</span></div>}
              {recentImports.status === 'success' && recentImports.items.map((task) => (
                <button key={task.task_id} className="task-workbench__nav-link task-workbench__recent-import" type="button" onClick={() => { setIsRailOpen(false); onOpenImportTask?.(task.task_id) }}>
                  <Clock3 aria-hidden="true" size={15} />
                  <span><strong>{getImportTaskTitle(task)}</strong><small>{getImportTaskMeta(task)}</small></span>
                </button>
              ))}
            </RailSection>
          </nav>
        </aside>}

        {!embedded && isRailOpen && <button className="task-workbench__rail-backdrop" type="button" aria-label="关闭工作区导航" onClick={() => { setIsRailOpen(false); window.requestAnimationFrame(() => mobileMenuRef.current?.focus()) }} />}

        <MainElement
          id="task-workbench-main"
          className="task-workbench__main"
          aria-labelledby="task-workbench-title"
          aria-hidden={isCompactLayout && isRailOpen ? true : undefined}
          inert={isCompactLayout && isRailOpen ? true : undefined}
        >
          <div className="task-workbench__reading-column">
            <header className="task-workbench__agent-intro">
              <div className="task-workbench__agent-eyebrow">
                <Bot size={16} strokeWidth={1.7} aria-hidden="true" />
                <span>Agent 工作台</span>
              </div>
              <h1 id="task-workbench-title">发起岗位研究任务</h1>
              <p>描述目标后提交；涉及写入的高风险操作会在执行前展示服务端脱敏摘要，由你批准或拒绝。</p>
              <div className="task-workbench__agent-scope" aria-label="Agent 当前能力范围">
                <span><strong>运行模式</strong> Ask me</span>
                <span><strong>监督能力</strong> 暂停、恢复、取消、追问、操作审批</span>
              </div>
            </header>
            <form
              className="task-workbench__composer"
              aria-label="岗位任务输入"
              onSubmit={(event) => {
                event.preventDefault()
                if (!canRunAgent) return
                void agent.submit(taskDraft).then((created) => {
                  if (created) {
                    setTaskDraft('')
                    onRunChange?.(created.run_id)
                  }
                })
              }}
            >
              <label className="task-workbench__sr-only" htmlFor="task-workbench-input">任务描述</label>
              <textarea
                id="task-workbench-input"
                value={taskDraft}
                disabled={!canRunAgent || agent.isSubmitting || isComposerLocked}
                placeholder={
                  canRunAgent
                    ? '描述你要交给 Agent 的岗位任务，例如「梳理后端工程师岗位的核心技能要求」。'
                    : '当前角色没有 Agent 运行权限，仅所有者、管理员、数据管理员和分析师可以发起任务。'
                }
                rows={2}
                onChange={(event) => setTaskDraft(event.target.value)}
                onKeyDown={(event) => {
                  if (event.key === 'Enter' && (event.metaKey || event.ctrlKey)) {
                    event.currentTarget.form?.requestSubmit()
                  }
                }}
              />
              <div className="task-workbench__composer-bottom">
                <button
                  className="task-workbench__send-button"
                  type="submit"
                  disabled={!canRunAgent || agent.isSubmitting || isComposerLocked || !taskDraft.trim()}
                  title={canRunAgent ? '发起任务（Ctrl/Cmd + Enter）' : '当前角色没有 Agent 运行权限'}
                  aria-label={agent.isSubmitting ? '正在发起任务' : '发起任务'}
                >
                  <ArrowUp aria-hidden="true" size={17} />
                </button>
              </div>
            </form>

            {agent.error && (
              <p className="task-workbench__composer-error" role="alert">
                {agent.error}
                <button type="button" onClick={agent.dismissError}>关闭</button>
              </p>
            )}

            {agent.isRestoring && !agent.run && (
              <p className="agent-run__notice" role="status">正在从服务端恢复运行…</p>
            )}

            {agent.run ? (
              <AgentRunTimeline
                run={agent.run}
                events={agent.events}
                messages={agent.messages}
                pendingInput={agent.pendingInput}
                action={agent.action}
                answerErrors={agent.answerErrors}
                actionError={agent.actionError}
                isControlPending={agent.isControlPending}
                isAnswering={agent.isAnswering}
                isActionLoading={agent.isActionLoading}
                isDecidingAction={agent.isDecidingAction}
                streamStatus={agent.streamStatus}
                onControl={(action) => void agent.control(action)}
                onAnswer={(answers) => void agent.answer(answers)}
                onDecideAction={(outcome, reason) => void agent.decideAction(outcome, reason)}
              />
            ) : null}
          </div>
        </MainElement>
      </div>
    </div>
  )
}
