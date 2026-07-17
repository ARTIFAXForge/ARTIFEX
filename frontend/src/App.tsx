import { DataSourcesPage } from './features/data-sources/DataSourcesPage'
import './App.css'

function App() {
  return (
    <main id="center">
      <header>
        <p>ARTIFEX</p>
        <h1>岗位能力图谱工作台</h1>
        <p>
          从多源岗位数据出发，发现岗位变化并构建能力图谱。
        </p>
      </header>

      <DataSourcesPage />
    </main>
  )
}

export default App