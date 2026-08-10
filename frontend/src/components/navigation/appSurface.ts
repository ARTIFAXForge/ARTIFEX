export type AppSurface = 'invitation' | 'login' | 'workbench'

export function getAppSurface(pathname: string): AppSurface {
  if (pathname === '/app' || pathname.startsWith('/app/')) {
    return 'workbench'
  }

  if (pathname === '/accept-invitation') {
    return 'invitation'
  }

  return 'login'
}
