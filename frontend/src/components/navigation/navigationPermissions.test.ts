import assert from 'node:assert/strict'
import { describe, it } from 'node:test'

import type { WorkspaceRole } from '../../features/auth/api.ts'
import { workspaceRoles } from '../../features/auth/permissions.ts'
import {
  availableNavigationItems,
  canRoleReachSection,
  getNavigationGroupsForRole,
  navigationItemBySection,
  type WorkspaceSection,
} from './navigationConfig.ts'

function sectionsFor(role: WorkspaceRole): WorkspaceSection[] {
  return getNavigationGroupsForRole(role)
    .flatMap((group) => group.items)
    .map((item) => item.section)
    .filter((section): section is WorkspaceSection => section !== undefined)
}

describe('navigation permission gating', () => {
  it('keeps every gated section reachable by owner', () => {
    const ownerSections = sectionsFor('owner')
    for (const item of availableNavigationItems) {
      assert.ok(
        ownerSections.includes(item.section),
        `owner 应当可以进入 ${item.section}`,
      )
    }
  })

  it('hides audit from every role except owner and admin', () => {
    for (const role of workspaceRoles) {
      const expected = role === 'owner' || role === 'admin'
      assert.equal(
        sectionsFor(role).includes('audit'),
        expected,
        `${role} 的审计可见性不正确`,
      )
      assert.equal(canRoleReachSection(role, 'audit'), expected, role)
    }
  })

  it('hides resumes from roles without data.manage', () => {
    for (const role of workspaceRoles) {
      const expected =
        role === 'owner' || role === 'admin' || role === 'data_manager'
      assert.equal(canRoleReachSection(role, 'resumes'), expected, role)
    }
  })

  it('hides matching from viewer only', () => {
    for (const role of workspaceRoles) {
      assert.equal(
        canRoleReachSection(role, 'matching'),
        role !== 'viewer',
        role,
      )
    }
  })

  it('leaves ungated sections reachable by every role', () => {
    const ungated = availableNavigationItems
      .filter((item) => item.permission === undefined)
      .map((item) => item.section)

    assert.ok(ungated.length > 0, '应当存在所有角色都能读取的区域')
    for (const role of workspaceRoles) {
      for (const section of ungated) {
        assert.equal(canRoleReachSection(role, section), true, `${role}/${section}`)
      }
    }
  })

  it('drops groups that end up empty for a role', () => {
    // Only analysis-and-improvement holds matching, so a viewer loses the group.
    const viewerGroups = getNavigationGroupsForRole('viewer').map(
      (group) => group.id,
    )
    assert.ok(!viewerGroups.includes('analysis'))
    assert.ok(getNavigationGroupsForRole('analyst').map((g) => g.id).includes('analysis'))
  })

  it('denies every gated section when no workspace is selected', () => {
    for (const item of availableNavigationItems) {
      const expected = item.permission === undefined
      assert.equal(canRoleReachSection(null, item.section), expected, item.section)
    }
  })

  it('records a permission for each gated section in the lookup table', () => {
    assert.equal(navigationItemBySection.audit.permission, 'audit.read')
    assert.equal(navigationItemBySection.resumes.permission, 'data.manage')
    assert.equal(navigationItemBySection.matching.permission, 'analysis.run')
    assert.equal(navigationItemBySection.dashboard.permission, undefined)
  })
})
