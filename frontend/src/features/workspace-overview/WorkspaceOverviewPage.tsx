import { useEffect, useState, type ReactNode } from 'react'
import {
  ArrowRight,
  Bot,
  BriefcaseBusiness,
  CheckSquare,
  Clock3,
  Database,
  FileText,
  FileUser,
  Network,
  RefreshCw,
  ShieldCheck,
  Sparkles,
  type LucideIcon,
} from 'lucide-react'
import {
  canRoleReachSection,
  type WorkspaceSection,
} from '../../components/navigation/navigationConfig'
import type { WorkspaceRole } from '../auth/api'
import { getDataSources } from '../data-sources/api'
import { getHealth } from '../health/api'
import {
  getImportTasks,
  type ImportTaskPage,
  type ImportTaskSummary,
} from '../imports/api'
import { getJobs } from '../jobs/api'
import { getReviewItems } from '../reviews/api'
import './WorkspaceOverviewPage.css'

type Loadable<T> =
  | { status: 'loading' }
  | { status: 'success'; value: T }
  | { status: 'error' }

type OverviewSnapshot = {
  health: Loadable<'online'>
  dataSources: Loadable<number>
  jobs: Loadable<number>
  pendingReviews: Loadable<number>
  imports: Loadable<ImportTaskPage>
}

type WorkflowStep = {
  section: WorkspaceSection
  label: string
  icon: LucideIcon
}

type WorkflowDefinition = {
  id: string
  eyebrow: string
  title: string
  description: string
  icon: LucideIcon
  steps: WorkflowStep[]
}

type WorkspaceOverviewPageProps = {
  role: WorkspaceRole
  canRunAgent: boolean
  onNavigate: (section: WorkspaceSection) => void
  onOpenImportTask?: (taskId: string) => void
}

const initialSnapshot: OverviewSnapshot = {
  health: { status: 'loading' },
  dataSources: { status: 'loading' },
  jobs: { status: 'loading' },
  pendingReviews: { status: 'loading' },
  imports: { status: 'loading' },
}

const workflows: WorkflowDefinition[] = [
  {
    id: 'jobs',
    eyebrow: '岗位对象',
    title: '岗位工作流',
    description: '从可信数据源进入导入运行，再沉淀岗位与能力图谱。',
    icon: BriefcaseBusiness,
    steps: [
      { section: 'data-sources', label: '数据源', icon: Database },
      { section: 'imports', label: '导入运行', icon: Clock3 },
      { section: 'jobs', label: '岗位库', icon: FileText },
      { section: 'graphs', label: '能力图谱', icon: Network },
    ],
  },
  {
    id: 'candidates',
    eyebrow: '候选人对象',
    title: '候选人工作流',
    description: '保留简历证据，完成人工复核，再进入人岗匹配。',
    icon: FileUser,
    steps: [
      { section: 'resumes', label: '简历解析', icon: FileUser },
      { section: 'resume-skill-reviews', label: '技能复核', icon: CheckSquare },
      { section: 'matching', label: '人岗匹配', icon: Sparkles },
    ],
  },
  {
    id: 'governance',
    eyebrow: '共享标准',
    title: '标准与治理',
    description: '维护领域与技能标准，通过审核闸门形成可追溯变更。',
    icon: ShieldCheck,
    steps: [
      { section: 'fields', label: '领域字典', icon: FileText },
      { section: 'skills', label: '技能库', icon: Sparkles },
      { section: 'reviews', label: '审核队列', icon: CheckSquare },
      { section: 'audit', label: '审计记录', icon: Clock3 },
    ],
  },
]

const importStatusLabels: Record<ImportTaskSummary['status'], string> = {
  pending: '等待处理',
  running: '处理中',
  succeeded: '已完成',
  failed: '失败',
  cancelled: '已取消',
}

async function settle<T>(promise: Promise<T>): Promise<Loadable<T>> {
  try {
    return { status: 'success', value: await promise }
  } catch {
    return { status: 'error' }
  }
}

function formatUpdatedAt(value: string): string {
  const date = new Date(value)
  if (Number.isNaN(date.getTime())) return '更新时间未知'

  return new Intl.DateTimeFormat('zh-CN', {
    month: 'numeric',
    day: 'numeric',
    hour: '2-digit',
    minute: '2-digit',
  }).format(date)
}

function Fact({
  label,
  state,
  suffix = '',
}: {
  label: string
  state: Loadable<number | 'online'>
  suffix?: string
}) {
  const value = state.status === 'loading'
    ? '读取中'
    : state.status === 'error'
      ? '暂不可用'
      : state.value === 'online'
        ? '服务在线'
        : `${state.value}${suffix}`

  return (
    <div className="workspace-overview__fact" role="listitem">
      <span>{label}</span>
      <strong className={`workspace-overview__fact-value workspace-overview__fact-value--${state.status}`}>
        {state.status === 'success' && state.value === 'online' && (
          <i aria-hidden="true" />
        )}
        {value}
      </strong>
    </div>
  )
}

function WorkflowCard({
  workflow,
  role,
  onNavigate,
}: {
  workflow: WorkflowDefinition
  role: WorkspaceRole
  onNavigate: (section: WorkspaceSection) => void
}) {
  const Icon = workflow.icon
  const visibleSteps = workflow.steps.filter((step) =>
    canRoleReachSection(role, step.section),
  )

  return (
    <article className="workspace-overview__workflow">
      <header>
        <span className="workspace-overview__workflow-icon" aria-hidden="true">
          <Icon size={19} strokeWidth={1.7} />
        </span>
        <div>
          <span>{workflow.eyebrow}</span>
          <h3>{workflow.title}</h3>
          <p>{workflow.description}</p>
        </div>
      </header>
      <ol className="workspace-overview__steps">
        {visibleSteps.map((step, index) => {
          const StepIcon = step.icon
          return (
            <li key={step.section}>
              <button type="button" onClick={() => onNavigate(step.section)}>
                <span className="workspace-overview__step-number">
                  {String(index + 1).padStart(2, '0')}
                </span>
                <StepIcon size={15} strokeWidth={1.7} aria-hidden="true" />
                <span>{step.label}</span>
                <ArrowRight size={14} strokeWidth={1.7} aria-hidden="true" />
              </button>
            </li>
          )
        })}
      </ol>
    </article>
  )
}

function OverviewPanel({
  title,
  action,
  children,
}: {
  title: string
  action?: ReactNode
  children: ReactNode
}) {
  return (
    <section className="workspace-overview__panel">
      <header className="workspace-overview__panel-header">
        <h2>{title}</h2>
        {action}
      </header>
      {children}
    </section>
  )
}

export function WorkspaceOverviewPage({
  role,
  canRunAgent,
  onNavigate,
  onOpenImportTask,
}: WorkspaceOverviewPageProps) {
  const [snapshot, setSnapshot] = useState<OverviewSnapshot>(initialSnapshot)
  const [loadVersion, setLoadVersion] = useState(0)

  useEffect(() => {
    const controller = new AbortController()

    void Promise.all([
      settle(getHealth(controller.signal)),
      settle(getDataSources({ page: 1, pageSize: 1, signal: controller.signal })),
      settle(getJobs({ page: 1, pageSize: 1, signal: controller.signal })),
      settle(getReviewItems({
        page: 1,
        pageSize: 1,
        status: 'needs_review',
        signal: controller.signal,
      })),
      settle(getImportTasks({ page: 1, pageSize: 4, signal: controller.signal })),
    ]).then(([health, dataSources, jobs, pendingReviews, imports]) => {
      if (controller.signal.aborted) return
      setSnapshot({
        health: health.status === 'success'
          ? { status: 'success', value: 'online' }
          : health,
        dataSources: dataSources.status === 'success'
          ? { status: 'success', value: dataSources.value.total }
          : dataSources,
        jobs: jobs.status === 'success'
          ? { status: 'success', value: jobs.value.total }
          : jobs,
        pendingReviews: pendingReviews.status === 'success'
          ? { status: 'success', value: pendingReviews.value.total }
          : pendingReviews,
        imports,
      })
    })

    return () => controller.abort()
  }, [loadVersion])

  const recentImports = snapshot.imports.status === 'success'
    ? snapshot.imports.value.items
    : []

  return (
    <section className="workspace-overview" aria-labelledby="workspace-overview-title">
      <header className="workspace-overview__hero">
        <div>
          <span className="workspace-overview__eyebrow">工作区概览</span>
          <h1 id="workspace-overview-title">先选择对象，再决定 Agent 如何介入</h1>
          <p>
            从岗位、候选人或治理对象进入稳定工作流。概览数字和运行状态直接读取当前工作区接口，不用演示数据补齐缺口。
          </p>
        </div>
        <button
          className="workspace-overview__primary-action"
          type="button"
          onClick={() => onNavigate('data-sources')}
        >
          开始岗位研究
          <ArrowRight size={16} aria-hidden="true" />
        </button>
      </header>

      <div className="workspace-overview__facts" role="list" aria-label="工作区实时概况">
        <Fact label="服务状态" state={snapshot.health} />
        <Fact label="数据源" state={snapshot.dataSources} suffix=" 个" />
        <Fact label="岗位" state={snapshot.jobs} suffix=" 个" />
        <Fact label="待审核" state={snapshot.pendingReviews} suffix=" 项" />
      </div>

      <div className="workspace-overview__layout">
        <section className="workspace-overview__workflows" aria-labelledby="workspace-overview-workflows">
          <header className="workspace-overview__section-heading">
            <div>
              <span>对象入口</span>
              <h2 id="workspace-overview-workflows">核心工作流</h2>
            </div>
            <p>每条路径都从真实资源页面开始，Agent 不替代人工治理与确定性操作。</p>
          </header>
          <div className="workspace-overview__workflow-list">
            {workflows.map((workflow) => (
              <WorkflowCard
                key={workflow.id}
                workflow={workflow}
                role={role}
                onNavigate={onNavigate}
              />
            ))}
          </div>
        </section>

        <aside className="workspace-overview__side" aria-label="工作区动态与能力边界">
          <OverviewPanel
            title="最近导入"
            action={snapshot.imports.status === 'error' ? (
              <button
                className="workspace-overview__text-action"
                type="button"
                onClick={() => {
                  setSnapshot(initialSnapshot)
                  setLoadVersion((version) => version + 1)
                }}
              >
                <RefreshCw size={14} aria-hidden="true" />
                重试
              </button>
            ) : (
              <button
                className="workspace-overview__text-action"
                type="button"
                onClick={() => onNavigate('imports')}
              >
                查看全部
                <ArrowRight size={14} aria-hidden="true" />
              </button>
            )}
          >
            {snapshot.imports.status === 'loading' && (
              <div className="workspace-overview__loading" role="status">
                <span /><span /><span />
                正在读取运行
              </div>
            )}
            {snapshot.imports.status === 'error' && (
              <p className="workspace-overview__empty">
                暂时无法读取导入运行。其他工作区入口仍可正常使用。
              </p>
            )}
            {snapshot.imports.status === 'success' && recentImports.length === 0 && (
              <p className="workspace-overview__empty">
                当前没有导入运行。先从数据源选择一个活动来源。
              </p>
            )}
            {recentImports.length > 0 && (
              <ul className="workspace-overview__runs">
                {recentImports.map((task) => (
                  <li key={task.task_id}>
                    <button
                      type="button"
                      onClick={() => {
                        if (onOpenImportTask) onOpenImportTask(task.task_id)
                        else onNavigate('imports')
                      }}
                    >
                      <span className={`workspace-overview__run-state workspace-overview__run-state--${task.status}`}>
                        {importStatusLabels[task.status]}
                      </span>
                      <strong>{task.message?.trim() || '岗位 JD 导入'}</strong>
                      <small>
                        {task.processed_count}/{task.accepted_count + task.rejected_count || 0} 条
                        <span aria-hidden="true"> · </span>
                        {formatUpdatedAt(task.updated_at)}
                      </small>
                    </button>
                  </li>
                ))}
              </ul>
            )}
          </OverviewPanel>

          <OverviewPanel title="Agent 能力边界">
            <div className="workspace-overview__agent-head">
              <span aria-hidden="true"><Bot size={18} strokeWidth={1.7} /></span>
              <div>
                <strong>Agent 工作台</strong>
                <small>预览</small>
              </div>
            </div>
            <p className="workspace-overview__agent-copy">
              当前可运行固定的 <code>job_research v1</code>，并监督暂停、恢复、取消和服务端事件。
            </p>
            <dl className="workspace-overview__agent-boundary">
              <div>
                <dt>已接通</dt>
                <dd>真实 Session、Run、追问与事件流</dd>
              </div>
              <div>
                <dt>尚未成熟</dt>
                <dd>工作流目录、真实上下文选择、稳定会话历史</dd>
              </div>
            </dl>
            {canRunAgent ? (
              <button
                className="workspace-overview__agent-action"
                type="button"
                onClick={() => onNavigate('agent')}
              >
                打开 Agent 预览
                <ArrowRight size={15} aria-hidden="true" />
              </button>
            ) : (
              <p className="workspace-overview__permission-note">
                当前角色没有 Agent 运行权限，稳定业务工作流不受影响。
              </p>
            )}
          </OverviewPanel>
        </aside>
      </div>
    </section>
  )
}
