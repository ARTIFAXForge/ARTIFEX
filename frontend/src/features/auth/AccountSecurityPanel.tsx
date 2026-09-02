import {
  useCallback,
  useEffect,
  useId,
  useRef,
  useState,
} from 'react'
import {
  Link2,
  LoaderCircle,
  RefreshCw,
  ShieldCheck,
  Unlink,
  X,
} from 'lucide-react'

import { ApiRequestError } from '../../api/client'
import dingtalkIcon from '../../assets/icons/auth-dingtalk.svg'
import feishuIcon from '../../assets/icons/auth-feishu.svg'
import wechatIcon from '../../assets/icons/auth-wechat.svg'
import { useUiLanguage } from '../../i18n/uiLanguage'
import type { SSOProvider } from './api'
import {
  authorizeSSOBinding,
  clearPendingSSOBinding,
  getMySSOIdentities,
  getSSOProviderLabel,
  resolveSSOBindingAuthorizationUrl,
  unbindMySSOIdentity,
  writePendingSSOBinding,
  type AccountStorage,
  type SSOBindingFeedback,
  type SSOIdentityItem,
} from './accountApi'
import './AccountSecurityPanel.css'

export type AccountSecurityPanelProps = {
  callbackFeedback?: SSOBindingFeedback | null
  callbackVerificationProvider?: SSOProvider | null
  onClose: () => void
}

type PendingAction = {
  provider: SSOProvider
  kind: 'bind' | 'unbind'
}

const ssoProviderIcons: Record<SSOProvider, string> = {
  feishu: feishuIcon,
  dingtalk: dingtalkIcon,
  wechat: wechatIcon,
}

function getSessionStorage(): AccountStorage | null {
  try {
    return window.sessionStorage
  } catch {
    return null
  }
}

function formatBoundAt(value: string, locale: 'zh-CN' | 'en-US'): string {
  const timestamp = Date.parse(value)
  if (!Number.isFinite(timestamp)) return locale === 'en-US' ? 'Binding time unknown' : '绑定时间未知'

  return new Intl.DateTimeFormat(locale, {
    year: 'numeric',
    month: '2-digit',
    day: '2-digit',
    hour: '2-digit',
    minute: '2-digit',
  }).format(timestamp)
}

function getRequestErrorMessage(error: unknown, fallback: string, english = false): string {
  if (error instanceof ApiRequestError) {
    if (
      error.status === 409 &&
      error.code === 'CANNOT_REMOVE_LAST_LOGIN_METHOD'
    ) {
      return english
        ? 'Cannot disconnect the last available sign-in method. Connect another method first.'
        : '无法解绑：这是当前账号最后一种可用登录方式。请先绑定其他方式，再进行解绑。'
    }

    const message = error.message.trim()
    return message || fallback
  }

  if (error instanceof Error && error.message.trim()) {
    return error.message
  }

  return fallback
}

export function AccountSecurityPanel({
  callbackFeedback = null,
  callbackVerificationProvider = null,
  onClose,
}: AccountSecurityPanelProps) {
  const { english, locale, text } = useUiLanguage()
  const dialogRef = useRef<HTMLDialogElement>(null)
  const listRequestRef = useRef<AbortController | null>(null)
  const actionRequestRef = useRef<AbortController | null>(null)
  const titleId = useId()
  const [identities, setIdentities] = useState<SSOIdentityItem[]>([])
  const [loadState, setLoadState] = useState<'loading' | 'ready' | 'error'>(
    'loading',
  )
  const [requestError, setRequestError] = useState<string | null>(null)
  const [feedback, setFeedback] = useState<SSOBindingFeedback | null>(
    callbackFeedback,
  )
  const [pendingAction, setPendingAction] = useState<PendingAction | null>(null)
  const [identityToUnbind, setIdentityToUnbind] = useState<SSOIdentityItem | null>(null)

  const loadIdentities = useCallback(async () => {
    listRequestRef.current?.abort()
    const controller = new AbortController()
    listRequestRef.current = controller
    setLoadState('loading')
    setRequestError(null)

    try {
      const result = await getMySSOIdentities(controller.signal)
      if (controller.signal.aborted) return

      setIdentities(result.identities)
      if (callbackVerificationProvider) {
        const verifiedIdentity = result.identities.find(
          (identity) =>
            identity.provider === callbackVerificationProvider,
        )
        const providerName =
          verifiedIdentity?.display_name ||
          getSSOProviderLabel(callbackVerificationProvider)
        setFeedback({
          tone: verifiedIdentity?.bound ? 'success' : 'error',
          provider: callbackVerificationProvider,
          message: verifiedIdentity?.bound
            ? text(`${providerName}账号已绑定。`, `${providerName} account connected.`)
            : text(`${providerName}账号尚未绑定，请刷新后重试。`, `${providerName} account is not connected. Refresh and try again.`),
        })
      }
      setLoadState('ready')
    } catch (error: unknown) {
      if (controller.signal.aborted) return

      setLoadState('error')
      setRequestError(
        getRequestErrorMessage(error, text('暂时无法读取登录方式，请稍后重试。', 'Could not load sign-in methods. Try again later.'), english),
      )
    }
  }, [callbackVerificationProvider, english, text])

  useEffect(() => {
    const dialog = dialogRef.current
    if (dialog && !dialog.open) {
      dialog.showModal()
    }

    const frame = window.requestAnimationFrame(() => {
      void loadIdentities()
    })

    return () => {
      window.cancelAnimationFrame(frame)
      listRequestRef.current?.abort()
      actionRequestRef.current?.abort()
    }
  }, [loadIdentities])

  async function handleBind(provider: SSOProvider) {
    if (pendingAction || actionRequestRef.current || identityToUnbind) return

    const controller = new AbortController()
    actionRequestRef.current = controller
    setPendingAction({ provider, kind: 'bind' })
    setRequestError(null)
    setFeedback(null)
    let navigationStarted = false

    try {
      const authorization = await authorizeSSOBinding(
        provider,
        controller.signal,
      )
      if (controller.signal.aborted) return

      const target = resolveSSOBindingAuthorizationUrl(
        authorization,
        provider,
      )
      const storage = getSessionStorage()
      writePendingSSOBinding(storage, provider)

      try {
        window.location.assign(target)
        navigationStarted = true
      } catch (error: unknown) {
        clearPendingSSOBinding(storage)
        throw error
      }
    } catch (error: unknown) {
      if (!controller.signal.aborted) {
        setRequestError(
          getRequestErrorMessage(error, text('暂时无法发起账号绑定，请稍后重试。', 'Could not start account linking. Try again later.'), english),
        )
      }
    } finally {
      if (!controller.signal.aborted && !navigationStarted) {
        actionRequestRef.current = null
        setPendingAction(null)
      }
    }
  }

  function handleUnbind(identity: SSOIdentityItem) {
    if (pendingAction || actionRequestRef.current || identityToUnbind || !identity.bound) return
    setIdentityToUnbind(identity)
  }

  async function executeUnbind(identity: SSOIdentityItem) {
    const providerName = identity.display_name || getSSOProviderLabel(identity.provider)

    const controller = new AbortController()
    actionRequestRef.current = controller
    setPendingAction({ provider: identity.provider, kind: 'unbind' })
    setRequestError(null)
    setFeedback(null)

    try {
      const result = await unbindMySSOIdentity(
        identity.provider,
        controller.signal,
      )
      if (controller.signal.aborted) return

      setIdentities((current) =>
        current.map((item) =>
          item.provider === identity.provider
            ? { ...item, bound: false, identity: null }
            : item,
        ),
      )
      setFeedback({
        tone: 'success',
        provider: identity.provider,
        message: result.removed
          ? text(`${providerName}已解绑。`, `${providerName} disconnected.`)
          : text(`${providerName}当前未绑定。`, `${providerName} is not connected.`),
      })
    } catch (error: unknown) {
      if (!controller.signal.aborted) {
        setRequestError(
          getRequestErrorMessage(error, text('暂时无法解绑该登录方式，请稍后重试。', 'Could not disconnect this sign-in method. Try again later.'), english),
        )
      }
    } finally {
      if (!controller.signal.aborted) {
        actionRequestRef.current = null
        setPendingAction(null)
      }
    }
  }

  const isActionPending = pendingAction !== null

  return (
    <dialog
      ref={dialogRef}
      className="account-security-panel"
      aria-labelledby={titleId}
      onClick={(event) => {
        if (event.target === event.currentTarget && !isActionPending) {
          event.currentTarget.close()
        }
      }}
      onCancel={(event) => {
        if (isActionPending) event.preventDefault()
      }}
      onClose={onClose}
    >
      <article className="account-security-panel__surface">
        <header className="account-security-panel__header">
          <span className="account-security-panel__heading-icon" aria-hidden="true">
            <ShieldCheck size={20} strokeWidth={1.8} />
          </span>
          <div>
            <p>{text('账号安全', 'Account security')}</p>
            <h2 id={titleId}>{text('账号与登录方式', 'Account and sign-in methods')}</h2>
          </div>
          <button
            className="account-security-panel__close"
            type="button"
            aria-label={text('关闭账号与登录方式', 'Close account and sign-in methods')}
            disabled={isActionPending}
            onClick={() => dialogRef.current?.close()}
          >
            <X aria-hidden="true" size={18} strokeWidth={1.8} />
          </button>
        </header>

        <div className="account-security-panel__body">
          {feedback && (
            <div
              className={`account-security-panel__notice account-security-panel__notice--${feedback.tone}`}
              role={feedback.tone === 'error' ? 'alert' : 'status'}
            >
              <strong>{feedback.tone === 'success' ? text('操作完成', 'Completed') : text('绑定未完成', 'Linking incomplete')}</strong>
              <span>{feedback.message}</span>
            </div>
          )}

          {requestError && (
            <div className="account-security-panel__notice account-security-panel__notice--error" role="alert">
              <strong>{text('操作失败', 'Action failed')}</strong>
              <span>{requestError}</span>
            </div>
          )}

          {identityToUnbind && (
            <div
              className="account-security-panel__notice account-security-panel__notice--error"
              role="alertdialog"
              aria-label={text('确认解绑登录方式', 'Confirm disconnecting sign-in method')}
            >
              <strong>{text(`确认解绑${identityToUnbind.display_name || getSSOProviderLabel(identityToUnbind.provider)}？`, `Disconnect ${identityToUnbind.display_name || getSSOProviderLabel(identityToUnbind.provider)}?`)}</strong>
              <span>{text('解绑后将不能再用该第三方账号登录。', 'You will no longer be able to sign in with this third-party account.')}</span>
              <div className="account-security-panel__confirm-actions">
                <button
                  className="account-security-panel__action account-security-panel__action--danger"
                  type="button"
                  onClick={() => {
                    const identity = identityToUnbind
                    setIdentityToUnbind(null)
                    void executeUnbind(identity)
                  }}
                >
                  {text('确认解绑', 'Disconnect')}
                </button>
                <button
                  className="account-security-panel__action"
                  type="button"
                  onClick={() => setIdentityToUnbind(null)}
                >
                  {text('取消', 'Cancel')}
                </button>
              </div>
            </div>
          )}

          <section className="account-security-panel__section" aria-labelledby={`${titleId}-methods`}>
            <div className="account-security-panel__section-heading">
              <div>
                <h3 id={`${titleId}-methods`}>{text('第三方登录', 'Third-party sign-in')}</h3>
              </div>
              {loadState === 'ready' && (
                <button
                  className="account-security-panel__refresh"
                  type="button"
                  disabled={isActionPending}
                  onClick={() => void loadIdentities()}
                >
                  <RefreshCw aria-hidden="true" size={14} strokeWidth={1.8} />
                  {text('刷新', 'Refresh')}
                </button>
              )}
            </div>

            {loadState === 'loading' && (
              <div className="account-security-panel__loading" role="status">
                <LoaderCircle aria-hidden="true" size={18} />
                <span>{text('正在读取登录方式…', 'Loading sign-in methods…')}</span>
              </div>
            )}

            {loadState === 'error' && (
              <button
                className="account-security-panel__retry"
                type="button"
                onClick={() => void loadIdentities()}
              >
                <RefreshCw aria-hidden="true" size={15} strokeWidth={1.8} />
                {text('重新加载', 'Reload')}
              </button>
            )}

            {loadState === 'ready' && identities.length === 0 && (
              <p className="account-security-panel__empty">
                {text('当前环境没有可管理的第三方登录方式。', 'No third-party sign-in methods are available in this environment.')}
              </p>
            )}

            {loadState === 'ready' && identities.length > 0 && (
              <ul className="account-security-panel__methods">
                {identities.map((identity) => {
                  const isPending = pendingAction?.provider === identity.provider
                  const providerName =
                    identity.display_name || getSSOProviderLabel(identity.provider)

                  return (
                    <li key={identity.provider} className="account-security-panel__method">
                      <span className="account-security-panel__method-icon" aria-hidden="true">
                        <img
                          src={ssoProviderIcons[identity.provider]}
                          alt=""
                          width="22"
                          height="22"
                          decoding="async"
                        />
                      </span>
                      <span className="account-security-panel__method-copy">
                        <span className="account-security-panel__method-title">
                          <strong>{providerName}</strong>
                          <small className={identity.bound ? 'is-bound' : undefined}>
                            {identity.bound
                              ? text('已绑定', 'Connected')
                              : identity.enabled
                                ? text('未绑定', 'Not connected')
                                : text('未启用', 'Disabled')}
                          </small>
                        </span>
                        {identity.bound && identity.identity ? (
                          <span className="account-security-panel__identity">
                            <span>{identity.identity.display_name?.trim() || text('已绑定账号', 'Connected account')}</span>
                            <time dateTime={identity.identity.bound_at}>
                              {formatBoundAt(identity.identity.bound_at, locale)}
                            </time>
                          </span>
                        ) : (
                          <span className="account-security-panel__identity">
                            {identity.enabled
                              ? text('尚未关联第三方身份', 'No third-party identity connected')
                              : text('暂不可用', 'Unavailable')}
                          </span>
                        )}
                      </span>
                      {identity.bound ? (
                        <button
                          className="account-security-panel__action account-security-panel__action--danger"
                          type="button"
                          disabled={isActionPending}
                          onClick={() => void handleUnbind(identity)}
                        >
                          {isPending && pendingAction.kind === 'unbind' ? (
                            <LoaderCircle className="account-security-panel__spinner" aria-hidden="true" size={15} />
                          ) : (
                            <Unlink aria-hidden="true" size={15} strokeWidth={1.8} />
                          )}
                          {isPending && pendingAction.kind === 'unbind' ? text('解绑中', 'Disconnecting') : text('解绑', 'Disconnect')}
                        </button>
                      ) : (
                        <button
                          className="account-security-panel__action"
                          type="button"
                          disabled={!identity.enabled || isActionPending}
                          onClick={() => void handleBind(identity.provider)}
                        >
                          {isPending && pendingAction.kind === 'bind' ? (
                            <LoaderCircle className="account-security-panel__spinner" aria-hidden="true" size={15} />
                          ) : (
                            <Link2 aria-hidden="true" size={15} strokeWidth={1.8} />
                          )}
                          {isPending && pendingAction.kind === 'bind' ? text('跳转中', 'Redirecting') : text('绑定', 'Connect')}
                        </button>
                      )}
                    </li>
                  )
                })}
              </ul>
            )}
          </section>

          <p className="account-security-panel__guardrail">
            {text('为避免账号被锁定，系统会阻止解绑最后一种可用登录方式。', 'To prevent account lockout, the last available sign-in method cannot be disconnected.')}
          </p>
        </div>
      </article>
    </dialog>
  )
}
