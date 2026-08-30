import type { WorkspaceSection } from './navigationConfig'
import {
  parseGraphViewQuery,
  serializeGraphViewQuery,
  type GraphViewQuery,
} from './graphRouteQuery.ts'

export type { GraphViewQuery } from './graphRouteQuery.ts'

export type DevelopmentPlanView = 'recommendations'

export type ResumeParseView = 'import' | 'queue' | 'review' | 'mobile'

/**
 * 岗位动态页的时间窗档位。同时是解析时的白名单：地址栏里出现别的值不是「就近
 * 取整」，而是一个我们没生成过的链接，按 notFound 处理。
 */
export const jobDynamicsWindowChoices = [7, 30, 90] as const

export type JobDynamicsWindowDays = (typeof jobDynamicsWindowChoices)[number]

function parseJobDynamicsWindow(
  raw: string | null,
): JobDynamicsWindowDays | undefined {
  if (raw === null) return undefined
  const parsed = Number(raw)
  return (jobDynamicsWindowChoices as readonly number[]).includes(parsed)
    ? (parsed as JobDynamicsWindowDays)
    : undefined
}

/**
 * 采集运行状态的白名单。必须与 `features/discovery-records/api.ts` 的
 * `DiscoveryRunStatus` 一致；那一侧有一行编译期断言盯着这件事。
 */
export const discoveryRunStatusChoices = [
  'pending',
  'running',
  'succeeded',
  'failed',
  'cancelled',
] as const

export type DiscoveryRunStatusFilter =
  (typeof discoveryRunStatusChoices)[number]

function parseDiscoveryRunStatus(
  raw: string | null,
): DiscoveryRunStatusFilter | undefined {
  if (raw === null) return undefined
  return (discoveryRunStatusChoices as readonly string[]).includes(raw)
    ? (raw as DiscoveryRunStatusFilter)
    : undefined
}

export type WorkspaceRoute = {
  section: WorkspaceSection
  agentRunId?: string | undefined
  sourceId?: string | undefined
  jobId?: string | undefined
  jobEvidenceQuality?: boolean | undefined
  jobVersions?: boolean | undefined
  importTaskId?: string | undefined
  resumeId?: string | undefined
  matchId?: string | undefined
  newAnalysis?: boolean | undefined
  developmentView?: DevelopmentPlanView | undefined
  recommendationId?: string | undefined
  parseView?: ResumeParseView | undefined
  reviewResumeId?: string | undefined
  talentId?: string | undefined
  matchReportId?: string | undefined
  graphField?: string | undefined
  graphJobId?: string | undefined
  /** 技能透镜。快照层级下是 `/s/:id/skills/:skillId`，实时层级下是 `/live/skills/:id`。 */
  graphSkillId?: string | undefined
  snapshotId?: string | undefined
  /**
   * 实时切片：读的是当前业务图谱而不是某个快照。界面必须显式标注「实时数据，
   * 非快照」，否则同一个画布在两种数据源之间来回切换却长得一模一样。
   */
  graphLive?: boolean | undefined
  /**
   * 旧形状 `/app/graphs/fields/:code` 等命中的标记。**不是 notFound**：
   * 这些链接已经发出去了。WorkbenchRoute 拿到它以后用最近快照补齐层级并
   * replaceState 升级，补不出来就落到实时切片。序列化时会被忽略。
   */
  graphLegacy?: boolean | undefined
  /** 画布视图态（view/color/pivot/hops/sel/筛选/关键词），详见 graphRouteQuery。 */
  graphQuery?: GraphViewQuery | undefined
  /**
   * 岗位动态页的筛选状态。
   *
   * 它们必须住在 WorkspaceRoute 里，不能用 useSearchParams：WorkbenchRoute 每次
   * 路由变化都会用 getWorkspaceRouteHref(route) 重写地址栏，任何没被这里复现的
   * 查询参数会被静默抹掉。
   */
  dynamicsWindowDays?: JobDynamicsWindowDays | undefined
  dynamicsSource?: string | undefined
  /**
   * 采集运行状况页的下钻参数。没有它们的时候，从待关注事项或岗位动态跳过来
   * 只能落到未筛选的第一页，用户还得自己把刚才看到的来源和状态再选一遍。
   */
  discoverySourceId?: string | undefined
  discoveryStatus?: DiscoveryRunStatusFilter | undefined
  discoveryWindowDays?: JobDynamicsWindowDays | undefined
  /** 评测运行 id。契约没有运行列表接口，不进 URL 就刷新即丢。 */
  evaluationRunId?: string | undefined
  isNotFound?: boolean | undefined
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
  'evaluation',
  'graphs',
  'job-dynamics',
  'emerging-jobs',
  'audit',
  'workspace-admin',
])

function decodePathSegment(segment: string | undefined): string | undefined {
  if (!segment) return undefined

  try {
    return decodeURIComponent(segment)
  } catch {
    return undefined
  }
}

/** 三个透镜的路径段与 WorkspaceRoute 字段的唯一映射表。 */
type GraphLensRoute = Pick<
  WorkspaceRoute,
  'graphField' | 'graphJobId' | 'graphSkillId'
>

function parseGraphLens(
  segment: string | undefined,
  identifier: string | undefined,
): GraphLensRoute | null {
  if (!identifier) return null
  if (segment === 'fields') return { graphField: identifier }
  if (segment === 'jobs') return { graphJobId: identifier }
  if (segment === 'skills') return { graphSkillId: identifier }
  return null
}

function getGraphLensPath(route: WorkspaceRoute): string {
  if (route.graphField) return `/fields/${encodeURIComponent(route.graphField)}`
  if (route.graphJobId) return `/jobs/${encodeURIComponent(route.graphJobId)}`
  if (route.graphSkillId) return `/skills/${encodeURIComponent(route.graphSkillId)}`
  return ''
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
  if (segments[1] === 'agent' && segments[2] === 'runs' && segments.length === 4) {
    const agentRunId = decodePathSegment(segments[3])
    return agentRunId ? { section: 'agent', agentRunId } : notFound()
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

  /*
   * 匹配报告归属人才线，不是人岗匹配。
   *
   * 它只会从人才库 / 人才画像点进来，读的是 /resume-workbench/match/reports/{id}，
   * 用的也是简历工作台那套视觉。之前把它挂在 section='matching' 下，导致同一个
   * 「人岗匹配」入口会因为你从哪儿进来而渲染出两套完全不同的设计，而且报告里
   * 没有任何通往匹配工作台的路。人岗匹配负责「建与管分析」，人才线负责「看这个
   * 人的匹配结果」。
   */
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
    const graphQuery = parseGraphViewQuery(search)
    const withQuery = (route: WorkspaceRoute): WorkspaceRoute => (
      serializeGraphViewQuery(graphQuery) ? { ...route, graphQuery } : route
    )

    // 快照目录：唯一一个不带切片的层级，也是所有钻取的根。
    if (segments.length === 2) return withQuery({ section: 'graphs' })

    // 快照切片 /app/graphs/s/:snapshotId[/(fields|jobs|skills)/:id]
    if (segments[2] === 's') {
      const snapshotId = decodePathSegment(segments[3])
      if (!snapshotId) return notFound()
      if (segments.length === 4) {
        return withQuery({ section: 'graphs', snapshotId })
      }
      if (segments.length !== 6) return notFound()
      const lens = parseGraphLens(segments[4], decodePathSegment(segments[5]))
      return lens ? withQuery({ section: 'graphs', snapshotId, ...lens }) : notFound()
    }

    // 实时切片 /app/graphs/live/(fields|jobs|skills)/:id
    if (segments[2] === 'live') {
      if (segments.length !== 5) return notFound()
      const lens = parseGraphLens(segments[3], decodePathSegment(segments[4]))
      return lens
        ? withQuery({ section: 'graphs', graphLive: true, ...lens })
        : notFound()
    }

    // 旧形状。已经分享出去的链接不能 404，标记为 legacy 交给上层升级。
    if (segments.length !== 4) return notFound()
    const graphIdentifier = decodePathSegment(segments[3])
    if (!graphIdentifier) return notFound()

    if (segments[2] === 'snapshots') {
      return withQuery({
        section: 'graphs',
        snapshotId: graphIdentifier,
        graphLegacy: true,
      })
    }
    const legacyLens = parseGraphLens(segments[2], graphIdentifier)
    return legacyLens
      ? withQuery({ section: 'graphs', graphLegacy: true, ...legacyLens })
      : notFound()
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
  if (
    segments[1] === 'governance'
    && segments[2] === 'discovery-records'
    && segments.length === 3
  ) {
    const params = new URLSearchParams(search)
    const rawStatus = params.get('status')
    const discoveryStatus = parseDiscoveryRunStatus(rawStatus)
    if (rawStatus !== null && discoveryStatus === undefined) return notFound()
    const rawWindow = params.get('window')
    const discoveryWindowDays = parseJobDynamicsWindow(rawWindow)
    if (rawWindow !== null && discoveryWindowDays === undefined) {
      return notFound()
    }
    const discoverySourceId = params.get('source')?.trim()
    return {
      section: 'discovery-records',
      ...(discoverySourceId ? { discoverySourceId } : {}),
      ...(discoveryStatus ? { discoveryStatus } : {}),
      ...(discoveryWindowDays !== undefined ? { discoveryWindowDays } : {}),
    }
  }
  if (
    segments[1] === 'governance'
    && segments[2] === 'extraction-runs'
    && segments.length === 3
  ) {
    return { section: 'extraction-runs' }
  }
  if (
    segments[1] === 'insights'
    && segments[2] === 'job-dynamics'
    && segments.length === 3
  ) {
    const params = new URLSearchParams(search)
    const rawWindow = params.get('window')
    const dynamicsWindowDays = parseJobDynamicsWindow(rawWindow)
    // 参数缺省是合法的（用页面默认值）；参数存在但不在白名单里不是。
    if (rawWindow !== null && dynamicsWindowDays === undefined) return notFound()
    const dynamicsSource = params.get('source')?.trim()
    return {
      section: 'job-dynamics',
      ...(dynamicsWindowDays !== undefined ? { dynamicsWindowDays } : {}),
      ...(dynamicsSource ? { dynamicsSource } : {}),
    }
  }
  if (
    segments[1] === 'insights'
    && segments[2] === 'emerging-jobs'
    && segments.length === 3
  ) {
    return { section: 'emerging-jobs' }
  }
  if (segments[1] === 'governance' && segments[2] === 'evaluation') {
    if (segments.length === 3) return { section: 'evaluation' }
    /*
     * 评测没有 `GET /evaluation/runs` 列表，只能按 run_id 单查。
     * run id 不进路径的话，刷新一次就再也找不回刚跑的那次评测。
     */
    if (segments.length === 5 && segments[3] === 'runs') {
      const evaluationRunId = decodePathSegment(segments[4])
      return evaluationRunId ? { section: 'evaluation', evaluationRunId } : notFound()
    }
    return notFound()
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
    evaluation: '/app/governance/evaluation',
    graphs: '/app/graphs',
    'job-dynamics': '/app/insights/job-dynamics',
    'emerging-jobs': '/app/insights/emerging-jobs',
    audit: '/app/audit',
    'workspace-admin': '/app/settings/workspace',
  }

  return hrefs[section]
}

export function getWorkspaceRouteHref(
  route: WorkspaceRoute,
): string {
  let pathname = getWorkspaceHref(route.section)

  if (route.section === 'agent' && route.agentRunId) {
    pathname = getAgentRunHref(route.agentRunId)
  } else if (route.section === 'parse') {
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
  } else if (route.section === 'discovery-records') {
    return getDiscoveryRecordsHref({
      sourceId: route.discoverySourceId,
      status: route.discoveryStatus,
      windowDays: route.discoveryWindowDays,
    })
  } else if (route.section === 'job-dynamics') {
    // 带查询串，必须直接 return：下面的 pathname 收尾会丢掉 ?window/?source。
    return getJobDynamicsHref({
      windowDays: route.dynamicsWindowDays,
      sourceId: route.dynamicsSource,
    })
  } else if (route.section === 'evaluation' && route.evaluationRunId) {
    pathname = getEvaluationRunHref(route.evaluationRunId)
  } else if (route.section === 'graphs') {
    // 带查询串，必须直接 return：下面的 pathname 收尾会丢掉 ?view/?pivot/…
    return getGraphWorkbenchHref(route)
  }

  return pathname
}

/**
 * 岗位动态页的链接。参数缺省时不写查询串，这样 getWorkspaceRoute 解析回来的
 * route 和传进来的 route 完全一致——WorkbenchRoute 的 replaceState 对账依赖这个
 * 往返一致性，否则地址栏会在每次渲染时来回跳。
 */
export function getJobDynamicsHref(
  options: {
    windowDays?: JobDynamicsWindowDays | undefined
    sourceId?: string | undefined
  } = {},
): string {
  const query = new URLSearchParams()
  if (options.windowDays !== undefined) {
    query.set('window', String(options.windowDays))
  }
  if (options.sourceId) query.set('source', options.sourceId)
  const suffix = query.toString()
  const base = getWorkspaceHref('job-dynamics')
  return suffix ? `${base}?${suffix}` : base
}

/**
 * 采集运行状况页的链接。与 getJobDynamicsHref 同一套规则：参数缺省时不写查询串，
 * 保证 route → href → route 完全往返。
 */
export function getDiscoveryRecordsHref(
  options: {
    sourceId?: string | undefined
    status?: DiscoveryRunStatusFilter | undefined
    windowDays?: JobDynamicsWindowDays | undefined
  } = {},
): string {
  const query = new URLSearchParams()
  if (options.sourceId) query.set('source', options.sourceId)
  if (options.status) query.set('status', options.status)
  if (options.windowDays !== undefined) {
    query.set('window', String(options.windowDays))
  }
  const suffix = query.toString()
  const base = getWorkspaceHref('discovery-records')
  return suffix ? `${base}?${suffix}` : base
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

/**
 * 图谱工作台的唯一序列化入口。
 *
 * 层级由「切片 + 透镜」两段构成，而不是四条彼此平级的旧路径——只有这样面包屑
 * 才能一路回溯到快照，任何一层也才能被完整分享。`graphLegacy` 在这里被忽略：
 * 一条旧链接解析出来的 route 序列化回去就是新形状，WorkbenchRoute 的
 * replaceState 对账会自动把地址栏升级掉。
 */
export function getGraphWorkbenchHref(route: WorkspaceRoute): string {
  const base = getWorkspaceHref('graphs')
  const lens = getGraphLensPath(route)
  const slice = route.snapshotId
    ? `/s/${encodeURIComponent(route.snapshotId)}`
    // 没有快照又有透镜，说明这是实时切片；两者都没有就是快照目录。
    : lens ? '/live' : ''
  const query = route.graphQuery
    ? serializeGraphViewQuery(route.graphQuery)
    : ''
  const pathname = `${base}${slice}${lens}`

  return query ? `${pathname}?${query}` : pathname
}

export function getGraphSnapshotHref(
  snapshotId: string,
  query?: GraphViewQuery,
): string {
  return getGraphWorkbenchHref({ section: 'graphs', snapshotId, graphQuery: query })
}

export function getGraphFieldHref(field: string, snapshotId?: string): string {
  return getGraphWorkbenchHref({ section: 'graphs', snapshotId, graphField: field })
}

export function getGraphJobHref(jobId: string, snapshotId?: string): string {
  return getGraphWorkbenchHref({ section: 'graphs', snapshotId, graphJobId: jobId })
}

export function getGraphSkillHref(skillId: string, snapshotId?: string): string {
  return getGraphWorkbenchHref({ section: 'graphs', snapshotId, graphSkillId: skillId })
}

/**
 * 旧形状链接的升级。
 *
 * 有最近快照就把它补成快照层级，补不出来就落到实时切片并由界面标注数据源。
 * 纯函数：最近快照 id 由调用方（知道 workspaceId 的 WorkbenchRoute）读出来传进来。
 */
export function upgradeLegacyGraphRoute(
  route: WorkspaceRoute,
  recentSnapshotId: string,
): WorkspaceRoute {
  if (route.section !== 'graphs' || !route.graphLegacy) return route

  const rest: WorkspaceRoute = { ...route }
  delete rest.graphLegacy
  if (rest.snapshotId) return rest

  const lens = getGraphLensPath(rest)
  if (!lens) return rest

  const snapshotId = recentSnapshotId.trim()
  return snapshotId ? { ...rest, snapshotId } : { ...rest, graphLive: true }
}

export function getJobEvidenceQualityHref(jobId: string): string {
  return `${getJobHref(jobId)}/evidence-quality`
}

export function getEvaluationRunHref(runId: string): string {
  return `${getWorkspaceHref('evaluation')}/runs/${encodeURIComponent(runId)}`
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

export function getAgentRunHref(runId: string): string {
  return `${getWorkspaceHref('agent')}/runs/${encodeURIComponent(runId)}`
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
