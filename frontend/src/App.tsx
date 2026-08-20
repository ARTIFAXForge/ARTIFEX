import { lazy, Suspense, useEffect, useState } from 'react'
import { getAppSurface } from './components/navigation/appSurface'
import { AppErrorBoundary } from './components/shell/AppErrorBoundary'
import { AuthProvider } from './features/auth/AuthProvider'
import './App.css'
import './workbench-theme.css'
import './styles/resource-workspace.css'

const AgentTestRoute = lazy(() => import('./routes/AgentTestRoute'))
const InvitationRoute = lazy(() => import('./routes/LoginRoute').then((module) => ({ default: module.InvitationRoute })))
const LoginRoute = lazy(() => import('./routes/LoginRoute'))
const WorkbenchRoute = lazy(() => import('./routes/WorkbenchRoute'))

function RouteLoadingFallback() {
  return (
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
        <Suspense fallback={<RouteLoadingFallback />}>
          {surface === 'agent-test' ? (
            <AgentTestRoute />
          ) : surface === 'workbench' ? (
            <WorkbenchRoute />
          ) : surface === 'invitation' ? (
            <InvitationRoute />
          ) : (
            <LoginRoute />
          )}
        </Suspense>
      </AppErrorBoundary>
    </AuthProvider>
  )
}

export default App
