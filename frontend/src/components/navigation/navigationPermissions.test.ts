import assert from 'node:assert/strict'
import { describe, it } from 'node:test'

import type { WorkspaceRole } from '../../features/auth/api.ts'
import { workspaceRoles } from '../../features/auth/permissions.ts'
import {
  availableNavigationItems,
  canRoleReachSection,
  getModeForSection,
  getModelessNavigationGroups,
  getNavigationGroupsForMode,
  getNavigationGroupsForRole,
  navigationGroups,
  navigationItemBySection,
  navigationModes,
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

  /*
   * 顶层二分把导航切成两个标签页，所以「某个区域解析出的模式必须真的包含它」
   * 是硬约束：一旦不成立，深链进来时当前项会藏在另一个标签页里，界面看起来
   * 像什么都没选中。
   */
  it('resolves every moded section to a mode that actually lists it', () => {
    const modedSections = getNavigationGroupsForRole('owner')
      .filter((group) => group.label !== undefined)
      .flatMap((group) => group.items)
      .flatMap((item) => (item.section ? [item.section] : []))

    for (const section of modedSections) {
      const mode = getModeForSection(section)
      const listed = getNavigationGroupsForMode(navigationGroups, mode)
        .flatMap((group) => group.items)
        .map((entry) => entry.section)

      assert.ok(listed.includes(section), `${section} → ${mode}`)
    }
  })

  it('splits every labelled group into exactly one mode', () => {
    const grouped = navigationModes.flatMap((mode) => mode.groupIds)
    const labelled = navigationGroups
      .filter((group) => group.label !== undefined)
      .map((group) => group.id)

    assert.deepEqual([...grouped].sort(), [...labelled].sort())
    assert.equal(new Set(grouped).size, grouped.length, '分组不能同时属于两个模式')
  })

  /*
   * 任务工作台是两类工作共同的入口，渲染在模式切换器之上。它一旦被划进某个
   * 模式，切到另一侧就会消失——而那是任何时候都要能点到的地方。
   */
  it('keeps the shared entry outside both modes', () => {
    const modeless = getModelessNavigationGroups(navigationGroups)

    assert.deepEqual(
      modeless.flatMap((group) => group.items).map((item) => item.section),
      ['dashboard'],
    )
    for (const group of modeless) {
      assert.equal(group.label, undefined, `${group.id} 不应有分组头`)
    }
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
    assert.equal(navigationItemBySection.dashboard.permission, undefined)
  })
})
