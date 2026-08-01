import assert from 'node:assert/strict'
import { describe, it } from 'node:test'

import {
  getWorkspaceHref,
  getWorkspaceSectionFromSearch,
} from './workspaceLocation.ts'

describe('workspace location helpers', () => {
  it('resolves supported deep links and rejects unknown sections', () => {
    assert.equal(
      getWorkspaceSectionFromSearch('?section=imports'),
      'imports',
    )
    assert.equal(
      getWorkspaceSectionFromSearch('?section=unknown'),
      'dashboard',
    )
    assert.equal(getWorkspaceSectionFromSearch(''), 'dashboard')
  })

  it('builds canonical links for landing-page entry points', () => {
    assert.equal(getWorkspaceHref(), '/app')
    assert.equal(
      getWorkspaceHref('data-sources'),
      '/app?section=data-sources',
    )
    assert.equal(getWorkspaceHref('reviews'), '/app?section=reviews')
  })
})
