import { useCallback, useEffect, useMemo, useRef, useState } from 'react'
import {
  Building2,
  ChevronDown,
  Clock3,
  PanelRightOpen,
  Plus,
  RefreshCw,
  Search,
} from 'lucide-react'
import { formatVersionTimestamp } from './buildInfo'
import { GlobalNavigationPanel } from './components/navigation/GlobalNavigationPanel'
import { NavigationIcon } from './components/navigation/NavigationIcon'
import { RecentNavigationPanel } from './components/navigation/RecentNavigationPanel'
import { getAppSurface } from './components/navigation/appSurface'
import {
  canRoleReachSection,
  getModeForSection,
  getModelessNavigationGroups,
  getNavigationGroupsForMode,
  getNavigationGroupsForRole,
  navigationItemBySection,
  navigationModes,
  workspaceSectionLabels,
  type NavigationModeId,
  type WorkspaceSection,
} from './components/navigation/navigationConfig'
import {
  addRecentNavigationEntry,
  clearRecentNavigationEntries,
  readRecentNavigationEntries,
  readRecentNavigationHidden,
  writeRecentNavigationEntries,
  writeRecentNavigationHidden,
} from './components/navigation/recentNavigation'
import {
  getWorkspaceRouteHref,
  getWorkspaceRoute,
  type WorkspaceRoute,
} from './components/navigation/workspaceLocation'
import { AppErrorBoundary } from './components/shell/AppErrorBoundary'
import { ThemeToggle } from './components/shell/ThemeToggle'
import { UserAvatarIcon } from './components/shell/UserAvatarIcon'
import { AuditLogsPage } from './features/audit/AuditLogsPage'
import { AgentTestPage } from './features/agent-test/AgentTestPage'
import { AuthProvider } from './features/auth/AuthProvider'
import { isSSOBindingCallback } from './features/auth/accountApi'
import { useAuth } from './features/auth/authContext'
import {
  buildLoginHref,
  consumePendingSSORedirect,
  isSuccessfulSSOLogin,
  resolveSafeAppRedirect,
} from './features/auth/authState'
import type { CurrentUser, WorkspaceAccessItem } from './features/auth/api'
import { AuthLoadingPage, LoginPage } from './features/auth/LoginPage'
import { InvitationAcceptPage } from './features/auth/InvitationAcceptPage'
import { CreateOrganizationForm } from './features/auth/CreateOrganizationForm'
import { UserMenu } from './features/auth/UserMenu'
import { DataSourcesPage } from './features/data-sources/DataSourcesPage'
import { SourceImportsRoute } from './features/data-sources/SourceImportsRoute'
import type { DataSource } from './features/data-sources/api'
import { EvidenceQualityPage } from './features/evidence-quality/EvidenceQualityPage'
import { OccupationFieldsPage } from './features/fields/OccupationFieldsPage'
import { GraphsPage } from './features/graphs/GraphsPage'
import { ImportsPage } from './features/imports/ImportsPage'
import { getImportTasks, type ImportTaskSummary } from './features/imports/api'
import { JobsPage } from './features/jobs/JobsPage'
import { DevelopmentPlanPage } from './features/matching/DevelopmentPlanPage'
import { MatchingPage } from './features/matching/MatchingPage'
import {
  describeMissingPermission,
  roleHasPermission,
} from './features/auth/permissions'
import { ResumeSkillReviewPage } from './features/resume-skill-reviews/ResumeSkillReviewPage'
import { WorkspaceAdminPage } from './features/workspace-admin/WorkspaceAdminPage'
import { ReviewCenterPage } from './features/reviews/ReviewCenterPage'
import { ResumesPage } from './features/resumes/ResumesPage'
import { SkillsPage } from './features/skills'
import { TaskWorkbenchPage } from './features/task-workbench/TaskWorkbenchPage'
import './App.css'
import './workbench-theme.css'
import './styles/resource-workspace.css'

type NavigationPanel = 'global' | 'recent'

const resumeUploadPendingMessage =
  '简历文件仍在上传。收到解析编号后才能离开本页，以免原文件失去可恢复入口。'

const versionTimestamp = import.meta.env.VITE_ARTIFEX_VERSION_TIME as string
const versionTimestampLabel =
  import.meta.env.VITE_ARTIFEX_VERSION_TIME_SOURCE === 'commit'
    ? '提交时间'
    : '构建时间'

const recentImportStatusLabels: Record<ImportTaskSummary['status'], string> = {
  pending: '等待处理',
  running: '处理中',
  succeeded: '已完成',
  failed: '失败',
  cancelled: '已取消',
}

function getRecentImportTitle(task: ImportTaskSummary) {
  const message = task.message?.trim()
  return message && message.length <= 56 ? message : '岗位 JD 导入'
}

function getRecentImportMeta(task: ImportTaskSummary) {
  const total = task.accepted_count + task.rejected_count
  const progress = total > 0 ? `${task.processed_count}/${total} 条` : '等待数据'
  return `岗位 JD 导入 · ${recentImportStatusLabels[task.status]} · ${progress}`
}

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
  const initialRoute = getWorkspaceRoute(
    window.location.pathname,
    window.location.search,
  )
  const [route, setRoute] = useState<WorkspaceRoute>(initialRoute)
  const resumeUploadPendingRef = useRef(false)
  const [knownSource, setKnownSource] = useState<DataSource | null>(null)
  const [recentImports, setRecentImports] = useState<ImportTaskSummary[]>([])
  const [collapsedRailSections, setCollapsedRailSections] = useState<Set<string>>(
    () => new Set(),
  )
  const [isContentTransitioning, setIsContentTransitioning] = useState(false)
  const [isGlobalNavigationOpen, setIsGlobalNavigationOpen] = useState(false)
  const [isRecentNavigationOpen, setIsRecentNavigationOpen] = useState(false)
  const [recentEntries, setRecentEntries] = useState(() =>
    addRecentNavigationEntry(readRecentNavigationEntries(), initialRoute.section),
  )
  const [isRecentNavigationHidden, setIsRecentNavigationHidden] =
    useState(readRecentNavigationHidden)
  const navigationToggleRef = useRef<HTMLButtonElement>(null)
  const workspaceContentRef = useRef<HTMLElement>(null)
  const transitionTimerRef = useRef<number | null>(null)
  const activeSection = route.section
  const isNavigationOpen = isGlobalNavigationOpen || isRecentNavigationOpen
  const role = currentWorkspace.role
  const visibleNavigationGroups = useMemo(
    () => getNavigationGroupsForRole(role),
    [role],
  )
  /*
   * 导航模式默认跟着当前区域走。用户点了标签页就停在那一侧，但只要导航到另一
   * 侧的区域（深链、面包屑、最近访问都会），模式立刻跟过去——否则当前项藏在
   * 另一个标签页里，看起来像什么都没选中。
   *
   * 记住「这次选择是针对哪个 section 做的」，就能在渲染期直接推导出结果，不用
   * 靠 effect 去同步两份状态。
   */
  const sectionMode = getModeForSection(activeSection)
  const [pickedMode, setPickedMode] = useState<{
    mode: NavigationModeId
    forSection: WorkspaceSection
  } | null>(null)
  const activeNavigationMode =
    pickedMode && pickedMode.forSection === activeSection
      ? pickedMode.mode
      : sectionMode
  const modeNavigationGroups = useMemo(
    () => getNavigationGroupsForMode(visibleNavigationGroups, activeNavigationMode),
    [visibleNavigationGroups, activeNavigationMode],
  )
  const modelessNavigationGroups = useMemo(
    () => getModelessNavigationGroups(visibleNavigationGroups),
    [visibleNavigationGroups],
  )
  const can = useCallback(
    (permission: Parameters<typeof roleHasPermission>[1]) =>
      roleHasPermission(role, permission),
    [role],
  )

  const closeGlobalNavigation = useCallback(() => setIsGlobalNavigationOpen(false), [])
  const closeRecentNavigation = useCallback(() => setIsRecentNavigationOpen(false), [])
  const handleResumeUploadPendingChange = useCallback((isPending: boolean) => {
    resumeUploadPendingRef.current = isPending
  }, [])
  const handleWorkspaceSwitch = useCallback(async (workspaceId: string) => {
    if (resumeUploadPendingRef.current) {
      window.alert(resumeUploadPendingMessage)
      return
    }
    await onSwitchWorkspace(workspaceId)
  }, [onSwitchWorkspace])
  const handleLogout = useCallback(async () => {
    if (resumeUploadPendingRef.current) {
      window.alert(resumeUploadPendingMessage)
      return
    }
    await onLogout()
  }, [onLogout])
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
        window.alert(resumeUploadPendingMessage)
        return
      }
      const nextRoute = getWorkspaceRoute(
        window.location.pathname,
        window.location.search,
      )
      const normalizedRoute = nextRoute.isNotFound
        ? { section: 'dashboard' as const }
        : nextRoute
      startContentTransition()
      setRoute(normalizedRoute)
      setKnownSource(null)
      setIsGlobalNavigationOpen(false)
      setIsRecentNavigationOpen(false)
      setRecentEntries((currentEntries) => {
        const nextEntries = addRecentNavigationEntry(
          currentEntries,
          normalizedRoute.section,
        )
        writeRecentNavigationEntries(nextEntries)
        return nextEntries
      })
      window.requestAnimationFrame(() => workspaceContentRef.current?.focus())
    }

    window.addEventListener('popstate', handleHistoryNavigation)
    return () => window.removeEventListener('popstate', handleHistoryNavigation)
  }, [route, startContentTransition])

  useEffect(() => {
    if (
      isSSOBindingCallback(
        window.location.search,
        getBrowserSessionStorage(),
      )
    ) {
      return
    }
    const canonicalHref = `${getWorkspaceRouteHref(route, window.location.search)}${window.location.hash}`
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

  useEffect(() => {
    const controller = new AbortController()
    void getImportTasks({ page: 1, pageSize: 3, signal: controller.signal })
      .then((data) => {
        if (!controller.signal.aborted) setRecentImports(data.items)
      })
      .catch(() => {
        if (!controller.signal.aborted) setRecentImports([])
      })
    return () => controller.abort()
  }, [])

  function toggleRailSection(sectionId: string) {
    setCollapsedRailSections((currentSections) => {
      const nextSections = new Set(currentSections)

      if (nextSections.has(sectionId)) {
        nextSections.delete(sectionId)
      } else {
        nextSections.add(sectionId)
      }

      return nextSections
    })
  }

  function commitRoute(nextRoute: WorkspaceRoute): boolean {
    const isUploadAcceptanceRoute =
      route.section === 'resumes' &&
      nextRoute.section === 'resumes' &&
      Boolean(nextRoute.resumeId)
    if (resumeUploadPendingRef.current && !isUploadAcceptanceRoute) {
      window.alert(resumeUploadPendingMessage)
      return false
    }

    const nextHref = getWorkspaceRouteHref(nextRoute)
    const currentHref = `${window.location.pathname}${window.location.search}${window.location.hash}`

    if (nextHref !== currentHref) {
      window.history.pushState(window.history.state, '', nextHref)
    }

    startContentTransition()
    setRoute(nextRoute)
    setRecentEntries((currentEntries) => {
      const nextEntries = addRecentNavigationEntry(
        currentEntries,
        nextRoute.section,
      )
      writeRecentNavigationEntries(nextEntries)
      return nextEntries
    })
    setIsGlobalNavigationOpen(false)
    setIsRecentNavigationOpen(false)
    window.requestAnimationFrame(() => workspaceContentRef.current?.focus())
    return true
  }

  function selectSection(section: WorkspaceSection) {
    if (!commitRoute({ section })) return
    window.scrollTo({ top: 0, left: 0, behavior: 'auto' })
    setKnownSource(null)
  }

  function openSourceImports(source: DataSource) {
    if (source.status !== 'active') return
    window.scrollTo({ top: 0, left: 0, behavior: 'auto' })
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
    clearRecentNavigationEntries()
  }, [])

  function renderWorkspaceContent() {
    // A deep link can still point at a section this role cannot read. The
    // server would answer 403; say so here instead of rendering a page whose
    // every request fails.
    if (!canRoleReachSection(role, route.section)) {
      return (
        <SectionPermissionNotice
          section={route.section}
          onBackToWorkbench={() => selectSection('dashboard')}
        />
      )
    }

    switch (route.section) {
      case 'dashboard':
        return (
          <TaskWorkbenchPage
            embedded
            canRunAgent={can('agent.run')}
            canDecideAgentAction={can('data.manage')}
            workspaceId={currentWorkspace.workspace_id}
            onNavigate={selectSection}
            onOpenImportTask={(taskId) =>
              commitRoute({ section: 'imports', importTaskId: taskId })
            }
          />
        )
      case 'data-sources':
        return route.sourceId ? (
          <SourceImportsRoute
            sourceId={route.sourceId}
            knownSource={knownSource}
            initialTaskId={route.importTaskId}
            canManage={can('data.manage')}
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
            onOpenDataSources={() => selectSection('data-sources')}
            onTaskSelected={(taskId) =>
              commitRoute({ section: 'imports', importTaskId: taskId })
            }
            onTaskClosed={() =>
              commitRoute({ section: 'imports' })
            }
          />
        )
      case 'resumes':
        return (
          <ResumesPage
            initialResumeId={route.resumeId}
            isSessionTransitionPending={
              isLogoutPending || switchingWorkspaceId !== null
            }
            canManage={can('data.manage')}
            onResumeSelected={(resumeId) =>
              commitRoute({ section: 'resumes', resumeId })
            }
            onResumeClosed={() => commitRoute({ section: 'resumes' })}
            onStartMatch={(resumeId) =>
              commitRoute({ section: 'matching', resumeId })
            }
            onOpenSkillReviews={() =>
              selectSection('resume-skill-reviews')
            }
            onUploadPendingChange={handleResumeUploadPendingChange}
          />
        )
      case 'matching':
        if (
          route.developmentView
          || route.recommendationId
          || route.learningPathId
        ) {
          const developmentView = route.learningPathId
            ? 'learning-path' as const
            : 'recommendations' as const
          const activeDevelopmentView = route.developmentView ?? developmentView
          return (
            <DevelopmentPlanPage
              key={route.matchId ?? 'development-plan'}
              initialMatchId={route.matchId}
              initialRecommendationId={route.recommendationId}
              initialLearningPathId={route.learningPathId}
              initialView={activeDevelopmentView}
              canAnalyze={can('analysis.run')}
              onMatchSelected={(matchId) =>
                commitRoute({
                  section: 'matching',
                  matchId,
                  developmentView: activeDevelopmentView,
                })
              }
              onMatchClosed={() =>
                commitRoute(
                  route.matchId
                    ? { section: 'matching', matchId: route.matchId }
                    : { section: 'matching' },
                )
              }
              onViewChange={(view) =>
                route.matchId && commitRoute({
                  section: 'matching',
                  matchId: route.matchId,
                  developmentView: view,
                })
              }
              onArtifactSelected={(view, artifactId) => {
                if (!route.matchId) return
                commitRoute(
                  view === 'recommendations'
                    ? {
                        section: 'matching',
                        matchId: route.matchId,
                        recommendationId: artifactId,
                      }
                    : {
                        section: 'matching',
                        matchId: route.matchId,
                        learningPathId: artifactId,
                      },
                )
              }}
              onOpenMatch={(matchId) =>
                commitRoute({ section: 'matching', matchId })
              }
              onStartMatching={() => commitRoute({ section: 'matching' })}
            />
          )
        }
        return (
          <MatchingPage
            initialMatchId={route.matchId}
            initialResumeId={route.matchId ? undefined : route.resumeId}
            canAnalyze={can('analysis.run')}
            canUseResume={can('analysis.run')}
            onMatchSelected={(matchId) =>
              commitRoute({ section: 'matching', matchId })
            }
            onMatchClosed={() => commitRoute({ section: 'matching' })}
            // Reading a resume needs data.manage, which analysis.run does not
            // imply. Without it the link is omitted rather than left to 403.
            onOpenResume={
              can('data.manage')
                ? (resumeId) => commitRoute({ section: 'resumes', resumeId })
                : undefined
            }
            onOpenDevelopmentPlan={(matchId, view, artifactId) =>
              commitRoute(
                view === 'recommendations' && artifactId
                  ? { section: 'matching', matchId, recommendationId: artifactId }
                  : view === 'learning-path' && artifactId
                    ? { section: 'matching', matchId, learningPathId: artifactId }
                    : { section: 'matching', matchId, developmentView: view },
              )
            }
          />
        )
      case 'jobs':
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
          />
        )
      case 'fields':
        return <OccupationFieldsPage canEdit={can('catalog.edit')} />
      case 'skills':
        return <SkillsPage canEdit={can('catalog.edit')} />
      case 'graphs':
        return <GraphsPage canRebuild={can('knowledge.rebuild')} />
      case 'reviews':
        return <ReviewCenterPage />
      case 'resume-skill-reviews':
        return <ResumeSkillReviewPage canReview={can('catalog.review')} />
      case 'workspace-admin':
        return (
          <WorkspaceAdminPage
            key={currentWorkspace.workspace_id}
            workspaceId={currentWorkspace.workspace_id}
            workspaceName={currentWorkspace.workspace_name}
            canManageMembers={can('member.manage')}
            canManageApiKeys={can('api_key.manage')}
            canConfigure={can('workspace.configure')}
            canTransfer={can('workspace.transfer')}
            canDelete={can('workspace.delete')}
            onWorkspaceChanged={() => void onWorkspaceChanged()}
          />
        )
      case 'audit':
        return <AuditLogsPage />
    }
  }

  return (
    <div className="app-shell app-shell--workbench">
      <a className="skip-link" href="#workspace-content" aria-hidden={isNavigationOpen || undefined} tabIndex={isNavigationOpen ? -1 : undefined}>
        跳至主要内容
      </a>

      <header className="app-topbar">
        <div className="app-topbar__primary">
          <button
            ref={navigationToggleRef}
            className="app-navigation-toggle"
            type="button"
            aria-label={isNavigationOpen ? '关闭功能导航' : '打开功能导航'}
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
            aria-label="返回任务工作台"
            onClick={(event) => {
              event.preventDefault()
              selectSection('dashboard')
            }}
          >
            <span className="app-brand__mark" aria-hidden="true"><img src="/artifex-hammer-mark-transparent.png" alt="" /></span>
            <span className="app-brand__name">ARTIFEX</span>
            <span className="app-brand__divider" aria-hidden="true" />
            <span className="app-brand__product">岗位研究工作区</span>
          </a>
        </div>
        <div className="app-topbar__meta">
          <button
            className="task-workbench__inspector-trigger"
            type="button"
            disabled
            title="选择真实对象后才会开放检查器"
            aria-label="检查器：尚未选择真实对象"
          >
            <PanelRightOpen aria-hidden="true" size={15} strokeWidth={1.8} />
            <span>检查器</span>
          </button>
          <span className="service-indicator"><span aria-hidden="true" />真实资源工作台</span>
          <ThemeToggle />
          <UserMenu
            user={user}
            currentWorkspace={currentWorkspace}
            switchingWorkspaceId={switchingWorkspaceId}
            isLogoutPending={isLogoutPending}
            onSwitchWorkspace={handleWorkspaceSwitch}
            onLogout={handleLogout}
          />
        </div>
      </header>

      <div className="app-shell__body">
        {isGlobalNavigationOpen && (
          <GlobalNavigationPanel
            activeSection={activeSection}
            role={role}
            onClose={closeGlobalNavigation}
            onOpenRecent={() => openNavigationPanel('recent')}
            onSelectSection={selectSection}
            railFooter={
              <div className="global-navigation-panel__rail-footer">
                <div className="app-sidebar__user" aria-label={`当前用户：${user.display_name || user.email || 'ARTIFEX 用户'}`}>
                  <span className="app-sidebar__user-avatar"><UserAvatarIcon /></span>
                  <span className="app-sidebar__user-identity"><strong>{user.display_name || user.email || 'ARTIFEX 用户'}</strong><small>{currentWorkspace.workspace_name}</small></span>
                </div>
                <div className="app-sidebar__footer"><span aria-hidden="true">◆</span><span className="app-sidebar__version"><small>{versionTimestampLabel}</small><time dateTime={versionTimestamp} title={versionTimestamp}>{formatVersionTimestamp(versionTimestamp)}</time></span></div>
              </div>
            }
            recentCountLabel={isRecentNavigationHidden ? '已隐藏' : String(recentEntries.length)}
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

        <aside className="workspace-resource-rail" aria-label="工作台主导航" aria-hidden={isNavigationOpen || undefined} inert={isNavigationOpen || undefined}>
          <div className="workspace-resource-rail__identity">
            <span className="task-workbench__workspace-mark" aria-hidden="true"><img src="/artifex-hammer-mark-transparent.png" alt="" /></span>
            <span><strong>{currentWorkspace.workspace_name}</strong><small>{currentWorkspace.organization_name}</small></span>
            <div className="workspace-resource-rail__tools" aria-label="工作区工具">
              {/*
                * 纯图标按钮必须自带 aria-label：title 在无障碍名称计算里是最后兜底，
                * 读屏与键盘用户不能只靠它识别控件。
                */}
              <button className="workspace-resource-rail__tool" type="button" disabled aria-label="命令搜索（暂未接入）" title="命令搜索暂未接入">
                <Search aria-hidden="true" size={15} />
              </button>
              <button className="workspace-resource-rail__tool" type="button" disabled aria-label="新建 Agent 任务（请从任务工作台发起）" title="新建 Agent 任务请从任务工作台发起">
                <Plus aria-hidden="true" size={16} />
              </button>
            </div>
          </div>
          {/*
            * 任务工作台是两类工作共同的入口，所以放在模式切换器之上、不随标签
            * 页切换。它同时接管了原来「发起岗位任务」那个常驻主位；那个按钮当年
            * 的提示停在「服务端 Session / Run 尚未提供」，而 Run 接口早已接通，
            * 所以按钮连同过期提示一并移除，不再保留会误导的入口。
            */}
          {modelessNavigationGroups.map((group) => (
            <div className="workspace-resource-rail__pinned" key={group.id}>
              {group.items.map((item) => (
                <button
                  key={item.id}
                  type="button"
                  className={`workspace-resource-rail__nav-item workspace-resource-rail__nav-item--pinned${item.section === activeSection ? ' is-active' : ''}`}
                  aria-current={item.section === activeSection ? 'page' : undefined}
                  disabled={item.status !== 'available' || !item.section}
                  onClick={() => item.section && selectSection(item.section)}
                >
                  <NavigationIcon name={item.icon} />
                  <span>{item.label}</span>
                </button>
              ))}
            </div>
          ))}
          <div className="workspace-resource-rail__modes" role="tablist" aria-label="导航模式">
            {navigationModes.map((mode) => (
              <button
                key={mode.id}
                type="button"
                role="tab"
                aria-selected={mode.id === activeNavigationMode}
                className={`workspace-resource-rail__mode${mode.id === activeNavigationMode ? ' is-active' : ''}`}
                onClick={() =>
                  setPickedMode({ mode: mode.id, forSection: activeSection })
                }
              >
                {mode.label}
              </button>
            ))}
          </div>
          <nav>
            {modeNavigationGroups.map((group) => {
              const contentId = `workspace-resource-rail-group-${group.id}`
              const isExpanded = !collapsedRailSections.has(group.id)
              const items = group.items.map((item) => (
                <button
                  key={item.id}
                  type="button"
                  className={`workspace-resource-rail__nav-item${item.section === activeSection ? ' is-active' : ''}`}
                  aria-current={item.section === activeSection ? 'page' : undefined}
                  disabled={item.status !== 'available' || !item.section}
                  onClick={() => item.section && selectSection(item.section)}
                >
                  <NavigationIcon name={item.icon} />
                  <span>{item.label}</span>
                </button>
              ))

              // 没有标题的组是置顶常驻区：不给分组头，也不可折叠。
              if (!group.label) {
                return (
                  <section
                    key={group.id}
                    className="workspace-resource-rail__pinned"
                  >
                    <div className="workspace-resource-rail__group-items">
                      {items}
                    </div>
                  </section>
                )
              }

              return (
                <section key={group.id}>
                  <h2>
                    <button
                      className="workspace-resource-rail__group-toggle"
                      type="button"
                      aria-expanded={isExpanded}
                      aria-controls={contentId}
                      onClick={() => toggleRailSection(group.id)}
                    >
                      <span>{group.label}</span>
                      <ChevronDown aria-hidden="true" size={15} />
                    </button>
                  </h2>
                  <div
                    id={contentId}
                    className="workspace-resource-rail__group-items"
                    hidden={!isExpanded}
                  >
                    {items}
                  </div>
                </section>
              )
            })}
          </nav>
          <section className="workspace-resource-rail__recent" aria-label="最近导入">
            <h2>
              <button
                className="workspace-resource-rail__group-toggle"
                type="button"
                aria-expanded={!collapsedRailSections.has('recent-imports')}
                aria-controls="workspace-resource-rail-recent-imports"
                onClick={() => toggleRailSection('recent-imports')}
              >
                <span>最近导入</span>
                <ChevronDown aria-hidden="true" size={15} />
              </button>
            </h2>
            <div
              id="workspace-resource-rail-recent-imports"
              className="workspace-resource-rail__recent-list"
              hidden={collapsedRailSections.has('recent-imports')}
            >
              {recentImports.map((task) => (
                <button
                  key={task.task_id}
                  type="button"
                  title={task.task_id}
                  onClick={() => commitRoute({ section: 'imports', importTaskId: task.task_id })}
                >
                  <Clock3 aria-hidden="true" size={15} />
                  <span>
                    <strong>{getRecentImportTitle(task)}</strong>
                    <small>{getRecentImportMeta(task)}</small>
                  </span>
                </button>
              ))}
              {recentImports.length === 0 && (
                <p className="workspace-resource-rail__recent-empty">暂无导入运行</p>
              )}
            </div>
          </section>
          <p>页面只呈现当前后端已实现的真实能力。</p>
        </aside>

        <main
          ref={workspaceContentRef}
          id="workspace-content"
          className={`workspace-content workspace-content--with-rail${activeSection === 'dashboard' ? ' workspace-content--dashboard' : ''}${activeSection === 'reviews' ? ' workspace-content--reviews' : ''}${isContentTransitioning ? ' is-transitioning' : ''}`}
          aria-hidden={isNavigationOpen || undefined}
          inert={isNavigationOpen || undefined}
          aria-busy={isContentTransitioning || undefined}
          tabIndex={-1}
        >
          {activeSection !== 'dashboard' && activeSection !== 'reviews' && (
            <nav className="workspace-breadcrumb" aria-label="面包屑">
              <button type="button" onClick={() => selectSection('dashboard')}>任务工作台</button>
              <span aria-hidden="true">/</span>
              <strong>{workspaceSectionLabels[activeSection]}</strong>
              {route.sourceId && <><span aria-hidden="true">/</span><code>{route.sourceId}</code></>}
              {route.importTaskId && <><span aria-hidden="true">/</span><code>{route.importTaskId}</code></>}
              {route.jobId && <><span aria-hidden="true">/</span><code>{route.jobId}</code></>}
              {route.jobEvidenceQuality && <><span aria-hidden="true">/</span><span>证据质量</span></>}
              {route.resumeId && <><span aria-hidden="true">/</span><code>{route.resumeId}</code></>}
              {route.matchId && <><span aria-hidden="true">/</span><code>{route.matchId}</code></>}
            </nav>
          )}
          {/* Scoped to the content column so a page-level throw keeps the
              shell, rail and workspace switcher usable. */}
          <AppErrorBoundary resetKey={getWorkspaceRouteHref(route)}>
            {renderWorkspaceContent()}
          </AppErrorBoundary>
          {isContentTransitioning && (
            <div className="workspace-content-loading" role="status" aria-label="正在加载内容">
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
  onBackToWorkbench: () => void
}

function SectionPermissionNotice({
  section,
  onBackToWorkbench,
}: SectionPermissionNoticeProps) {
  const permission = navigationItemBySection[section]?.permission

  return (
    <div className="section-permission-notice" role="status">
      <h1>无权访问「{workspaceSectionLabels[section]}」</h1>
      <p>
        {permission
          ? describeMissingPermission(permission)
          : '当前角色没有该权限。'}
      </p>
      <p className="section-permission-notice__hint">
        如果这不符合预期，请让工作区管理员调整你的角色，或切换到有权限的工作区。
      </p>
      <button type="button" onClick={onBackToWorkbench}>
        返回任务工作台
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

function LoginRoute() {
  const { status } = useAuth()

  useEffect(() => {
    if (status !== 'authenticated') return
    if (
      isSSOBindingCallback(
        window.location.search,
        getBrowserSessionStorage(),
      )
    ) {
      replaceLocation(
        `/app${window.location.search}${window.location.hash}`,
      )
      return
    }
    const redirectTarget = isSuccessfulSSOLogin(window.location.search)
      ? consumePendingSSORedirect(
          getBrowserSessionStorage(),
          window.location.origin,
        ) ??
        resolveSafeAppRedirect(
          window.location.search,
          window.location.origin,
        )
      : resolveSafeAppRedirect(
          window.location.search,
          window.location.origin,
        )
    replaceLocation(redirectTarget)
  }, [status])

  if (status === 'authenticated') return <AuthLoadingPage />
  return <LoginPage />
}

function InvitationRoute() {
  const { status, unavailable } = useAuth()

  if (status === 'checking') {
    return <AuthLoadingPage />
  }
  if (
    status === 'bootstrap-required' ||
    (status === 'unavailable' &&
      (unavailable?.reason === 'session-recovery' ||
        unavailable?.reason === 'csrf-missing'))
  ) {
    return <LoginPage />
  }

  return (
    <InvitationAcceptPage onAccepted={() => replaceLocation('/app')} />
  )
}

function NoWorkspacePage() {
  const {
    user,
    currentWorkspace,
    switchingWorkspaceId,
    isLogoutPending,
    switchWorkspace,
    logout,
    retry,
  } = useAuth()
  const [isRefreshing, setIsRefreshing] = useState(false)

  if (!user) return <AuthLoadingPage />

  async function refreshWorkspaceAccess() {
    if (isRefreshing) return
    setIsRefreshing(true)
    try {
      await retry()
    } finally {
      setIsRefreshing(false)
    }
  }

  return (
    <div className="app-shell app-shell--workbench">
      <header className="app-topbar">
        <a className="app-brand app-brand__home" href="/" aria-label="返回 ARTIFEX 首页">
          <span className="app-brand__name">ARTIFEX</span>
        </a>
        <div className="app-topbar__meta">
          <ThemeToggle />
          <UserMenu
            user={user}
            currentWorkspace={currentWorkspace}
            switchingWorkspaceId={switchingWorkspaceId}
            isLogoutPending={isLogoutPending}
            onSwitchWorkspace={switchWorkspace}
            onLogout={logout}
          />
        </div>
      </header>
      <main className="auth-empty-workspace">
        <div className="auth-empty-workspace__content">
          <span className="auth-empty-workspace__icon" aria-hidden="true">
            <Building2 size={24} strokeWidth={1.7} />
          </span>
          <p className="auth-empty-workspace__eyebrow">工作区权限</p>
          <h1>账号已登录，暂未加入工作区</h1>
          <p className="auth-empty-workspace__description">
            你可以创建一个新组织并成为首个工作区的所有者；如果应当加入已有组织，也可以等待管理员邀请或分配权限。
          </p>
          <CreateOrganizationForm
            onCreated={() => {
              void retry()
            }}
          />
          <p className="auth-empty-workspace__alternative">已有组织为你分配了权限？</p>
          <button
            className="auth-empty-workspace__refresh"
            type="button"
            disabled={isRefreshing}
            onClick={() => void refreshWorkspaceAccess()}
          >
            <RefreshCw
              className={isRefreshing ? 'auth-empty-workspace__spinner' : undefined}
              size={16}
              aria-hidden="true"
            />
            {isRefreshing ? '正在检查…' : '重新检查权限'}
          </button>
        </div>
      </main>
    </div>
  )
}

function WorkbenchRoute() {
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

function AgentTestRoute() {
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
    <AgentTestPage
      key={`${auth.currentWorkspace.workspace_id}:${auth.contextVersion}`}
      user={auth.user}
      currentWorkspace={auth.currentWorkspace}
    />
  )
}

function App() {
  const [pathname, setPathname] = useState(() => window.location.pathname)

  useEffect(() => {
    function handleHistoryNavigation() {
      setPathname(window.location.pathname)
    }
    window.addEventListener('popstate', handleHistoryNavigation)
    return () => window.removeEventListener('popstate', handleHistoryNavigation)
  }, [])

  const surface = getAppSurface(pathname)
    return (
      <AuthProvider>
        {/* Outer net: a throw in the auth shell itself still renders a recovery. */}
        <AppErrorBoundary resetKey={pathname}>
          {surface === 'agent-test' ? (
            <AgentTestRoute />
          ) : surface === 'workbench' ? (
            <WorkbenchRoute />
          ) : surface === 'invitation' ? (
            <InvitationRoute />
          ) : (
            <LoginRoute />
          )}
        </AppErrorBoundary>
      </AuthProvider>
  )
}

export default App
