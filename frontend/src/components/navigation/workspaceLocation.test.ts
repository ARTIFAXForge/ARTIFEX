import assert from 'node:assert/strict'
import { describe, it } from 'node:test'

import {
  getDataSourceImportsHref,
  getDataSourceImportTaskHref,
  getImportTaskHref,
  getJobHref,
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
    assert.equal(getWorkspaceHref('data-sources'), '/app/resources/data-sources')
    assert.equal(getWorkspaceHref('imports'), '/app/runs/imports')
    assert.equal(getWorkspaceHref('jobs'), '/app/resources/jobs')
    assert.equal(getWorkspaceHref('fields'), '/app/resources/fields')
    assert.equal(getWorkspaceHref('skills'), '/app/resources/skills')
    assert.equal(getWorkspaceHref('graphs'), '/app/graphs')
    assert.equal(getWorkspaceHref('reviews'), '/app/reviews')
    assert.equal(getWorkspaceHref('audit'), '/app/audit')
  })

  it('round-trips detail identifiers safely', () => {
    assert.equal(getJobHref('岗位/01'), '/app/resources/jobs/%E5%B2%97%E4%BD%8D%2F01')
    assert.deepEqual(
      getWorkspaceRoute('/app/resources/jobs/%E5%B2%97%E4%BD%8D%2F01'),
      { section: 'jobs', jobId: '岗位/01' },
    )
    assert.equal(getImportTaskHref('task 01'), '/app/runs/imports/task%2001')
    assert.equal(
      getDataSourceImportsHref('source/01'),
      '/app/resources/data-sources/source%2F01/imports',
    )
    assert.equal(
      getDataSourceImportTaskHref('source/01', 'task 01'),
      '/app/resources/data-sources/source%2F01/imports/task%2001',
    )
  })

  it('builds canonical history locations for navigation and review details', () => {
    assert.equal(
      getWorkspaceRouteHref(
        { section: 'reviews' },
        '?section=reviews&review_type=job_version&review_id=job%2F01',
      ),
      '/app/reviews?review_type=job_version&review_id=job%2F01',
    )
    assert.equal(
      getWorkspaceRouteHref(
        { section: 'dashboard' },
        '?review_type=job_version&review_id=job%2F01',
      ),
      '/app',
    )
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
  })

  it('restores list, detail and legacy locations after refresh', () => {
    assert.deepEqual(getWorkspaceRoute('/app', '?section=reviews'), {
      section: 'reviews',
    })
    assert.deepEqual(getWorkspaceRoute('/app/runs/imports/task_01'), {
      section: 'imports',
      importTaskId: 'task_01',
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
    assert.deepEqual(getWorkspaceRoute('/app/resources/jobs/%ZZ'), {
      section: 'dashboard',
      isNotFound: true,
    })
  })
})
