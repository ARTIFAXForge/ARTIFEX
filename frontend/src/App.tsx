import { useState } from 'react'
import { DataSourcesPage } from './features/data-sources/DataSourcesPage'
import { ImportsPage } from './features/imports/ImportsPage'
import './App.css'

type WorkspaceSection = 'data-sources' | 'imports'

function App() {
  const [activeSection, setActiveSection] =
    useState<WorkspaceSection>('data-sources')

  return (
    <main id="center">
      <header>
        <p>ARTIFEX</p>
        <h1>岗位能力图谱工作台</h1>
        <p>
          从多源岗位数据出发，发现岗位变化并构建能力图谱。
        </p>
      </header>

      <nav className="workspace-nav" aria-label="工作台模块">
        <button
          type="button"
          aria-pressed={activeSection === 'data-sources'}
          onClick={() => {
            setActiveSection('data-sources')
          }}
        >
          数据源管理
        </button>
        <button
          type="button"
          aria-pressed={activeSection === 'imports'}
          onClick={() => {
            setActiveSection('imports')
          }}
        >
          导入任务
        </button>
      </nav>

      {activeSection === 'data-sources' ? (
        <DataSourcesPage />
      ) : (
        <ImportsPage />
      )}
    </main>
  )
}

export default App
