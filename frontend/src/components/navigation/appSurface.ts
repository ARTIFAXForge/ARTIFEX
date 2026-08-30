export type AppSurface =
  | 'agent-test'
  | 'invitation'
  | 'login'
  | 'marketing'
  | 'technical'
  | 'workbench'

export function getAppSurface(pathname: string): AppSurface {
  const isDevelopment = Boolean(
    (import.meta as ImportMeta & { env?: { DEV?: boolean } }).env?.DEV,
  )

  if (isDevelopment && pathname === '/agent-test') {
    return 'agent-test'
  }

  if (pathname === '/app' || pathname.startsWith('/app/')) {
    return 'workbench'
  }

  if (pathname === '/') {
    return 'marketing'
  }

  if (pathname === '/technology') {
    return 'technical'
  }

  if (pathname === '/accept-invitation') {
    return 'invitation'
  }

  return 'login'
}
