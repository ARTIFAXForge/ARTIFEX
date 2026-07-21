import { useCallback, useState } from 'react'
import { GlobalNavigationPanel } from './components/navigation/GlobalNavigationPanel'
import { NavigationIcon } from './components/navigation/NavigationIcon'
import { RecentNavigationPanel } from './components/navigation/RecentNavigationPanel'
import {
  workspaceSectionGroups,
  workspaceSectionLabels,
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
import { DashboardPage } from './features/dashboard/DashboardPage'
import { DataSourcesPage } from './features/data-sources/DataSourcesPage'
import { ImportsPage } from './features/imports/ImportsPage'
import './App.css'

function App() {
  const [activeSection, setActiveSection] =
    useState<WorkspaceSection>('dashboard')
  const [isMobileNavigationOpen, setIsMobileNavigationOpen] =
    useState(false)
  const [isGlobalNavigationOpen, setIsGlobalNavigationOpen] =
    useState(false)
  const [isRecentNavigationOpen, setIsRecentNavigationOpen] =
    useState(false)
  const [recentEntries, setRecentEntries] = useState(() =>
    addRecentNavigationEntry(
      readRecentNavigationEntries(),
      'dashboard',
    ),
  )
  const [isRecentNavigationHidden, setIsRecentNavigationHidden] =
    useState(readRecentNavigationHidden)

  const closeGlobalNavigation = useCallback(() => {
    setIsGlobalNavigationOpen(false)
  }, [])

  const closeRecentNavigation = useCallback(() => {
    setIsRecentNavigationOpen(false)
  }, [])

  function selectSection(section: WorkspaceSection) {
    const nextRecentEntries = addRecentNavigationEntry(
      recentEntries,
      section,
    )

    setActiveSection(section)
    setRecentEntries(nextRecentEntries)
    writeRecentNavigationEntries(nextRecentEntries)
    setIsMobileNavigationOpen(false)
    setIsGlobalNavigationOpen(false)
    setIsRecentNavigationOpen(false)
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

  return (
    <div className="app-shell">
      <a className="skip-link" href="#workspace-content">
        跳至主要内容
      </a>

      <header className="app-topbar">
        <div className="app-brand">
          <span className="app-brand__mark" aria-hidden="true">
            A
          </span>
          <span className="app-brand__name">ARTIFEX</span>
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
              onClick={() => {
                setIsMobileNavigationOpen(false)
                setIsRecentNavigationOpen(false)
                setIsGlobalNavigationOpen(true)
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
              onClick={() => {
                setIsMobileNavigationOpen(false)
                setIsGlobalNavigationOpen(false)
                setIsRecentNavigationOpen(true)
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
            <p>工作台</p>
            <button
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
              aria-pressed={activeSection === 'imports'}
              aria-current={
                activeSection === 'imports' ? 'page' : undefined
              }
              onClick={() => {
                selectSection('imports')
              }}
            >
              <NavigationIcon name="imports" />
              <span>导入任务</span>
            </button>
          </nav>

          <div className="app-sidebar__footer">
            <span aria-hidden="true">◆</span>
            <span>ARTIFEX Console</span>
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
            onClose={closeGlobalNavigation}
            onSelectSection={selectSection}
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
          />
        )}

        <main id="workspace-content" className="workspace-content">
          <nav className="workspace-breadcrumb" aria-label="面包屑">
            <span>工作台</span>
            <span aria-hidden="true">/</span>
            <span>{workspaceSectionGroups[activeSection]}</span>
            <span aria-hidden="true">/</span>
            <strong>{workspaceSectionLabels[activeSection]}</strong>
          </nav>

          {activeSection === 'dashboard' ? (
            <DashboardPage
              onOpenImports={() => {
                selectSection('imports')
              }}
            />
          ) : activeSection === 'data-sources' ? (
            <DataSourcesPage />
          ) : (
            <ImportsPage />
          )}
        </main>
      </div>
    </div>
  )
}

export default App
