import type { WorkspaceSection } from './navigationConfig'

export type DevelopmentPlanView = 'recommendations'

export type WorkspaceRoute = {
  section: WorkspaceSection
  sourceId?: string
  jobId?: string
  jobEvidenceQuality?: boolean
  jobVersions?: boolean
  importTaskId?: string
  resumeId?: string
  matchId?: string
  newAnalysis?: boolean
  developmentView?: DevelopmentPlanView
  recommendationId?: string
  parseView?: ResumeParseView
  reviewResumeId?: string
  talentId?: string
  matchReportId?: string
  graphField?: string
  graphJobId?: string
  snapshotId?: string
  isNotFound?: boolean
}

const legacyWorkspaceSections = new Set<WorkspaceSection>([
  'dashboard',
  'agent',
  'data-sources',
  'imports',
  'parse',
  'resumes',
  'matching',
  'talent',
  'jobs',
  'fields',
  'skills',
  'extraction-runs',
  'discovery-records',
  'graphs',
  'graphrag',
  'audit',
  'workspace-admin',
  'evidence-debug',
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

  if (segments[1] === 'agent' && segments.length === 2) {
    return { section: 'agent' }
  }

  if (segments[1] === 'parse') {
    if (segments.length === 2) return { section: 'parse', parseView: 'import' }
    if (segments.length === 3 && segments[2] === 'import') {
      return { section: 'parse', parseView: 'import' }
    }
    if (segments.length === 3 && segments[2] === 'queue') {
      return { section: 'parse', parseView: 'queue' }
    }
    if (segments.length === 3 && segments[2] === 'mobile') {
      return { section: 'parse', parseView: 'mobile' }
    }
    if (segments.length === 4 && segments[2] === 'review') {
      const reviewResumeId = decodePathSegment(segments[3])
      return reviewResumeId
        ? { section: 'parse', parseView: 'review', reviewResumeId }
        : notFound()
    }
    return notFound()
  }

  if (segments[1] === 'talent') {
    if (segments.length === 2) return { section: 'talent' }
    if (segments.length === 4 && segments[3] === 'profile') {
      const talentId = decodePathSegment(segments[2])
      return talentId ? { section: 'talent', talentId } : notFound()
    }
    return notFound()
  }

  if (segments[1] === 'match' && segments[2] === 'report') {
    if (segments.length !== 4) return notFound()
    const matchReportId = decodePathSegment(segments[3])
    return matchReportId
      ? { section: 'talent', matchReportId }
      : notFound()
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
      const jobId = decodePathSegment(segments[3])
      if (!jobId) return notFound()
      if (segments.length === 4) return { section: 'jobs', jobId }
      if (segments.length === 5 && segments[4] === 'evidence-quality') {
        return { section: 'jobs', jobId, jobEvidenceQuality: true }
      }
      if (segments.length === 5 && segments[4] === 'versions') {
        return { section: 'jobs', jobId, jobVersions: true }
      }
      return notFound()
    }
    if (segments[2] === 'resumes') {
      if (segments.length === 3) return { section: 'resumes' }
      if (segments.length !== 4) return notFound()
      const resumeId = decodePathSegment(segments[3])
      return resumeId ? { section: 'resumes', resumeId } : notFound()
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

  if (segments[1] === 'graphs') {
    if (segments.length === 2) return { section: 'graphs' }
    if (segments.length !== 4) return notFound()

    const graphIdentifier = decodePathSegment(segments[3])
    if (!graphIdentifier) return notFound()

    if (segments[2] === 'snapshots') {
      return { section: 'graphs', snapshotId: graphIdentifier }
    }
    if (segments[2] === 'fields') {
      return { section: 'graphs', graphField: graphIdentifier }
    }
    if (segments[2] === 'jobs') {
      return { section: 'graphs', graphJobId: graphIdentifier }
    }
    return notFound()
  }
  if (segments[1] === 'graphrag' && segments.length === 2) {
    return { section: 'graphrag' }
  }
  if (segments[1] === 'analysis' && segments[2] === 'matches') {
    if (segments.length === 3) {
      const resumeId = new URLSearchParams(search).get('resume_id')?.trim()
      return {
        section: 'matching',
        ...(resumeId ? { resumeId } : {}),
      }
    }
    if (segments.length === 4 && segments[3] === 'new') {
      const resumeId = new URLSearchParams(search).get('resume_id')?.trim()
      return {
        section: 'matching',
        newAnalysis: true,
        ...(resumeId ? { resumeId } : {}),
      }
    }
    const matchId = decodePathSegment(segments[3])
    if (!matchId) return notFound()
    if (segments.length === 4) return { section: 'matching', matchId }
    if (segments.length === 5 && segments[4] === 'development') {
      const developmentView = getDevelopmentPlanView(search)
      return developmentView
        ? { section: 'matching', matchId, developmentView }
        : notFound()
    }
    if (segments.length === 6 && segments[4] === 'recommendations') {
      const recommendationId = decodePathSegment(segments[5])
      return recommendationId
        ? { section: 'matching', matchId, recommendationId }
        : notFound()
    }
    if (segments.length === 6 && segments[4] === 'learning-paths') {
      const learningPathId = decodePathSegment(segments[5])
      return learningPathId
        ? { section: 'matching', matchId, developmentView: 'recommendations' }
        : notFound()
    }
    return notFound()
  }
  if (segments[1] === 'audit' && segments.length === 2) {
    return { section: 'audit' }
  }
  if (segments[1] === 'evidence-debug' && segments.length === 2) {
    return { section: 'evidence-debug' }
  }
  if (
    segments[1] === 'governance'
    && segments[2] === 'discovery-records'
    && segments.length === 3
  ) {
    return { section: 'discovery-records' }
  }
  if (
    segments[1] === 'governance'
    && segments[2] === 'extraction-runs'
    && segments.length === 3
  ) {
    return { section: 'extraction-runs' }
  }
  if (
    segments[1] === 'settings'
    && segments[2] === 'workspace'
    && segments.length === 3
  ) {
    return { section: 'workspace-admin' }
  }

  return notFound()
}

export function getWorkspaceHref(
  section: WorkspaceSection = 'dashboard',
): string {
  const hrefs: Record<WorkspaceSection, string> = {
    dashboard: '/app',
    agent: '/app/agent',
    'data-sources': '/app/resources/data-sources',
    imports: '/app/runs/imports',
    parse: '/app/parse/import',
    resumes: '/app/resources/resumes',
    matching: '/app/analysis/matches',
    talent: '/app/talent',
    jobs: '/app/resources/jobs',
    fields: '/app/resources/fields',
    skills: '/app/resources/skills',
    'extraction-runs': '/app/governance/extraction-runs',
    'discovery-records': '/app/governance/discovery-records',
    graphs: '/app/graphs',
    graphrag: '/app/graphrag',
    audit: '/app/audit',
    'workspace-admin': '/app/settings/workspace',
    'evidence-debug': '/app/evidence-debug',
  }

  return hrefs[section]
}

export function getWorkspaceRouteHref(
  route: WorkspaceRoute,
): string {
  let pathname = getWorkspaceHref(route.section)

  if (route.section === 'parse') {
    if (route.parseView === 'review' && route.reviewResumeId) {
      pathname = getParseReviewHref(route.reviewResumeId)
    } else if (route.parseView === 'queue') {
      pathname = getParseQueueHref()
    } else if (route.parseView === 'mobile') {
      pathname = getParseMobileHref()
    }
  } else if (route.section === 'talent' && route.matchReportId) {
    pathname = getMatchReportHref(route.matchReportId)
  } else if (route.section === 'talent' && route.talentId) {
    pathname = getTalentProfileHref(route.talentId)
  } else if (route.section === 'data-sources' && route.sourceId) {
    pathname = route.importTaskId
      ? getDataSourceImportTaskHref(route.sourceId, route.importTaskId)
      : getDataSourceImportsHref(route.sourceId)
  } else if (route.section === 'imports' && route.importTaskId) {
    pathname = getImportTaskHref(route.importTaskId)
  } else if (route.section === 'jobs' && route.jobId) {
    if (route.jobEvidenceQuality) pathname = getJobEvidenceQualityHref(route.jobId)
    else if (route.jobVersions) pathname = getJobVersionsHref(route.jobId)
    else pathname = getJobHref(route.jobId)
  } else if (route.section === 'resumes' && route.resumeId) {
    pathname = getResumeHref(route.resumeId)
  } else if (route.section === 'matching' && route.matchId) {
    if (route.recommendationId) {
      pathname = getMatchRecommendationHref(route.matchId, route.recommendationId)
    } else if (route.developmentView) {
      pathname = getMatchDevelopmentHref(route.matchId, route.developmentView)
    } else {
      pathname = getMatchHref(route.matchId)
    }
  } else if (route.section === 'matching' && route.newAnalysis) {
    pathname = `${pathname}/new`
    if (route.resumeId) {
      return `${pathname}?resume_id=${encodeURIComponent(route.resumeId)}`
    }
  } else if (route.section === 'matching' && route.resumeId) {
    return `${pathname}?resume_id=${encodeURIComponent(route.resumeId)}`
  } else if (route.section === 'graphs') {
    if (route.snapshotId) {
      pathname = getGraphSnapshotHref(route.snapshotId)
    } else if (route.graphField) {
      pathname = getGraphFieldHref(route.graphField)
    } else if (route.graphJobId) {
      pathname = getGraphJobHref(route.graphJobId)
    }
  }

  return pathname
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

export function getGraphSnapshotHref(snapshotId: string): string {
  return `${getWorkspaceHref('graphs')}/snapshots/${encodeURIComponent(snapshotId)}`
}

export function getGraphFieldHref(field: string): string {
  return `${getWorkspaceHref('graphs')}/fields/${encodeURIComponent(field)}`
}

export function getGraphJobHref(jobId: string): string {
  return `${getWorkspaceHref('graphs')}/jobs/${encodeURIComponent(jobId)}`
}

export function getJobEvidenceQualityHref(jobId: string): string {
  return `${getJobHref(jobId)}/evidence-quality`
}

export function getJobVersionsHref(jobId: string): string {
  return `${getJobHref(jobId)}/versions`
}

function getDevelopmentPlanView(search: string): DevelopmentPlanView | undefined {
  const view = new URLSearchParams(search).get('view')
  if (view === 'recommendations' || view === 'learning-path') return 'recommendations'
  return undefined
}

export function getResumeHref(resumeId: string): string {
  return `${getWorkspaceHref('resumes')}/${encodeURIComponent(resumeId)}`
}

export function getParseQueueHref(): string {
  return '/app/parse/queue'
}

export function getParseMobileHref(): string {
  return '/app/parse/mobile'
}

export function getParseReviewHref(resumeId: string): string {
  return `/app/parse/review/${encodeURIComponent(resumeId)}`
}

export function getTalentProfileHref(talentId: string): string {
  return `${getWorkspaceHref('talent')}/${encodeURIComponent(talentId)}/profile`
}

export function getMatchReportHref(reportId: string): string {
  return `/app/match/report/${encodeURIComponent(reportId)}`
}
export function getMatchHref(matchId: string): string {
  return `${getWorkspaceHref('matching')}/${encodeURIComponent(matchId)}`
}

export function getMatchDevelopmentHref(
  matchId: string,
  view: DevelopmentPlanView,
): string {
  return `${getMatchHref(matchId)}/development?view=${encodeURIComponent(view)}`
}

export function getMatchRecommendationHref(
  matchId: string,
  recommendationId: string,
): string {
  return `${getMatchHref(matchId)}/recommendations/${encodeURIComponent(recommendationId)}`
}

export function getImportTaskHref(taskId: string): string {
  return `${getWorkspaceHref('imports')}/${encodeURIComponent(taskId)}`
}
