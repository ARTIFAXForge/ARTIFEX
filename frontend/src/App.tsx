import { useState } from 'react'
import { DataSourcesPage } from './features/data-sources/DataSourcesPage'
import { ImportsPage } from './features/imports/ImportsPage'
import './App.css'

type WorkspaceSection = 'data-sources' | 'imports'

const workspaceSectionLabels: Record<WorkspaceSection, string> = {
  'data-sources': '数据源',
  imports: '导入任务',
}

type WorkspaceIconProps = {
  type: WorkspaceSection
}

function WorkspaceIcon({ type }: WorkspaceIconProps) {
  if (type === 'data-sources') {
    return (
      <svg viewBox="0 0 24 24" aria-hidden="true">
        <ellipse cx="12" cy="5" rx="7" ry="3" />
        <path d="M5 5v6c0 1.7 3.1 3 7 3s7-1.3 7-3V5" />
        <path d="M5 11v6c0 1.7 3.1 3 7 3s7-1.3 7-3v-6" />
      </svg>
    )
  }

  return (
    <svg viewBox="0 0 24 24" aria-hidden="true">
      <rect x="5" y="3" width="14" height="18" rx="2" />
      <path d="M9 8h6M9 12h6M9 16h4" />
    </svg>
  )
}

function App() {
  const [activeSection, setActiveSection] =
    useState<WorkspaceSection>('data-sources')
  const [isMobileNavigationOpen, setIsMobileNavigationOpen] =
    useState(false)

  function selectSection(section: WorkspaceSection) {
    setActiveSection(section)
    setIsMobileNavigationOpen(false)
  }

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
            <strong>数据管理</strong>
          </div>

          <nav className="workspace-nav" aria-label="工作台模块">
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
              <WorkspaceIcon type="data-sources" />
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
              <WorkspaceIcon type="imports" />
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

        <main id="workspace-content" className="workspace-content">
          <nav className="workspace-breadcrumb" aria-label="面包屑">
            <span>工作台</span>
            <span aria-hidden="true">/</span>
            <span>数据管理</span>
            <span aria-hidden="true">/</span>
            <strong>{workspaceSectionLabels[activeSection]}</strong>
          </nav>

          {activeSection === 'data-sources' ? (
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
