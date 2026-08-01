import assert from 'node:assert/strict'
import { describe, it } from 'node:test'
import { buildJobsQuery, getJobPath } from './jobQuery.ts'

describe('jobs query', () => {
  it('serializes the documented list filters', () => {
    assert.equal(
      buildJobsQuery({
        page: 2,
        keyword: '  AI 平台  ',
        level: 'senior',
        status: 'published',
      }),
      'page=2&page_size=20&keyword=AI+%E5%B9%B3%E5%8F%B0&level=senior&status=published',
    )
  })

  it('omits an empty keyword and keeps explicit page size', () => {
    assert.equal(
      buildJobsQuery({ keyword: '   ', pageSize: 50 }),
      'page=1&page_size=50',
    )
  })

  it('encodes a job id before building its detail path', () => {
    assert.equal(getJobPath('job/with space'), '/jobs/job%2Fwith%20space')
  })
})
