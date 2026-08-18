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
  CircleHelp,
  History,
  Info,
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
import {
  LanguageDialog,
  SettingsDialog,
} from '../settings/SettingsDialog'
import {
  readLanguagePreference,
  writeLanguagePreference,
  type LanguagePreference,
} from '../settings/settingsPreferences'
import './UserMenu.css'

export type UserMenuProps = {
  user: CurrentUser
  currentWorkspace: WorkspaceAccessItem | null
  switchingWorkspaceId: string | null
  isLogoutPending: boolean
  onSwitchWorkspace: (workspaceId: string) => Promise<void>
  onLogout: () => Promise<void>
  placement?: 'topbar' | 'rail'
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
}: UserMenuProps) {
  const [isOpen, setIsOpen] = useState(false)
  const [isWorkspacePickerOpen, setIsWorkspacePickerOpen] = useState(false)
  const [isSettingsOpen, setIsSettingsOpen] = useState(false)
  const [isSecurityPanelOpen, setIsSecurityPanelOpen] = useState(false)
  const [isLanguageDialogOpen, setIsLanguageDialogOpen] = useState(false)
  const [language, setLanguage] = useState<LanguagePreference>(() =>
    readLanguagePreference(),
  )
  const [bindingFeedback, setBindingFeedback] =
    useState<SSOBindingFeedback | null>(null)
  const [bindingVerificationProvider, setBindingVerificationProvider] =
    useState<SSOProvider | null>(null)
  const [actionError, setActionError] = useState<string | null>(null)
  const [actionNotice, setActionNotice] = useState<string | null>(null)
  const rootRef = useRef<HTMLDivElement>(null)
  const triggerRef = useRef<HTMLButtonElement>(null)
  const popoverRef = useRef<HTMLDivElement>(null)
  const popoverId = useId()
  const titleId = useId()
  const workspacePickerId = useId()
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
          window.location.pathname + callback.nextSearch + window.location.hash,
        )
      } catch {
        // Callback parameters contain no credentials. The sessionStorage marker
        // still prevents replaying an error if History is unavailable.
      }
    })

    return () => window.cancelAnimationFrame(frame)
  }, [])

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

  function openSettings() {
    setIsOpen(false)
    setIsWorkspacePickerOpen(false)
    setActionNotice(null)
    setIsSettingsOpen(true)
  }

  function openLanguageDialog() {
    setIsOpen(false)
    setIsWorkspacePickerOpen(false)
    setActionNotice(null)
    setIsLanguageDialogOpen(true)
  }

  function showPlaceholderNotice(label: string) {
    setActionNotice(label + '将在后续版本接入。')
  }

  function toggleMenu() {
    if (isOpen) {
      closeAndRestoreFocus()
      return
    }
    setActionError(null)
    setActionNotice(null)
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
            '账号菜单：' +
            displayName +
            '，当前工作区：' +
            (currentWorkspace?.workspace_name ?? '未选择')
          }
          aria-haspopup="dialog"
          aria-expanded={isOpen}
          aria-controls={popoverId}
          onClick={toggleMenu}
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

        {placement === 'rail' && (
          <>
            <button
              className="auth-user-menu__quick-action auth-user-menu__quick-action--language"
              type="button"
              aria-label="切换界面语言"
              title="切换界面语言"
              onClick={openLanguageDialog}
            >
              {language === 'en-US' ? '中' : 'EN'}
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
            <span className="auth-user-menu__avatar auth-user-menu__avatar--large" aria-hidden="true">
              {getUserInitial(user)}
            </span>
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
              <small>当前工作区</small>
              <strong>{currentWorkspace?.workspace_name ?? '未选择工作区'}</strong>
            </span>
            <ChevronRight
              aria-hidden="true"
              size={15}
              strokeWidth={1.8}
              className={isWorkspacePickerOpen ? 'is-open' : undefined}
            />
          </button>

          <div className="auth-user-menu__actions">
            <MenuAction
              icon={Settings2}
              label="设置"
              hint="Ctrl + ,"
              disabled={isActionPending}
              onClick={openSettings}
            />
            <MenuAction
              icon={CircleHelp}
              label="获取帮助"
              disabled={isActionPending}
              onClick={() => showPlaceholderNotice('帮助中心')}
            />

            <div className="auth-user-menu__divider" />

            <MenuAction
              icon={History}
              label="查看更新日志"
              disabled={isActionPending}
              onClick={() => showPlaceholderNotice('更新日志')}
            />
            <MenuAction
              icon={Info}
              label="了解更多"
              hint="›"
              disabled={isActionPending}
              onClick={() => showPlaceholderNotice('产品说明')}
            />

            <div className="auth-user-menu__divider" />

            <MenuAction
              icon={LogOut}
              label={isLogoutPending ? '正在退出…' : '退出登录'}
              danger
              disabled={isActionPending}
              onClick={() => {
                void handleLogout()
              }}
            />
          </div>

          {(actionError || actionNotice) && (
            <p
              className={
                'auth-user-menu__feedback' + (actionError ? ' is-error' : '')
              }
              role={actionError ? 'alert' : 'status'}
            >
              {actionError || actionNotice}
            </p>
          )}
        </div>
      )}

      {isOpen && isWorkspacePickerOpen && (
        <div
          id={workspacePickerId}
          className="auth-user-menu__workspace-popover"
          role="dialog"
          aria-label="切换工作区"
          tabIndex={-1}
        >
          <p className="auth-user-menu__workspace-heading">切换工作区</p>
          <div className="auth-user-menu__workspace-list" aria-label="可访问工作区">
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
                      workspace.workspace_name +
                      '，' +
                      workspace.organization_name +
                      '，角色：' +
                      getRoleLabel(workspace.role) +
                      (isCurrent ? '，当前工作区' : '')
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
                      {isSwitching ? '正在切换' : getRoleLabel(workspace.role)}
                    </small>
                  </button>
                )
              })
            ) : (
              <p className="auth-user-menu__workspace-empty">
                当前账号暂无可访问的工作区。
              </p>
            )}
          </div>
        </div>
      )}

      {isSettingsOpen && (
        <SettingsDialog
          user={user}
          onLanguageChange={setLanguage}
          onClose={() => {
            setIsSettingsOpen(false)
            window.requestAnimationFrame(() => triggerRef.current?.focus())
          }}
          onOpenAccountSecurity={() => {
            setIsSettingsOpen(false)
            setBindingFeedback(null)
            setBindingVerificationProvider(null)
            setIsSecurityPanelOpen(true)
          }}
        />
      )}

      {isLanguageDialogOpen && (
        <LanguageDialog
          value={language}
          onChange={(nextLanguage) => {
            setLanguage(nextLanguage)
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
