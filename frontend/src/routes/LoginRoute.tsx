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

export function InvitationRoute() {
  const { status, unavailable } = useAuth()

  if (status === 'checking') {
    return <AuthLoadingPage />
  }
  if (
    status === 'bootstrap-required' ||
    (status === 'unavailable' &&
      (unavailable?.reason === 'session-recovery' ||
        unavailable?.reason === 'csrf-missing'))
  ) {
    return <LoginPage />
  }

  return (
    <InvitationAcceptPage onAccepted={() => replaceLocation('/app')} />
  )
}
