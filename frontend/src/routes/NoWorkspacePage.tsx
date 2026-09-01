import { lazy, useState } from 'react'
import { Building2, RefreshCw } from 'lucide-react'
import { ThemeToggle } from '../components/shell/ThemeToggle'
import { CreateOrganizationForm } from '../features/auth/CreateOrganizationForm'
import { useAuth } from '../features/auth/authContext'
import { UserMenu } from '../features/auth/UserMenu'
import { useUiLanguage } from '../i18n/uiLanguage'

const AuthLoadingPage = lazy(() => import('../features/auth/LoginPage').then((module) => ({ default: module.AuthLoadingPage })))

export default function NoWorkspacePage() {
  const { text } = useUiLanguage()
  const {
    user,
    currentWorkspace,
    switchingWorkspaceId,
    isLogoutPending,
    switchWorkspace,
    logout,
    retry,
  } = useAuth()
  const [isRefreshing, setIsRefreshing] = useState(false)

  if (!user) return <AuthLoadingPage />

  async function refreshWorkspaceAccess() {
    if (isRefreshing) return
    setIsRefreshing(true)
    try {
      await retry()
    } finally {
      setIsRefreshing(false)
    }
  }

  return (
    <div className="app-shell app-shell--workbench">
      <header className="app-topbar">
        <a className="app-brand app-brand__home" href="/" aria-label={text('返回 ARTIFEX 首页', 'Back to ARTIFEX home')}>
          <span className="app-brand__name">ARTIFEX</span>
        </a>
        <div className="app-topbar__meta">
          <ThemeToggle />
          <UserMenu
            user={user}
            currentWorkspace={currentWorkspace}
            switchingWorkspaceId={switchingWorkspaceId}
            isLogoutPending={isLogoutPending}
            onSwitchWorkspace={switchWorkspace}
            onLogout={logout}
          />
        </div>
      </header>
      <main className="auth-empty-workspace">
        <div className="auth-empty-workspace__content">
          <span className="auth-empty-workspace__icon" aria-hidden="true">
            <Building2 size={24} strokeWidth={1.7} />
          </span>
          <p className="auth-empty-workspace__eyebrow">{text('工作区权限', 'Workspace access')}</p>
          <h1>{text('账号已登录，暂未加入工作区', 'Signed in, but no workspace access yet')}</h1>
          <p className="auth-empty-workspace__description">
            {text('你可以创建一个新组织并成为首个工作区的所有者；如果应当加入已有组织，也可以等待管理员邀请或分配权限。', 'Create an organization and own its first workspace, or wait for an administrator to invite you to an existing organization.')}
          </p>
          <CreateOrganizationForm
            onCreated={() => {
              void retry()
            }}
          />
          <p className="auth-empty-workspace__alternative">{text('已有组织为你分配了权限？', 'Already granted access by an organization?')}</p>
          <button
            className="auth-empty-workspace__refresh"
            type="button"
            disabled={isRefreshing}
            onClick={() => void refreshWorkspaceAccess()}
          >
            <RefreshCw
              className={isRefreshing ? 'auth-empty-workspace__spinner' : undefined}
              size={16}
              aria-hidden="true"
            />
            {isRefreshing ? text('正在检查…', 'Checking…') : text('重新检查权限', 'Check access again')}
          </button>
        </div>
      </main>
    </div>
  )
}
