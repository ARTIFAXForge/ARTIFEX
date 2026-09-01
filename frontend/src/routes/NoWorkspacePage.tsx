import { lazy, useEffect, useState } from 'react'
import { Building2, Plus, RefreshCw, Settings } from 'lucide-react'
import { ThemeToggle } from '../components/shell/ThemeToggle'
import { useAuth } from '../features/auth/authContext'
import { UserMenu } from '../features/auth/UserMenu'
import { CreateWorkspaceDrawer } from '../features/organizations/CreateWorkspaceDrawer'
import { CreateOrganizationModal } from '../features/organizations/CreateOrganizationModal'
import { getOrganizations } from '../features/organizations/api'
import { OrganizationSettingsModal } from '../features/organizations/OrganizationSettingsModal'
import type { OrganizationSummary } from '../features/organizations/types'
import { useUiLanguage } from '../i18n/uiLanguage'

const AuthLoadingPage = lazy(() => import('../features/auth/LoginPage').then((module) => ({ default: module.AuthLoadingPage })))

type OrganizationLoadState =
  | { status: 'loading' }
  | { status: 'error'; message: string }
  | { status: 'success'; data: OrganizationSummary[] }

const organizationRoleLabels = {
  owner: ['所有者', 'Owner'],
  admin: ['管理员', 'Administrator'],
  member: ['成员', 'Member'],
} as const

export default function NoWorkspacePage() {
  const { text } = useUiLanguage()
  const { user, isLogoutPending, switchWorkspace, logout, retry } = useAuth()
  const [isRefreshing, setIsRefreshing] = useState(false)
  const [organizationsState, setOrganizationsState] = useState<OrganizationLoadState>({ status: 'loading' })
  const [organizationsVersion, setOrganizationsVersion] = useState(0)
  const [createInOrganization, setCreateInOrganization] = useState<OrganizationSummary | null>(null)
  const [createOrganizationOpen, setCreateOrganizationOpen] = useState(false)
  const [settingsOrganization, setSettingsOrganization] = useState<OrganizationSummary | null>(null)

  useEffect(() => {
    const controller = new AbortController()
    void getOrganizations(controller.signal)
      .then((organizations) => {
        if (!controller.signal.aborted) {
          setOrganizationsState({ status: 'success', data: organizations })
        }
      })
      .catch((error: unknown) => {
        if (!controller.signal.aborted) {
          setOrganizationsState({
            status: 'error',
            message: error instanceof Error ? error.message : text('组织列表暂时无法加载。', 'Organizations could not be loaded.'),
          })
        }
      })
    return () => controller.abort()
  }, [organizationsVersion, text])

  if (!user) return <AuthLoadingPage />

  async function refreshWorkspaceAccess() {
    if (isRefreshing) return
    setIsRefreshing(true)
    try {
      await retry()
      setOrganizationsState({ status: 'loading' })
      setOrganizationsVersion((current) => current + 1)
    } finally {
      setIsRefreshing(false)
    }
  }

  const organizations = organizationsState.status === 'success' ? organizationsState.data : []

  return (
    <div className="app-shell app-shell--workbench">
      <header className="app-topbar">
        <a className="app-brand app-brand__home" href="/" aria-label={text('返回 ARTIFEX 首页', 'Back to ARTIFEX home')}>
          <span className="app-brand__name">ARTIFEX</span>
        </a>
        <div className="app-topbar__meta">
          <ThemeToggle />
          <UserMenu user={user} isLogoutPending={isLogoutPending} onLogout={logout} />
        </div>
      </header>
      <main className="auth-empty-workspace">
        <div className="auth-empty-workspace__content">
          <span className="auth-empty-workspace__icon" aria-hidden="true">
            <Building2 size={24} strokeWidth={1.7} />
          </span>
          <p className="auth-empty-workspace__eyebrow">{text('工作区权限', 'Workspace access')}</p>
          <h1>{text('当前没有可访问的工作区', 'No accessible workspaces')}</h1>
          <p className="auth-empty-workspace__description">
            {text(
              '账号可以先加入 Organization，再由所有者或管理员创建并分配工作区权限。这里仅展示你可访问的工作区，不代表 Organization 内没有其他工作区。',
              'You can belong to an Organization without having workspace access. Only workspaces you can access are shown here; the Organization may contain others.',
            )}
          </p>

          {organizationsState.status === 'loading' && (
            <p className="auth-empty-workspace__loading" role="status">
              {text('正在检查 Organization…', 'Checking Organizations…')}
            </p>
          )}

          {organizationsState.status === 'error' && (
            <div className="auth-empty-workspace__load-error" role="alert">
              <span>{organizationsState.message}</span>
              <button
                type="button"
                onClick={() => {
                  setOrganizationsState({ status: 'loading' })
                  setOrganizationsVersion((current) => current + 1)
                }}
              >
                {text('重试', 'Retry')}
              </button>
            </div>
          )}

          {organizationsState.status === 'success' && organizations.length === 0 && (
            <p className="auth-empty-workspace__empty-organization">
              {text(
                '你还没有加入任何 Organization。先创建组织，再按需添加第一个工作区。',
                'You have not joined an Organization yet. Create one first, then add a workspace when needed.',
              )}
            </p>
          )}

          {organizations.length > 0 && (
            <div className="auth-empty-workspace__organizations" aria-label={text('已加入的组织', 'Organizations you belong to')}>
              {organizations.map((organization) => {
                const roleLabel = organizationRoleLabels[organization.role]
                return (
                  <article className="auth-empty-workspace__organization" key={organization.organization_id}>
                    <div>
                      <strong>{organization.name}</strong>
                      <span>{text(roleLabel[0], roleLabel[1])}</span>
                    </div>
                    <div className="auth-empty-workspace__organization-actions">
                      <button
                        className="auth-empty-workspace__organization-settings"
                        type="button"
                        aria-label={text(`管理 Organization ${organization.name}`, `Manage organization ${organization.name}`)}
                        title={text('Organization 设置', 'Organization settings')}
                        onClick={() => setSettingsOrganization(organization)}
                      >
                        <Settings size={15} aria-hidden="true" />
                      </button>
                      {organization.can_create_workspace ? (
                        <button
                          className="auth-empty-workspace__create-workspace"
                          type="button"
                          onClick={() => setCreateInOrganization(organization)}
                        >
                          <Plus size={15} aria-hidden="true" />
                          {text('新建工作区', 'New workspace')}
                        </button>
                      ) : (
                        <p>{text('请联系 Organization 所有者或管理员分配工作区权限。', 'Ask an Organization owner or administrator for workspace access.')}</p>
                      )}
                    </div>
                  </article>
                )
              })}
            </div>
          )}

          {organizationsState.status === 'success' && (
            <button
              className="auth-empty-workspace__create-organization"
              type="button"
              onClick={() => setCreateOrganizationOpen(true)}
            >
              <Building2 size={16} aria-hidden="true" />
              {text('新建 Organization', 'New organization')}
            </button>
          )}

          <p className="auth-empty-workspace__alternative">{text('已有管理员为你分配了权限？', 'Already granted access by an administrator?')}</p>
          <button
            className="auth-empty-workspace__refresh"
            type="button"
            disabled={isRefreshing}
            onClick={() => void refreshWorkspaceAccess()}
          >
            <RefreshCw className={isRefreshing ? 'auth-empty-workspace__spinner' : undefined} size={16} aria-hidden="true" />
            {isRefreshing ? text('正在检查…', 'Checking…') : text('重新检查权限', 'Check access again')}
          </button>
        </div>
      </main>

      {createInOrganization && (
        <CreateWorkspaceDrawer
          organizationId={createInOrganization.organization_id}
          organizationName={createInOrganization.name}
          onClose={() => setCreateInOrganization(null)}
          onEnterWorkspace={switchWorkspace}
        />
      )}

      {createOrganizationOpen && (
        <CreateOrganizationModal
          onClose={() => setCreateOrganizationOpen(false)}
          onOrganizationCreated={(organization) => {
            setOrganizationsState((current) => {
              if (current.status !== 'success') return current
              return { status: 'success', data: [...current.data, organization] }
            })
          }}
          onEnterWorkspace={switchWorkspace}
        />
      )}

      {settingsOrganization && (
        <OrganizationSettingsModal
          organization={settingsOrganization}
          onClose={() => setSettingsOrganization(null)}
          onOrganizationChanged={(organization) => {
            setOrganizationsState((current) => {
              if (current.status !== 'success') return current
              return {
                status: 'success',
                data: organization
                  ? current.data.map((entry) => entry.organization_id === organization.organization_id ? organization : entry)
                  : current.data.filter((entry) => entry.organization_id !== settingsOrganization.organization_id),
              }
            })
          }}
        />
      )}
    </div>
  )
}
