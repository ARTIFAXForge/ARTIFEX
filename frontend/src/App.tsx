import { useCallback, useEffect, useRef, useState } from 'react'
import { formatVersionTimestamp } from './buildInfo'
import { GlobalNavigationPanel } from './components/navigation/GlobalNavigationPanel'
import { getAppSurface } from './components/navigation/appSurface'
import { RecentNavigationPanel } from './components/navigation/RecentNavigationPanel'
import { UserAvatarIcon } from './components/shell/UserAvatarIcon'
import {
  workspaceSectionLabels,
  type WorkspaceSection,
} from './components/navigation/navigationConfig'
import {
  getWorkspaceHref,
  getWorkspaceSectionFromSearch,
} from './components/navigation/workspaceLocation'
import {
  addRecentNavigationEntry,
  clearRecentNavigationEntries,
  readRecentNavigationEntries,
  readRecentNavigationHidden,
  writeRecentNavigationEntries,
  writeRecentNavigationHidden,
} from './components/navigation/recentNavigation'
import { DashboardPage } from './features/dashboard/DashboardPage'
import { LoginPage } from './features/auth/LoginPage'
import { DataSourcesPage } from './features/data-sources/DataSourcesPage'
import type { DataSource } from './features/data-sources/api'
import { OccupationFieldsPage } from './features/fields/OccupationFieldsPage'
import { ImportsPage } from './features/imports/ImportsPage'
import { ReviewCenterPage } from './features/reviews/ReviewCenterPage'
import { LandingPage } from './features/landing/LandingPage'
import './App.css'
import './motion-theme.css'
import './features/dashboard/DashboardWorkbench.css'

type NavigationPanel = 'global' | 'recent'

const versionTimestamp = import.meta.env.VITE_ARTIFEX_VERSION_TIME as string
const versionTimestampLabel =
  import.meta.env.VITE_ARTIFEX_VERSION_TIME_SOURCE === 'commit'
    ? '提交时间'
    : '构建时间'

function WorkbenchApp() {
  const initialSection = getWorkspaceSectionFromSearch(
    window.location.search,
  )
  const [activeSection, setActiveSection] =
    useState<WorkspaceSection>(initialSection)
  const [isGlobalNavigationOpen, setIsGlobalNavigationOpen] =
    useState(false)
  const [isRecentNavigationOpen, setIsRecentNavigationOpen] =
    useState(false)
  const [managedImportSource, setManagedImportSource] =
    useState<DataSource | null>(null)
  const [recentEntries, setRecentEntries] = useState(() =>
    addRecentNavigationEntry(
      readRecentNavigationEntries(),
      initialSection,
    ),
  )
  const [isRecentNavigationHidden, setIsRecentNavigationHidden] =
    useState(readRecentNavigationHidden)
  const navigationToggleRef = useRef<HTMLButtonElement>(null)
  const workspaceContentRef = useRef<HTMLElement>(null)
  const isNavigationOpen =
    isGlobalNavigationOpen || isRecentNavigationOpen

  const closeGlobalNavigation = useCallback(() => {
    setIsGlobalNavigationOpen(false)
  }, [])

  const closeRecentNavigation = useCallback(() => {
    setIsRecentNavigationOpen(false)
  }, [])

  useEffect(() => {
    function handleHistoryNavigation() {
      const section = getWorkspaceSectionFromSearch(
        window.location.search,
      )

      setActiveSection(section)
      setManagedImportSource(null)
      setIsGlobalNavigationOpen(false)
      setIsRecentNavigationOpen(false)
      setRecentEntries((currentEntries) => {
        const nextEntries = addRecentNavigationEntry(
          currentEntries,
          section,
        )
        writeRecentNavigationEntries(nextEntries)
        return nextEntries
      })
      window.requestAnimationFrame(() => {
        workspaceContentRef.current?.focus()
      })
    }

    window.addEventListener('popstate', handleHistoryNavigation)
    return () => {
      window.removeEventListener('popstate', handleHistoryNavigation)
    }
  }, [])

  const openNavigationPanel = useCallback(
    (panel: NavigationPanel) => {
      setIsGlobalNavigationOpen(panel === 'global')
      setIsRecentNavigationOpen(panel === 'recent')
    },
    [],
  )

  function selectSection(section: WorkspaceSection) {
    const nextRecentEntries = addRecentNavigationEntry(
      recentEntries,
      section,
    )

    const nextHref = getWorkspaceHref(section)
    const currentHref = `${window.location.pathname}${window.location.search}`

    if (currentHref !== nextHref) {
      window.history.pushState({ section }, '', nextHref)
    }

    setActiveSection(section)
    setManagedImportSource(null)
    setRecentEntries(nextRecentEntries)
    writeRecentNavigationEntries(nextRecentEntries)
    setIsGlobalNavigationOpen(false)
    setIsRecentNavigationOpen(false)
    window.requestAnimationFrame(() => {
      workspaceContentRef.current?.focus()
    })
  }

  function openSourceImports(source: DataSource) {
    if (source.status !== 'active') {
      return
    }

    const nextRecentEntries = addRecentNavigationEntry(
      recentEntries,
      'data-sources',
    )

    const nextHref = getWorkspaceHref('data-sources')
    const currentHref = `${window.location.pathname}${window.location.search}`

    if (currentHref !== nextHref) {
      window.history.pushState(
        { section: 'data-sources' },
        '',
        nextHref,
      )
    }

    setActiveSection('data-sources')
    setManagedImportSource(source)
    setRecentEntries(nextRecentEntries)
    writeRecentNavigationEntries(nextRecentEntries)
    setIsGlobalNavigationOpen(false)
    setIsRecentNavigationOpen(false)
    window.requestAnimationFrame(() => {
      workspaceContentRef.current?.focus()
    })
  }

  const toggleRecentNavigationHidden = useCallback(() => {
    setIsRecentNavigationHidden((isHidden) => {
      const nextHiddenState = !isHidden
      writeRecentNavigationHidden(nextHiddenState)
      return nextHiddenState
    })
  }, [])

  const clearRecentNavigation = useCallback(() => {
    setRecentEntries([])
    clearRecentNavigationEntries()
  }, [])

  function renderWorkspaceContent() {
    switch (activeSection) {
      case 'dashboard':
        return (
          <DashboardPage
            onNavigate={(destination) => {
              selectSection(destination)
            }}
          />
        )
      case 'data-sources':
        if (managedImportSource) {
          return (
            <ImportsPage
              key={managedImportSource.source_id}
              source={managedImportSource}
              onBackToDataSources={() => {
                setManagedImportSource(null)
              }}
            />
          )
        }

        return <DataSourcesPage onManageImports={openSourceImports} />
      case 'fields':
        return <OccupationFieldsPage />
      case 'reviews':
        return <ReviewCenterPage />
      case 'imports':
        return (
          <ImportsPage
            key="global-import-center"
            onOpenDataSources={() => {
              selectSection('data-sources')
            }}
          />
        )
    }
  }

  return (
    <div
      className={
        'app-shell' +
        (activeSection === 'dashboard'
          ? ' app-shell--dashboard'
          : '')
      }
    >
      <a
        className="skip-link"
        href="#workspace-content"
        aria-hidden={isNavigationOpen || undefined}
        tabIndex={isNavigationOpen ? -1 : undefined}
      >
        跳至主要内容
      </a>

      <header className="app-topbar">
        <div className="app-topbar__primary">
          <button
            ref={navigationToggleRef}
            className="app-navigation-toggle"
            type="button"
            aria-label={
              isNavigationOpen
                ? '关闭产品与功能导航'
                : '打开产品与功能导航'
            }
            aria-haspopup="dialog"
            aria-expanded={isNavigationOpen}
            aria-controls={
              isRecentNavigationOpen
                ? 'recent-navigation-panel'
                : 'global-navigation-panel'
            }
            onClick={() => {
              if (isNavigationOpen) {
                setIsGlobalNavigationOpen(false)
                setIsRecentNavigationOpen(false)
                return
              }

              openNavigationPanel('global')
            }}
          >
            <span aria-hidden="true" />
            <span aria-hidden="true" />
            <span aria-hidden="true" />
          </button>

          <div
            className={
              'app-brand' +
              (isNavigationOpen
                ? ' app-brand--navigation-open'
                : '')
            }
            aria-hidden={isNavigationOpen || undefined}
          >
            <a
              className="app-brand__home"
              href="/"
              aria-label="返回 ARTIFEX 首页"
            >
              <span className="app-brand__mark" aria-hidden="true">
                <img src="/favicon.svg" alt="" />
              </span>
              <span className="app-brand__name">ARTIFEX</span>
            </a>
            <span className="app-brand__divider" aria-hidden="true" />
            <span className="app-brand__product">
              岗位能力图谱工作台
            </span>
            <span className="app-brand__edition" lang="en">
              CONSOLE
            </span>
          </div>
        </div>

        <div
          className="app-topbar__meta"
          aria-hidden={isNavigationOpen || undefined}
          inert={isNavigationOpen || undefined}
        >
          <span className="service-indicator">
            <span aria-hidden="true" />
            岗位能力数据工作台
          </span>
        </div>
      </header>

      <div className="app-shell__body">
        {isGlobalNavigationOpen && (
          <GlobalNavigationPanel
            activeSection={activeSection}
            onClose={closeGlobalNavigation}
            onOpenRecent={() => {
              openNavigationPanel('recent')
            }}
            onSelectSection={selectSection}
            railFooter={
              <div className="global-navigation-panel__rail-footer">
                <div
                  className="app-sidebar__user"
                  aria-label="用户区域：身份服务待接入"
                >
                  <span className="app-sidebar__user-avatar">
                    <UserAvatarIcon />
                  </span>
                  <span className="app-sidebar__user-identity">
                    <strong>当前用户</strong>
                    <small>身份服务待接入</small>
                  </span>
                </div>

                <div className="app-sidebar__footer">
                  <span aria-hidden="true">◆</span>
                  <span className="app-sidebar__version">
                    <small>{versionTimestampLabel}</small>
                    <time
                      dateTime={versionTimestamp}
                      title={versionTimestamp}
                    >
                      {formatVersionTimestamp(versionTimestamp)}
                    </time>
                  </span>
                </div>
              </div>
            }
            recentCountLabel={
              isRecentNavigationHidden
                ? '已隐藏'
                : String(recentEntries.length)
            }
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

        <main
          ref={workspaceContentRef}
          id="workspace-content"
          className="workspace-content"
          aria-hidden={isNavigationOpen || undefined}
          inert={isNavigationOpen || undefined}
          tabIndex={-1}
        >
          <nav
            className={
              'workspace-breadcrumb' +
              (activeSection === 'dashboard'
                ? ' workspace-breadcrumb--dashboard'
                : '')
            }
            aria-label="面包屑"
          >
            {activeSection === 'dashboard' ? (
              <span>工作台</span>
            ) : (
              <button
                type="button"
                onClick={() => {
                  selectSection('dashboard')
                }}
              >
                工作台
              </button>
            )}
            <span aria-hidden="true">/</span>
            {activeSection === 'data-sources' &&
            managedImportSource ? (
              <>
                <button
                  type="button"
                  onClick={() => {
                    selectSection('data-sources')
                  }}
                >
                  {workspaceSectionLabels[activeSection]}
                </button>
                <span aria-hidden="true">/</span>
                <strong title={managedImportSource.name}>
                  {managedImportSource.name}
                </strong>
              </>
            ) : (
              <strong>{workspaceSectionLabels[activeSection]}</strong>
            )}
          </nav>

          {renderWorkspaceContent()}
        </main>
      </div>
    </div>
  )
}

function App() {
  const [pathname, setPathname] = useState(
    () => window.location.pathname,
  )

  useEffect(() => {
    function handleHistoryNavigation() {
      setPathname(window.location.pathname)
    }

    window.addEventListener('popstate', handleHistoryNavigation)
    return () => {
      window.removeEventListener('popstate', handleHistoryNavigation)
    }
  }, [])

  const surface = getAppSurface(pathname)

  if (surface === 'workbench') {
    return <WorkbenchApp />
  }

  if (surface === 'login') {
    return <LoginPage />
  }

  return <LandingPage />
}

export default App
