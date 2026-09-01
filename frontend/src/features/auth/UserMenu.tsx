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
  ChevronRight,
  Languages,
  LoaderCircle,
  LogOut,
  Settings2,
} from 'lucide-react'

import type { CurrentUser, SSOProvider, WorkspaceAccessItem } from './api'
import { AccountSecurityPanel } from './AccountSecurityPanel'
import {
  consumeSSOBindingCallback,
  type AccountStorage,
  type SSOBindingFeedback,
} from './accountApi'
import { LanguageDialog } from '../settings/LanguageDialog'
import { writeLanguagePreference } from '../settings/settingsPreferences'
import { useLanguagePreference } from '../settings/useLanguagePreference'
import './UserMenu.css'

export type UserMenuProps = {
  user: CurrentUser
  currentWorkspace: WorkspaceAccessItem | null
  switchingWorkspaceId: string | null
  isLogoutPending: boolean
  onSwitchWorkspace: (workspaceId: string) => Promise<void>
  onLogout: () => Promise<void>
  placement?: 'topbar' | 'rail'
  /** 同一壳层可能同时挂载响应式菜单；只允许一个实例消费 SSO 回调。 */
  handleSSOBindingCallback?: boolean
  /** 打开当前用户的个人偏好，不承载工作区管理。 */
  onOpenSettings?: () => void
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

const workspaceRoleLabelsEn: Partial<
  Record<WorkspaceAccessItem['role'], string>
> = {
  owner: 'Owner',
  admin: 'Administrator',
  data_manager: 'Data manager',
  reviewer: 'Reviewer',
  analyst: 'Analyst',
  viewer: 'Viewer',
}

function getRoleLabel(role: WorkspaceAccessItem['role'], english: boolean) {
  return (english ? workspaceRoleLabelsEn : workspaceRoleLabels)[role] ?? role
}

function getDisplayName(user: CurrentUser, english: boolean) {
  return user.display_name.trim()
    || user.email?.trim()
    || (english ? 'ARTIFEX user' : 'ARTIFEX 用户')
}

function getUserInitial(user: CurrentUser, english: boolean) {
  const [initial] = Array.from(getDisplayName(user, english))
  return initial?.toLocaleUpperCase(english ? 'en-US' : 'zh-CN')
    ?? (english ? 'U' : '用')
}

function getSessionStorage(): AccountStorage | null {
  try {
    return window.sessionStorage
  } catch {
    return null
  }
}

type MenuActionProps = {
  icon: typeof Settings2
  label: string
  hint?: string
  danger?: boolean
  disabled?: boolean
  onClick: () => void
}

function MenuAction({
  icon: Icon,
  label,
  hint,
  danger = false,
  disabled = false,
  onClick,
}: MenuActionProps) {
  return (
    <button
      className={'auth-user-menu__action' + (danger ? ' is-danger' : '')}
      type="button"
      disabled={disabled}
      onClick={onClick}
    >
      <Icon aria-hidden="true" size={16} strokeWidth={1.8} />
      <span>{label}</span>
      {hint && <small>{hint}</small>}
    </button>
  )
}

export function UserMenu({
  user,
  currentWorkspace,
  switchingWorkspaceId,
  isLogoutPending,
  onSwitchWorkspace,
  onLogout,
  placement = 'topbar',
  handleSSOBindingCallback = true,
  onOpenSettings,
}: UserMenuProps) {
  const language = useLanguagePreference()
  const english = language === 'en-US'
  const [isOpen, setIsOpen] = useState(false)
  const [isWorkspacePickerOpen, setIsWorkspacePickerOpen] = useState(false)
  const [isSecurityPanelOpen, setIsSecurityPanelOpen] = useState(false)
  const [isLanguageDialogOpen, setIsLanguageDialogOpen] = useState(false)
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
  const workspacePickerId = useId()
  const displayName = getDisplayName(user, english)
  const isActionPending = switchingWorkspaceId !== null || isLogoutPending

  useEffect(() => {
    if (!handleSSOBindingCallback) return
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
          window.location.pathname + callback.nextSearch + window.location.hash,
        )
      } catch {
        // Callback parameters contain no credentials. The sessionStorage marker
        // still prevents replaying an error if History is unavailable.
      }
    })

    return () => window.cancelAnimationFrame(frame)
  }, [handleSSOBindingCallback])

  const closeAndRestoreFocus = useCallback(() => {
    setIsOpen(false)
    setIsWorkspacePickerOpen(false)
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
        setIsWorkspacePickerOpen(false)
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
      setActionError(english
        ? 'Unable to switch workspaces. Please try again.'
        : '无法切换工作区，请稍后重试。')
    }
  }

  async function handleLogout() {
    if (isActionPending) return

    setActionError(null)
    try {
      await onLogout()
      setIsOpen(false)
    } catch {
      setActionError(english
        ? 'Unable to sign out right now. Please try again.'
        : '暂时无法退出登录，请稍后重试。')
    }
  }

  function openSettings() {
    setIsOpen(false)
    setIsWorkspacePickerOpen(false)
    onOpenSettings?.()
  }

  function openLanguageDialog() {
    setIsOpen(false)
    setIsWorkspacePickerOpen(false)
    setIsLanguageDialogOpen(true)
  }

  function toggleMenu() {
    if (isOpen) {
      closeAndRestoreFocus()
      return
    }
    setActionError(null)
    setIsOpen(true)
  }

  return (
    <div
      className={'auth-user-menu auth-user-menu--' + placement}
      ref={rootRef}
      onBlur={(event) => {
        if (
          event.relatedTarget instanceof Node &&
          event.currentTarget.contains(event.relatedTarget)
        ) {
          return
        }
        setIsOpen(false)
        setIsWorkspacePickerOpen(false)
      }}
    >
      <div className="auth-user-menu__bar">
        <button
          ref={triggerRef}
          className="auth-user-menu__trigger"
          type="button"
          aria-label={
            english
              ? `Account menu: ${displayName}; current workspace: ${currentWorkspace?.workspace_name ?? 'none selected'}`
              : `账号菜单：${displayName}，当前工作区：${currentWorkspace?.workspace_name ?? '未选择'}`
          }
          aria-haspopup="dialog"
          aria-expanded={isOpen}
          aria-controls={popoverId}
          onClick={toggleMenu}
        >
          <span className="auth-user-menu__avatar" aria-hidden="true">
            {getUserInitial(user, english)}
          </span>
          <span className="auth-user-menu__trigger-copy">
            <strong>{displayName}</strong>
            <small>
              {currentWorkspace?.workspace_name
                ?? (english ? 'No workspace selected' : '未选择工作区')}
            </small>
          </span>
          <ChevronDown
            className="auth-user-menu__chevron"
            aria-hidden="true"
            size={14}
            strokeWidth={1.8}
          />
        </button>

        {placement === 'rail' && (
          <>
            <button
              className="auth-user-menu__quick-action auth-user-menu__quick-action--language"
              type="button"
              aria-label={english ? 'Switch interface language' : '切换界面语言'}
              title={english ? 'Switch interface language' : '切换界面语言'}
              onClick={openLanguageDialog}
            >
              <Languages size={17} strokeWidth={1.7} aria-hidden="true" />
            </button>
          </>
        )}
      </div>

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
            <span>
              <strong id={titleId}>{displayName}</strong>
              {user.email?.trim() && <small>{user.email}</small>}
            </span>
          </header>

          <button
            className="auth-user-menu__workspace-trigger"
            type="button"
            aria-haspopup="dialog"
            aria-expanded={isWorkspacePickerOpen}
            aria-controls={workspacePickerId}
            onClick={() => setIsWorkspacePickerOpen((current) => !current)}
          >
            <Building2 aria-hidden="true" size={15} strokeWidth={1.8} />
            <span>
              <small>{english ? 'Current workspace' : '当前工作区'}</small>
              <strong>
                {currentWorkspace?.workspace_name
                  ?? (english ? 'No workspace selected' : '未选择工作区')}
              </strong>
            </span>
            <ChevronRight
              aria-hidden="true"
              size={15}
              strokeWidth={1.8}
              className={isWorkspacePickerOpen ? 'is-open' : undefined}
            />
          </button>

          <div className="auth-user-menu__actions">
            {onOpenSettings && (
              <MenuAction
                icon={Settings2}
                label={english ? 'Preferences' : '个人偏好'}
                hint="Ctrl + ,"
                disabled={isActionPending}
                onClick={openSettings}
              />
            )}
            <MenuAction
              icon={LogOut}
              label={isLogoutPending
                ? (english ? 'Signing out…' : '正在退出…')
                : (english ? 'Sign out' : '退出登录')}
              danger
              disabled={isActionPending}
              onClick={() => {
                void handleLogout()
              }}
            />
          </div>

          {actionError && (
            <p className="auth-user-menu__feedback is-error" role="alert">
              {actionError}
            </p>
          )}
        </div>
      )}

      {isOpen && isWorkspacePickerOpen && (
        <div
          id={workspacePickerId}
          className="auth-user-menu__workspace-popover"
          role="dialog"
          aria-label={english ? 'Switch workspace' : '切换工作区'}
          tabIndex={-1}
        >
          <p className="auth-user-menu__workspace-heading">
            {english ? 'Switch workspace' : '切换工作区'}
          </p>
          <div
            className="auth-user-menu__workspace-list"
            aria-label={english ? 'Accessible workspaces' : '可访问工作区'}
          >
            {user.workspaces.length > 0 ? (
              user.workspaces.map((workspace) => {
                const isCurrent =
                  workspace.workspace_id === currentWorkspace?.workspace_id
                const isSwitching =
                  workspace.workspace_id === switchingWorkspaceId
                return (
                  <button
                    key={workspace.workspace_id}
                    className={
                      'auth-user-menu__workspace' +
                      (isCurrent ? ' is-current' : '')
                    }
                    type="button"
                    aria-label={
                      english
                        ? `${workspace.workspace_name}, ${workspace.organization_name}, role: ${getRoleLabel(workspace.role, true)}${isCurrent ? ', current workspace' : ''}`
                        : `${workspace.workspace_name}，${workspace.organization_name}，角色：${getRoleLabel(workspace.role, false)}${isCurrent ? '，当前工作区' : ''}`
                    }
                    aria-pressed={isCurrent}
                    disabled={isCurrent || isActionPending}
                    onClick={() => {
                      void handleWorkspaceSwitch(workspace.workspace_id)
                    }}
                  >
                    <span className="auth-user-menu__workspace-state" aria-hidden="true">
                      {isSwitching ? (
                        <LoaderCircle className="auth-user-menu__spinner" size={15} />
                      ) : isCurrent ? (
                        <Check size={15} strokeWidth={2} />
                      ) : (
                        <span />
                      )}
                    </span>
                    <span className="auth-user-menu__workspace-copy">
                      <strong>{workspace.workspace_name}</strong>
                      <small>{workspace.organization_name}</small>
                    </span>
                    <small className="auth-user-menu__role">
                      {isSwitching
                        ? (english ? 'Switching' : '正在切换')
                        : getRoleLabel(workspace.role, english)}
                    </small>
                  </button>
                )
              })
            ) : (
              <p className="auth-user-menu__workspace-empty">
                {english
                  ? 'This account has no accessible workspaces.'
                  : '当前账号暂无可访问的工作区。'}
              </p>
            )}
          </div>
        </div>
      )}

      {isLanguageDialogOpen && (
        <LanguageDialog
          value={language}
          onChange={(nextLanguage) => {
            writeLanguagePreference(nextLanguage)
          }}
          onClose={() => {
            setIsLanguageDialogOpen(false)
            window.requestAnimationFrame(() => triggerRef.current?.focus())
          }}
        />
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
