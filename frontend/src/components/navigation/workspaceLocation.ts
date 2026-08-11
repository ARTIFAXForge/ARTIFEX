import type { WorkspaceSection } from './navigationConfig'

export type WorkspaceRoute = {
  section: WorkspaceSection
  sourceId?: string
  jobId?: string
  importTaskId?: string
  isNotFound?: boolean
}

const legacyWorkspaceSections = new Set<WorkspaceSection>([
  'dashboard',
  'data-sources',
  'imports',
  'jobs',
  'fields',
  'skills',
  'graphs',
  'reviews',
  'audit',
])

function decodePathSegment(segment: string | undefined): string | undefined {
  if (!segment) return undefined

  try {
    return decodeURIComponent(segment)
  } catch {
    return undefined
  }
}

export function isWorkspaceSection(
  value: string | null,
): value is WorkspaceSection {
  return value !== null && legacyWorkspaceSections.has(value as WorkspaceSection)
}

export function getWorkspaceSectionFromSearch(search: string): WorkspaceSection {
  const section = new URLSearchParams(search).get('section')
  return isWorkspaceSection(section) ? section : 'dashboard'
}

export function getWorkspaceRoute(pathname: string, search = ''): WorkspaceRoute {
  const segments = pathname.split('/').filter(Boolean)
  const notFound = (): WorkspaceRoute => ({
    section: 'dashboard',
    isNotFound: true,
  })

  if (segments[0] !== 'app') return notFound()
  if (segments.length === 1) {
    return { section: getWorkspaceSectionFromSearch(search) }
  }

  if (segments[1] === 'resources') {
    if (segments[2] === 'data-sources') {
      if (segments.length === 3) return { section: 'data-sources' }
      const sourceId = decodePathSegment(segments[3])
      if (!sourceId || segments[4] !== 'imports') return notFound()
      if (segments.length === 5) return { section: 'data-sources', sourceId }
      if (segments.length === 6) {
        const importTaskId = decodePathSegment(segments[5])
        return importTaskId
          ? { section: 'data-sources', sourceId, importTaskId }
          : notFound()
      }
      return notFound()
    }
    if (segments[2] === 'jobs') {
      if (segments.length === 3) return { section: 'jobs' }
      if (segments.length !== 4) return notFound()
      const jobId = decodePathSegment(segments[3])
      return jobId ? { section: 'jobs', jobId } : notFound()
    }
    if (segments[2] === 'fields' && segments.length === 3) {
      return { section: 'fields' }
    }
    if (segments[2] === 'skills' && segments.length === 3) {
      return { section: 'skills' }
    }
    return notFound()
  }

  if (segments[1] === 'runs' && segments[2] === 'imports') {
    if (segments.length === 3) return { section: 'imports' }
    if (segments.length !== 4) return notFound()
    const importTaskId = decodePathSegment(segments[3])
    return importTaskId
      ? { section: 'imports', importTaskId }
      : notFound()
  }

  if (segments[1] === 'graphs' && segments.length === 2) {
    return { section: 'graphs' }
  }
  if (segments[1] === 'reviews' && segments.length === 2) {
    return { section: 'reviews' }
  }
  if (segments[1] === 'audit' && segments.length === 2) {
    return { section: 'audit' }
  }

  return notFound()
}

export function getWorkspaceHref(
  section: WorkspaceSection = 'dashboard',
): string {
  const hrefs: Record<WorkspaceSection, string> = {
    dashboard: '/app',
    'data-sources': '/app/resources/data-sources',
    imports: '/app/runs/imports',
    jobs: '/app/resources/jobs',
    fields: '/app/resources/fields',
    skills: '/app/resources/skills',
    graphs: '/app/graphs',
    reviews: '/app/reviews',
    audit: '/app/audit',
  }

  return hrefs[section]
}

export function getWorkspaceRouteHref(
  route: WorkspaceRoute,
  currentSearch = '',
): string {
  let pathname = getWorkspaceHref(route.section)

  if (route.section === 'data-sources' && route.sourceId) {
    pathname = route.importTaskId
      ? getDataSourceImportTaskHref(route.sourceId, route.importTaskId)
      : getDataSourceImportsHref(route.sourceId)
  } else if (route.section === 'imports' && route.importTaskId) {
    pathname = getImportTaskHref(route.importTaskId)
  } else if (route.section === 'jobs' && route.jobId) {
    pathname = getJobHref(route.jobId)
  }

  if (route.section !== 'reviews' || !currentSearch) {
    return pathname
  }

  const query = new URLSearchParams(currentSearch)
  query.delete('section')
  const serialized = query.toString()
  return serialized ? `${pathname}?${serialized}` : pathname
}

export function getDataSourceImportsHref(sourceId: string): string {
  return `${getWorkspaceHref('data-sources')}/${encodeURIComponent(sourceId)}/imports`
}

export function getDataSourceImportTaskHref(
  sourceId: string,
  taskId: string,
): string {
  return `${getDataSourceImportsHref(sourceId)}/${encodeURIComponent(taskId)}`
}

export function getJobHref(jobId: string): string {
  return `${getWorkspaceHref('jobs')}/${encodeURIComponent(jobId)}`
}

export function getImportTaskHref(taskId: string): string {
  return `${getWorkspaceHref('imports')}/${encodeURIComponent(taskId)}`
}
