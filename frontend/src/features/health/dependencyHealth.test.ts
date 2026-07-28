import assert from 'node:assert/strict'
import { describe, it } from 'node:test'

import { getDependencyHealthEntries } from './dependencyHealth.ts'

describe('dependency health presentation', () => {
  it('lists only dependencies from the nested API contract', () => {
    const entries = getDependencyHealthEntries({
      status: 'unhealthy',
      dependencies: {
        postgres: {
          status: 'ok',
          latency_ms: 8,
        },
        llm: {
          status: 'error',
          latency_ms: null,
          error: 'TimeoutError',
        },
      },
    })

    assert.deepEqual(
      entries.map(([name]) => name),
      ['postgres', 'llm'],
    )
    assert.equal(entries[1]?.[1].error, 'TimeoutError')
  })
})
