import type {
  CurrentUser,
  WorkspaceAccessItem,
} from '../../features/auth/api'
import { UserMenu } from '../../features/auth/UserMenu'
import { OrganizationWorkspaceSwitcher } from '../../features/organizations/OrganizationWorkspaceSwitcher.tsx'
import { useLanguagePreference } from '../../features/settings/useLanguagePreference'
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
  /**
   * 是否由侧栏的用户菜单消费 SSO 绑定回调。侧栏在 <960px 被 CSS 隐藏，那时回调
   * 归顶栏那个菜单，否则绑定结果会渲染进一个看不见的组件。
   */
  handleSSOBindingCallback?: boolean
  user: CurrentUser
  currentWorkspace: WorkspaceAccessItem
  switchingWorkspaceId: string | null
  isLogoutPending: boolean
  isNavigationOpen: boolean
  onSelectSection: (section: WorkspaceSection) => void
  onSwitchWorkspace: (workspaceId: string) => Promise<void>
  onWorkspacesChanged: () => void | Promise<void>
  onLogout: () => Promise<void>
}

const groupLabelsEn: Record<string, string> = {
  'job-workflow': 'Job workflow',
  'candidate-workflow': 'Candidate workflow',
  governance: 'Standards and governance',
  'agent-capability': 'Collaboration',
  'workspace-utility': 'Workspace',
}

const itemLabelsEn: Record<string, string> = {
  dashboard: 'Workspace overview',
  agent: 'Agent workspace',
  'data-sources': 'Data sources',
  imports: 'Import runs',
  jobs: 'Job catalog',
  graphs: 'Capability graphs',
  parse: 'Resume parsing',
  matching: 'Job matching',
  resumes: 'Talent pool',
  fields: 'Domain dictionary',
  skills: 'Skills catalog',
  'discovery-records': 'Discovery records',
  'extraction-runs': 'Extraction runs',
  evaluation: 'Evaluation',
  audit: 'Audit log',
  settings: 'Workspace admin',
}

function RailItem({
  activeSection,
  english,
  item,
  onSelectSection,
}: {
  activeSection: WorkspaceSection
  english: boolean
  item: NavigationItem
  onSelectSection: (section: WorkspaceSection) => void
}) {
  const isActive = item.section === activeSection
  const isFeatured = item.section === 'agent'

  return (
    <button
      type="button"
      className={`workspace-navigation__item${isActive ? ' is-active' : ''}${isFeatured ? ' is-featured' : ''}`}
      aria-current={isActive ? 'page' : undefined}
      disabled={item.status !== 'available' || !item.section}
      onClick={() => item.section && onSelectSection(item.section)}
    >
      <span className="workspace-navigation__item-icon" aria-hidden="true">
        <NavigationIcon name={item.icon} />
      </span>
      <span className="workspace-navigation__item-label">
        {english ? (itemLabelsEn[item.id] ?? item.label) : item.label}
      </span>
      {item.badge && (
        <span className="workspace-navigation__item-badge">{item.badge}</span>
      )}
    </button>
  )
}

function RailGroup({
  activeSection,
  english,
  group,
  onSelectSection,
}: {
  activeSection: WorkspaceSection
  english: boolean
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
      {group.label && !group.pinned && (
        <h2>{english ? (groupLabelsEn[group.id] ?? group.label) : group.label}</h2>
      )}
      <div className="workspace-navigation__items">
        {group.items.map((item) => (
          <RailItem
            key={item.id}
            activeSection={activeSection}
            english={english}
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
  handleSSOBindingCallback,
  user,
  currentWorkspace,
  switchingWorkspaceId,
  isLogoutPending,
  isNavigationOpen,
  onSelectSection,
  onSwitchWorkspace,
  onWorkspacesChanged,
  onLogout,
}: WorkspaceRailProps) {
  const english = useLanguagePreference() === 'en-US'
  const visibleGroups = getNavigationGroupsForRole(
    currentWorkspace.role,
    undefined,
    { reviewerCanRunAgent: currentWorkspace.reviewer_can_run_agent },
  )
  const pinnedGroups = visibleGroups.filter((group) => group.pinned)
  const mainGroups = visibleGroups.filter(
    (group) => !group.pinned && group.placement !== 'utility',
  )
  /* 工作区管理是团队作用域，放在主导航底部；个人设置只留在账号菜单。 */
  const utilityGroups = visibleGroups.filter(
    (group) => !group.pinned && group.placement === 'utility',
  )

  return (
    <aside
      className="workspace-navigation"
      aria-label={english ? 'Workspace navigation' : '工作区主导航'}
      aria-hidden={isNavigationOpen || undefined}
      inert={isNavigationOpen || undefined}
    >
      <OrganizationWorkspaceSwitcher
        currentWorkspace={currentWorkspace}
        switchingWorkspaceId={switchingWorkspaceId}
        onSwitchWorkspace={onSwitchWorkspace}
        onWorkspacesChanged={onWorkspacesChanged}
      />

      {pinnedGroups.length > 0 && (
        <nav
          className="workspace-navigation__pinned"
          aria-label={english ? 'Pinned destinations' : '常驻入口'}
        >
          {pinnedGroups.map((group) => (
            <RailGroup
              key={group.id}
              activeSection={activeSection}
              english={english}
              group={group}
              onSelectSection={onSelectSection}
            />
          ))}
        </nav>
      )}

      <nav
        className="workspace-navigation__primary"
        aria-label={english ? 'Object workflows' : '对象工作流'}
      >
        {mainGroups.map((group) => (
          <RailGroup
            key={group.id}
            activeSection={activeSection}
            english={english}
            group={group}
            onSelectSection={onSelectSection}
          />
        ))}
      </nav>

      {utilityGroups.length > 0 && (
        <nav
          className="workspace-navigation__utility"
          aria-label={english ? 'Workspace configuration' : '工作区配置'}
        >
          {utilityGroups.map((group) => (
            <RailGroup
              key={group.id}
              activeSection={activeSection}
              english={english}
              group={group}
              onSelectSection={onSelectSection}
            />
          ))}
        </nav>
      )}

      <div className="workspace-navigation__footer">
        <UserMenu
          placement="rail"
          handleSSOBindingCallback={handleSSOBindingCallback}
          user={user}
          isLogoutPending={isLogoutPending}
          onLogout={onLogout}
          onOpenSettings={() => onSelectSection('preferences')}
        />
      </div>
    </aside>
  )
}
