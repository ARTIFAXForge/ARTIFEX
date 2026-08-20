import { lazy, useState } from 'react'
import { Building2, RefreshCw } from 'lucide-react'
import { ThemeToggle } from '../components/shell/ThemeToggle'
import { CreateOrganizationForm } from '../features/auth/CreateOrganizationForm'
import { useAuth } from '../features/auth/authContext'
import { UserMenu } from '../features/auth/UserMenu'

const AuthLoadingPage = lazy(() => import('../features/auth/LoginPage').then((module) => ({ default: module.AuthLoadingPage })))

export default function NoWorkspacePage() {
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
        <a className="app-brand app-brand__home" href="/" aria-label="返回 ARTIFEX 首页">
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
          <p className="auth-empty-workspace__eyebrow">工作区权限</p>
          <h1>账号已登录，暂未加入工作区</h1>
          <p className="auth-empty-workspace__description">
            你可以创建一个新组织并成为首个工作区的所有者；如果应当加入已有组织，也可以等待管理员邀请或分配权限。
          </p>
          <CreateOrganizationForm
            onCreated={() => {
              void retry()
            }}
          />
          <p className="auth-empty-workspace__alternative">已有组织为你分配了权限？</p>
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
            {isRefreshing ? '正在检查…' : '重新检查权限'}
          </button>
        </div>
      </main>
    </div>
  )
}
