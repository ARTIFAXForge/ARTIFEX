import {
  CirclePlay,
  Eye,
  EyeOff,
  LoaderCircle,
  LockKeyhole,
  Mail,
  RefreshCw,
} from 'lucide-react'
import {
  useEffect,
  useId,
  useState,
  type FormEvent,
  type ReactNode,
} from 'react'
import dingtalkIcon from '../../assets/icons/auth-dingtalk.svg'
import feishuIcon from '../../assets/icons/auth-feishu.svg'
import wechatIcon from '../../assets/icons/auth-wechat.svg'
import { ApiRequestError } from '../../api/client'
import {
  authorizeSSOLogin,
  type AuthMethodItem,
  type SSOProvider,
} from './api'
import { useAuth } from './authContext'
import {
  clearSSOCallbackParameters,
  consumePendingSSORedirect,
  getSSOLoginFeedback,
  isSuccessfulSSOLogin,
  resolveSafeAppRedirect,
  resolveSSOAuthorizationUrl,
  writePendingSSORedirect,
} from './authState'
import {
  AUTH_EMAIL_MAX_LENGTH,
  AUTH_NAME_MAX_LENGTH,
  AUTH_PASSWORD_MAX_LENGTH,
  hasValidationErrors,
  validateBootstrapInput,
  validateLoginInput,
  type BootstrapField,
  type LoginField,
} from './authValidation'
import './LoginPage.css'

type FormError = {
  message: string
  retryAfterSeconds: number | null
}

type LoginScaffoldProps = {
  children: ReactNode
  description: string
  heading: string
  variant?: 'default' | 'bootstrap' | 'status'
}

const ssoMethodVisuals: Record<SSOProvider, { iconSrc: string }> = {
  wechat: { iconSrc: wechatIcon },
  feishu: { iconSrc: feishuIcon },
  dingtalk: { iconSrc: dingtalkIcon },
}

function getSessionStorage() {
  try {
    return window.sessionStorage
  } catch {
    return null
  }
}

function isSSOMethod(
  method: AuthMethodItem,
): method is AuthMethodItem & { id: SSOProvider; type: 'sso' } {
  return method.type === 'sso' && method.id !== 'password'
}

function AuthBrand() {
  return (
    <header className="login-header">
      <a className="login-brand" href="/login" aria-label="ARTIFEX 登录">
        <span className="login-brand__mark" aria-hidden="true">
          <img src="/artifex-hammer-mark-transparent.png" alt="" />
        </span>
        <strong>ARTIFEX</strong>
      </a>
    </header>
  )
}

function AuthMedia() {
  return (
    <aside className="login-media" aria-label="ARTIFEX 品牌短片预留区域">
      <div className="login-media__frame" data-video-slot>
        <div className="login-media__placeholder" role="note">
          <span className="login-media__play" aria-hidden="true">
            <CirclePlay size={34} strokeWidth={1.45} />
          </span>
          <strong>品牌短片位置已预留</strong>
          <p>建议使用 4:5 竖版视频，静音循环，时长 8-12 秒。</p>
        </div>
      </div>
    </aside>
  )
}

function LoginScaffold({
  children,
  description,
  heading,
  variant = 'default',
}: LoginScaffoldProps) {
  return (
    <main className={`login-page login-page--${variant}`}>
      <section
        className={`login-surface login-surface--${variant}`}
        aria-labelledby="login-heading"
      >
        <div className="login-panel">
          <AuthBrand />
          <div className={`login-content login-content--${variant}`}>
            <div className="login-content__heading">
              <h1 id="login-heading">{heading}</h1>
              <p>{description}</p>
            </div>
            {children}
          </div>
        </div>
        <AuthMedia />
      </section>
    </main>
  )
}

function describeRequestError(error: unknown): FormError {
  if (error instanceof ApiRequestError) {
    if (error.status === 401) {
      return {
        message: '邮箱或密码不正确，请重新输入。',
        retryAfterSeconds: null,
      }
    }
    if (error.status === 429) {
      return {
        message: '登录尝试过于频繁，请稍后再试。',
        retryAfterSeconds: error.retryAfterSeconds,
      }
    }
    if (error.status === 400 || error.status === 422) {
      return {
        message: '提交内容不符合要求，请检查后重试。',
        retryAfterSeconds: null,
      }
    }
    if (error.status === 0) {
      return {
        message: '无法连接身份服务，请检查网络后重试。',
        retryAfterSeconds: null,
      }
    }
    if (error.status >= 500) {
      return {
        message: '身份服务暂时不可用，请稍后重试。',
        retryAfterSeconds: null,
      }
    }
  }

  return {
    message: error instanceof Error ? error.message : '操作失败，请稍后重试。',
    retryAfterSeconds: null,
  }
}

function describeSSORequestError(error: unknown): string {
  if (error instanceof ApiRequestError) {
    if (error.code === 'AUTH_METHOD_DISABLED' || error.status === 403) {
      return '该登录方式当前未启用，请刷新后选择其他方式。'
    }
    if (error.status === 0) {
      return '无法连接身份服务，请检查网络后重试。'
    }
    if (error.status === 400) {
      return '身份服务未识别该登录方式，请刷新后重试。'
    }
    if (error.status === 409 || error.status === 410) {
      return '本次第三方登录请求已经失效，请重新发起。'
    }
    if (error.status >= 500) {
      return '第三方登录服务暂时不可用，请稍后重试。'
    }
  }

  return error instanceof Error
    ? error.message
    : '暂时无法发起第三方登录，请稍后重试。'
}

function SSOLoginMethods({
  methods,
}: {
  methods: Array<AuthMethodItem & { id: SSOProvider; type: 'sso' }>
}) {
  const errorId = useId()
  const [pendingProvider, setPendingProvider] = useState<SSOProvider | null>(null)
  const [error, setError] = useState<string | null>(null)

  async function handleSSOLogin(provider: SSOProvider) {
    if (pendingProvider) return

    setError(null)
    setPendingProvider(provider)
    try {
      const authorization = await authorizeSSOLogin(provider)
      const authorizationUrl = resolveSSOAuthorizationUrl(
        authorization,
        provider,
        window.location.origin,
      )
      writePendingSSORedirect(
        getSessionStorage(),
        resolveSafeAppRedirect(
          window.location.search,
          window.location.origin,
        ),
        window.location.origin,
      )
      window.location.assign(authorizationUrl)
    } catch (requestError) {
      setError(describeSSORequestError(requestError))
      setPendingProvider(null)
    }
  }

  return (
    <>
      <div
        className="login-methods"
        aria-label="第三方登录方式"
        aria-describedby={error ? errorId : undefined}
      >
        {methods.map((method) => {
          const isPending = method.id === pendingProvider
          const visual = ssoMethodVisuals[method.id]

          return (
            <button
              className={`login-method login-method--${method.id}`}
              key={method.id}
              type="button"
              disabled={pendingProvider !== null}
              aria-busy={isPending || undefined}
              onClick={() => {
                void handleSSOLogin(method.id)
              }}
            >
              <span className="login-method__icon" aria-hidden="true">
                {isPending ? (
                  <LoaderCircle className="login-spinner" />
                ) : (
                  <img
                    src={visual.iconSrc}
                    alt=""
                    width="24"
                    height="24"
                    decoding="async"
                  />
                )}
              </span>
              <span>
                {isPending
                  ? `正在打开${method.display_name}…`
                  : method.display_name}
              </span>
            </button>
          )
        })}
      </div>

      {error && (
        <p
          id={errorId}
          className="login-form__error login-sso-feedback"
          role="alert"
        >
          {error}
        </p>
      )}
    </>
  )
}

function LoginForm({ methods }: { methods: AuthMethodItem[] }) {
  const { login } = useAuth()
  const errorId = useId()
  const emailErrorId = useId()
  const passwordErrorId = useId()
  const [email, setEmail] = useState('')
  const [password, setPassword] = useState('')
  const [showPassword, setShowPassword] = useState(false)
  const [isSubmitting, setIsSubmitting] = useState(false)
  const [requestError, setRequestError] = useState<string | null>(null)
  const [retryAfterSeconds, setRetryAfterSeconds] = useState(0)
  const [submitAttempted, setSubmitAttempted] = useState(false)
  const [touchedFields, setTouchedFields] = useState<
    Partial<Record<LoginField, boolean>>
  >({})
  const ssoMethods = methods.filter(isSSOMethod)
  const passwordEnabled = methods.some(
    (method) => method.id === 'password' && method.type === 'local',
  )
  const validationErrors = validateLoginInput({ email, password })
  const emailError =
    submitAttempted || touchedFields.email
      ? validationErrors.email
      : undefined
  const passwordError =
    submitAttempted || touchedFields.password
      ? validationErrors.password
      : undefined

  useEffect(() => {
    if (retryAfterSeconds <= 0) return
    const timer = window.setInterval(() => {
      setRetryAfterSeconds((seconds) => Math.max(0, seconds - 1))
    }, 1000)
    return () => window.clearInterval(timer)
  }, [retryAfterSeconds])

  async function handleSubmit(event: FormEvent<HTMLFormElement>) {
    event.preventDefault()
    if (isSubmitting || retryAfterSeconds > 0) return

    setSubmitAttempted(true)
    if (hasValidationErrors(validationErrors)) {
      const form = event.currentTarget
      window.requestAnimationFrame(() =>
        form.querySelector<HTMLElement>('[aria-invalid="true"]')?.focus(),
      )
      return
    }

    setRequestError(null)
    setIsSubmitting(true)
    try {
      await login({ email: email.trim(), password })
    } catch (requestError) {
      const describedError = describeRequestError(requestError)
      setRequestError(describedError.message)
      setRetryAfterSeconds(describedError.retryAfterSeconds ?? 0)
    } finally {
      setIsSubmitting(false)
    }
  }

  return (
    <>
      {ssoMethods.length > 0 && <SSOLoginMethods methods={ssoMethods} />}

      {ssoMethods.length > 0 && passwordEnabled && (
        <div className="login-divider" aria-hidden="true">
          <span />
          <small>或</small>
          <span />
        </div>
      )}

      {passwordEnabled && (
        <form className="login-email-form" onSubmit={handleSubmit} noValidate>
          <div className="login-field-group">
            <label htmlFor="login-email">
              邮箱 <span aria-hidden="true">*</span>
            </label>
            <div
              className={`login-input-shell${emailError ? ' is-invalid' : ''}`}
            >
              <Mail aria-hidden="true" size={18} strokeWidth={1.8} />
              <input
                id="login-email"
                name="email"
                type="email"
                value={email}
                onChange={(event) => {
                  setEmail(event.target.value)
                  setRequestError(null)
                }}
                onBlur={() =>
                  setTouchedFields((fields) => ({ ...fields, email: true }))
                }
                autoComplete="email"
                inputMode="email"
                spellCheck={false}
                placeholder="name@company.com"
                required
                maxLength={AUTH_EMAIL_MAX_LENGTH}
                autoFocus
                aria-invalid={emailError ? true : undefined}
                aria-describedby={emailError ? emailErrorId : undefined}
              />
            </div>
            {emailError && (
              <small id={emailErrorId} className="login-field-error">
                {emailError}
              </small>
            )}
          </div>

          <div className="login-field-group">
            <label htmlFor="login-password">
              密码 <span aria-hidden="true">*</span>
            </label>
            <div
              className={`login-input-shell login-input-shell--password${passwordError ? ' is-invalid' : ''}`}
            >
              <LockKeyhole aria-hidden="true" size={18} strokeWidth={1.8} />
              <input
                id="login-password"
                name="password"
                type={showPassword ? 'text' : 'password'}
                value={password}
                onChange={(event) => {
                  setPassword(event.target.value)
                  setRequestError(null)
                }}
                onBlur={() =>
                  setTouchedFields((fields) => ({ ...fields, password: true }))
                }
                autoComplete="current-password"
                placeholder="输入密码"
                required
                maxLength={AUTH_PASSWORD_MAX_LENGTH}
                aria-invalid={passwordError ? true : undefined}
                aria-describedby={passwordError ? passwordErrorId : undefined}
              />
              <button
                className="login-password-visibility"
                type="button"
                onClick={() => setShowPassword((visible) => !visible)}
                aria-label={showPassword ? '隐藏密码' : '显示密码'}
                aria-pressed={showPassword}
              >
                {showPassword ? (
                  <EyeOff aria-hidden="true" size={18} strokeWidth={1.8} />
                ) : (
                  <Eye aria-hidden="true" size={18} strokeWidth={1.8} />
                )}
              </button>
            </div>
            {passwordError && (
              <small id={passwordErrorId} className="login-field-error">
                {passwordError}
              </small>
            )}
          </div>

          {requestError && (
            <div className="login-form__error" role="alert">
              <p id={errorId}>{requestError}</p>
              {retryAfterSeconds > 0 && (
                <span role="status" aria-live="polite">
                  {retryAfterSeconds} 秒后可重试。
                </span>
              )}
            </div>
          )}

          <button
            className="login-email-submit"
            type="submit"
            disabled={isSubmitting || retryAfterSeconds > 0}
          >
            {isSubmitting && (
              <LoaderCircle className="login-spinner" aria-hidden="true" />
            )}
            {isSubmitting
              ? '正在验证…'
              : retryAfterSeconds > 0
                ? `${retryAfterSeconds} 秒后重试`
                : '登录'}
          </button>
        </form>
      )}
    </>
  )
}

function BootstrapForm() {
  const { bootstrapSession, completeBootstrap, user } = useAuth()
  const requestErrorId = useId()
  const emailErrorId = useId()
  const displayNameErrorId = useId()
  const organizationErrorId = useId()
  const workspaceErrorId = useId()
  const passwordErrorId = useId()
  const passwordConfirmationErrorId = useId()
  const passwordHintId = useId()
  const [email, setEmail] = useState(bootstrapSession?.email ?? user?.email ?? '')
  const [displayName, setDisplayName] = useState(
    bootstrapSession?.display_name ?? user?.display_name ?? '',
  )
  const [organizationName, setOrganizationName] = useState('')
  const [workspaceName, setWorkspaceName] = useState('')
  const [password, setPassword] = useState('')
  const [passwordConfirmation, setPasswordConfirmation] = useState('')
  const [showPassword, setShowPassword] = useState(false)
  const [isSubmitting, setIsSubmitting] = useState(false)
  const [requestError, setRequestError] = useState<string | null>(null)
  const [submitAttempted, setSubmitAttempted] = useState(false)
  const [touchedFields, setTouchedFields] = useState<
    Partial<Record<BootstrapField, boolean>>
  >({})
  const validationInput = {
    email,
    display_name: displayName,
    organization_name: organizationName,
    workspace_name: workspaceName,
    password,
    passwordConfirmation,
  }
  const validationErrors = validateBootstrapInput(validationInput)

  function visibleFieldError(field: BootstrapField) {
    return submitAttempted || touchedFields[field]
      ? validationErrors[field]
      : undefined
  }

  function markTouched(field: BootstrapField) {
    setTouchedFields((fields) => ({ ...fields, [field]: true }))
  }

  async function handleSubmit(event: FormEvent<HTMLFormElement>) {
    event.preventDefault()
    if (isSubmitting) return

    setSubmitAttempted(true)
    if (hasValidationErrors(validationErrors)) {
      const form = event.currentTarget
      window.requestAnimationFrame(() =>
        form.querySelector<HTMLElement>('[aria-invalid="true"]')?.focus(),
      )
      return
    }

    setRequestError(null)
    setIsSubmitting(true)
    try {
      await completeBootstrap({
        email: email.trim(),
        display_name: displayName.trim(),
        password,
        organization_name: organizationName.trim(),
        workspace_name: workspaceName.trim(),
      })
    } catch (requestError) {
      setRequestError(describeRequestError(requestError).message)
    } finally {
      setIsSubmitting(false)
    }
  }

  return (
    <form
      className="login-email-form login-email-form--bootstrap"
      onSubmit={handleSubmit}
      noValidate
    >
      <div className="login-bootstrap-grid">
        <div className="login-field-group">
          <label htmlFor="bootstrap-email">
            首位所有者邮箱 <span aria-hidden="true">*</span>
          </label>
          <div
            className={`login-input-shell${visibleFieldError('email') ? ' is-invalid' : ''}`}
          >
            <Mail aria-hidden="true" size={18} strokeWidth={1.8} />
            <input
              id="bootstrap-email"
              name="email"
              type="email"
              value={email}
              onChange={(event) => {
                setEmail(event.target.value)
                setRequestError(null)
              }}
              onBlur={() => markTouched('email')}
              autoComplete="email"
              inputMode="email"
              spellCheck={false}
              maxLength={AUTH_EMAIL_MAX_LENGTH}
              required
              autoFocus
              aria-invalid={visibleFieldError('email') ? true : undefined}
              aria-describedby={
                visibleFieldError('email') ? emailErrorId : undefined
              }
            />
          </div>
          {visibleFieldError('email') && (
            <small id={emailErrorId} className="login-field-error">
              {visibleFieldError('email')}
            </small>
          )}
        </div>

        <div className="login-field-group">
          <label htmlFor="bootstrap-display-name">
            显示名称 <span aria-hidden="true">*</span>
          </label>
          <div
            className={`login-input-shell login-input-shell--plain${visibleFieldError('display_name') ? ' is-invalid' : ''}`}
          >
            <input
              id="bootstrap-display-name"
              name="displayName"
              value={displayName}
              onChange={(event) => {
                setDisplayName(event.target.value)
                setRequestError(null)
              }}
              onBlur={() => markTouched('display_name')}
              autoComplete="name"
              maxLength={AUTH_NAME_MAX_LENGTH}
              required
              aria-invalid={
                visibleFieldError('display_name') ? true : undefined
              }
              aria-describedby={
                visibleFieldError('display_name')
                  ? displayNameErrorId
                  : undefined
              }
            />
          </div>
          {visibleFieldError('display_name') && (
            <small id={displayNameErrorId} className="login-field-error">
              {visibleFieldError('display_name')}
            </small>
          )}
        </div>

        <div className="login-field-group">
          <label htmlFor="bootstrap-organization">
            组织名称 <span aria-hidden="true">*</span>
          </label>
          <div
            className={`login-input-shell login-input-shell--plain${visibleFieldError('organization_name') ? ' is-invalid' : ''}`}
          >
            <input
              id="bootstrap-organization"
              name="organizationName"
              value={organizationName}
              onChange={(event) => {
                setOrganizationName(event.target.value)
                setRequestError(null)
              }}
              onBlur={() => markTouched('organization_name')}
              autoComplete="organization"
              maxLength={AUTH_NAME_MAX_LENGTH}
              required
              aria-invalid={
                visibleFieldError('organization_name') ? true : undefined
              }
              aria-describedby={
                visibleFieldError('organization_name')
                  ? organizationErrorId
                  : undefined
              }
            />
          </div>
          {visibleFieldError('organization_name') && (
            <small id={organizationErrorId} className="login-field-error">
              {visibleFieldError('organization_name')}
            </small>
          )}
        </div>

        <div className="login-field-group">
          <label htmlFor="bootstrap-workspace">
            工作区名称 <span aria-hidden="true">*</span>
          </label>
          <div
            className={`login-input-shell login-input-shell--plain${visibleFieldError('workspace_name') ? ' is-invalid' : ''}`}
          >
            <input
              id="bootstrap-workspace"
              name="workspaceName"
              value={workspaceName}
              onChange={(event) => {
                setWorkspaceName(event.target.value)
                setRequestError(null)
              }}
              onBlur={() => markTouched('workspace_name')}
              maxLength={AUTH_NAME_MAX_LENGTH}
              required
              aria-invalid={
                visibleFieldError('workspace_name') ? true : undefined
              }
              aria-describedby={
                visibleFieldError('workspace_name')
                  ? workspaceErrorId
                  : undefined
              }
            />
          </div>
          {visibleFieldError('workspace_name') && (
            <small id={workspaceErrorId} className="login-field-error">
              {visibleFieldError('workspace_name')}
            </small>
          )}
        </div>
      </div>

      <div className="login-field-group">
        <label htmlFor="bootstrap-password">
          设置密码 <span aria-hidden="true">*</span>
        </label>
        <div
          className={`login-input-shell login-input-shell--password${visibleFieldError('password') ? ' is-invalid' : ''}`}
        >
          <LockKeyhole aria-hidden="true" size={18} strokeWidth={1.8} />
          <input
            id="bootstrap-password"
            name="password"
            type={showPassword ? 'text' : 'password'}
            value={password}
            onChange={(event) => {
              setPassword(event.target.value)
              setRequestError(null)
            }}
            onBlur={() => markTouched('password')}
            autoComplete="new-password"
            minLength={15}
            maxLength={AUTH_PASSWORD_MAX_LENGTH}
            required
            aria-invalid={visibleFieldError('password') ? true : undefined}
            aria-describedby={
              visibleFieldError('password')
                ? `${passwordHintId} ${passwordErrorId}`
                : passwordHintId
            }
          />
          <button
            className="login-password-visibility"
            type="button"
            onClick={() => setShowPassword((visible) => !visible)}
            aria-label={showPassword ? '隐藏密码' : '显示密码'}
            aria-pressed={showPassword}
          >
            {showPassword ? (
              <EyeOff aria-hidden="true" size={18} strokeWidth={1.8} />
            ) : (
              <Eye aria-hidden="true" size={18} strokeWidth={1.8} />
            )}
          </button>
        </div>
        <small id={passwordHintId}>至少 15 个字符。</small>
        {visibleFieldError('password') && (
          <small id={passwordErrorId} className="login-field-error">
            {visibleFieldError('password')}
          </small>
        )}
      </div>

      <div className="login-field-group">
        <label htmlFor="bootstrap-password-confirmation">
          确认密码 <span aria-hidden="true">*</span>
        </label>
        <div
          className={`login-input-shell login-input-shell--plain${visibleFieldError('passwordConfirmation') ? ' is-invalid' : ''}`}
        >
          <input
            id="bootstrap-password-confirmation"
            name="passwordConfirmation"
            type={showPassword ? 'text' : 'password'}
            value={passwordConfirmation}
            onChange={(event) => {
              setPasswordConfirmation(event.target.value)
              setRequestError(null)
            }}
            onBlur={() => markTouched('passwordConfirmation')}
            autoComplete="new-password"
            minLength={15}
            maxLength={AUTH_PASSWORD_MAX_LENGTH}
            required
            aria-invalid={
              visibleFieldError('passwordConfirmation') ? true : undefined
            }
            aria-describedby={
              visibleFieldError('passwordConfirmation')
                ? passwordConfirmationErrorId
                : undefined
            }
          />
        </div>
        {visibleFieldError('passwordConfirmation') && (
          <small
            id={passwordConfirmationErrorId}
            className="login-field-error"
          >
            {visibleFieldError('passwordConfirmation')}
          </small>
        )}
      </div>

      {requestError && (
        <p id={requestErrorId} className="login-form__error" role="alert">
          {requestError}
        </p>
      )}

      <button className="login-email-submit" type="submit" disabled={isSubmitting}>
        {isSubmitting && <LoaderCircle className="login-spinner" aria-hidden="true" />}
        {isSubmitting ? '正在创建工作区…' : '完成初始化'}
      </button>
    </form>
  )
}

export function AuthLoadingPage() {
  return (
    <LoginScaffold
      heading="正在连接 ARTIFEX"
      description="正在确认登录状态，请稍候。"
      variant="status"
    >
      <div className="auth-loading-status" role="status" aria-live="polite">
        <LoaderCircle className="login-spinner" aria-hidden="true" />
        <span>正在确认登录状态…</span>
      </div>
    </LoginScaffold>
  )
}

export function LoginPage() {
  const {
    authMethods,
    status,
    unavailable,
    retry,
    restartAuthentication,
  } = useAuth()
  const [isRetrying, setIsRetrying] = useState(false)
  const [isRestarting, setIsRestarting] = useState(false)
  const [callbackFeedback] = useState(() =>
    getSSOLoginFeedback(window.location.search),
  )

  useEffect(() => {
    if (status === 'checking') return

    const currentSearch = window.location.search
    const preservedRedirect = isSuccessfulSSOLogin(currentSearch)
      ? consumePendingSSORedirect(
          getSessionStorage(),
          window.location.origin,
        ) ?? resolveSafeAppRedirect(currentSearch, window.location.origin)
      : null
    const nextSearch = clearSSOCallbackParameters(
      currentSearch,
      preservedRedirect,
    )
    if (nextSearch === currentSearch) return
    window.history.replaceState(
      window.history.state,
      '',
      `${window.location.pathname}${nextSearch}${window.location.hash}`,
    )
  }, [status])

  async function handleRetry() {
    setIsRetrying(true)
    try {
      await retry()
    } finally {
      setIsRetrying(false)
    }
  }

  async function handleRestartAuthentication() {
    setIsRestarting(true)
    try {
      await restartAuthentication()
    } finally {
      setIsRestarting(false)
    }
  }

  if (status === 'checking') return <AuthLoadingPage />

  const isBootstrap = status === 'bootstrap-required'
  const canRestartAuthentication =
    unavailable?.reason === 'session-recovery' ||
    unavailable?.reason === 'csrf-missing'
  const isRecoveryPending = isRetrying || isRestarting

  return (
    <LoginScaffold
      heading={isBootstrap ? '完成首次初始化' : '登录'}
      description={
        isBootstrap
          ? '创建首位所有者、组织与工作区。'
          : '使用组织已启用的方式进入工作台。'
      }
      variant={isBootstrap ? 'bootstrap' : 'default'}
    >
      {callbackFeedback && !isBootstrap && (
        <p className="login-form__error login-sso-feedback" role="alert">
          {callbackFeedback.message}
        </p>
      )}

      {status === 'unavailable' ? (
        <div className="login-unavailable" role="status">
          <strong>暂时无法登录</strong>
          <p>{unavailable?.message}</p>
          <div className="login-unavailable__actions">
            <button
              type="button"
              onClick={handleRetry}
              disabled={isRecoveryPending}
            >
              <RefreshCw
                className={isRetrying ? 'login-spinner' : undefined}
                aria-hidden="true"
              />
              {isRetrying ? '正在重试…' : '重新检查'}
            </button>
            {canRestartAuthentication && (
              <button
                type="button"
                onClick={handleRestartAuthentication}
                disabled={isRecoveryPending}
              >
                {isRestarting ? '正在返回…' : '返回重新登录'}
              </button>
            )}
          </div>
        </div>
      ) : isBootstrap ? (
        <BootstrapForm />
      ) : authMethods?.methods.length ? (
        <LoginForm methods={authMethods.methods} />
      ) : (
        <div className="login-unavailable" role="status">
          <strong>
            {authMethods ? '当前环境未启用登录方式' : '登录方式尚未就绪'}
          </strong>
          <p>
            {authMethods
              ? '请联系系统管理员启用至少一种登录方式。'
              : '正在等待身份服务返回可用的登录方式。'}
          </p>
          <div className="login-unavailable__actions">
            <button
              type="button"
              onClick={handleRetry}
              disabled={isRetrying}
            >
              <RefreshCw
                className={isRetrying ? 'login-spinner' : undefined}
                aria-hidden="true"
              />
              {isRetrying ? '正在重试…' : '重新检查'}
            </button>
          </div>
        </div>
      )}
    </LoginScaffold>
  )
}
