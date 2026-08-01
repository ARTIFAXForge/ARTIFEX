import assert from 'node:assert/strict'
import { describe, it } from 'node:test'
import {
  navigationItemBySection,
  workspaceSectionGroups,
  workspaceSectionLabels,
} from './navigationConfig.ts'
import { addRecentNavigationEntry } from './recentNavigation.ts'

describe('jobs navigation', () => {
  it('registers the read-only jobs page as an available section', () => {
    assert.equal(workspaceSectionLabels.jobs, '岗位库')
    assert.equal(workspaceSectionGroups.jobs, '岗位洞察')
    assert.equal(navigationItemBySection.jobs.status, 'available')
  })

  it('allows the jobs page to participate in recent navigation', () => {
    const entries = addRecentNavigationEntry([], 'jobs', 123)

    assert.deepEqual(entries, [{ section: 'jobs', visitedAt: 123 }])
  })
})
