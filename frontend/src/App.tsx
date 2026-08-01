import { useCallback, useEffect, useRef, useState } from 'react'
import { formatVersionTimestamp } from './buildInfo'
import { GlobalNavigationPanel } from './components/navigation/GlobalNavigationPanel'
import { NavigationIcon } from './components/navigation/NavigationIcon'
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
import { DataSourcesPage } from './features/data-sources/DataSourcesPage'
import type { DataSource } from './features/data-sources/api'
import { OccupationFieldsPage } from './features/fields/OccupationFieldsPage'
import { ImportsPage } from './features/imports/ImportsPage'
import { ReviewCenterPage } from './features/reviews/ReviewCenterPage'
import { LandingPage } from './features/landing/LandingPage'
import './App.css'

type NavigationPanel = 'global' | 'recent'
type NavigationOpenMode = 'hover' | 'manual' | null

const navigationHoverOpenDelay = 220
const navigationHoverCloseDelay = 180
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
  const [isMobileNavigationOpen, setIsMobileNavigationOpen] =
    useState(false)
  const [isGlobalNavigationOpen, setIsGlobalNavigationOpen] =
    useState(false)
  const [isRecentNavigationOpen, setIsRecentNavigationOpen] =
    useState(false)
  const [navigationOpenMode, setNavigationOpenMode] =
    useState<NavigationOpenMode>(null)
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
  const navigationHoverOpenTimerRef = useRef<number | null>(null)
  const navigationHoverCloseTimerRef = useRef<number | null>(null)

  const cancelNavigationHoverOpen = useCallback(() => {
    if (navigationHoverOpenTimerRef.current !== null) {
      window.clearTimeout(navigationHoverOpenTimerRef.current)
      navigationHoverOpenTimerRef.current = null
    }
  }, [])

  const cancelNavigationHoverClose = useCallback(() => {
    if (navigationHoverCloseTimerRef.current !== null) {
      window.clearTimeout(navigationHoverCloseTimerRef.current)
      navigationHoverCloseTimerRef.current = null
    }
  }, [])

  const closeGlobalNavigation = useCallback(() => {
    cancelNavigationHoverOpen()
    cancelNavigationHoverClose()
    setIsGlobalNavigationOpen(false)
    setNavigationOpenMode(null)
  }, [cancelNavigationHoverClose, cancelNavigationHoverOpen])

  const closeRecentNavigation = useCallback(() => {
    cancelNavigationHoverOpen()
    cancelNavigationHoverClose()
    setIsRecentNavigationOpen(false)
    setNavigationOpenMode(null)
  }, [cancelNavigationHoverClose, cancelNavigationHoverOpen])

  const openNavigationPanel = useCallback(
    (panel: NavigationPanel, mode: Exclude<NavigationOpenMode, null>) => {
      cancelNavigationHoverOpen()
      cancelNavigationHoverClose()
      setIsMobileNavigationOpen(false)
      setIsGlobalNavigationOpen(panel === 'global')
      setIsRecentNavigationOpen(panel === 'recent')
      setNavigationOpenMode(mode)
    },
    [cancelNavigationHoverClose, cancelNavigationHoverOpen],
  )

  const openNavigationPanelOnHover = useCallback(
    (panel: NavigationPanel) => {
      if (
        !window.matchMedia(
          '(min-width: 761px) and (hover: hover) and (pointer: fine)',
        ).matches
      ) {
        return
      }

      cancelNavigationHoverClose()
      cancelNavigationHoverOpen()
      navigationHoverOpenTimerRef.current = window.setTimeout(() => {
        navigationHoverOpenTimerRef.current = null
        openNavigationPanel(panel, 'hover')
      }, navigationHoverOpenDelay)
    },
    [
      cancelNavigationHoverClose,
      cancelNavigationHoverOpen,
      openNavigationPanel,
    ],
  )

  const scheduleNavigationHoverClose = useCallback(
    (panel: NavigationPanel) => {
      cancelNavigationHoverOpen()

      if (navigationOpenMode !== 'hover') {
        return
      }

      cancelNavigationHoverClose()
      navigationHoverCloseTimerRef.current = window.setTimeout(() => {
        if (panel === 'global') {
          setIsGlobalNavigationOpen(false)
        } else {
          setIsRecentNavigationOpen(false)
        }

        setNavigationOpenMode(null)
        navigationHoverCloseTimerRef.current = null
      }, navigationHoverCloseDelay)
    },
    [
      cancelNavigationHoverClose,
      cancelNavigationHoverOpen,
      navigationOpenMode,
    ],
  )

  useEffect(
    () => () => {
      cancelNavigationHoverOpen()
      cancelNavigationHoverClose()
    },
    [cancelNavigationHoverClose, cancelNavigationHoverOpen],
  )

  useEffect(() => {
    function handleHistoryNavigation() {
      const section = getWorkspaceSectionFromSearch(
        window.location.search,
      )

      cancelNavigationHoverOpen()
      cancelNavigationHoverClose()
      setActiveSection(section)
      setManagedImportSource(null)
      setIsMobileNavigationOpen(false)
      setIsGlobalNavigationOpen(false)
      setIsRecentNavigationOpen(false)
      setNavigationOpenMode(null)
      setRecentEntries((currentEntries) => {
        const nextEntries = addRecentNavigationEntry(
          currentEntries,
          section,
        )
        writeRecentNavigationEntries(nextEntries)
        return nextEntries
      })
    }

    window.addEventListener('popstate', handleHistoryNavigation)
    return () => {
      window.removeEventListener('popstate', handleHistoryNavigation)
    }
  }, [cancelNavigationHoverClose, cancelNavigationHoverOpen])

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
    cancelNavigationHoverOpen()
    cancelNavigationHoverClose()
    setIsMobileNavigationOpen(false)
    setIsGlobalNavigationOpen(false)
    setIsRecentNavigationOpen(false)
    setNavigationOpenMode(null)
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
    cancelNavigationHoverOpen()
    cancelNavigationHoverClose()
    setIsMobileNavigationOpen(false)
    setIsGlobalNavigationOpen(false)
    setIsRecentNavigationOpen(false)
    setNavigationOpenMode(null)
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
            onOpenImports={() => {
              selectSection('imports')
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
    <div className="app-shell">
      <a className="skip-link" href="#workspace-content">
        跳至主要内容
      </a>

      <header className="app-topbar">
        <div className="app-brand">
          <a
            className="app-brand__home"
            href="/"
            aria-label="返回 ARTIFEX 首页"
          >
            <span className="app-brand__mark" aria-hidden="true">
              A
            </span>
            <span className="app-brand__name">ARTIFEX</span>
          </a>
          <span className="app-brand__divider" aria-hidden="true" />
          <span className="app-brand__product">
            岗位能力图谱工作台
          </span>
        </div>

        <div className="app-topbar__meta">
          <span className="service-indicator">
            <span aria-hidden="true" />
            前端开发工作区
          </span>
        </div>

        <button
          className="mobile-navigation-toggle"
          type="button"
          aria-label={
            isMobileNavigationOpen ? '关闭导航' : '打开导航'
          }
          aria-expanded={isMobileNavigationOpen}
          onClick={() => {
            setIsMobileNavigationOpen((isOpen) => !isOpen)
          }}
        >
          <span />
          <span />
          <span />
        </button>
      </header>

      <div className="app-shell__body">
        <aside
          className={
            'app-sidebar' +
            (isMobileNavigationOpen
              ? ' app-sidebar--mobile-open'
              : '')
          }
        >
          <div className="app-sidebar__heading">
            <span>控制台</span>
            <strong>岗位能力工作台</strong>
          </div>

          <nav className="workspace-nav" aria-label="工作台模块">
            <button
              className="global-navigation-trigger"
              type="button"
              aria-haspopup="dialog"
              aria-expanded={isGlobalNavigationOpen}
              onMouseEnter={() => {
                openNavigationPanelOnHover('global')
              }}
              onMouseLeave={() => {
                scheduleNavigationHoverClose('global')
              }}
              onClick={() => {
                openNavigationPanel('global', 'manual')
              }}
            >
              <NavigationIcon name="all" />
              <span>全部功能</span>
              <i aria-hidden="true">›</i>
            </button>
            <button
              className="recent-navigation-trigger"
              type="button"
              aria-haspopup="dialog"
              aria-expanded={isRecentNavigationOpen}
              onMouseEnter={() => {
                openNavigationPanelOnHover('recent')
              }}
              onMouseLeave={() => {
                scheduleNavigationHoverClose('recent')
              }}
              onClick={() => {
                openNavigationPanel('recent', 'manual')
              }}
            >
              <NavigationIcon name="history" />
              <span>最近访问</span>
              <small>
                {isRecentNavigationHidden
                  ? '已隐藏'
                  : recentEntries.length}
              </small>
              <i aria-hidden="true">›</i>
            </button>
            <button
              className="workspace-nav__overview"
              type="button"
              aria-pressed={activeSection === 'dashboard'}
              aria-current={
                activeSection === 'dashboard' ? 'page' : undefined
              }
              onClick={() => {
                selectSection('dashboard')
              }}
            >
              <NavigationIcon name="dashboard" />
              <span>Dashboard</span>
            </button>
            <p>数据管理</p>
            <button
              type="button"
              aria-pressed={activeSection === 'data-sources'}
              aria-current={
                activeSection === 'data-sources' ? 'page' : undefined
              }
              onClick={() => {
                selectSection('data-sources')
              }}
            >
              <NavigationIcon name="database" />
              <span>数据源</span>
            </button>
            <button
              type="button"
              aria-pressed={activeSection === 'fields'}
              aria-current={
                activeSection === 'fields' ? 'page' : undefined
              }
              onClick={() => {
                selectSection('fields')
              }}
            >
              <NavigationIcon name="dictionary" />
              <span>领域字典</span>
            </button>
            <p>任务监控</p>
            <button
              type="button"
              aria-pressed={activeSection === 'imports'}
              aria-current={
                activeSection === 'imports' ? 'page' : undefined
              }
              onClick={() => {
                selectSection('imports')
              }}
            >
              <NavigationIcon name="imports" />
              <span>任务中心</span>
            </button>
            <button
              type="button"
              aria-pressed={activeSection === 'reviews'}
              aria-current={
                activeSection === 'reviews' ? 'page' : undefined
              }
              onClick={() => {
                selectSection('reviews')
              }}
            >
              <NavigationIcon name="review" />
              <span>审核中心</span>
            </button>
          </nav>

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
        </aside>

        {isMobileNavigationOpen && (
          <button
            className="mobile-navigation-backdrop"
            type="button"
            aria-label="关闭导航"
            onClick={() => {
              setIsMobileNavigationOpen(false)
            }}
          />
        )}

        {isGlobalNavigationOpen && (
          <GlobalNavigationPanel
            activeSection={activeSection}
            focusOnOpen={navigationOpenMode !== 'hover'}
            onHoverEnter={cancelNavigationHoverClose}
            onHoverLeave={() => {
              scheduleNavigationHoverClose('global')
            }}
            onClose={closeGlobalNavigation}
            onSelectSection={selectSection}
          />
        )}

        {isRecentNavigationOpen && (
          <RecentNavigationPanel
            activeSection={activeSection}
            entries={recentEntries}
            focusOnOpen={navigationOpenMode !== 'hover'}
            isHidden={isRecentNavigationHidden}
            onClear={clearRecentNavigation}
            onClose={closeRecentNavigation}
            onHoverEnter={cancelNavigationHoverClose}
            onHoverLeave={() => {
              scheduleNavigationHoverClose('recent')
            }}
            onSelectSection={selectSection}
            onToggleHidden={toggleRecentNavigationHidden}
          />
        )}

        <main id="workspace-content" className="workspace-content">
          <nav className="workspace-breadcrumb" aria-label="面包屑">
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

  const isWorkbenchPath =
    pathname === '/app' || pathname.startsWith('/app/')

  return isWorkbenchPath ? <WorkbenchApp /> : <LandingPage />
}

export default App
