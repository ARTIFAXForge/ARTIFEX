import assert from 'node:assert/strict'
import { describe, it } from 'node:test'

import {
  getDataSourceImportsHref,
  getDataSourceImportTaskHref,
  getImportTaskHref,
  getGraphFieldHref,
  getGraphJobHref,
  getGraphSnapshotHref,
  getJobEvidenceQualityHref,
  getJobHref,
  getMatchDevelopmentHref,
  getMatchHref,
  getMatchLearningPathHref,
  getMatchRecommendationHref,
  getResumeHref,
  getWorkspaceHref,
  getWorkspaceRouteHref,
  getWorkspaceRoute,
  getWorkspaceSectionFromSearch,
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
      '/app/graphs/snapshots/snapshot%2F01',
    )
    assert.deepEqual(
      getWorkspaceRoute('/app/graphs/snapshots/snapshot%2F01'),
      { section: 'graphs', snapshotId: 'snapshot/01' },
    )
    assert.equal(
      getGraphFieldHref('人工智能/AI'),
      '/app/graphs/fields/%E4%BA%BA%E5%B7%A5%E6%99%BA%E8%83%BD%2FAI',
    )
    assert.deepEqual(
      getWorkspaceRoute(
        '/app/graphs/fields/%E4%BA%BA%E5%B7%A5%E6%99%BA%E8%83%BD%2FAI',
      ),
      { section: 'graphs', graphField: '人工智能/AI' },
    )
    assert.equal(
      getGraphJobHref('岗位/01'),
      '/app/graphs/jobs/%E5%B2%97%E4%BD%8D%2F01',
    )
    assert.deepEqual(
      getWorkspaceRoute('/app/graphs/jobs/%E5%B2%97%E4%BD%8D%2F01'),
      { section: 'graphs', graphJobId: '岗位/01' },
    )
  })

  it('round-trips match development and versioned artifact deep links', () => {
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
    assert.equal(
      getMatchDevelopmentHref('匹配/01', 'learning-path'),
      '/app/analysis/matches/%E5%8C%B9%E9%85%8D%2F01/development?view=learning-path',
    )
    assert.deepEqual(
      getWorkspaceRoute(
        '/app/analysis/matches/%E5%8C%B9%E9%85%8D%2F01/development',
        '?view=learning-path',
      ),
      {
        section: 'matching',
        matchId: '匹配/01',
        developmentView: 'learning-path',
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
    assert.equal(
      getMatchLearningPathHref('匹配/01', '路径/01'),
      '/app/analysis/matches/%E5%8C%B9%E9%85%8D%2F01/learning-paths/%E8%B7%AF%E5%BE%84%2F01',
    )
    assert.deepEqual(
      getWorkspaceRoute(
        '/app/analysis/matches/%E5%8C%B9%E9%85%8D%2F01/learning-paths/%E8%B7%AF%E5%BE%84%2F01',
      ),
      {
        section: 'matching',
        matchId: '匹配/01',
        learningPathId: '路径/01',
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
        developmentView: 'learning-path',
      }),
      '/app/analysis/matches/%E5%8C%B9%E9%85%8D%2F01/development?view=learning-path',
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
      getWorkspaceRouteHref({
        section: 'matching',
        matchId: '匹配/01',
        learningPathId: '路径/01',
      }),
      '/app/analysis/matches/%E5%8C%B9%E9%85%8D%2F01/learning-paths/%E8%B7%AF%E5%BE%84%2F01',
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
      '/app/graphs/snapshots/snapshot%2F01',
    )
    assert.equal(
      getWorkspaceRouteHref({ section: 'graphs', graphField: '人工智能/AI' }),
      '/app/graphs/fields/%E4%BA%BA%E5%B7%A5%E6%99%BA%E8%83%BD%2FAI',
    )
    assert.equal(
      getWorkspaceRouteHref({ section: 'graphs', graphJobId: '岗位/01' }),
      '/app/graphs/jobs/%E5%B2%97%E4%BD%8D%2F01',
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
