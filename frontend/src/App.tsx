import { lazy, Suspense, useEffect, useState } from 'react'
import { getAppSurface } from './components/navigation/appSurface'
import { AppErrorBoundary } from './components/shell/AppErrorBoundary'
import { AuthProvider } from './features/auth/AuthProvider'
import { useUiLanguage } from './i18n/uiLanguage'
import './App.css'
import './workbench-theme.css'
import './styles/resource-workspace.css'

/*
 * `/agent-test` 只在开发态可达（见 getAppSurface）。但无条件的 `lazy(() => import(...))`
 * 仍会让 Rollup 把整个开发态验证页切成一个产物分片：生产构建里躺着一份永远不会被
 * fetch 的 ~56 kB JS + ~28 kB CSS。把动态 import 放进 `import.meta.env.DEV` 的死分支里，
 * 生产构建时这个条件被替换成 `false`，整棵子树连同分片一起被摇掉。
 */
const AgentTestRoute = import.meta.env.DEV
  ? lazy(() => import('./routes/AgentTestRoute'))
  : null
const InvitationRoute = lazy(() => import('./routes/LoginRoute').then((module) => ({ default: module.InvitationRoute })))
const JoinRoute = lazy(() => import('./routes/LoginRoute').then((module) => ({ default: module.JoinRoute })))
const LoginRoute = lazy(() => import('./routes/LoginRoute'))
const MarketingRoute = lazy(() => import('./routes/MarketingRoute'))
const TechnologyRoute = lazy(() => import('./routes/TechnicalDetailsRoute'))
const WorkbenchRoute = lazy(() => import('./routes/WorkbenchRoute'))

function RouteLoadingFallback({ publicSurface = false }: { publicSurface?: boolean }) {
  const { text } = useUiLanguage()
  if (publicSurface) {
    return (
      <div className="public-route-loading" role="status" aria-label={text('正在加载 ARTIFEX', 'Loading ARTIFEX')}>
        <span className="public-route-loading__mark" aria-hidden="true">
          <img src="/artifex-hammer-mark-transparent.png" alt="" />
        </span>
        <span className="public-route-loading__line" aria-hidden="true" />
      </div>
    )
  }

  return (
    <div className="workspace-content-loading" role="status" aria-label={text('正在加载内容', 'Loading content')}>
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
  const isPublicBrandSurface = surface === 'marketing' || surface === 'technical'
  return (
    <AuthProvider>
      {/* Outer net: a throw in the auth shell itself still renders a recovery. */}
      <AppErrorBoundary resetKey={pathname}>
        <Suspense fallback={<RouteLoadingFallback publicSurface={isPublicBrandSurface} />}>
          {surface === 'agent-test' && AgentTestRoute !== null ? (
            <AgentTestRoute />
          ) : surface === 'marketing' ? (
            <MarketingRoute />
          ) : surface === 'technical' ? (
            <TechnologyRoute />
          ) : surface === 'workbench' ? (
            <WorkbenchRoute />
          ) : surface === 'invitation' ? (
            <InvitationRoute />
          ) : surface === 'join' ? (
            <JoinRoute />
          ) : (
            <LoginRoute />
          )}
        </Suspense>
      </AppErrorBoundary>
    </AuthProvider>
  )
}

export default App
