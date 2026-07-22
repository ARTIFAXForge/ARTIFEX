import assert from 'node:assert/strict'
import { describe, it } from 'node:test'
import { shouldLoadNextDataSourcePage } from './dataSourcePagination.ts'

describe('data source pagination progress', () => {
  it('stops when the backend marks the current page as terminal', () => {
    assert.equal(
      shouldLoadNextDataSourcePage({
        hasNext: false,
        pageItemCount: 20,
        loadedCount: 20,
        total: 40,
      }),
      false,
    )
  })

  it('rejects an empty non-terminal page', () => {
    assert.throws(
      () =>
        shouldLoadNextDataSourcePage({
          hasNext: true,
          pageItemCount: 0,
          loadedCount: 0,
          total: 40,
        }),
      /数据源分页响应未推进/,
    )
  })

  it('stops when the accumulated rows reach the reported total', () => {
    assert.equal(
      shouldLoadNextDataSourcePage({
        hasNext: true,
        pageItemCount: 20,
        loadedCount: 40,
        total: 40,
      }),
      false,
    )
  })

  it('continues while a non-empty next page is still required', () => {
    assert.equal(
      shouldLoadNextDataSourcePage({
        hasNext: true,
        pageItemCount: 20,
        loadedCount: 20,
        total: 40,
      }),
      true,
    )
  })
})
