import assert from 'node:assert/strict'
import { it } from 'node:test'

import { createExternalId } from './externalId.ts'

it('creates unique frontend fallback IDs with the documented prefix', () => {
  const ids = Array.from({ length: 100 }, () => createExternalId())

  ids.forEach((id) => assert.match(id, /^jd_\d+$/))
  assert.equal(new Set(ids).size, ids.length)
})
