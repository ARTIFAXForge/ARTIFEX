import type { WorkspaceSection } from './navigationConfig'

const workspaceSections = new Set<WorkspaceSection>([
  'dashboard',
  'data-sources',
  'fields',
  'imports',
  'reviews',
])

export function isWorkspaceSection(
  value: string | null,
): value is WorkspaceSection {
  return value !== null && workspaceSections.has(value as WorkspaceSection)
}

export function getWorkspaceSectionFromSearch(
  search: string,
): WorkspaceSection {
  const section = new URLSearchParams(search).get('section')
  return isWorkspaceSection(section) ? section : 'dashboard'
}

export function getWorkspaceHref(
  section: WorkspaceSection = 'dashboard',
): string {
  return section === 'dashboard'
    ? '/app'
    : `/app?section=${encodeURIComponent(section)}`
}
