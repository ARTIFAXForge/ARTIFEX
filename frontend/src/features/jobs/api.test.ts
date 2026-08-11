import assert from 'node:assert/strict'
import { describe, it } from 'node:test'

import { buildJobsPath } from './jobQuery.ts'

describe('jobs API query', () => {
  it('uses the runtime list parameters and encodes values', () => {
    assert.equal(
      buildJobsPath({
        page: 2,
        pageSize: 50,
        keyword: 'AI 平台',
        field: 'data_governance',
        level: 'senior',
        status: 'published',
      }),
      '/jobs?page=2&page_size=50&keyword=AI+%E5%B9%B3%E5%8F%B0&field=data_governance&level=senior&status=published',
    )
  })
})
