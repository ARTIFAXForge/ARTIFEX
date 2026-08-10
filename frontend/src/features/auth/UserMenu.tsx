import {
  useCallback,
  useEffect,
  useId,
  useRef,
  useState,
} from 'react'
import {
  Building2,
  Check,
  ChevronDown,
  KeyRound,
  LoaderCircle,
  LogOut,
} from 'lucide-react'

import type { CurrentUser, SSOProvider, WorkspaceAccessItem } from './api'
import { AccountSecurityPanel } from './AccountSecurityPanel'
import {
  consumeSSOBindingCallback,
  type AccountStorage,
  type SSOBindingFeedback,
} from './accountApi'
import './UserMenu.css'

export type UserMenuProps = {
  user: CurrentUser
  currentWorkspace: WorkspaceAccessItem | null
  switchingWorkspaceId: string | null
  isLogoutPending: boolean
  onSwitchWorkspace: (workspaceId: string) => Promise<void>
  onLogout: () => Promise<void>
}

const workspaceRoleLabels: Partial<
  Record<WorkspaceAccessItem['role'], string>
> = {
  owner: '所有者',
  admin: '管理员',
  data_manager: '数据管理员',
  reviewer: '审核员',
  analyst: '分析员',
  viewer: '查看者',
}

function getRoleLabel(role: WorkspaceAccessItem['role']) {
  return workspaceRoleLabels[role] ?? role
}

function getDisplayName(user: CurrentUser) {
  return user.display_name.trim() || user.email?.trim() || 'ARTIFEX 用户'
}

function getUserInitial(user: CurrentUser) {
  const [initial] = Array.from(getDisplayName(user))
  return initial?.toLocaleUpperCase('zh-CN') ?? '用'
}

function getSessionStorage(): AccountStorage | null {
  try {
    return window.sessionStorage
  } catch {
    return null
  }
}

export function UserMenu({
  user,
  currentWorkspace,
  switchingWorkspaceId,
  isLogoutPending,
  onSwitchWorkspace,
  onLogout,
}: UserMenuProps) {
  const [isOpen, setIsOpen] = useState(false)
  const [isSecurityPanelOpen, setIsSecurityPanelOpen] = useState(false)
  const [bindingFeedback, setBindingFeedback] =
    useState<SSOBindingFeedback | null>(null)
  const [bindingVerificationProvider, setBindingVerificationProvider] =
    useState<SSOProvider | null>(null)
  const [actionError, setActionError] = useState<string | null>(null)
  const rootRef = useRef<HTMLDivElement>(null)
  const triggerRef = useRef<HTMLButtonElement>(null)
  const popoverRef = useRef<HTMLDivElement>(null)
  const popoverId = useId()
  const titleId = useId()
  const workspaceHeadingId = useId()
  const displayName = getDisplayName(user)
  const isActionPending = switchingWorkspaceId !== null || isLogoutPending

  useEffect(() => {
    const frame = window.requestAnimationFrame(() => {
      const callback = consumeSSOBindingCallback(
        window.location.search,
        getSessionStorage(),
      )
      if (!callback) return

      setBindingFeedback(callback.feedback)
      setBindingVerificationProvider(callback.verificationProvider)
      setIsOpen(false)
      setIsSecurityPanelOpen(true)

      try {
        window.history.replaceState(
          window.history.state,
          '',
          `${window.location.pathname}${callback.nextSearch}${window.location.hash}`,
        )
      } catch {
        // Callback parameters contain no credentials. If History is unavailable,
        // the consumed sessionStorage marker still prevents replaying an error.
      }
    })

    return () => window.cancelAnimationFrame(frame)
  }, [])

  const closeAndRestoreFocus = useCallback(() => {
    setIsOpen(false)
    window.requestAnimationFrame(() => triggerRef.current?.focus())
  }, [])

  useEffect(() => {
    if (!isOpen) return

    const frame = window.requestAnimationFrame(() => {
      const firstInteractive = popoverRef.current?.querySelector<HTMLElement>(
        'button:not([disabled]), [href], [tabindex]:not([tabindex="-1"])',
      )
      ;(firstInteractive ?? popoverRef.current)?.focus()
    })

    function handlePointerDown(event: PointerEvent) {
      if (
        event.target instanceof Node &&
        !rootRef.current?.contains(event.target)
      ) {
        setIsOpen(false)
      }
    }

    function handleKeyDown(event: KeyboardEvent) {
      if (event.key !== 'Escape') return
      event.preventDefault()
      closeAndRestoreFocus()
    }

    document.addEventListener('pointerdown', handlePointerDown)
    document.addEventListener('keydown', handleKeyDown)

    return () => {
      window.cancelAnimationFrame(frame)
      document.removeEventListener('pointerdown', handlePointerDown)
      document.removeEventListener('keydown', handleKeyDown)
    }
  }, [closeAndRestoreFocus, isOpen])

  async function handleWorkspaceSwitch(workspaceId: string) {
    if (
      isActionPending ||
      workspaceId === currentWorkspace?.workspace_id
    ) {
      return
    }

    setActionError(null)
    try {
      await onSwitchWorkspace(workspaceId)
      closeAndRestoreFocus()
    } catch {
      setActionError('无法切换工作区，请稍后重试。')
    }
  }

  async function handleLogout() {
    if (isActionPending) return

    setActionError(null)
    try {
      await onLogout()
      setIsOpen(false)
    } catch {
      setActionError('暂时无法退出登录，请稍后重试。')
    }
  }

  return (
    <div
      className="auth-user-menu"
      ref={rootRef}
      onBlur={(event) => {
        if (
          event.relatedTarget instanceof Node &&
          event.currentTarget.contains(event.relatedTarget)
        ) {
          return
        }
        setIsOpen(false)
      }}
    >
      <button
        ref={triggerRef}
        className="auth-user-menu__trigger"
        type="button"
        aria-label={`账号菜单：${displayName}，当前工作区：${currentWorkspace?.workspace_name ?? '未选择'}`}
        aria-haspopup="dialog"
        aria-expanded={isOpen}
        aria-controls={popoverId}
        onClick={() => {
          if (isOpen) {
            closeAndRestoreFocus()
            return
          }
          setActionError(null)
          setIsOpen(true)
        }}
      >
        <span className="auth-user-menu__avatar" aria-hidden="true">
          {getUserInitial(user)}
        </span>
        <span className="auth-user-menu__trigger-copy">
          <strong>{displayName}</strong>
          <small>{currentWorkspace?.workspace_name ?? '未选择工作区'}</small>
        </span>
        <ChevronDown
          className="auth-user-menu__chevron"
          aria-hidden="true"
          size={14}
          strokeWidth={1.8}
        />
      </button>

      {isOpen && (
        <div
          ref={popoverRef}
          id={popoverId}
          className="auth-user-menu__popover"
          role="dialog"
          aria-labelledby={titleId}
          aria-busy={isActionPending || undefined}
          tabIndex={-1}
        >
          <header className="auth-user-menu__account">
            <span className="auth-user-menu__avatar auth-user-menu__avatar--large" aria-hidden="true">
              {getUserInitial(user)}
            </span>
            <span>
              <strong id={titleId}>{displayName}</strong>
              <small>{user.email ?? '未提供邮箱'}</small>
            </span>
          </header>

          <dl className="auth-user-menu__summary">
            <div>
              <dt>组织</dt>
              <dd>
                <Building2 aria-hidden="true" size={14} strokeWidth={1.7} />
                <span>
                  {currentWorkspace?.organization_name ?? '暂无可访问的组织'}
                </span>
              </dd>
            </div>
            <div>
              <dt>角色</dt>
              <dd>
                {currentWorkspace
                  ? getRoleLabel(currentWorkspace.role)
                  : '—'}
              </dd>
            </div>
          </dl>

          <section
            className="auth-user-menu__workspaces"
            aria-labelledby={workspaceHeadingId}
          >
            <h3 id={workspaceHeadingId}>工作区</h3>
            {user.workspaces.length > 0 ? (
              <div className="auth-user-menu__workspace-list">
                {user.workspaces.map((workspace) => {
                  const isCurrent =
                    workspace.workspace_id === currentWorkspace?.workspace_id
                  const isSwitching =
                    workspace.workspace_id === switchingWorkspaceId

                  return (
                    <button
                      key={workspace.workspace_id}
                      className={`auth-user-menu__workspace${isCurrent ? ' is-current' : ''}`}
                      type="button"
                      aria-label={`${workspace.workspace_name}，${workspace.organization_name}，角色：${getRoleLabel(workspace.role)}${isCurrent ? '，当前工作区' : ''}`}
                      aria-pressed={isCurrent}
                      disabled={isCurrent || isActionPending}
                      onClick={() => {
                        void handleWorkspaceSwitch(workspace.workspace_id)
                      }}
                    >
                      <span className="auth-user-menu__workspace-state" aria-hidden="true">
                        {isSwitching ? (
                          <LoaderCircle className="auth-user-menu__spinner" size={16} />
                        ) : isCurrent ? (
                          <Check size={16} strokeWidth={2} />
                        ) : (
                          <span />
                        )}
                      </span>
                      <span className="auth-user-menu__workspace-copy">
                        <strong>{workspace.workspace_name}</strong>
                        <small>{workspace.organization_name}</small>
                      </span>
                      <span className="auth-user-menu__role">
                        {isSwitching ? '正在切换' : getRoleLabel(workspace.role)}
                      </span>
                    </button>
                  )
                })}
              </div>
            ) : (
              <p className="auth-user-menu__workspace-empty">
                当前账号暂无可访问的工作区。
              </p>
            )}
          </section>

          {actionError && (
            <p className="auth-user-menu__error" role="alert">
              {actionError}
            </p>
          )}

          <footer className="auth-user-menu__footer">
            <button
              className="auth-user-menu__security"
              type="button"
              aria-haspopup="dialog"
              disabled={isActionPending}
              onClick={() => {
                setIsOpen(false)
                setActionError(null)
                setBindingFeedback(null)
                setBindingVerificationProvider(null)
                setIsSecurityPanelOpen(true)
              }}
            >
              <KeyRound aria-hidden="true" size={16} strokeWidth={1.8} />
              <span>账号与登录方式</span>
            </button>
            <button
              className="auth-user-menu__logout"
              type="button"
              disabled={isActionPending}
              onClick={() => {
                void handleLogout()
              }}
            >
              {isLogoutPending ? (
                <LoaderCircle
                  className="auth-user-menu__spinner"
                  aria-hidden="true"
                  size={16}
                />
              ) : (
                <LogOut aria-hidden="true" size={16} strokeWidth={1.8} />
              )}
              <span>{isLogoutPending ? '正在退出…' : '退出登录'}</span>
            </button>
          </footer>
        </div>
      )}

      {isSecurityPanelOpen && (
        <AccountSecurityPanel
          callbackFeedback={bindingFeedback}
          callbackVerificationProvider={bindingVerificationProvider}
          onClose={() => {
            setIsSecurityPanelOpen(false)
            setBindingFeedback(null)
            setBindingVerificationProvider(null)
            window.requestAnimationFrame(() => triggerRef.current?.focus())
          }}
        />
      )}
    </div>
  )
}
