import assert from 'node:assert/strict'
import { describe, it } from 'node:test'

import {
  getAgentRunHref,
  getDataSourceImportsHref,
  getDataSourceImportTaskHref,
  getImportTaskHref,
  getGraphFieldHref,
  getGraphJobHref,
  getGraphSkillHref,
  getGraphSnapshotHref,
  getJobEvidenceQualityHref,
  getJobDynamicsHref,
  getJobHref,
  getJobVersionsHref,
  getMatchDevelopmentHref,
  getMatchHref,
  getMatchRecommendationHref,
  getMatchReportHref,
  getParseMobileHref,
  getParseQueueHref,
  getParseReviewHref,
  getResumeHref,
  getTalentProfileHref,
  getWorkspaceHref,
  getWorkspaceRouteHref,
  getWorkspaceRoute,
  getWorkspaceSectionFromSearch,
  upgradeLegacyGraphRoute,
} from './workspaceLocation.ts'

describe('workspace location helpers', () => {
  it('keeps legacy section links readable', () => {
    assert.equal(getWorkspaceSectionFromSearch('?section=imports'), 'imports')
    assert.equal(getWorkspaceSectionFromSearch('?section=unknown'), 'dashboard')
  })

  it('builds canonical path links for every delivered workspace', () => {
    assert.equal(getWorkspaceHref(), '/app')
    assert.equal(getWorkspaceHref('agent'), '/app/agent')
    assert.equal(getWorkspaceHref('data-sources'), '/app/resources/data-sources')
    assert.equal(getWorkspaceHref('imports'), '/app/runs/imports')
    assert.equal(getWorkspaceHref('resumes'), '/app/resources/resumes')
    assert.equal(getWorkspaceHref('matching'), '/app/analysis/matches')
    assert.equal(getWorkspaceHref('jobs'), '/app/resources/jobs')
    assert.equal(getWorkspaceHref('fields'), '/app/resources/fields')
    assert.equal(getWorkspaceHref('skills'), '/app/resources/skills')
    assert.equal(
      getWorkspaceHref('extraction-runs'),
      '/app/governance/extraction-runs',
    )
    assert.equal(
      getWorkspaceHref('discovery-records'),
      '/app/governance/discovery-records',
    )
    assert.equal(getWorkspaceHref('graphs'), '/app/graphs')
    assert.equal(getWorkspaceHref('audit'), '/app/audit')
  })

  it('round-trips a restorable Agent Run link', () => {
    assert.equal(getAgentRunHref('run/中文'), '/app/agent/runs/run%2F%E4%B8%AD%E6%96%87')
    assert.deepEqual(getWorkspaceRoute('/app/agent/runs/run_01'), {
      section: 'agent',
      agentRunId: 'run_01',
    })
    assert.equal(
      getWorkspaceRouteHref({ section: 'agent', agentRunId: 'run_01' }),
      '/app/agent/runs/run_01',
    )
    assert.deepEqual(getWorkspaceRoute('/app/agent/runs/%ZZ'), {
      section: 'dashboard',
      isNotFound: true,
    })
  })

  it('round-trips the extraction records route', () => {
    assert.deepEqual(
      getWorkspaceRoute('/app/governance/extraction-runs'),
      { section: 'extraction-runs' },
    )
    assert.equal(
      getWorkspaceRouteHref({ section: 'extraction-runs' }),
      '/app/governance/extraction-runs',
    )
  })

  it('round-trips the discovery records route', () => {
    assert.deepEqual(
      getWorkspaceRoute('/app/governance/discovery-records'),
      { section: 'discovery-records' },
    )
    assert.equal(
      getWorkspaceRouteHref({ section: 'discovery-records' }),
      '/app/governance/discovery-records',
    )
  })

  it('round-trips the resume parse workbench routes', () => {
    assert.equal(getWorkspaceHref('parse'), '/app/parse/import')
    assert.deepEqual(
      getWorkspaceRoute('/app/parse'),
      { section: 'parse', parseView: 'import' },
    )
    assert.deepEqual(
      getWorkspaceRoute('/app/parse/import'),
      { section: 'parse', parseView: 'import' },
    )
    assert.equal(getParseQueueHref(), '/app/parse/queue')
    assert.deepEqual(
      getWorkspaceRoute('/app/parse/queue'),
      { section: 'parse', parseView: 'queue' },
    )
    assert.equal(
      getWorkspaceRouteHref({ section: 'parse', parseView: 'queue' }),
      '/app/parse/queue',
    )
    assert.equal(getParseMobileHref(), '/app/parse/mobile')
    assert.deepEqual(
      getWorkspaceRoute('/app/parse/mobile'),
      { section: 'parse', parseView: 'mobile' },
    )
    assert.equal(
      getWorkspaceRouteHref({ section: 'parse', parseView: 'mobile' }),
      '/app/parse/mobile',
    )
    assert.equal(getParseReviewHref('简历/01'), '/app/parse/review/%E7%AE%80%E5%8E%86%2F01')
    assert.deepEqual(
      getWorkspaceRoute('/app/parse/review/%E7%AE%80%E5%8E%86%2F01'),
      { section: 'parse', parseView: 'review', reviewResumeId: '简历/01' },
    )
    assert.equal(
      getWorkspaceRouteHref({
        section: 'parse',
        parseView: 'review',
        reviewResumeId: '简历/01',
      }),
      '/app/parse/review/%E7%AE%80%E5%8E%86%2F01',
    )
    assert.deepEqual(getWorkspaceRoute('/app/parse/unknown'), {
      section: 'dashboard',
      isNotFound: true,
    })
  })

  it('round-trips the talent library and match report routes', () => {
    assert.equal(getWorkspaceHref('talent'), '/app/talent')
    assert.deepEqual(getWorkspaceRoute('/app/talent'), { section: 'talent' })
    assert.equal(getTalentProfileHref('1024'), '/app/talent/1024/profile')
    assert.deepEqual(
      getWorkspaceRoute('/app/talent/1024/profile'),
      { section: 'talent', talentId: '1024' },
    )
    assert.equal(
      getWorkspaceRouteHref({ section: 'talent', talentId: '1024' }),
      '/app/talent/1024/profile',
    )
    assert.deepEqual(getWorkspaceRoute('/app/talent/1024'), {
      section: 'dashboard',
      isNotFound: true,
    })
    // 匹配报告归属人才线：它只从人才库 / 人才画像进入，走的是简历工作台那套
    // 视觉。挂在 matching 下会让同一个入口按来路渲染出两套设计。
    assert.equal(getMatchReportHref('2088'), '/app/match/report/2088')
    assert.deepEqual(
      getWorkspaceRoute('/app/match/report/2088'),
      { section: 'talent', matchReportId: '2088' },
    )
    assert.equal(
      getWorkspaceRouteHref({ section: 'talent', matchReportId: '2088' }),
      '/app/match/report/2088',
    )
    // 人才画像与报告是人才线上的两个页面，各自有自己的地址。
    assert.equal(
      getWorkspaceRouteHref({ section: 'talent', talentId: 't_1' }),
      '/app/talent/t_1/profile',
    )
  })

  it('round-trips detail identifiers safely', () => {
    assert.equal(getJobHref('岗位/01'), '/app/resources/jobs/%E5%B2%97%E4%BD%8D%2F01')
    assert.deepEqual(
      getWorkspaceRoute('/app/resources/jobs/%E5%B2%97%E4%BD%8D%2F01'),
      { section: 'jobs', jobId: '岗位/01' },
    )
    assert.equal(
      getJobEvidenceQualityHref('岗位/01'),
      '/app/resources/jobs/%E5%B2%97%E4%BD%8D%2F01/evidence-quality',
    )
    assert.deepEqual(
      getWorkspaceRoute(
        '/app/resources/jobs/%E5%B2%97%E4%BD%8D%2F01/evidence-quality',
      ),
      { section: 'jobs', jobId: '岗位/01', jobEvidenceQuality: true },
    )
    assert.equal(
      getJobVersionsHref('岗位/01'),
      '/app/resources/jobs/%E5%B2%97%E4%BD%8D%2F01/versions',
    )
    assert.deepEqual(
      getWorkspaceRoute('/app/resources/jobs/%E5%B2%97%E4%BD%8D%2F01/versions'),
      { section: 'jobs', jobId: '岗位/01', jobVersions: true },
    )
    assert.equal(getImportTaskHref('task 01'), '/app/runs/imports/task%2001')
    assert.equal(
      getResumeHref('简历/01'),
      '/app/resources/resumes/%E7%AE%80%E5%8E%86%2F01',
    )
    assert.deepEqual(
      getWorkspaceRoute('/app/resources/resumes/%E7%AE%80%E5%8E%86%2F01'),
      { section: 'resumes', resumeId: '简历/01' },
    )
    assert.equal(
      getMatchHref('匹配/01'),
      '/app/analysis/matches/%E5%8C%B9%E9%85%8D%2F01',
    )
    assert.deepEqual(
      getWorkspaceRoute('/app/analysis/matches/%E5%8C%B9%E9%85%8D%2F01'),
      { section: 'matching', matchId: '匹配/01' },
    )
    assert.equal(
      getDataSourceImportsHref('source/01'),
      '/app/resources/data-sources/source%2F01/imports',
    )
    assert.equal(
      getDataSourceImportTaskHref('source/01', 'task 01'),
      '/app/resources/data-sources/source%2F01/imports/task%2001',
    )
  })

  it('round-trips graph overview and drill-down routes safely', () => {
    assert.deepEqual(getWorkspaceRoute('/app/graphs'), {
      section: 'graphs',
    })
    assert.equal(
      getGraphSnapshotHref('snapshot/01'),
      '/app/graphs/s/snapshot%2F01',
    )
    assert.deepEqual(
      getWorkspaceRoute('/app/graphs/s/snapshot%2F01'),
      { section: 'graphs', snapshotId: 'snapshot/01' },
    )
    // 透镜挂在快照下面，面包屑才能从领域一路回到它所属的那个快照。
    assert.equal(
      getGraphFieldHref('人工智能/AI', 'snapshot/01'),
      '/app/graphs/s/snapshot%2F01/fields/%E4%BA%BA%E5%B7%A5%E6%99%BA%E8%83%BD%2FAI',
    )
    assert.deepEqual(
      getWorkspaceRoute(
        '/app/graphs/s/snapshot%2F01/fields/%E4%BA%BA%E5%B7%A5%E6%99%BA%E8%83%BD%2FAI',
      ),
      { section: 'graphs', snapshotId: 'snapshot/01', graphField: '人工智能/AI' },
    )
    assert.equal(
      getGraphJobHref('岗位/01', 'snapshot/01'),
      '/app/graphs/s/snapshot%2F01/jobs/%E5%B2%97%E4%BD%8D%2F01',
    )
    assert.deepEqual(
      getWorkspaceRoute('/app/graphs/s/snapshot%2F01/jobs/%E5%B2%97%E4%BD%8D%2F01'),
      { section: 'graphs', snapshotId: 'snapshot/01', graphJobId: '岗位/01' },
    )
    assert.equal(
      getGraphSkillHref('skill/01', 'snapshot/01'),
      '/app/graphs/s/snapshot%2F01/skills/skill%2F01',
    )
    assert.deepEqual(
      getWorkspaceRoute('/app/graphs/s/snapshot%2F01/skills/skill%2F01'),
      { section: 'graphs', snapshotId: 'snapshot/01', graphSkillId: 'skill/01' },
    )
  })

  it('keeps live slices distinguishable from snapshot slices', () => {
    assert.equal(
      getGraphFieldHref('人工智能/AI'),
      '/app/graphs/live/fields/%E4%BA%BA%E5%B7%A5%E6%99%BA%E8%83%BD%2FAI',
    )
    assert.deepEqual(
      getWorkspaceRoute('/app/graphs/live/jobs/job_1'),
      { section: 'graphs', graphLive: true, graphJobId: 'job_1' },
    )
    assert.deepEqual(
      getWorkspaceRoute('/app/graphs/live/skills/skill_1'),
      { section: 'graphs', graphLive: true, graphSkillId: 'skill_1' },
    )
    assert.deepEqual(getWorkspaceRoute('/app/graphs/live'), {
      section: 'dashboard',
      isNotFound: true,
    })
  })

  it('upgrades legacy graph links instead of answering 404', () => {
    // 旧形状照样解析得出层级，只是带上 legacy 标记等待补齐。
    assert.deepEqual(getWorkspaceRoute('/app/graphs/fields/ai'), {
      section: 'graphs',
      graphLegacy: true,
      graphField: 'ai',
    })
    assert.deepEqual(getWorkspaceRoute('/app/graphs/snapshots/snap_1'), {
      section: 'graphs',
      graphLegacy: true,
      snapshotId: 'snap_1',
    })

    // 有最近快照就补进层级；补不出来才落到实时切片。
    assert.deepEqual(
      upgradeLegacyGraphRoute(getWorkspaceRoute('/app/graphs/fields/ai'), 'snap_9'),
      { section: 'graphs', graphField: 'ai', snapshotId: 'snap_9' },
    )
    assert.deepEqual(
      upgradeLegacyGraphRoute(getWorkspaceRoute('/app/graphs/fields/ai'), ''),
      { section: 'graphs', graphField: 'ai', graphLive: true },
    )
    assert.deepEqual(
      upgradeLegacyGraphRoute(getWorkspaceRoute('/app/graphs/snapshots/snap_1'), 'snap_9'),
      { section: 'graphs', snapshotId: 'snap_1' },
    )

    // 升级后的 route 序列化出来就是新形状——地址栏的 replaceState 对账免费拿到升级。
    assert.equal(
      getWorkspaceRouteHref(
        upgradeLegacyGraphRoute(getWorkspaceRoute('/app/graphs/jobs/job_1'), 'snap_9'),
      ),
      '/app/graphs/s/snap_9/jobs/job_1',
    )
    assert.equal(
      getWorkspaceRouteHref(
        upgradeLegacyGraphRoute(getWorkspaceRoute('/app/graphs/jobs/job_1'), ''),
      ),
      '/app/graphs/live/jobs/job_1',
    )
  })

  it('round-trips the canvas view query and refuses element ids in shared links', () => {
    const href = getWorkspaceRouteHref({
      section: 'graphs',
      snapshotId: 'snap_1',
      graphField: 'ai',
      graphQuery: {
        view: 'table',
        color: 'level',
        pivot: 'job_1',
        hops: 2,
        sel: 'skill_1',
        kinds: ['Job', 'Skill'],
        q: '推荐',
      },
    })
    assert.equal(
      href,
      '/app/graphs/s/snap_1/fields/ai'
        + '?view=table&color=level&pivot=job_1&hops=2&sel=skill_1'
        + '&kinds=Job%2CSkill&q=%E6%8E%A8%E8%8D%90',
    )
    const [pathname, search] = href.split('?')
    assert.deepEqual(getWorkspaceRoute(pathname, `?${search}`), {
      section: 'graphs',
      snapshotId: 'snap_1',
      graphField: 'ai',
      graphQuery: {
        view: 'table',
        color: 'level',
        pivot: 'job_1',
        hops: 2,
        sel: 'skill_1',
        kinds: ['Job', 'Skill'],
        q: '推荐',
      },
    })

    // element_id 在 rebuild 后会变，写进链接会让分享出去的地址静默指向不存在的
    // 节点。解析与序列化两侧都必须丢掉它，而不是原样保留。
    const elementId = '4:9f0f6f52-4a5c-4a5f-9b3e-2f0f6f52d3a1:1234'
    assert.equal(
      getWorkspaceRouteHref({
        section: 'graphs',
        snapshotId: 'snap_1',
        graphQuery: { pivot: elementId, sel: elementId },
      }),
      '/app/graphs/s/snap_1',
    )
    assert.deepEqual(
      getWorkspaceRoute('/app/graphs/s/snap_1', `?pivot=${elementId}&hops=9&view=nope`),
      { section: 'graphs', snapshotId: 'snap_1' },
    )
  })

  it('round-trips growth-plan links and folds legacy learning paths into them', () => {
    assert.equal(
      getMatchDevelopmentHref('匹配/01', 'recommendations'),
      '/app/analysis/matches/%E5%8C%B9%E9%85%8D%2F01/development?view=recommendations',
    )
    assert.deepEqual(
      getWorkspaceRoute(
        '/app/analysis/matches/%E5%8C%B9%E9%85%8D%2F01/development',
        '?view=recommendations',
      ),
      {
        section: 'matching',
        matchId: '匹配/01',
        developmentView: 'recommendations',
      },
    )
    assert.deepEqual(
      getWorkspaceRoute(
        '/app/analysis/matches/%E5%8C%B9%E9%85%8D%2F01/development',
        '?view=learning-path',
      ),
      {
        section: 'matching',
        matchId: '匹配/01',
        developmentView: 'recommendations',
      },
    )
    assert.equal(
      getMatchRecommendationHref('匹配/01', '建议/01'),
      '/app/analysis/matches/%E5%8C%B9%E9%85%8D%2F01/recommendations/%E5%BB%BA%E8%AE%AE%2F01',
    )
    assert.deepEqual(
      getWorkspaceRoute(
        '/app/analysis/matches/%E5%8C%B9%E9%85%8D%2F01/recommendations/%E5%BB%BA%E8%AE%AE%2F01',
      ),
      {
        section: 'matching',
        matchId: '匹配/01',
        recommendationId: '建议/01',
      },
    )
    assert.deepEqual(
      getWorkspaceRoute(
        '/app/analysis/matches/%E5%8C%B9%E9%85%8D%2F01/learning-paths/%E8%B7%AF%E5%BE%84%2F01',
      ),
      {
        section: 'matching',
        matchId: '匹配/01',
        developmentView: 'recommendations',
      },
    )
  })

  it('builds canonical history locations for delivered resources', () => {
    assert.equal(
      getWorkspaceRouteHref({
        section: 'data-sources',
        sourceId: 'source/01',
        importTaskId: 'task 01',
      }),
      '/app/resources/data-sources/source%2F01/imports/task%2001',
    )
    assert.equal(
      getWorkspaceRouteHref({ section: 'imports', importTaskId: 'task 01' }),
      '/app/runs/imports/task%2001',
    )
    assert.equal(
      getWorkspaceRouteHref({ section: 'jobs', jobId: '岗位/01' }),
      '/app/resources/jobs/%E5%B2%97%E4%BD%8D%2F01',
    )
    assert.equal(
      getWorkspaceRouteHref({
        section: 'jobs',
        jobId: '岗位/01',
        jobEvidenceQuality: true,
      }),
      '/app/resources/jobs/%E5%B2%97%E4%BD%8D%2F01/evidence-quality',
    )
    assert.equal(
      getWorkspaceRouteHref({
        section: 'jobs',
        jobId: '岗位/01',
        jobVersions: true,
      }),
      '/app/resources/jobs/%E5%B2%97%E4%BD%8D%2F01/versions',
    )
    assert.equal(
      getWorkspaceRouteHref({ section: 'resumes', resumeId: '简历/01' }),
      '/app/resources/resumes/%E7%AE%80%E5%8E%86%2F01',
    )
    assert.equal(
      getWorkspaceRouteHref({ section: 'matching', matchId: '匹配/01' }),
      '/app/analysis/matches/%E5%8C%B9%E9%85%8D%2F01',
    )
    assert.equal(
      getWorkspaceRouteHref({
        section: 'matching',
        matchId: '匹配/01',
        developmentView: 'recommendations',
      }),
      '/app/analysis/matches/%E5%8C%B9%E9%85%8D%2F01/development?view=recommendations',
    )
    assert.equal(
      getWorkspaceRouteHref({
        section: 'matching',
        matchId: '匹配/01',
        recommendationId: '建议/01',
      }),
      '/app/analysis/matches/%E5%8C%B9%E9%85%8D%2F01/recommendations/%E5%BB%BA%E8%AE%AE%2F01',
    )
    assert.equal(
      getWorkspaceRouteHref({ section: 'matching', resumeId: '简历/01' }),
      '/app/analysis/matches?resume_id=%E7%AE%80%E5%8E%86%2F01',
    )
    assert.equal(
      getWorkspaceRouteHref({ section: 'matching', newAnalysis: true }),
      '/app/analysis/matches/new',
    )
    assert.equal(
      getWorkspaceRouteHref({
        section: 'matching',
        newAnalysis: true,
        resumeId: '简历/01',
      }),
      '/app/analysis/matches/new?resume_id=%E7%AE%80%E5%8E%86%2F01',
    )
    assert.equal(
      getWorkspaceRouteHref({
        section: 'graphs',
        snapshotId: 'snapshot/01',
      }),
      '/app/graphs/s/snapshot%2F01',
    )
    assert.equal(
      getWorkspaceRouteHref({
        section: 'graphs',
        snapshotId: 'snapshot/01',
        graphField: '人工智能/AI',
      }),
      '/app/graphs/s/snapshot%2F01/fields/%E4%BA%BA%E5%B7%A5%E6%99%BA%E8%83%BD%2FAI',
    )
    assert.equal(
      getWorkspaceRouteHref({ section: 'graphs', graphJobId: '岗位/01' }),
      '/app/graphs/live/jobs/%E5%B2%97%E4%BD%8D%2F01',
    )
  })

  it('restores list, detail and legacy locations after refresh', () => {
    assert.deepEqual(getWorkspaceRoute('/app/agent'), {
      section: 'agent',
    })
    assert.deepEqual(getWorkspaceRoute('/app', '?section=reviews'), {
      section: 'dashboard',
    })
    assert.deepEqual(getWorkspaceRoute('/app/reviews'), {
      section: 'dashboard',
      isNotFound: true,
    })
    assert.deepEqual(getWorkspaceRoute('/app/reviews/resume-skills'), {
      section: 'dashboard',
      isNotFound: true,
    })
    assert.deepEqual(getWorkspaceRoute('/app/runs/imports/task_01'), {
      section: 'imports',
      importTaskId: 'task_01',
    })
    assert.deepEqual(getWorkspaceRoute('/app/resources/resumes'), {
      section: 'resumes',
    })
    assert.deepEqual(getWorkspaceRoute('/app/resources/resumes/resume_01'), {
      section: 'resumes',
      resumeId: 'resume_01',
    })
    assert.deepEqual(getWorkspaceRoute('/app/analysis/matches'), {
      section: 'matching',
    })
    assert.deepEqual(
      getWorkspaceRoute('/app/analysis/matches', '?resume_id=resume_01'),
      { section: 'matching', resumeId: 'resume_01' },
    )
    assert.deepEqual(getWorkspaceRoute('/app/analysis/matches/new'), {
      section: 'matching',
      newAnalysis: true,
    })
    assert.deepEqual(
      getWorkspaceRoute(
        '/app/analysis/matches/new',
        '?resume_id=resume_01',
      ),
      { section: 'matching', newAnalysis: true, resumeId: 'resume_01' },
    )
    assert.deepEqual(getWorkspaceRoute('/app/analysis/matches/match_01'), {
      section: 'matching',
      matchId: 'match_01',
    })
    assert.deepEqual(
      getWorkspaceRoute('/app/resources/data-sources/source_01/imports'),
      { section: 'data-sources', sourceId: 'source_01' },
    )
    assert.deepEqual(
      getWorkspaceRoute(
        '/app/resources/data-sources/source_01/imports/task_01',
      ),
      {
        section: 'data-sources',
        sourceId: 'source_01',
        importTaskId: 'task_01',
      },
    )
    assert.deepEqual(getWorkspaceRoute('/app/not-a-real-page'), {
      section: 'dashboard',
      isNotFound: true,
    })
  })

  it('rejects surplus segments and malformed identifiers', () => {
    assert.deepEqual(getWorkspaceRoute('/app/resources/jobs/job_1/extra'), {
      section: 'dashboard',
      isNotFound: true,
    })
    assert.deepEqual(
      getWorkspaceRoute('/app/resources/jobs/job_1/evidence-quality/extra'),
      { section: 'dashboard', isNotFound: true },
    )
    assert.deepEqual(getWorkspaceRoute('/app/resources/jobs/%ZZ'), {
      section: 'dashboard',
      isNotFound: true,
    })
    assert.deepEqual(getWorkspaceRoute('/app/resources/resumes/resume_1/extra'), {
      section: 'dashboard',
      isNotFound: true,
    })
    assert.deepEqual(getWorkspaceRoute('/app/resources/resumes/%ZZ'), {
      section: 'dashboard',
      isNotFound: true,
    })
    assert.deepEqual(getWorkspaceRoute('/app/analysis/matches/match_1/extra'), {
      section: 'dashboard',
      isNotFound: true,
    })
    assert.deepEqual(getWorkspaceRoute('/app/analysis/matches/%ZZ'), {
      section: 'dashboard',
      isNotFound: true,
    })
    assert.deepEqual(
      getWorkspaceRoute('/app/analysis/matches/match_1/development'),
      { section: 'dashboard', isNotFound: true },
    )
    assert.deepEqual(
      getWorkspaceRoute(
        '/app/analysis/matches/match_1/development',
        '?view=unknown',
      ),
      { section: 'dashboard', isNotFound: true },
    )
    assert.deepEqual(
      getWorkspaceRoute(
        '/app/analysis/matches/match_1/recommendations/%ZZ',
      ),
      { section: 'dashboard', isNotFound: true },
    )
    assert.deepEqual(
      getWorkspaceRoute(
        '/app/analysis/matches/match_1/learning-paths/path_1/extra',
      ),
      { section: 'dashboard', isNotFound: true },
    )
    assert.deepEqual(getWorkspaceRoute('/app/graphs/fields'), {
      section: 'dashboard',
      isNotFound: true,
    })
    assert.deepEqual(getWorkspaceRoute('/app/graphs/fields/%ZZ'), {
      section: 'dashboard',
      isNotFound: true,
    })
    assert.deepEqual(getWorkspaceRoute('/app/graphs/jobs/job_1/extra'), {
      section: 'dashboard',
      isNotFound: true,
    })
    assert.deepEqual(getWorkspaceRoute('/app/graphs/unknown/value'), {
      section: 'dashboard',
      isNotFound: true,
    })
  })
})

describe('job dynamics route', () => {
  it('parses the page and both of its filters', () => {
    assert.deepEqual(getWorkspaceRoute('/app/insights/job-dynamics'), {
      section: 'job-dynamics',
    })
    assert.deepEqual(
      getWorkspaceRoute('/app/insights/job-dynamics', '?window=90'),
      { section: 'job-dynamics', dynamicsWindowDays: 90 },
    )
    assert.deepEqual(
      getWorkspaceRoute(
        '/app/insights/job-dynamics',
        '?window=7&source=src%2F1',
      ),
      { section: 'job-dynamics', dynamicsWindowDays: 7, dynamicsSource: 'src/1' },
    )
  })

  it('rejects a window value we never generate instead of rounding it', () => {
    // 白名单外的值不是「就近取整」，是一个我们没生成过的链接。
    assert.deepEqual(
      getWorkspaceRoute('/app/insights/job-dynamics', '?window=45'),
      { section: 'dashboard', isNotFound: true },
    )
    assert.deepEqual(
      getWorkspaceRoute('/app/insights/job-dynamics', '?window=abc'),
      { section: 'dashboard', isNotFound: true },
    )
    // 参数缺省仍然合法：页面用自己的默认值。
    assert.deepEqual(getWorkspaceRoute('/app/insights/job-dynamics', '?source='), {
      section: 'job-dynamics',
    })
  })

  it('rejects extra path segments', () => {
    assert.deepEqual(getWorkspaceRoute('/app/insights/job-dynamics/extra'), {
      section: 'dashboard',
      isNotFound: true,
    })
    assert.deepEqual(getWorkspaceRoute('/app/insights'), {
      section: 'dashboard',
      isNotFound: true,
    })
  })

  it('builds hrefs that percent-encode the source id', () => {
    assert.equal(getJobDynamicsHref(), '/app/insights/job-dynamics')
    assert.equal(
      getJobDynamicsHref({ windowDays: 90 }),
      '/app/insights/job-dynamics?window=90',
    )
    assert.equal(
      getJobDynamicsHref({ windowDays: 7, sourceId: 'src/1' }),
      '/app/insights/job-dynamics?window=7&source=src%2F1',
    )
  })

  /*
   * WorkbenchRoute 每次路由变化都会用 getWorkspaceRouteHref(route) 重写地址栏。
   * 如果 href 和 parse 不是一对一的，地址栏会在渲染之间来回跳，或者悄悄丢掉筛选。
   */
  it('round-trips route -> href -> route', () => {
    const routes = [
      { section: 'job-dynamics' as const },
      { section: 'job-dynamics' as const, dynamicsWindowDays: 30 as const },
      {
        section: 'job-dynamics' as const,
        dynamicsWindowDays: 7 as const,
        dynamicsSource: 'src/1',
      },
    ]
    for (const route of routes) {
      const href = getWorkspaceRouteHref(route)
      const [pathname, search] = href.split('?')
      assert.deepEqual(
        getWorkspaceRoute(pathname, search ? `?${search}` : ''),
        route,
        href,
      )
    }
  })
})
