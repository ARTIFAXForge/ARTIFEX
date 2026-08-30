import { lazy, useEffect } from 'react'
import {
  consumePendingSSORedirect,
  isSuccessfulSSOLogin,
  resolveSafeAppRedirect,
} from '../features/auth/authState'
import { isSSOBindingCallback } from '../features/auth/accountApi'
import { useAuth } from '../features/auth/authContext'

const AuthLoadingPage = lazy(() => import('../features/auth/LoginPage').then((module) => ({ default: module.AuthLoadingPage })))
const LoginPage = lazy(() => import('../features/auth/LoginPage').then((module) => ({ default: module.LoginPage })))
const InvitationAcceptPage = lazy(() => import('../features/auth/InvitationAcceptPage').then((module) => ({ default: module.InvitationAcceptPage })))
const JoinWorkspacePage = lazy(() => import('../features/auth/JoinWorkspacePage').then((module) => ({ default: module.JoinWorkspacePage })))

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

export default function LoginRoute() {
  const { status } = useAuth()

  useEffect(() => {
    if (status !== 'authenticated') return
    if (
      isSSOBindingCallback(
        window.location.search,
        getBrowserSessionStorage(),
      )
    ) {
      replaceLocation(
        `/app${window.location.search}${window.location.hash}`,
      )
      return
    }
    const redirectTarget = isSuccessfulSSOLogin(window.location.search)
      ? consumePendingSSORedirect(
          getBrowserSessionStorage(),
          window.location.origin,
        ) ??
        resolveSafeAppRedirect(
          window.location.search,
          window.location.origin,
        )
      : resolveSafeAppRedirect(
          window.location.search,
          window.location.origin,
        )
    replaceLocation(redirectTarget)
  }, [status])

  if (status === 'authenticated') return <AuthLoadingPage />
  return <LoginPage />
}

/**
 * 两个公开入口的可达性判断完全一样：都在未登录时提供「建号 + 入组」，
 * 都要在 bootstrap 未完成或会话不可恢复时退回登录页。
 */
function usePublicJoinFallback(): 'loading' | 'login' | null {
  const { status, unavailable } = useAuth()

  if (status === 'checking') return 'loading'
  if (
    status === 'bootstrap-required' ||
    (status === 'unavailable' &&
      (unavailable?.reason === 'session-recovery' ||
        unavailable?.reason === 'csrf-missing'))
  ) {
    return 'login'
  }
  return null
}

export function InvitationRoute() {
  const fallback = usePublicJoinFallback()

  if (fallback === 'loading') return <AuthLoadingPage />
  if (fallback === 'login') return <LoginPage />

  return (
    <InvitationAcceptPage onAccepted={() => replaceLocation('/app')} />
  )
}

export function JoinRoute() {
  const fallback = usePublicJoinFallback()

  if (fallback === 'loading') return <AuthLoadingPage />
  if (fallback === 'login') return <LoginPage />

  return <JoinWorkspacePage onJoined={() => replaceLocation('/app')} />
}
