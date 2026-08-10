export type AppSurface = 'login' | 'workbench'

export function getAppSurface(pathname: string): AppSurface {
  if (pathname === '/app' || pathname.startsWith('/app/')) {
    return 'workbench'
  }

  return 'login'
}
