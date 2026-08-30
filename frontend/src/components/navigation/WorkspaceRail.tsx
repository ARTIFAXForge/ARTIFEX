import type {
  CurrentUser,
  WorkspaceAccessItem,
} from '../../features/auth/api'
import { UserMenu } from '../../features/auth/UserMenu'
import { NavigationIcon } from './NavigationIcon'
import {
  getNavigationGroupsForRole,
  type NavigationGroup,
  type NavigationItem,
  type WorkspaceSection,
} from './navigationConfig'
import './WorkspaceRail.css'

type WorkspaceRailProps = {
  activeSection: WorkspaceSection
  user: CurrentUser
  currentWorkspace: WorkspaceAccessItem
  switchingWorkspaceId: string | null
  isLogoutPending: boolean
  isNavigationOpen: boolean
  onSelectSection: (section: WorkspaceSection) => void
  onSwitchWorkspace: (workspaceId: string) => Promise<void>
  onLogout: () => Promise<void>
}

function RailItem({
  activeSection,
  item,
  onSelectSection,
}: {
  activeSection: WorkspaceSection
  item: NavigationItem
  onSelectSection: (section: WorkspaceSection) => void
}) {
  const isActive = item.section === activeSection

  return (
    <button
      type="button"
      className={`workspace-navigation__item${isActive ? ' is-active' : ''}`}
      aria-current={isActive ? 'page' : undefined}
      disabled={item.status !== 'available' || !item.section}
      onClick={() => item.section && onSelectSection(item.section)}
    >
      <span className="workspace-navigation__item-icon" aria-hidden="true">
        <NavigationIcon name={item.icon} />
      </span>
      <span className="workspace-navigation__item-label">{item.label}</span>
      {item.badge && (
        <span className="workspace-navigation__item-badge">{item.badge}</span>
      )}
    </button>
  )
}

function RailGroup({
  activeSection,
  group,
  onSelectSection,
}: {
  activeSection: WorkspaceSection
  group: NavigationGroup
  onSelectSection: (section: WorkspaceSection) => void
}) {
  const containsActiveSection = group.items.some(
    (item) => item.section === activeSection,
  )

  return (
    <section
      className={`workspace-navigation__group${containsActiveSection ? ' is-current-group' : ''}${group.pinned ? ' is-pinned' : ''}`}
    >
      {group.label && !group.pinned && <h2>{group.label}</h2>}
      <div className="workspace-navigation__items">
        {group.items.map((item) => (
          <RailItem
            key={item.id}
            activeSection={activeSection}
            item={item}
            onSelectSection={onSelectSection}
          />
        ))}
      </div>
    </section>
  )
}

export function WorkspaceRail({
  activeSection,
  user,
  currentWorkspace,
  switchingWorkspaceId,
  isLogoutPending,
  isNavigationOpen,
  onSelectSection,
  onSwitchWorkspace,
  onLogout,
}: WorkspaceRailProps) {
  const visibleGroups = getNavigationGroupsForRole(currentWorkspace.role)
  const pinnedGroups = visibleGroups.filter((group) => group.pinned)
  const mainGroups = visibleGroups.filter(
    (group) => !group.pinned && group.placement !== 'utility',
  )
  /*
   * utility 组以前被这里过滤掉却没有任何地方渲染它——「设置」只存在于配置里，
   * 侧栏上根本长不出来。它落在账号卡片正上方：跟对象工作流分开，又不用去
   * 头像菜单里翻。
   */
  const utilityGroups = visibleGroups.filter(
    (group) => !group.pinned && group.placement === 'utility',
  )

  return (
    <aside
      className="workspace-navigation"
      aria-label="工作区主导航"
      aria-hidden={isNavigationOpen || undefined}
      inert={isNavigationOpen || undefined}
    >
      <div className="workspace-navigation__identity">
        <span className="workspace-navigation__mark" aria-hidden="true">
          <img src="/artifex-hammer-mark-transparent.png" alt="" />
        </span>
        <span className="workspace-navigation__workspace">
          <strong>{currentWorkspace.workspace_name}</strong>
          <small>{currentWorkspace.organization_name}</small>
        </span>
      </div>

      {pinnedGroups.length > 0 && (
        <nav className="workspace-navigation__pinned" aria-label="常驻入口">
          {pinnedGroups.map((group) => (
            <RailGroup
              key={group.id}
              activeSection={activeSection}
              group={group}
              onSelectSection={onSelectSection}
            />
          ))}
        </nav>
      )}

      <nav className="workspace-navigation__primary" aria-label="对象工作流">
        {mainGroups.map((group) => (
          <RailGroup
            key={group.id}
            activeSection={activeSection}
            group={group}
            onSelectSection={onSelectSection}
          />
        ))}
      </nav>

      {utilityGroups.length > 0 && (
        <nav className="workspace-navigation__utility" aria-label="工作区配置">
          {utilityGroups.map((group) => (
            <RailGroup
              key={group.id}
              activeSection={activeSection}
              group={group}
              onSelectSection={onSelectSection}
            />
          ))}
        </nav>
      )}

      <div className="workspace-navigation__footer">
        <UserMenu
          placement="rail"
          user={user}
          currentWorkspace={currentWorkspace}
          switchingWorkspaceId={switchingWorkspaceId}
          isLogoutPending={isLogoutPending}
          onSwitchWorkspace={onSwitchWorkspace}
          onLogout={onLogout}
          onOpenSettings={() => onSelectSection('settings')}
        />
      </div>
    </aside>
  )
}
