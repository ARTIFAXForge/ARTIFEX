import {
  useCallback,
  useEffect,
  useId,
  useRef,
  useState,
} from 'react'
import {
  ChevronDown,
  Languages,
  LogOut,
  Settings2,
} from 'lucide-react'

import type { CurrentUser, SSOProvider } from './api'
import { AccountSecurityPanel } from './AccountSecurityPanel'
import {
  consumeSSOBindingCallback,
  type AccountStorage,
  type SSOBindingFeedback,
} from './accountApi'
import { LanguageDialog } from '../settings/LanguageDialog'
import { writeLanguagePreference } from '../settings/settingsPreferences'
import { useUserAvatar } from '../settings/userAvatarPreference'
import { useLanguagePreference } from '../settings/useLanguagePreference'
import './UserMenu.css'

export type UserMenuProps = {
  user: CurrentUser
  isLogoutPending: boolean
  onLogout: () => Promise<void>
  placement?: 'topbar' | 'rail'
  /** 同一壳层可能同时挂载响应式菜单；只允许一个实例消费 SSO 回调。 */
  handleSSOBindingCallback?: boolean
  /** 打开当前用户设置，不承载工作区管理。 */
  onOpenSettings?: () => void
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
  isLogoutPending,
  onLogout,
  placement = 'topbar',
  handleSSOBindingCallback = true,
  onOpenSettings,
}: UserMenuProps) {
  const language = useLanguagePreference()
  const english = language === 'en-US'
  const [isOpen, setIsOpen] = useState(false)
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
  const displayName = getDisplayName(user, english)
  const avatarUrl = useUserAvatar(user.user_id, user.avatar_url)
  const isActionPending = isLogoutPending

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
    onOpenSettings?.()
  }

  function openLanguageDialog() {
    setIsOpen(false)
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
      }}
    >
      <div className="auth-user-menu__bar">
        <button
          ref={triggerRef}
          className="auth-user-menu__trigger"
          type="button"
          aria-label={
            english
              ? `Account menu: ${displayName}`
              : `账号菜单：${displayName}`
          }
          aria-haspopup="dialog"
          aria-expanded={isOpen}
          aria-controls={popoverId}
          onClick={toggleMenu}
          >
            <span className="auth-user-menu__avatar" aria-hidden="true">
              {avatarUrl ? (
                <img src={avatarUrl} alt="" />
              ) : (
                getUserInitial(user, english)
              )}
            </span>
          <span className="auth-user-menu__trigger-copy">
            <strong>{displayName}</strong>
            <small>
              {user.email?.trim()
                ?? (english ? 'Account' : '账号')}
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

          <div className="auth-user-menu__actions">
            {onOpenSettings && (
              <MenuAction
                icon={Settings2}
                label={english ? 'Settings' : '设置'}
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
