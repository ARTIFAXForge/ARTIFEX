import {
  useCallback,
  useEffect,
  useId,
  useRef,
  useState,
} from 'react'
import {
  KeyRound,
  Link2,
  LoaderCircle,
  RefreshCw,
  ShieldCheck,
  Unlink,
  X,
} from 'lucide-react'

import { ApiRequestError } from '../../api/client'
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

function getSessionStorage(): AccountStorage | null {
  try {
    return window.sessionStorage
  } catch {
    return null
  }
}

function formatBoundAt(value: string): string {
  const timestamp = Date.parse(value)
  if (!Number.isFinite(timestamp)) return '绑定时间未知'

  return new Intl.DateTimeFormat('zh-CN', {
    year: 'numeric',
    month: '2-digit',
    day: '2-digit',
    hour: '2-digit',
    minute: '2-digit',
  }).format(timestamp)
}

function getRequestErrorMessage(error: unknown, fallback: string): string {
  if (error instanceof ApiRequestError) {
    if (
      error.status === 409 &&
      error.code === 'CANNOT_REMOVE_LAST_LOGIN_METHOD'
    ) {
      return '无法解绑：这是当前账号最后一种可用登录方式。请先绑定其他方式，再进行解绑。'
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
  const dialogRef = useRef<HTMLDialogElement>(null)
  const listRequestRef = useRef<AbortController | null>(null)
  const actionRequestRef = useRef<AbortController | null>(null)
  const titleId = useId()
  const descriptionId = useId()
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
            ? `${providerName}账号已绑定。`
            : `服务端尚未确认${providerName}账号已绑定，请刷新后重试。`,
        })
      }
      setLoadState('ready')
    } catch (error: unknown) {
      if (controller.signal.aborted) return

      setLoadState('error')
      setRequestError(
        getRequestErrorMessage(error, '暂时无法读取登录方式，请稍后重试。'),
      )
    }
  }, [callbackVerificationProvider])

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
          getRequestErrorMessage(error, '暂时无法发起账号绑定，请稍后重试。'),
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
          ? `${providerName}已解绑。`
          : `${providerName}当前未绑定。`,
      })
    } catch (error: unknown) {
      if (!controller.signal.aborted) {
        setRequestError(
          getRequestErrorMessage(error, '暂时无法解绑该登录方式，请稍后重试。'),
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
      aria-describedby={descriptionId}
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
            <p>账号安全</p>
            <h2 id={titleId}>账号与登录方式</h2>
            <span id={descriptionId}>
              管理可用于登录当前 ARTIFEX 账号的第三方身份。
            </span>
          </div>
          <button
            className="account-security-panel__close"
            type="button"
            aria-label="关闭账号与登录方式"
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
              <strong>{feedback.tone === 'success' ? '操作完成' : '绑定未完成'}</strong>
              <span>{feedback.message}</span>
            </div>
          )}

          {requestError && (
            <div className="account-security-panel__notice account-security-panel__notice--error" role="alert">
              <strong>操作失败</strong>
              <span>{requestError}</span>
            </div>
          )}

          {identityToUnbind && (
            <div
              className="account-security-panel__notice account-security-panel__notice--error"
              role="alertdialog"
              aria-label="确认解绑登录方式"
            >
              <strong>确认解绑{identityToUnbind.display_name || getSSOProviderLabel(identityToUnbind.provider)}？</strong>
              <span>解绑后将不能再用该第三方账号登录。</span>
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
                  确认解绑
                </button>
                <button
                  className="account-security-panel__action"
                  type="button"
                  onClick={() => setIdentityToUnbind(null)}
                >
                  取消
                </button>
              </div>
            </div>
          )}

          <section className="account-security-panel__section" aria-labelledby={`${titleId}-methods`}>
            <div className="account-security-panel__section-heading">
              <div>
                <h3 id={`${titleId}-methods`}>第三方登录</h3>
                <p>绑定后可直接使用对应组织账号进入工作台。</p>
              </div>
              {loadState === 'ready' && (
                <button
                  className="account-security-panel__refresh"
                  type="button"
                  disabled={isActionPending}
                  onClick={() => void loadIdentities()}
                >
                  <RefreshCw aria-hidden="true" size={14} strokeWidth={1.8} />
                  刷新
                </button>
              )}
            </div>

            {loadState === 'loading' && (
              <div className="account-security-panel__loading" role="status">
                <LoaderCircle aria-hidden="true" size={18} />
                <span>正在读取登录方式…</span>
              </div>
            )}

            {loadState === 'error' && (
              <button
                className="account-security-panel__retry"
                type="button"
                onClick={() => void loadIdentities()}
              >
                <RefreshCw aria-hidden="true" size={15} strokeWidth={1.8} />
                重新加载
              </button>
            )}

            {loadState === 'ready' && identities.length === 0 && (
              <p className="account-security-panel__empty">
                当前环境没有可管理的第三方登录方式。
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
                        <KeyRound size={17} strokeWidth={1.8} />
                      </span>
                      <span className="account-security-panel__method-copy">
                        <span className="account-security-panel__method-title">
                          <strong>{providerName}</strong>
                          <small className={identity.bound ? 'is-bound' : undefined}>
                            {identity.bound
                              ? '已绑定'
                              : identity.enabled
                                ? '未绑定'
                                : '未启用'}
                          </small>
                        </span>
                        {identity.bound && identity.identity ? (
                          <span className="account-security-panel__identity">
                            <span>{identity.identity.display_name?.trim() || '已绑定账号'}</span>
                            <time dateTime={identity.identity.bound_at}>
                              {formatBoundAt(identity.identity.bound_at)}
                            </time>
                          </span>
                        ) : (
                          <span className="account-security-panel__identity">
                            {identity.enabled
                              ? '尚未关联第三方身份'
                              : '需要管理员先完成服务端配置'}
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
                          {isPending && pendingAction.kind === 'unbind' ? '解绑中' : '解绑'}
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
                          {isPending && pendingAction.kind === 'bind' ? '跳转中' : '绑定'}
                        </button>
                      )}
                    </li>
                  )
                })}
              </ul>
            )}
          </section>

          <p className="account-security-panel__guardrail">
            为避免账号被锁定，系统会阻止解绑最后一种可用登录方式。
          </p>
        </div>
      </article>
    </dialog>
  )
}
