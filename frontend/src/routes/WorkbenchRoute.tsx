import {
  lazy,
  useCallback,
  useEffect,
  useRef,
  useState,
  useSyncExternalStore,
} from 'react'
import { formatVersionTimestamp } from '../buildInfo'
import { GlobalNavigationPanel } from '../components/navigation/GlobalNavigationPanel'
import { RecentNavigationPanel } from '../components/navigation/RecentNavigationPanel'
import { WorkspaceRail } from '../components/navigation/WorkspaceRail'
import {
  isRailHidden,
  subscribeToRailVisibility,
} from '../components/navigation/railVisibility.ts'
import {
  canRoleReachSection,
  navigationItemBySection,
  workspaceSectionGroups,
  workspaceSectionGroupsEn,
  workspaceSectionLabels,
  workspaceSectionLabelsEn,
  type WorkspaceSection,
} from '../components/navigation/navigationConfig'
import {
  addRecentNavigationEntry,
  clearRecentNavigationEntries,
  readRecentNavigationEntries,
  readRecentNavigationHidden,
  writeRecentNavigationEntries,
  writeRecentNavigationHidden,
} from '../components/navigation/recentNavigation'
import {
  getWorkspaceRouteHref,
  getWorkspaceRoute,
  upgradeLegacyGraphRoute,
  type WorkspaceRoute,
} from '../components/navigation/workspaceLocation'
import { readRecentSnapshotId } from '../features/graphs/graphPreferences.ts'
import { AppErrorBoundary } from '../components/shell/AppErrorBoundary'
import { ThemeToggle } from '../components/shell/ThemeToggle'
import { UserAvatarIcon } from '../components/shell/UserAvatarIcon'
import { ResourceFeedback } from '../components/workspace/ResourceWorkspace'
import { isSSOBindingCallback } from '../features/auth/accountApi'
import { buildLoginHref } from '../features/auth/authState'
import type { CurrentUser, WorkspaceAccessItem } from '../features/auth/api'
import { useAuth } from '../features/auth/authContext'
import { UserMenu } from '../features/auth/UserMenu'
import { OrganizationWorkspaceSwitcher } from '../features/organizations/OrganizationWorkspaceSwitcher.tsx'
import type { DataSource } from '../features/data-sources/api'
import { describeMissingPermission, roleHasPermission } from '../features/auth/permissions'
import { useLanguagePreference } from '../features/settings/useLanguagePreference'

const AuthLoadingPage = lazy(() => import('../features/auth/LoginPage').then((module) => ({ default: module.AuthLoadingPage })))
const AuditLogsPage = lazy(() => import('../features/audit/AuditLogsPage').then((module) => ({ default: module.AuditLogsPage })))
const DataSourcesPage = lazy(() => import('../features/data-sources/DataSourcesPage').then((module) => ({ default: module.DataSourcesPage })))
const DiscoveryRecordsPage = lazy(() => import('../features/discovery-records/DiscoveryRecordsPage').then((module) => ({ default: module.DiscoveryRecordsPage })))
const SourceImportsRoute = lazy(() => import('../features/data-sources/SourceImportsRoute').then((module) => ({ default: module.SourceImportsRoute })))
const EvidenceQualityPage = lazy(() => import('../features/evidence-quality/EvidenceQualityPage').then((module) => ({ default: module.EvidenceQualityPage })))
const ExtractionRunsPage = lazy(() => import('../features/extraction-runs/ExtractionRunsPage').then((module) => ({ default: module.ExtractionRunsPage })))
const OccupationFieldsPage = lazy(() => import('../features/fields/OccupationFieldsPage').then((module) => ({ default: module.OccupationFieldsPage })))
const GraphWorkbench = lazy(() => import('../features/graphs/GraphWorkbench').then((module) => ({ default: module.GraphWorkbench })))
const ImportsPage = lazy(() => import('../features/imports/ImportsPage').then((module) => ({ default: module.ImportsPage })))
const EvaluationPage = lazy(() => import('../features/evaluation/EvaluationPage').then((module) => ({ default: module.EvaluationPage })))
const JobsPage = lazy(() => import('../features/jobs/JobsPage').then((module) => ({ default: module.JobsPage })))
const JobVersionManagementPage = lazy(() => import('../features/jobs/JobVersionManagementPage').then((module) => ({ default: module.JobVersionManagementPage })))
const CandidateWorkflowPage = lazy(() => import('../features/candidate-workflow/CandidateWorkflowPage').then((module) => ({ default: module.CandidateWorkflowPage })))
const ResumeParsePage = lazy(() => import('../features/resume-parse/ResumeParsePage').then((module) => ({ default: module.ResumeParsePage })))
const ReviewView = lazy(() => import('../features/resume-parse/ReviewView').then((module) => ({ default: module.ReviewView })))
const ResumeVersionManagementPage = lazy(() => import('../features/resume-parse/ResumeVersionManagementPage').then((module) => ({ default: module.ResumeVersionManagementPage })))
const MatchReportPage = lazy(() => import('../features/resume-parse/MatchReportPage').then((module) => ({ default: module.MatchReportPage })))
const SettingsPage = lazy(() => import('../features/settings/SettingsPage').then((module) => ({ default: module.SettingsPage })))
const SkillsPage = lazy(() => import('../features/skills').then((module) => ({ default: module.SkillsPage })))
const AgentWorkbenchPage = lazy(() => import('../features/agent-workbench/AgentWorkbenchPage').then((module) => ({ default: module.AgentWorkbenchPage })))
const DashboardPanoramaPage = lazy(() => import('../features/dashboard-panorama/DashboardPanoramaPage').then((module) => ({ default: module.DashboardPanoramaPage })))
const NoWorkspacePage = lazy(() => import('./NoWorkspacePage'))

type NavigationPanel = 'global' | 'recent'

/**
 * switch 的穷尽检查。
 *
 * tsconfig.app.json 既没开 `strict` 也没开 `noImplicitReturns`，所以漏掉一个
 * section 的 case 不会有任何编译错误，表现是「路由能进、导航高亮正确、主内容区
 * 空白、构建通过、测试全绿」。这个 never 参数是唯一能在编译期把它变成硬错误的
 * 手段：少一个 case，`route.section` 就不是 never，这里立刻报类型错。
 *
 * 运行时的 throw 只是兜底，主内容区包在 AppErrorBoundary 里。
 */
function assertExhaustiveSection(section: never): never {
  throw new Error(`未处理的工作区区块：${String(section)}`)
}

const versionTimestamp = import.meta.env.VITE_ARTIFEX_VERSION_TIME as string

type WorkbenchAppProps = {
  user: CurrentUser
  currentWorkspace: WorkspaceAccessItem
  switchingWorkspaceId: string | null
  isLogoutPending: boolean
  onSwitchWorkspace: (workspaceId: string) => Promise<void>
  onLogout: () => Promise<void>
  /** Re-reads /auth/me after the workspace is renamed, transferred or deleted. */
  onWorkspaceChanged: () => Promise<void>
}

function WorkbenchApp({
  user,
  currentWorkspace,
  switchingWorkspaceId,
  isLogoutPending,
  onSwitchWorkspace,
  onLogout,
  onWorkspaceChanged,
}: WorkbenchAppProps) {
  const english = useLanguagePreference() === 'en-US'
  /*
   * 侧栏在 <960px 被 CSS 隐藏，顶栏用户菜单在同一断点显示。SSO 绑定回调必须交给
   * 当前可见的那一个：挂在隐藏组件上等于绑完什么都看不到，而 sessionStorage 的
   * 标记已被消费，连重放都不行。两处互斥，回调只会被消费一次。
   */
  const railHidden = useSyncExternalStore(
    subscribeToRailVisibility,
    isRailHidden,
    () => false,
  )
  const resumeUploadPendingMessage = english
    ? 'Resume files are still uploading. Wait for the upload to finish before leaving this page.'
    : '简历文件仍在上传，请等待上传完成后再离开本页。'
  const versionTimestampLabel = import.meta.env.VITE_ARTIFEX_VERSION_TIME_SOURCE === 'commit'
    ? (english ? 'Commit time' : '提交时间')
    : (english ? 'Build time' : '构建时间')
  /**
   * 旧形状的图谱链接（/app/graphs/fields/:code 等）已经分享出去了，不能 404。
   * 有最近快照就补成快照层级，否则落到实时切片；补齐后的 route 序列化回去就是
   * 新形状，下面那条 replaceState 对账会顺手把地址栏也升级掉。
   */
  const upgradeRoute = useCallback(
    (nextRoute: WorkspaceRoute) => upgradeLegacyGraphRoute(
      nextRoute,
      readRecentSnapshotId(currentWorkspace.workspace_id),
    ),
    [currentWorkspace.workspace_id],
  )
  const initialRoute = upgradeRoute(getWorkspaceRoute(
    window.location.pathname,
    window.location.search,
  ))
  const [route, setRoute] = useState<WorkspaceRoute>(initialRoute)
  const resumeUploadPendingRef = useRef(false)
  const [knownSource, setKnownSource] = useState<DataSource | null>(null)
  const [isContentTransitioning, setIsContentTransitioning] = useState(false)
  const [navigationNotice, setNavigationNotice] = useState('')
  const [isGlobalNavigationOpen, setIsGlobalNavigationOpen] = useState(false)
  const [isRecentNavigationOpen, setIsRecentNavigationOpen] = useState(false)
  // 「最近访问」按用户 + 工作区隔离存储，共享设备上不再泄漏他人的浏览痕迹（登出时整体清除）。
  const recentNavigationScope = `${user.user_id}:${currentWorkspace.workspace_id}`
  const [recentEntries, setRecentEntries] = useState(() =>
    addRecentNavigationEntry(
      readRecentNavigationEntries(recentNavigationScope),
      initialRoute.section,
    ),
  )
  const [recentEntriesScope, setRecentEntriesScope] = useState(recentNavigationScope)
  if (recentEntriesScope !== recentNavigationScope) {
    // 切换工作区/账号：换成该作用域自己的记录（派生状态，在渲染期重置）。
    setRecentEntriesScope(recentNavigationScope)
    setRecentEntries(readRecentNavigationEntries(recentNavigationScope))
  }
  const [isRecentNavigationHidden, setIsRecentNavigationHidden] =
    useState(readRecentNavigationHidden)
  const navigationToggleRef = useRef<HTMLButtonElement>(null)
  const workspaceContentRef = useRef<HTMLElement>(null)
  const transitionTimerRef = useRef<number | null>(null)
  const activeSection = route.section
  const isNavigationOpen = isGlobalNavigationOpen || isRecentNavigationOpen
  const role = currentWorkspace.role
  const can = useCallback(
    (permission: Parameters<typeof roleHasPermission>[1]) =>
      roleHasPermission(role, permission, {
        reviewerCanRunAgent: currentWorkspace.reviewer_can_run_agent,
      }),
    [currentWorkspace.reviewer_can_run_agent, role],
  )

  const closeGlobalNavigation = useCallback(() => setIsGlobalNavigationOpen(false), [])
  const closeRecentNavigation = useCallback(() => setIsRecentNavigationOpen(false), [])
  const handleResumeUploadPendingChange = useCallback((isPending: boolean) => {
    resumeUploadPendingRef.current = isPending
    if (!isPending) setNavigationNotice('')
  }, [])
  const handleWorkspaceSwitch = useCallback(async (workspaceId: string) => {
    if (resumeUploadPendingRef.current) {
      setNavigationNotice(resumeUploadPendingMessage)
      return
    }
    await onSwitchWorkspace(workspaceId)
  }, [onSwitchWorkspace, resumeUploadPendingMessage])
  const handleLogout = useCallback(async () => {
    if (resumeUploadPendingRef.current) {
      setNavigationNotice(resumeUploadPendingMessage)
      return
    }
    await onLogout()
  }, [onLogout, resumeUploadPendingMessage])
  const startContentTransition = useCallback(() => {
    if (transitionTimerRef.current !== null) {
      window.clearTimeout(transitionTimerRef.current)
    }
    setIsContentTransitioning(true)
    transitionTimerRef.current = window.setTimeout(() => {
      transitionTimerRef.current = null
      setIsContentTransitioning(false)
    }, 120)
  }, [])

  useEffect(() => {
    function handleHistoryNavigation() {
      if (resumeUploadPendingRef.current) {
        window.history.pushState(
          window.history.state,
          '',
          getWorkspaceRouteHref(route),
        )
        setNavigationNotice(resumeUploadPendingMessage)
        return
      }
      const nextRoute = upgradeRoute(getWorkspaceRoute(
        window.location.pathname,
        window.location.search,
      ))
      const normalizedRoute = nextRoute.isNotFound
        ? { section: 'dashboard' as const }
        : nextRoute
      startContentTransition()
      setNavigationNotice('')
      resetWorkspaceScroll()
      setRoute(normalizedRoute)
      setKnownSource(null)
      setIsGlobalNavigationOpen(false)
      setIsRecentNavigationOpen(false)
      setRecentEntries((currentEntries) => {
        const nextEntries = addRecentNavigationEntry(
          currentEntries,
          normalizedRoute.section,
        )
        writeRecentNavigationEntries(nextEntries, recentNavigationScope)
        return nextEntries
      })
      window.requestAnimationFrame(() => workspaceContentRef.current?.focus())
    }

    window.addEventListener('popstate', handleHistoryNavigation)
    return () => window.removeEventListener('popstate', handleHistoryNavigation)
  }, [recentNavigationScope, resumeUploadPendingMessage, route, startContentTransition, upgradeRoute])

  function resetWorkspaceScroll() {
    window.scrollTo({ top: 0, left: 0, behavior: 'auto' })
    workspaceContentRef.current?.scrollTo({ top: 0, left: 0, behavior: 'auto' })
  }

  useEffect(() => {
    if (
      isSSOBindingCallback(
        window.location.search,
        getBrowserSessionStorage(),
      )
    ) {
      return
    }
    const canonicalHref = `${getWorkspaceRouteHref(route)}${window.location.hash}`
    const currentHref = `${window.location.pathname}${window.location.search}${window.location.hash}`

    if (canonicalHref !== currentHref) {
      window.history.replaceState(window.history.state, '', canonicalHref)
    }
  }, [route])

  useEffect(() => {
    return () => {
      if (transitionTimerRef.current !== null) {
        window.clearTimeout(transitionTimerRef.current)
      }
    }
  }, [])

  /*
   * commitRoute 每次渲染都是新函数，且闭包里带着当前 route。图谱工作台把导航回调
   * 放进 useMemo 依赖里，直接传它会让整棵子树每帧重算。用 ref 稳住标识、每帧刷新
   * 实现，两边都拿到自己要的东西。
   */
  const commitRouteRef = useRef(commitRoute)

  useEffect(() => {
    commitRouteRef.current = commitRoute
  })

  /*
   * Ctrl/⌘ + , 打开设置——菜单里一直挂着这个提示，但此前没有任何处理器接它。
   * 输入控件里让开：中文输入法和编辑器都可能把逗号组合键用作自己的功能。
   */
  useEffect(() => {
    function handleSettingsShortcut(event: KeyboardEvent) {
      if (event.key !== ',') return
      if (!(event.ctrlKey || event.metaKey) || event.altKey || event.shiftKey) {
        return
      }
      const target = event.target
      if (
        target instanceof HTMLElement &&
        (target.isContentEditable ||
          ['INPUT', 'TEXTAREA', 'SELECT'].includes(target.tagName))
      ) {
        return
      }
      event.preventDefault()
      commitRouteRef.current({ section: 'preferences', settingsTab: 'account' })
    }

    document.addEventListener('keydown', handleSettingsShortcut)
    return () =>
      document.removeEventListener('keydown', handleSettingsShortcut)
  }, [])

  function commitRoute(
    nextRoute: WorkspaceRoute,
    options: { replace?: boolean } = {},
  ): boolean {
    const isUploadAcceptanceRoute =
      route.section === 'resumes' &&
      nextRoute.section === 'resumes' &&
      Boolean(nextRoute.resumeId)
    if (resumeUploadPendingRef.current && !isUploadAcceptanceRoute) {
      setNavigationNotice(resumeUploadPendingMessage)
      return false
    }

    const nextHref = getWorkspaceRouteHref(nextRoute)
    const currentHref = `${window.location.pathname}${window.location.search}${window.location.hash}`

    if (nextHref !== currentHref) {
      /*
       * replace 是给「同一个地方看得更清楚」用的：调筛选、换着色、拖面板。
       * 每敲一个字符压一条历史会让后退键彻底失效——按十次才退得出这一页。
       */
      if (options.replace) {
        window.history.replaceState(window.history.state, '', nextHref)
      } else {
        window.history.pushState(window.history.state, '', nextHref)
        resetWorkspaceScroll()
      }
    }

    setNavigationNotice('')
    setRoute(nextRoute)

    /*
     * 原地改参数不是一次页面跳转：不放过场动画、不抢焦点、不记一条最近访问。
     * 少了这个分支，在筛选框里敲字会被每个字符把焦点抢回主内容区。
     */
    if (options.replace) return true

    startContentTransition()
    setRecentEntries((currentEntries) => {
      const nextEntries = addRecentNavigationEntry(
        currentEntries,
        nextRoute.section,
      )
      writeRecentNavigationEntries(nextEntries, recentNavigationScope)
      return nextEntries
    })
    setIsGlobalNavigationOpen(false)
    setIsRecentNavigationOpen(false)
    window.requestAnimationFrame(() => workspaceContentRef.current?.focus())
    return true
  }

  /**
   * 图谱工作台的路由入口。它自己决定 push 还是 replace（换切片/pivot/sel 压历史，
   * 调筛选不压），这里只负责把决定转成一次提交。
   */
  const commitGraphRoute = useCallback(
    (nextRoute: WorkspaceRoute, options?: { replace?: boolean }) => {
      commitRouteRef.current(nextRoute, options)
    },
    [],
  )

  function selectSection(section: WorkspaceSection) {
    navigateToRoute({ section })
  }

  /*
   * 页面级跳转的通用入口。`selectSection` 只能表达「去哪个区块」，表达不了
   * 「去哪个区块的哪一条」——待关注事项、增长排行的岗位名这类下钻都需要带 ID，
   * 否则用户落到列表页首屏还得自己再搜一遍。
   */
  function navigateToRoute(nextRoute: WorkspaceRoute) {
    if (!commitRoute(nextRoute)) return
    setKnownSource(null)
  }

  function openSourceImports(source: DataSource) {
    setKnownSource(source)
    commitRoute({ section: 'data-sources', sourceId: source.source_id })
  }

  function openNavigationPanel(panel: NavigationPanel) {
    setIsGlobalNavigationOpen(panel === 'global')
    setIsRecentNavigationOpen(panel === 'recent')
  }

  const toggleRecentNavigationHidden = useCallback(() => {
    setIsRecentNavigationHidden((isHidden) => {
      const next = !isHidden
      writeRecentNavigationHidden(next)
      return next
    })
  }, [])

  const clearRecentNavigation = useCallback(() => {
    setRecentEntries([])
    clearRecentNavigationEntries(recentNavigationScope)
  }, [recentNavigationScope])

  function renderWorkspaceContent() {
    // A deep link can still point at a section this role cannot read. The
    // server would answer 403; say so here instead of rendering a page whose
    // every request fails.
    if (!canRoleReachSection(role, route.section, {
      reviewerCanRunAgent: currentWorkspace.reviewer_can_run_agent,
    })) {
      return (
        <SectionPermissionNotice
          section={route.section}
          onBackToOverview={() => selectSection('dashboard')}
        />
      )
    }

    switch (route.section) {
      case 'dashboard':
        return (
          <DashboardPanoramaPage
            role={role}
            canRunAgent={can('agent.run')}
            // 重构后的概览只跳整块（agent / jobs），不再带资源 ID。
            onNavigate={(section) => navigateToRoute({ section })}
            onOpenImportTask={(taskId) =>
              commitRoute({ section: 'imports', importTaskId: taskId })
            }
          />
        )
      case 'agent':
        return (
          <AgentWorkbenchPage
            canRunAgent={can('agent.run')}
            workspaceId={currentWorkspace.workspace_id}
            workspaceName={currentWorkspace.workspace_name}
            workspaces={user.workspaces}
            switchingWorkspaceId={switchingWorkspaceId}
            onSwitchWorkspace={handleWorkspaceSwitch}
            onWorkspacesChanged={onWorkspaceChanged}
            initialRunId={route.agentRunId}
            onExit={() => selectSection('dashboard')}
            onRunChange={(runId, options) => {
              const nextRoute: WorkspaceRoute = {
                section: 'agent',
                ...(runId ? { agentRunId: runId } : {}),
              }
              // replace 是「同一页面里换了个 run」：只换地址栏，不走过场骨架、不抢焦点、
              // 不记最近访问。此前 replace 意图只改了 history，随后仍按 push 语义提交，
              // 每轮对话都会闪一次骨架并把焦点从输入框抢走。
              commitRoute(nextRoute, options)
            }}
          />
        )
      case 'data-sources':
        return route.sourceId ? (
          <SourceImportsRoute
            sourceId={route.sourceId}
            knownSource={knownSource}
            initialTaskId={route.importTaskId}
            canManage={can('data.manage')}
            onSourceResolved={setKnownSource}
            onBack={() => selectSection('data-sources')}
            onTaskSelected={(taskId) =>
              commitRoute({
                section: 'data-sources',
                sourceId: route.sourceId,
                importTaskId: taskId,
              })
            }
            onTaskClosed={() =>
              commitRoute({ section: 'data-sources', sourceId: route.sourceId })
            }
          />
        ) : (
          <DataSourcesPage
            canManage={can('data.manage')}
            onManageImports={openSourceImports}
          />
        )
      case 'imports':
        return (
          <ImportsPage
            initialTaskId={route.importTaskId}
            canManage={can('data.manage')}
            onTaskSelected={(taskId) =>
              commitRoute({ section: 'imports', importTaskId: taskId })
            }
            onTaskClosed={() =>
              commitRoute({ section: 'imports' })
            }
          />
        )
      case 'parse':
        return (
          <ResumeParsePage
            view={route.parseView ?? 'import'}
            canManage={can('data.manage')}
            onViewChange={(parseView) =>
              commitRoute({ section: 'parse', parseView })
            }
            onOpenTalent={(talentId) =>
              commitRoute({ section: 'resumes', resumeId: talentId })
            }
            onUploadPendingChange={handleResumeUploadPendingChange}
          />
        )
      case 'resumes':
        if (route.matchReportId) {
          return (
            <MatchReportPage
              key={route.matchReportId}
              reportId={route.matchReportId}
              onOpenTalent={(talentId) =>
                commitRoute({ section: 'resumes', resumeId: talentId })
              }
            />
          )
        }
        if (route.resumeEdit && route.resumeId) {
          return (
            <ReviewView
              key={route.resumeId}
              resumeId={route.resumeId}
              canManage={can('data.manage')}
              backLabel={english ? 'Talent pool' : '人才库'}
              onBackToQueue={() =>
                commitRoute({ section: 'resumes', resumeId: route.resumeId })
              }
            />
          )
        }
        if (route.resumeVersions && route.resumeId) {
          return (
            <ResumeVersionManagementPage
              key={`${route.resumeId}-versions`}
              talentId={route.resumeId}
              canEdit={can('data.manage')}
              onBack={() => commitRoute({ section: 'resumes', resumeId: route.resumeId })}
              onEdit={() =>
                commitRoute({
                  section: 'resumes',
                  resumeId: route.resumeId,
                  resumeEdit: true,
                })
              }
            />
          )
        }
        return (
          <CandidateWorkflowPage
            surface="resumes"
            initialResumeId={route.resumeId}
            canManageResumes={can('data.manage')}
            canAnalyze={can('analysis.run')}
            onResumeSelected={(resumeId: string) =>
              commitRoute({ section: 'resumes', resumeId })
            }
            onResumeClosed={() => commitRoute({ section: 'resumes' })}
            onOpenParse={() =>
              commitRoute({ section: 'parse', parseView: 'import' })
            }
            onOpenReview={(resumeId) =>
              commitRoute({ section: 'resumes', resumeId, resumeEdit: true })
            }
            onOpenVersions={(resumeId) =>
              commitRoute({ section: 'resumes', resumeId, resumeVersions: true })
            }
            onMatchSelected={(matchId) => commitRoute({ section: 'matching', matchId })}
            onMatchClosed={() => commitRoute({ section: 'matching' })}
          />
        )
      case 'matching':
        return (
          <CandidateWorkflowPage
            surface="matching"
            initialMatchId={route.matchId}
            initialNewAnalysis={route.newAnalysis}
            initialResumeId={route.matchId ? undefined : route.resumeId}
            initialRecommendationId={route.recommendationId}
            initialDevelopmentView={route.developmentView}
            canAnalyze={can('analysis.run')}
            canManageResumes={can('data.manage')}
            onMatchSelected={(matchId) =>
              commitRoute({ section: 'matching', matchId })
            }
            onMatchClosed={() => commitRoute({ section: 'matching' })}
            onOpenResume={
              can('data.manage')
                ? (resumeId) => commitRoute({ section: 'resumes', resumeId })
                : undefined
            }
            onOpenArtifact={(artifactId) => {
              if (!route.matchId) return
              commitRoute({ section: 'matching', matchId: route.matchId, recommendationId: artifactId })
            }}
            onOpenMatch={(matchId) => commitRoute({ section: 'matching', matchId })}
            onStartMatching={() => commitRoute({ section: 'matching', newAnalysis: true })}
            onViewChange={(view) => {
              if (route.matchId) commitRoute({ section: 'matching', matchId: route.matchId, developmentView: view })
            }}
            onResumeSelected={(resumeId: string) => commitRoute({ section: 'resumes', resumeId })}
            onResumeClosed={() => commitRoute({ section: 'resumes' })}
          />
        )
      case 'jobs':
        if (route.jobVersions && route.jobId) {
          return (
            <JobVersionManagementPage
              key={route.jobId}
              jobId={route.jobId}
              canEdit={can('catalog.edit')}
              onBack={() =>
                commitRoute({ section: 'jobs', jobId: route.jobId })
              }
            />
          )
        }
        if (route.jobEvidenceQuality && route.jobId) {
          return (
            <EvidenceQualityPage
              key={route.jobId}
              jobId={route.jobId}
              onBack={() =>
                commitRoute({ section: 'jobs', jobId: route.jobId })
              }
            />
          )
        }
        return (
          <JobsPage
            initialJobId={route.jobId}
            canEdit={can('catalog.edit')}
            onJobSelected={(jobId) =>
              commitRoute({ section: 'jobs', jobId })
            }
            onJobClosed={() =>
              commitRoute({ section: 'jobs' })
            }
            onOpenEvidenceQuality={(jobId) =>
              commitRoute({
                section: 'jobs',
                jobId,
                jobEvidenceQuality: true,
              })
            }
            onOpenVersionManagement={(jobId) =>
              commitRoute({ section: 'jobs', jobId, jobVersions: true })
            }
          />
        )
      case 'fields':
        return <OccupationFieldsPage canEdit={can('catalog.edit')} />
      case 'skills':
        return <SkillsPage canEdit={can('catalog.edit')} />
      case 'evaluation':
        return (
          <EvaluationPage
            runId={route.evaluationRunId}
            canRun={can('analysis.run')}
            onOpenRun={(runId) =>
              commitRoute({
                section: 'evaluation',
                ...(runId ? { evaluationRunId: runId } : {}),
              })
            }
          />
        )
      case 'discovery-records':
        return (
          <DiscoveryRecordsPage
            initialSourceId={route.discoverySourceId}
            initialStatus={route.discoveryStatus}
            initialWindowDays={route.discoveryWindowDays}
          />
        )
      case 'extraction-runs':
        return (
          <ExtractionRunsPage
            canManage={can('data.manage')}
            onOpenJob={(jobId) => commitRoute({ section: 'jobs', jobId })}
          />
        )
      case 'graphs':
        /*
         * key 只剩 workspaceId 一层。
         *
         * 它兼职「切工作区时清空子树」的租户隔离职责，不能整个删掉；但原先还把
         * 快照/领域/岗位也拼了进来，于是点一次面包屑就销毁重建整棵子树——画布的
         * 选中、支点、跳数、筛选、视口全部归零并重发三条请求。钻取由
         * GraphWorkbench 用 props + effect 响应，不再靠重挂。
         */
        return (
          <GraphWorkbench
            key={currentWorkspace.workspace_id}
            canRebuild={can('knowledge.rebuild')}
            workspaceId={currentWorkspace.workspace_id}
            route={route}
            onNavigate={commitGraphRoute}
          />
        )
      case 'preferences':
      case 'settings': {
        const settingsTab = route.section === 'settings'
          ? 'workspace'
          : route.settingsTab ?? 'account'
        return (
          <SettingsPage
            tab={settingsTab}
            user={user}
            currentWorkspace={currentWorkspace}
            canManageMembers={can('member.manage')}
            canManageApiKeys={can('api_key.manage')}
            canTransfer={can('workspace.transfer')}
            canDelete={can('workspace.delete')}
            onSelectTab={(nextSettingsTab) => commitRoute({
              section: nextSettingsTab === 'workspace' ? 'settings' : 'preferences',
              settingsTab: nextSettingsTab,
            })}
            onWorkspaceChanged={onWorkspaceChanged}
            onSwitchWorkspace={handleWorkspaceSwitch}
          />
        )
      }
      case 'audit':
        return <AuditLogsPage />
      default:
        return assertExhaustiveSection(route.section)
    }
  }

  return (
    <div className={`app-shell app-shell--workbench${activeSection === 'agent' ? ' app-shell--agent' : ''}`}>
      <a className="skip-link" href="#workspace-content" aria-hidden={isNavigationOpen || undefined} tabIndex={isNavigationOpen ? -1 : undefined}>
        {english ? 'Skip to main content' : '跳至主要内容'}
      </a>

      <header className="app-topbar">
        <div className="app-topbar__primary">
          <button
            ref={navigationToggleRef}
            className="app-navigation-toggle"
            type="button"
            aria-label={isNavigationOpen
              ? (english ? 'Close navigation' : '关闭功能导航')
              : (english ? 'Open navigation' : '打开功能导航')}
            aria-haspopup="dialog"
            aria-expanded={isNavigationOpen}
            aria-controls={isRecentNavigationOpen ? 'recent-navigation-panel' : 'global-navigation-panel'}
            onClick={() => {
              if (isNavigationOpen) {
                setIsGlobalNavigationOpen(false)
                setIsRecentNavigationOpen(false)
              } else {
                openNavigationPanel('global')
              }
            }}
          >
            <span aria-hidden="true" /><span aria-hidden="true" /><span aria-hidden="true" />
          </button>
          <a
            className="app-brand app-brand__home"
            href="/app"
            aria-label={english ? 'Back to workspace overview' : '返回工作区概览'}
            onClick={(event) => {
              event.preventDefault()
              selectSection('dashboard')
            }}
          >
            <span className="app-brand__mark" aria-hidden="true"><img src="/artifex-hammer-mark-transparent.png" alt="" /></span>
            <span className="app-brand__name">ARTIFEX</span>
            <span className="app-brand__divider" aria-hidden="true" />
            <span className="app-brand__product">
              {english ? 'Jobs and talent workspace' : '岗位与人才工作区'}
            </span>
          </a>
        </div>
        <div className="app-topbar__meta">
          <span
            className="app-topbar__location"
            aria-label={english
              ? `Current area: ${workspaceSectionGroupsEn[activeSection]}, ${workspaceSectionLabelsEn[activeSection]}`
              : `当前区域：${workspaceSectionGroups[activeSection]}，${workspaceSectionLabels[activeSection]}`}
          >
            <small>{english ? workspaceSectionGroupsEn[activeSection] : workspaceSectionGroups[activeSection]}</small>
            <strong>{english ? workspaceSectionLabelsEn[activeSection] : workspaceSectionLabels[activeSection]}</strong>
          </span>
          <ThemeToggle />
          <OrganizationWorkspaceSwitcher
            placement="topbar"
            currentWorkspace={currentWorkspace}
            switchingWorkspaceId={switchingWorkspaceId}
            onSwitchWorkspace={handleWorkspaceSwitch}
            onWorkspacesChanged={onWorkspaceChanged}
          />
          <div className="app-topbar__workbench-user">
            <UserMenu
              handleSSOBindingCallback={railHidden}
              user={user}
              isLogoutPending={isLogoutPending}
              onLogout={handleLogout}
              onOpenSettings={() => {
                commitRoute({ section: 'preferences', settingsTab: 'account' })
              }}
            />
          </div>
        </div>
      </header>

      <div className="app-shell__body">
        {isGlobalNavigationOpen && (
          <GlobalNavigationPanel
            activeSection={activeSection}
            role={role}
            reviewerCanRunAgent={currentWorkspace.reviewer_can_run_agent}
            onClose={closeGlobalNavigation}
            onOpenRecent={() => openNavigationPanel('recent')}
            onSelectSection={selectSection}
            railFooter={
              <div className="global-navigation-panel__rail-footer">
                <div className="app-sidebar__user" aria-label={`${english ? 'Current user' : '当前用户'}：${user.display_name || user.email || (english ? 'ARTIFEX user' : 'ARTIFEX 用户')}`}>
                  <span className="app-sidebar__user-avatar">
                    <UserAvatarIcon
                      userId={user.user_id}
                      serverAvatarUrl={user.avatar_url}
                    />
                  </span>
                  <span className="app-sidebar__user-identity"><strong>{user.display_name || user.email || (english ? 'ARTIFEX user' : 'ARTIFEX 用户')}</strong><small>{currentWorkspace.workspace_name}</small></span>
                </div>
                <div className="app-sidebar__footer"><span aria-hidden="true">◆</span><span className="app-sidebar__version"><small>{versionTimestampLabel}</small><time dateTime={versionTimestamp} title={versionTimestamp}>{formatVersionTimestamp(versionTimestamp)}</time></span></div>
              </div>
            }
            recentCountLabel={isRecentNavigationHidden ? (english ? 'Hidden' : '已隐藏') : String(recentEntries.length)}
            returnFocusRef={navigationToggleRef}
          />
        )}

        {isRecentNavigationOpen && (
          <RecentNavigationPanel
            activeSection={activeSection}
            entries={recentEntries}
            isHidden={isRecentNavigationHidden}
            onClear={clearRecentNavigation}
            onClose={closeRecentNavigation}
            onSelectSection={selectSection}
            onToggleHidden={toggleRecentNavigationHidden}
            returnFocusRef={navigationToggleRef}
          />
        )}

        <WorkspaceRail
          activeSection={activeSection}
          handleSSOBindingCallback={!railHidden}
          user={user}
          currentWorkspace={currentWorkspace}
          switchingWorkspaceId={switchingWorkspaceId}
          isLogoutPending={isLogoutPending}
          isNavigationOpen={isNavigationOpen}
          onSelectSection={selectSection}
          onSwitchWorkspace={handleWorkspaceSwitch}
          onWorkspacesChanged={onWorkspaceChanged}
          onLogout={handleLogout}
        />

        <main
          ref={workspaceContentRef}
          id="workspace-content"
          className={`workspace-content workspace-content--with-rail${activeSection === 'agent' ? ' workspace-content--agent' : ''}${activeSection === 'graphs' ? ' workspace-content--graphs' : ''}${activeSection === 'matching' || (activeSection === 'resumes' && !route.matchReportId && !route.resumeEdit && !route.resumeVersions) ? ' workspace-content--candidate' : ''}${activeSection === 'parse' || Boolean(route.matchReportId || route.resumeEdit || route.resumeVersions) ? ' workspace-content--rpx' : ''}${isContentTransitioning ? ' is-transitioning' : ''}`}
          aria-hidden={isNavigationOpen || undefined}
          inert={isNavigationOpen || undefined}
          aria-busy={isContentTransitioning || undefined}
          tabIndex={-1}
        >
          {/* Scoped to the content column so a page-level throw keeps the
              shell, rail and workspace switcher usable. */}
          <AppErrorBoundary resetKey={getWorkspaceRouteHref(route)}>
            {renderWorkspaceContent()}
          </AppErrorBoundary>
          {navigationNotice && (
            <ResourceFeedback
              tone="notice"
              action={(
                <button type="button" onClick={() => setNavigationNotice('')}>
                  {english ? 'Got it' : '知道了'}
                </button>
              )}
            >
              {navigationNotice}
            </ResourceFeedback>
          )}
          {isContentTransitioning && (
            <div className="workspace-content-loading" role="status" aria-label={english ? 'Loading content' : '正在加载内容'}>
              <div className="workspace-content-loading__column" aria-hidden="true">
                <span className="workspace-content-loading__line workspace-content-loading__line--eyebrow" />
                <span className="workspace-content-loading__line workspace-content-loading__line--title" />
                <span className="workspace-content-loading__line workspace-content-loading__line--copy" />
                <div className="workspace-content-loading__rows">
                  <span /><span /><span /><span /><span />
                </div>
              </div>
              <span className="workspace-content-loading__spinner" aria-hidden="true" />
            </div>
          )}
        </main>
      </div>
    </div>
  )
}

type SectionPermissionNoticeProps = {
  section: WorkspaceSection
  onBackToOverview: () => void
}

function SectionPermissionNotice({
  section,
  onBackToOverview,
}: SectionPermissionNoticeProps) {
  const english = useLanguagePreference() === 'en-US'
  const permission = navigationItemBySection[section]?.permission

  return (
    <div className="section-permission-notice" role="status">
      <h1>{english ? `Access denied: ${workspaceSectionLabelsEn[section]}` : `无权访问「${workspaceSectionLabels[section]}」`}</h1>
      <p>
        {permission
          ? describeMissingPermission(permission, english)
          : (english ? 'Your current role does not have this permission.' : '当前角色没有该权限。')}
      </p>
      <p className="section-permission-notice__hint">
        {english ? 'Ask a workspace administrator to adjust your role, or switch to a workspace where you have access.' : '如果这不符合预期，请让工作区管理员调整你的角色，或切换到有权限的工作区。'}
      </p>
      <button type="button" onClick={onBackToOverview}>
        {english ? 'Back to workspace overview' : '返回工作区概览'}
      </button>
    </div>
  )
}

function replaceLocation(href: string) {
  window.history.replaceState(window.history.state, '', href)
  window.dispatchEvent(new PopStateEvent('popstate'))
}

function getBrowserSessionStorage() {
  try {
    return window.sessionStorage
  } catch {
    return null
  }
}

export default function WorkbenchRoute() {
  const auth = useAuth()

  useEffect(() => {
    if (
      auth.status !== 'unauthenticated' &&
      auth.status !== 'bootstrap-required' &&
      auth.status !== 'unavailable'
    ) {
      return
    }

    const destination = `${window.location.pathname}${window.location.search}${window.location.hash}`
    replaceLocation(buildLoginHref(destination))
  }, [auth.status])

  if (auth.status !== 'authenticated' || !auth.user) {
    return <AuthLoadingPage />
  }
  if (!auth.currentWorkspace) return <NoWorkspacePage />

  return (
    <WorkbenchApp
      key={`${auth.currentWorkspace.workspace_id}:${auth.contextVersion}`}
      user={auth.user}
      currentWorkspace={auth.currentWorkspace}
      switchingWorkspaceId={auth.switchingWorkspaceId}
      isLogoutPending={auth.isLogoutPending}
      onSwitchWorkspace={auth.switchWorkspace}
      onLogout={auth.logout}
      onWorkspaceChanged={auth.retry}
    />
  )
}
