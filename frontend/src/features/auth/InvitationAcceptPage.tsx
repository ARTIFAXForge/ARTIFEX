import {
  CirclePlay,
  Eye,
  EyeOff,
  LoaderCircle,
  LockKeyhole,
  UserRound,
} from 'lucide-react'
import {
  useId,
  useLayoutEffect,
  useRef,
  useState,
  type FormEvent,
} from 'react'
import { ApiRequestError } from '../../api/client'
import { useLanguagePreference } from '../settings/useLanguagePreference'
import { useAuth } from './authContext'
import {
  INVITATION_DISPLAY_NAME_MAX_LENGTH,
  INVITATION_PASSWORD_MAX_LENGTH,
  INVITATION_PASSWORD_MIN_LENGTH,
  consumeInvitationTokenFromLocation,
  hasInvitationValidationErrors,
  validateInvitationAcceptInput,
  type InvitationAcceptField,
} from './invitationValidation'
import './LoginPage.css'
import './InvitationAcceptPage.css'

declare global {
  interface Window {
    __ARTIFEX_INVITATION_TOKEN__?: string
  }
}

export type InvitationAcceptPageProps = {
  onAccepted?: () => void
}

const FORM_FIELDS: InvitationAcceptField[] = [
  'token',
  'display_name',
  'password',
  'passwordConfirmation',
]

function readInvitationToken(): string {
  if (typeof window === 'undefined') return ''

  if (typeof window.__ARTIFEX_INVITATION_TOKEN__ === 'string') {
    return window.__ARTIFEX_INVITATION_TOKEN__
  }

  return (
    consumeInvitationTokenFromLocation({
      pathname: window.location.pathname,
      search: window.location.search,
      hash: window.location.hash,
    }).token ?? ''
  )
}

function clearInvitationTokenFromAddressBar(): void {
  if (typeof window === 'undefined') return

  Reflect.deleteProperty(window, '__ARTIFEX_INVITATION_TOKEN__')

  const consumed = consumeInvitationTokenFromLocation({
    pathname: window.location.pathname,
    search: window.location.search,
    hash: window.location.hash,
  })

  if (consumed.changed) {
    window.history.replaceState(window.history.state, '', consumed.sanitizedHref)
  }
}

function getInvitationRequestErrorMessage(error: unknown, english: boolean): string {
  if (!(error instanceof ApiRequestError)) {
    return english ? 'Unable to accept the invitation. Please try again.' : '接受邀请失败，请稍后重试。'
  }

  if (error.status === 0) {
    return english ? 'Unable to reach the identity service. Check your connection and try again.' : '无法连接身份服务，请检查网络后重试。'
  }

  if (error.status >= 500) {
    return english ? 'The identity service is unavailable. Please try again later.' : '身份服务暂时不可用，请稍后重试。'
  }

  switch (error.status) {
    case 400:
      return english ? 'Check your display name and password, then try again.' : '邀请信息不符合要求，请检查显示名称和密码后重试。'
    case 401:
      return english ? 'This email already has an account, but the password was incorrect. Enter the existing account password.' : '该邮箱已有关联账号，但密码验证失败。请输入现有账号密码后重试。'
    case 403:
      return english ? 'This organization does not allow password acceptance. Ask an administrator which sign-in method to use.' : '当前组织不允许通过密码接受邀请，请联系管理员确认登录方式。'
    case 409:
      return english ? 'This invitation was already accepted or the account changed. Sign in again to confirm.' : '该邀请已被接受或账号状态发生变化，请重新登录确认。'
    case 410:
      return english ? 'This invitation link is invalid or expired. Ask an administrator for a new one.' : '邀请链接无效或已过期，请向管理员获取新的邀请。'
    default:
      return english ? 'Unable to accept the invitation. Please try again.' : '接受邀请失败，请稍后重试。'
  }
}

function focusOnNextFrame(resolveElement: () => HTMLElement | null): void {
  if (typeof window === 'undefined') return
  window.requestAnimationFrame(() => resolveElement()?.focus())
}

function InvitationBrand({ english }: { english: boolean }) {
  return (
    <header className="login-header">
      <a className="login-brand" href="/login" aria-label={english ? 'ARTIFEX sign in' : 'ARTIFEX 登录'}>
        <span className="login-brand__mark" aria-hidden="true">
          <img src="/artifex-hammer-mark-transparent.png" alt="" />
        </span>
        <strong>ARTIFEX</strong>
      </a>
    </header>
  )
}

function InvitationMedia({ english }: { english: boolean }) {
  return (
    <aside className="login-media" aria-label={english ? 'ARTIFEX brand video area' : 'ARTIFEX 品牌短片预留区域'}>
      <div className="login-media__frame" data-video-slot>
        <div className="login-media__placeholder" role="note">
          <span className="login-media__play" aria-hidden="true">
            <CirclePlay size={34} strokeWidth={1.45} />
          </span>
          <strong>{english ? 'Brand video space reserved' : '品牌短片位置已预留'}</strong>
          <p>{english ? 'Recommended: 4:5 portrait video, muted loop, 8–12 seconds.' : '建议使用 4:5 竖版视频，静音循环，时长 8-12 秒。'}</p>
        </div>
      </div>
    </aside>
  )
}

export function InvitationAcceptPage({
  onAccepted,
}: InvitationAcceptPageProps = {}) {
  const language = useLanguagePreference()
  const english = language === 'en-US'
  const { acceptInvitation } = useAuth()
  const [token] = useState(readInvitationToken)
  const [displayName, setDisplayName] = useState('')
  const [password, setPassword] = useState('')
  const [passwordConfirmation, setPasswordConfirmation] = useState('')
  const [showPassword, setShowPassword] = useState(false)
  const [touchedFields, setTouchedFields] = useState<
    Partial<Record<InvitationAcceptField, boolean>>
  >({})
  const [requestError, setRequestError] = useState<string | null>(null)
  const [isSubmitting, setIsSubmitting] = useState(false)
  const formRef = useRef<HTMLFormElement>(null)
  const requestErrorRef = useRef<HTMLParagraphElement>(null)
  const submissionPendingRef = useRef(false)
  const displayNameErrorId = useId()
  const passwordHintId = useId()
  const passwordErrorId = useId()
  const passwordConfirmationErrorId = useId()
  const requestErrorId = useId()

  useLayoutEffect(clearInvitationTokenFromAddressBar, [])

  const input = {
    token,
    display_name: displayName,
    password,
    passwordConfirmation,
  }
  const validationErrors = validateInvitationAcceptInput(input, language)
  const tokenError = validationErrors.token

  function visibleFieldError(field: InvitationAcceptField): string | undefined {
    return touchedFields[field] ? validationErrors[field] : undefined
  }

  function markTouched(field: InvitationAcceptField): void {
    setTouchedFields((current) => ({ ...current, [field]: true }))
  }

  function clearRequestError(): void {
    setRequestError(null)
  }

  async function handleSubmit(event: FormEvent<HTMLFormElement>) {
    event.preventDefault()
    if (submissionPendingRef.current) return

    setTouchedFields(
      Object.fromEntries(FORM_FIELDS.map((field) => [field, true])),
    )
    setRequestError(null)

    if (hasInvitationValidationErrors(validationErrors)) {
      focusOnNextFrame(
        () =>
          formRef.current?.querySelector<HTMLElement>('[aria-invalid="true"]') ??
          null,
      )
      return
    }

    submissionPendingRef.current = true
    setIsSubmitting(true)

    try {
      await acceptInvitation({
        token,
        password,
        display_name: displayName.trim(),
      })
      onAccepted?.()
    } catch (error) {
      setRequestError(getInvitationRequestErrorMessage(error, english))
      submissionPendingRef.current = false
      setIsSubmitting(false)
      focusOnNextFrame(() => requestErrorRef.current)
    }
  }

  return (
    <main className="login-page login-page--invitation">
      <section
        className="login-surface login-surface--invitation"
        aria-labelledby="invitation-heading"
      >
        <div className="login-panel">
          <InvitationBrand english={english} />
          <div className="login-content login-content--invitation">
            <div className="login-content__heading">
              <h1 id="invitation-heading">
                {english ? 'Accept workspace invitation' : '接受工作区邀请'}
              </h1>
              <p>{english
                ? 'Set up your member profile and join the workspace.'
                : '设置你的成员资料并加入受邀工作区。'}</p>
            </div>

            {tokenError ? (
              <div
                className="invitation-invalid"
                role="alert"
                aria-labelledby="invitation-invalid-heading"
              >
                <strong id="invitation-invalid-heading">
                  {english ? 'This invitation cannot be used' : '无法使用此邀请'}
                </strong>
                <p>{tokenError}</p>
                <a href="/login">{english ? 'Back to sign in' : '返回登录'}</a>
              </div>
            ) : (
              <form
                ref={formRef}
                className="login-email-form invitation-form"
                onSubmit={handleSubmit}
                noValidate
                aria-busy={isSubmitting}
                aria-describedby={requestError ? requestErrorId : undefined}
              >
                <div className="login-field-group">
                  <label htmlFor="invitation-display-name">
                    {english ? 'Display name' : '显示名称'} <span aria-hidden="true">*</span>
                  </label>
                  <div
                    className={`login-input-shell${visibleFieldError('display_name') ? ' is-invalid' : ''}`}
                  >
                    <UserRound aria-hidden="true" size={18} strokeWidth={1.8} />
                    <input
                      id="invitation-display-name"
                      name="display_name"
                      type="text"
                      value={displayName}
                      onChange={(event) => {
                        setDisplayName(event.target.value)
                        clearRequestError()
                      }}
                      onBlur={() => markTouched('display_name')}
                      autoComplete="name"
                      maxLength={INVITATION_DISPLAY_NAME_MAX_LENGTH}
                      required
                      autoFocus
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
                    <small
                      id={displayNameErrorId}
                      className="login-field-error"
                    >
                      {visibleFieldError('display_name')}
                    </small>
                  )}
                </div>

                <div className="login-field-group">
                  <label htmlFor="invitation-password">
                    {english ? 'Password' : '密码'} <span aria-hidden="true">*</span>
                  </label>
                  <div
                    className={`login-input-shell login-input-shell--password${visibleFieldError('password') ? ' is-invalid' : ''}`}
                  >
                    <LockKeyhole aria-hidden="true" size={18} strokeWidth={1.8} />
                    <input
                      id="invitation-password"
                      name="password"
                      type={showPassword ? 'text' : 'password'}
                      value={password}
                      onChange={(event) => {
                        setPassword(event.target.value)
                        clearRequestError()
                      }}
                      onBlur={() => markTouched('password')}
                      autoComplete="new-password"
                      minLength={INVITATION_PASSWORD_MIN_LENGTH}
                      maxLength={INVITATION_PASSWORD_MAX_LENGTH}
                      required
                      aria-invalid={
                        visibleFieldError('password') ? true : undefined
                      }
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
                      aria-label={showPassword
                        ? (english ? 'Hide password' : '隐藏密码')
                        : (english ? 'Show password' : '显示密码')}
                      aria-pressed={showPassword}
                    >
                      {showPassword ? (
                        <EyeOff aria-hidden="true" size={18} strokeWidth={1.8} />
                      ) : (
                        <Eye aria-hidden="true" size={18} strokeWidth={1.8} />
                      )}
                    </button>
                  </div>
                  <small id={passwordHintId}>
                    {INVITATION_PASSWORD_MIN_LENGTH}–{INVITATION_PASSWORD_MAX_LENGTH}{' '}
                    {english
                      ? ' characters; if you already have an account, enter its current password.'
                      : ' 个字符；已有账号时请输入现有密码。'}
                  </small>
                  {visibleFieldError('password') && (
                    <small id={passwordErrorId} className="login-field-error">
                      {visibleFieldError('password')}
                    </small>
                  )}
                </div>

                <div className="login-field-group">
                  <label htmlFor="invitation-password-confirmation">
                    {english ? 'Confirm password' : '确认密码'} <span aria-hidden="true">*</span>
                  </label>
                  <div
                    className={`login-input-shell login-input-shell--plain${visibleFieldError('passwordConfirmation') ? ' is-invalid' : ''}`}
                  >
                    <input
                      id="invitation-password-confirmation"
                      name="passwordConfirmation"
                      type={showPassword ? 'text' : 'password'}
                      value={passwordConfirmation}
                      onChange={(event) => {
                        setPasswordConfirmation(event.target.value)
                        clearRequestError()
                      }}
                      onBlur={() => markTouched('passwordConfirmation')}
                      autoComplete="new-password"
                      minLength={INVITATION_PASSWORD_MIN_LENGTH}
                      maxLength={INVITATION_PASSWORD_MAX_LENGTH}
                      required
                      aria-invalid={
                        visibleFieldError('passwordConfirmation')
                          ? true
                          : undefined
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
                  <p
                    ref={requestErrorRef}
                    id={requestErrorId}
                    className="login-form__error invitation-form__error"
                    role="alert"
                    tabIndex={-1}
                  >
                    {requestError}
                  </p>
                )}

                <button
                  className="login-email-submit"
                  type="submit"
                  disabled={isSubmitting}
                >
                  {isSubmitting && (
                    <LoaderCircle
                      className="login-spinner"
                      aria-hidden="true"
                    />
                  )}
                  {isSubmitting
                    ? (english ? 'Joining workspace…' : '正在加入工作区…')
                    : (english ? 'Accept invitation and continue' : '接受邀请并进入工作台')}
                </button>
              </form>
            )}
          </div>
        </div>
        <InvitationMedia english={english} />
      </section>
    </main>
  )
}
