import assert from 'node:assert/strict'
import { describe, it } from 'node:test'

import {
  navigationGroups,
  navigationItemBySection,
  workspaceSectionGroups,
  workspaceSectionLabels,
  type WorkspaceSection,
} from './navigationConfig.ts'
import { isRecentNavigationEntry } from './recentNavigation.ts'
import {
  getWorkspaceHref,
  getWorkspaceRoute,
  getWorkspaceSectionFromSearch,
  isWorkspaceSection,
} from './workspaceLocation.ts'

/**
 * 新增一个 WorkspaceSection 需要改十个地方，其中六个编译器完全不管。
 *
 * 这些用例把那六个静默改点变成硬失败。它们值得单独存在，是因为漏改的表现
 * 全是「静默」：`?section=x` 静默回落 dashboard、最近访问记录静默被过滤、
 * 深链静默 notFound，而最狠的一个是 RecentNavigationPanel 读到 undefined
 * 直接把整个 Shell 打白——那个面板渲染在 AppErrorBoundary 之外。
 */

const sections = Object.keys(workspaceSectionLabels) as WorkspaceSection[]

describe('workspace section wiring', () => {
  it('covers every section in both label maps', () => {
    for (const section of sections) {
      assert.ok(workspaceSectionLabels[section], `${section} 缺少标签`)
      assert.ok(workspaceSectionGroups[section], `${section} 缺少分组`)
    }
  })

  it('gives every section a canonical href that parses back to itself', () => {
    for (const section of sections) {
      const href = getWorkspaceHref(section)
      assert.ok(href, `${section} 缺少 href`)
      assert.equal(
        getWorkspaceRoute(href).section,
        section,
        `${href} 解析不回 ${section}`,
      )
      assert.notEqual(
        getWorkspaceRoute(href).isNotFound,
        true,
        `${href} 落到了 notFound`,
      )
    }
  })

  it('keeps every section in the legacy ?section= whitelist', () => {
    for (const section of sections) {
      assert.ok(isWorkspaceSection(section), `${section} 不在 legacy 白名单里`)
      assert.equal(
        getWorkspaceSectionFromSearch(`?section=${section}`),
        section,
        `?section=${section} 静默回落了`,
      )
    }
  })

  it('keeps every section readable back out of the recent-navigation store', () => {
    for (const section of sections) {
      assert.ok(
        isRecentNavigationEntry({ section, visitedAt: 1 }),
        `${section} 会被最近访问记录静默丢掉`,
      )
    }
  })

  /*
   * navigationItemBySection 用 `as Record<WorkspaceSection, …>` 对类型系统宣称
   * 全覆盖，实际只收 status === 'available' 的条目。任何进了联合类型却还是
   * 'planned' 的 section，在这张表里类型上存在、运行时是 undefined。
   */
  it('has a real navigation item for every available section', () => {
    const declared = new Set(
      navigationGroups
        .flatMap((group) => group.items)
        .filter((item) => item.status === 'available' && item.section)
        .map((item) => item.section as WorkspaceSection),
    )
    for (const section of declared) {
      assert.ok(
        navigationItemBySection[section],
        `${section} 在 navigationItemBySection 里是 undefined`,
      )
    }
  })

  it('keeps the removed talent-library page out of navigation and maps old URLs', () => {
    assert.equal(
      navigationGroups
        .flatMap((group) => group.items)
        .some((item) => item.id === 'talent'),
      false,
    )
    assert.equal(getWorkspaceRoute('/app/talent').section, 'resumes')
    assert.equal(workspaceSectionLabels.resumes, '人才库')
  })

  it('keeps the removed emerging-jobs page out of navigation and routing', () => {
    assert.equal(
      navigationGroups
        .flatMap((group) => group.items)
        .some((item) => item.id === 'emerging-jobs'),
      false,
    )
    assert.equal(
      getWorkspaceRoute('/app/insights/emerging-jobs').isNotFound,
      true,
    )
    assert.equal(
      isRecentNavigationEntry({ section: 'emerging-jobs', visitedAt: 1 }),
      false,
    )
  })
})
