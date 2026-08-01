export type AppSurface = 'landing' | 'login' | 'workbench'

export function getAppSurface(pathname: string): AppSurface {
  if (pathname === '/app' || pathname.startsWith('/app/')) {
    return 'workbench'
  }

  if (pathname === '/login' || pathname.startsWith('/login/')) {
    return 'login'
  }

  return 'landing'
}
