import assert from 'node:assert/strict'
import { describe, it } from 'node:test'

import { collectPaginatedItems } from './pagination.ts'

describe('collectPaginatedItems', () => {
  it('collects every page in order', async () => {
    const requested: number[] = []
    const items = await collectPaginatedItems({
      signal: new AbortController().signal,
      loadPage: async (page) => {
        requested.push(page)
        return { items: [page], page, has_next: page < 3 }
      },
    })

    assert.deepEqual(items, [1, 2, 3])
    assert.deepEqual(requested, [1, 2, 3])
  })

  it('rejects an empty page that still claims to have a successor', async () => {
    await assert.rejects(
      collectPaginatedItems({
        signal: new AbortController().signal,
        loadPage: async () => ({ items: [], page: 1, has_next: true }),
      }),
      /分页响应未推进/,
    )
  })

  it('honours aborts between pages', async () => {
    const controller = new AbortController()
    await assert.rejects(
      collectPaginatedItems({
        signal: controller.signal,
        loadPage: async (page) => {
          controller.abort()
          return { items: [page], page, has_next: true }
        },
      }),
      (error: unknown) => error instanceof DOMException && error.name === 'AbortError',
    )
  })
})
