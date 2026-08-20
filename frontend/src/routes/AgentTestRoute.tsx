import { lazy, useEffect } from 'react'
import { buildLoginHref } from '../features/auth/authState'
import { useAuth } from '../features/auth/authContext'

const AuthLoadingPage = lazy(() => import('../features/auth/LoginPage').then((module) => ({ default: module.AuthLoadingPage })))
const AgentTestPage = lazy(() => import('../features/agent-test/AgentTestPage').then((module) => ({ default: module.AgentTestPage })))
const NoWorkspacePage = lazy(() => import('./NoWorkspacePage'))

function replaceLocation(href: string) {
  window.history.replaceState(window.history.state, '', href)
  window.dispatchEvent(new PopStateEvent('popstate'))
}
export default function AgentTestRoute() {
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
