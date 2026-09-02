import assert from 'node:assert/strict'
import { describe, it } from 'node:test'

import type { WorkspaceRole } from '../../features/auth/api.ts'
import { workspaceRoles } from '../../features/auth/permissions.ts'
import {
  availableNavigationItems,
  canRoleReachSection,
  getNavigationGroupsForRole,
  navigationGroups,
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
    /*
     * 真实配置里每个分组都至少有一条不受权限限制的入口，所以「整组被清空」
     * 这条分支要用合成数据来验：一个只放受限入口的组，对读不到它的角色应当
     * 整组消失，而不是留一个空标题。
     */
    const groups = getNavigationGroupsForRole('viewer', [
      {
        id: 'gated-only',
        label: '只有受限入口',
        items: [navigationItemBySection.matching],
      },
      {
        id: 'open',
        label: '公开入口',
        items: [navigationItemBySection.dashboard],
      },
    ])

    assert.deepEqual(groups.map((group) => group.id), ['open'])
  })

  it('keeps the overview first and exposes all object groups at once', () => {
    assert.equal(navigationGroups[0].id, 'overview')
    assert.deepEqual(
      navigationGroups[0].items.map((item) => item.section),
      ['dashboard'],
    )
    assert.deepEqual(
      navigationGroups
        .filter((group) => group.placement !== 'utility')
        .map((group) => group.id),
      [
        'overview',
        'job-workflow',
        'candidate-workflow',
        'governance',
        'agent-capability',
      ],
    )
  })

  it('keeps Agent separate, pinned and permission-gated', () => {
    assert.equal(
      navigationGroups.find((group) => group.id === 'agent-capability')?.pinned,
      true,
    )
    assert.equal(navigationItemBySection.agent.permission, 'agent.run')
    // 能力边界由 Agent 页自身说明，侧栏条目不挂角标。
    assert.equal(navigationItemBySection.agent.badge, undefined)
    for (const role of workspaceRoles) {
      const expected = ['owner', 'admin', 'data_manager', 'analyst'].includes(role)
      assert.equal(canRoleReachSection(role, 'agent'), expected, role)
    }
  })

  it('shows Agent to a reviewer only when the workspace enables the exception', () => {
    const disabledSections = getNavigationGroupsForRole('reviewer')
      .flatMap((group) => group.items)
      .map((item) => item.section)
    const enabledSections = getNavigationGroupsForRole(
      'reviewer',
      undefined,
      { reviewerCanRunAgent: true },
    )
      .flatMap((group) => group.items)
      .map((item) => item.section)

    assert.ok(!disabledSections.includes('agent'))
    assert.ok(enabledSections.includes('agent'))
    assert.equal(
      canRoleReachSection('reviewer', 'agent', {
        reviewerCanRunAgent: true,
      }),
      true,
    )
  })

  it('hides matching from a role without analysis.run', () => {
    const sections = getNavigationGroupsForRole('viewer')
      .flatMap((group) => group.items)
      .map((item) => item.section)

    assert.ok(!sections.includes('matching'))
    assert.ok(sections.includes('dashboard'))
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
    assert.equal(navigationItemBySection.agent.permission, 'agent.run')
    assert.equal(navigationItemBySection['extraction-runs'].permission, 'catalog.read')
    assert.equal(navigationItemBySection['discovery-records'].permission, 'data.read')
    assert.equal(navigationItemBySection.dashboard.permission, undefined)
  })
})
