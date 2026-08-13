import assert from 'node:assert/strict'
import { describe, it } from 'node:test'

import type { WorkspaceRole } from '../auth/api.ts'
import { canRunMatchingWithResume } from './permissions.ts'

describe('matching permission presentation', () => {
  it('mirrors the backend ANALYSIS_RUN role set', () => {
    const allowed: WorkspaceRole[] = [
      'owner',
      'admin',
      'data_manager',
      'reviewer',
      'analyst',
    ]

    for (const role of allowed) {
      assert.equal(canRunMatchingWithResume(role), true, role)
    }
    assert.equal(canRunMatchingWithResume('viewer'), false)
  })
})
