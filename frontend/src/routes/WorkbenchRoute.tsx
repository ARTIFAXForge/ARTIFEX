import { lazy, useCallback, useEffect, useRef, useState } from 'react'
import { formatVersionTimestamp } from '../buildInfo'
import { GlobalNavigationPanel } from '../components/navigation/GlobalNavigationPanel'
import { RecentNavigationPanel } from '../components/navigation/RecentNavigationPanel'
import { WorkspaceRail } from '../components/navigation/WorkspaceRail'
import {
  canRoleReachSection,
  navigationItemBySection,
  workspaceSectionGroups,
  workspaceSectionLabels,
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
  type WorkspaceRoute,
} from '../components/navigation/workspaceLocation'
import { AppErrorBoundary } from '../components/shell/AppErrorBoundary'
import { ThemeToggle } from '../components/shell/ThemeToggle'
import { UserAvatarIcon } from '../components/shell/UserAvatarIcon'
import { ResourceFeedback } from '../components/workspace/ResourceWorkspace'
import { isSSOBindingCallback } from '../features/auth/accountApi'
import { buildLoginHref } from '../features/auth/authState'
import type { CurrentUser, WorkspaceAccessItem } from '../features/auth/api'
import { useAuth } from '../features/auth/authContext'
import { UserMenu } from '../features/auth/UserMenu'
import type { DataSource } from '../features/data-sources/api'
import { describeMissingPermission, roleHasPermission } from '../features/auth/permissions'

const AuthLoadingPage = lazy(() => import('../features/auth/LoginPage').then((module) => ({ default: module.AuthLoadingPage })))
const AuditLogsPage = lazy(() => import('../features/audit/AuditLogsPage').then((module) => ({ default: module.AuditLogsPage })))
const EvidenceDebugPage = lazy(() => import('../features/evidence-debug/EvidenceDebugPage').then((module) => ({ default: module.EvidenceDebugPage })))
const DataSourcesPage = lazy(() => import('../features/data-sources/DataSourcesPage').then((module) => ({ default: module.DataSourcesPage })))
const DiscoveryRecordsPage = lazy(() => import('../features/discovery-records/DiscoveryRecordsPage').then((module) => ({ default: module.DiscoveryRecordsPage })))
const SourceImportsRoute = lazy(() => import('../features/data-sources/SourceImportsRoute').then((module) => ({ default: module.SourceImportsRoute })))
const EvidenceQualityPage = lazy(() => import('../features/evidence-quality/EvidenceQualityPage').then((module) => ({ default: module.EvidenceQualityPage })))
const ExtractionRunsPage = lazy(() => import('../features/extraction-runs/ExtractionRunsPage').then((module) => ({ default: module.ExtractionRunsPage })))
const OccupationFieldsPage = lazy(() => import('../features/fields/OccupationFieldsPage').then((module) => ({ default: module.OccupationFieldsPage })))
const GraphsPage = lazy(() => import('../features/graphs/GraphsPage').then((module) => ({ default: module.GraphsPage })))
const GraphRAGVisualizationPage = lazy(() => import('../features/graphrag/GraphRAGVisualizationPage').then((module) => ({ default: module.GraphRAGVisualizationPage })))
const ImportsPage = lazy(() => import('../features/imports/ImportsPage').then((module) => ({ default: module.ImportsPage })))
const JobsPage = lazy(() => import('../features/jobs/JobsPage').then((module) => ({ default: module.JobsPage })))
const JobVersionManagementPage = lazy(() => import('../features/jobs/JobVersionManagementPage').then((module) => ({ default: module.JobVersionManagementPage })))
const CandidateWorkflowPage = lazy(() => import('../features/candidate-workflow/CandidateWorkflowPage').then((module) => ({ default: module.CandidateWorkflowPage })))
const ResumeParsePage = lazy(() => import('../features/resume-parse/ResumeParsePage').then((module) => ({ default: module.ResumeParsePage })))
const TalentLibraryPage = lazy(() => import('../features/resume-parse/TalentLibraryPage').then((module) => ({ default: module.TalentLibraryPage })))
const TalentProfilePage = lazy(() => import('../features/resume-parse/TalentProfilePage').then((module) => ({ default: module.TalentProfilePage })))
const MatchReportPage = lazy(() => import('../features/resume-parse/MatchReportPage').then((module) => ({ default: module.MatchReportPage })))
const WorkspaceAdminPage = lazy(() => import('../features/workspace-admin/WorkspaceAdminPage').then((module) => ({ default: module.WorkspaceAdminPage })))
const SkillsPage = lazy(() => import('../features/skills').then((module) => ({ default: module.SkillsPage })))
const TaskWorkbenchPage = lazy(() => import('../features/task-workbench/TaskWorkbenchPage').then((module) => ({ default: module.TaskWorkbenchPage })))
const WorkspaceOverviewPage = lazy(() => import('../features/dashboard-panorama/DashboardPanoramaPage').then((module) => ({ default: module.DashboardPanoramaPage })))
const NoWorkspacePage = lazy(() => import('./NoWorkspacePage'))

type NavigationPanel = 'global' | 'recent'

const resumeUploadPendingMessage =
  '简历文件仍在上传，请等待上传完成后再离开本页。'

const versionTimestamp = import.meta.env.VITE_ARTIFEX_VERSION_TIME as string
const versionTimestampLabel =
  import.meta.env.VITE_ARTIFEX_VERSION_TIME_SOURCE === 'commit'
    ? '提交时间'
    : '构建时间'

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
  const [isContentTransitioning, setIsContentTransitioning] = useState(false)
  const [navigationNotice, setNavigationNotice] = useState('')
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
  const can = useCallback(
    (permission: Parameters<typeof roleHasPermission>[1]) =>
      roleHasPermission(role, permission),
    [role],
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
  }, [onSwitchWorkspace])
  const handleLogout = useCallback(async () => {
    if (resumeUploadPendingRef.current) {
      setNavigationNotice(resumeUploadPendingMessage)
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
        setNavigationNotice(resumeUploadPendingMessage)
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
        writeRecentNavigationEntries(nextEntries)
        return nextEntries
      })
      window.requestAnimationFrame(() => workspaceContentRef.current?.focus())
    }

    window.addEventListener('popstate', handleHistoryNavigation)
    return () => window.removeEventListener('popstate', handleHistoryNavigation)
  }, [route, startContentTransition])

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

  function commitRoute(nextRoute: WorkspaceRoute): boolean {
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
      window.history.pushState(window.history.state, '', nextHref)
      resetWorkspaceScroll()
    }

    startContentTransition()
    setNavigationNotice('')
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
          onBackToOverview={() => selectSection('dashboard')}
        />
      )
    }

    switch (route.section) {
      case 'dashboard':
        return (
          <WorkspaceOverviewPage
            role={role}
            canRunAgent={can('agent.run')}
            onNavigate={selectSection}
            onOpenImportTask={(taskId) =>
              commitRoute({ section: 'imports', importTaskId: taskId })
            }
          />
        )
      case 'agent':
        return (
          <TaskWorkbenchPage
            embedded
            canRunAgent={can('agent.run')}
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
            reviewResumeId={route.reviewResumeId}
            canManage={can('data.manage')}
            onViewChange={(parseView) =>
              commitRoute({ section: 'parse', parseView })
            }
            onOpenReview={(reviewResumeId) =>
              commitRoute({ section: 'parse', parseView: 'review', reviewResumeId })
            }
            onOpenTalent={(talentId) =>
              commitRoute({ section: 'talent', talentId })
            }
            onUploadPendingChange={handleResumeUploadPendingChange}
          />
        )
      case 'talent':
        if (route.matchReportId) {
          return (
            <MatchReportPage
              key={route.matchReportId}
              reportId={route.matchReportId}
              onOpenTalent={(talentId) =>
                commitRoute({ section: 'talent', talentId })
              }
            />
          )
        }
        return route.talentId ? (
          <TalentProfilePage
            key={route.talentId}
            talentId={route.talentId}
            canAnalyze={can('analysis.run')}
            onBack={() => commitRoute({ section: 'talent' })}
            onOpenReport={(matchReportId) =>
              commitRoute({ section: 'talent', matchReportId })
            }
          />
        ) : (
          <TalentLibraryPage
            onOpenProfile={(talentId) =>
              commitRoute({ section: 'talent', talentId })
            }
            onOpenReport={(matchReportId) =>
              commitRoute({ section: 'talent', matchReportId })
            }
            onOpenParse={() =>
              commitRoute({ section: 'parse', parseView: 'import' })
            }
          />
        )
      case 'resumes':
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
      case 'discovery-records':
        return <DiscoveryRecordsPage />
      case 'extraction-runs':
        return (
          <ExtractionRunsPage
            canManage={can('data.manage')}
            onOpenJob={(jobId) => commitRoute({ section: 'jobs', jobId })}
          />
        )
      case 'graphs':
        return (
          <GraphsPage
            key={`${currentWorkspace.workspace_id}:${
              route.snapshotId
                ? `snapshot:${route.snapshotId}`
                : route.graphField
                  ? `field:${route.graphField}`
                  : route.graphJobId
                    ? `job:${route.graphJobId}`
                    : 'overview'
            }`}
            canRebuild={can('knowledge.rebuild')}
            workspaceId={currentWorkspace.workspace_id}
            snapshotId={route.snapshotId}
            graphField={route.graphField}
            graphJobId={route.graphJobId}
            onOpenOverview={() => commitRoute({ section: 'graphs' })}
            onOpenSnapshot={(snapshotId) =>
              commitRoute({ section: 'graphs', snapshotId })
            }
            onOpenField={(graphField) =>
              commitRoute({ section: 'graphs', graphField })
            }
            onOpenJob={(graphJobId) =>
              commitRoute({ section: 'graphs', graphJobId })
            }
          />
        )
      case 'graphrag':
        return <GraphRAGVisualizationPage workspaceId={currentWorkspace.workspace_id} />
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
      case 'evidence-debug':
        return <EvidenceDebugPage workspaceId={currentWorkspace.workspace_id} />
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
            aria-label="返回工作区概览"
            onClick={(event) => {
              event.preventDefault()
              selectSection('dashboard')
            }}
          >
            <span className="app-brand__mark" aria-hidden="true"><img src="/artifex-hammer-mark-transparent.png" alt="" /></span>
            <span className="app-brand__name">ARTIFEX</span>
            <span className="app-brand__divider" aria-hidden="true" />
            <span className="app-brand__product">岗位与人才工作区</span>
          </a>
        </div>
        <div className="app-topbar__meta">
          <span className="app-topbar__location" aria-label={`当前区域：${workspaceSectionGroups[activeSection]}，${workspaceSectionLabels[activeSection]}`}>
            <small>{workspaceSectionGroups[activeSection]}</small>
            <strong>{workspaceSectionLabels[activeSection]}</strong>
          </span>
          <ThemeToggle />
          <div className="app-topbar__workbench-user">
            <UserMenu
              user={user}
              currentWorkspace={currentWorkspace}
              switchingWorkspaceId={switchingWorkspaceId}
              isLogoutPending={isLogoutPending}
              onSwitchWorkspace={handleWorkspaceSwitch}
              onLogout={handleLogout}
            />
          </div>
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

        <WorkspaceRail
          activeSection={activeSection}
          user={user}
          currentWorkspace={currentWorkspace}
          switchingWorkspaceId={switchingWorkspaceId}
          isLogoutPending={isLogoutPending}
          isNavigationOpen={isNavigationOpen}
          onSelectSection={selectSection}
          onSwitchWorkspace={handleWorkspaceSwitch}
          onLogout={handleLogout}
        />

        <main
          ref={workspaceContentRef}
          id="workspace-content"
          className={`workspace-content workspace-content--with-rail${activeSection === 'agent' ? ' workspace-content--agent' : ''}${activeSection === 'graphs' ? ' workspace-content--graphs' : ''}${activeSection === 'resumes' || activeSection === 'matching' ? ' workspace-content--candidate' : ''}${activeSection === 'parse' || activeSection === 'talent' ? ' workspace-content--rpx' : ''}${isContentTransitioning ? ' is-transitioning' : ''}`}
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
                  知道了
                </button>
              )}
            >
              {navigationNotice}
            </ResourceFeedback>
          )}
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
  onBackToOverview: () => void
}

function SectionPermissionNotice({
  section,
  onBackToOverview,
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
      <button type="button" onClick={onBackToOverview}>
        返回工作区概览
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
