import {
  CirclePlay,
  Eye,
  EyeOff,
  LoaderCircle,
  LockKeyhole,
  Mail,
  UserRound,
} from 'lucide-react'
import {
  useEffect,
  useId,
  useLayoutEffect,
  useRef,
  useState,
  type FormEvent,
} from 'react'
import { ApiRequestError } from '../../api/client'
import { previewWorkspaceInviteLink, type InviteLinkPreview } from './api'
import { useAuth } from './authContext'
import {
  INVITATION_DISPLAY_NAME_MAX_LENGTH,
  INVITATION_PASSWORD_MAX_LENGTH,
  INVITATION_PASSWORD_MIN_LENGTH,
} from './invitationValidation'
import {
  INVITE_LINK_CODE_MAX_LENGTH,
  INVITE_LINK_CODE_MIN_LENGTH,
  consumeInviteLinkCodeFromLocation,
  hasInviteLinkValidationErrors,
  validateInviteLinkJoinInput,
  type InviteLinkJoinField,
} from './inviteLinkValidation'
import { workspaceRoleLabels } from './permissions'
import { useLanguagePreference } from '../settings/useLanguagePreference'
import './LoginPage.css'
import './InvitationAcceptPage.css'

declare global {
  interface Window {
    __ARTIFEX_INVITE_LINK_CODE__?: string
  }
}

export type JoinWorkspacePageProps = {
  onJoined?: () => void
}

const FORM_FIELDS: InviteLinkJoinField[] = [
  'code',
  'email',
  'display_name',
  'password',
  'passwordConfirmation',
]

function readInviteLinkCode(): string {
  if (typeof window === 'undefined') return ''

  if (typeof window.__ARTIFEX_INVITE_LINK_CODE__ === 'string') {
    return window.__ARTIFEX_INVITE_LINK_CODE__
  }

  return (
    consumeInviteLinkCodeFromLocation({
      pathname: window.location.pathname,
      search: window.location.search,
      hash: window.location.hash,
    }).code ?? ''
  )
}

function clearInviteLinkCodeFromAddressBar(): void {
  if (typeof window === 'undefined') return

  Reflect.deleteProperty(window, '__ARTIFEX_INVITE_LINK_CODE__')

  const consumed = consumeInviteLinkCodeFromLocation({
    pathname: window.location.pathname,
    search: window.location.search,
    hash: window.location.hash,
  })

  if (consumed.changed) {
    window.history.replaceState(window.history.state, '', consumed.sanitizedHref)
  }
}

function getJoinRequestErrorMessage(error: unknown, english: boolean): string {
  if (!(error instanceof ApiRequestError)) {
    return english
      ? 'Unable to join the workspace. Please try again.'
      : '加入工作区失败，请稍后重试。'
  }

  if (error.status === 0) {
    return english
      ? 'Unable to reach the identity service. Check your connection and try again.'
      : '无法连接身份服务，请检查网络后重试。'
  }

  if (error.status >= 500) {
    return english
      ? 'The identity service is unavailable. Please try again later.'
      : '身份服务暂时不可用，请稍后重试。'
  }

  switch (error.status) {
    case 400:
      return english ? 'Check the information you entered and try again.' : '填写的信息不符合要求，请检查后重试。'
    case 401:
      return english ? 'This email already has an account, but the password was incorrect. Enter the existing account password.' : '该邮箱已有关联账号，但密码验证失败。请输入现有账号密码后重试。'
    case 403:
      return english ? 'This organization does not allow password sign-up. Ask an administrator which sign-in method to use.' : '当前组织不允许通过密码加入，请联系管理员确认登录方式。'
    case 410:
      return english ? 'This invitation link has expired, was revoked, or has reached its limit.' : '邀请链接已失效：可能已被吊销、过期，或名额已满。'
    default:
      return english ? 'Unable to join the workspace. Please try again.' : '加入工作区失败，请稍后重试。'
  }
}

function focusOnNextFrame(resolveElement: () => HTMLElement | null): void {
  if (typeof window === 'undefined') return
  window.requestAnimationFrame(() => resolveElement()?.focus())
}

function JoinBrand({ english }: { english: boolean }) {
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

function JoinMedia({ english }: { english: boolean }) {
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

type PreviewState =
  | { status: 'idle' }
  | { status: 'loading' }
  | { status: 'ready'; preview: InviteLinkPreview }
  | { status: 'invalid'; message: string }

/**
 * 码在挂载时读一次就不再变，所以「要不要探」这件事在初始状态里就能定死；
 * 放进 effect 里会变成一次同步 setState，触发级联渲染。
 */
function initialPreviewState(code: string): PreviewState {
  const usable =
    code.length >= INVITE_LINK_CODE_MIN_LENGTH &&
    code.length <= INVITE_LINK_CODE_MAX_LENGTH
  return usable ? { status: 'loading' } : { status: 'idle' }
}

export function JoinWorkspacePage({ onJoined }: JoinWorkspacePageProps = {}) {
  const language = useLanguagePreference()
  const english = language === 'en-US'
  const { joinViaInviteLink } = useAuth()
  const [code] = useState(readInviteLinkCode)
  const [email, setEmail] = useState('')
  const [displayName, setDisplayName] = useState('')
  const [password, setPassword] = useState('')
  const [passwordConfirmation, setPasswordConfirmation] = useState('')
  const [showPassword, setShowPassword] = useState(false)
  const [touchedFields, setTouchedFields] = useState<
    Partial<Record<InviteLinkJoinField, boolean>>
  >({})
  const [requestError, setRequestError] = useState<string | null>(null)
  const [isSubmitting, setIsSubmitting] = useState(false)
  const [previewState, setPreviewState] = useState<PreviewState>(() =>
    initialPreviewState(code),
  )
  const formRef = useRef<HTMLFormElement>(null)
  const requestErrorRef = useRef<HTMLParagraphElement>(null)
  const submissionPendingRef = useRef(false)
  const emailErrorId = useId()
  const displayNameErrorId = useId()
  const passwordHintId = useId()
  const passwordErrorId = useId()
  const passwordConfirmationErrorId = useId()
  const requestErrorId = useId()

  useLayoutEffect(clearInviteLinkCodeFromAddressBar, [])

  const input = {
    code,
    email,
    display_name: displayName,
    password,
    passwordConfirmation,
  }
  const validationErrors = validateInviteLinkJoinInput(input, language)
  const codeError = validationErrors.code

  /*
   * 先探一次再让人填表：邀请码可能早就吊销或名额已满，而这个页面的访客
   * 通常是被拉进来的陌生人——让他把密码填完再告诉他「链接失效」最劝退。
   */
  useEffect(() => {
    if (codeError) return

    const controller = new AbortController()

    void previewWorkspaceInviteLink(code, controller.signal)
      .then((preview) => {
        if (controller.signal.aborted) return
        setPreviewState({ status: 'ready', preview })
      })
      .catch((error: unknown) => {
        if (controller.signal.aborted) return
        setPreviewState({
          status: 'invalid',
          message:
            error instanceof ApiRequestError && error.status === 410
              ? (english
                  ? 'This invitation link has expired, was revoked, or has reached its limit.'
                  : '邀请链接已失效：可能已被吊销、过期，或名额已满。')
              : (english
                  ? 'We could not verify this invitation link. You can still try to continue.'
                  : '暂时无法校验邀请链接，你仍然可以尝试提交。'),
        })
      })

    return () => controller.abort()
  }, [code, codeError, english])

  function visibleFieldError(field: InviteLinkJoinField): string | undefined {
    return touchedFields[field] ? validationErrors[field] : undefined
  }

  function markTouched(field: InviteLinkJoinField): void {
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

    if (hasInviteLinkValidationErrors(validationErrors)) {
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
      await joinViaInviteLink({
        code,
        email: email.trim(),
        password,
        display_name: displayName.trim(),
      })
      onJoined?.()
    } catch (error) {
      setRequestError(getJoinRequestErrorMessage(error, english))
      submissionPendingRef.current = false
      setIsSubmitting(false)
      focusOnNextFrame(() => requestErrorRef.current)
    }
  }

  const unusable = codeError ?? (
    previewState.status === 'invalid' && (
      previewState.message.startsWith('邀请链接已失效')
      || previewState.message.startsWith('This invitation link has expired')
    )
      ? previewState.message
      : undefined
  )

  return (
    <main className="login-page login-page--invitation">
      <section
        className="login-surface login-surface--invitation"
        aria-labelledby="join-heading"
      >
        <div className="login-panel">
          <JoinBrand english={english} />
          <div className="login-content login-content--invitation">
            <div className="login-content__heading">
              <h1 id="join-heading">{english ? 'Join workspace' : '加入工作区'}</h1>
              <p>
                {previewState.status === 'ready'
                  ? (english
                      ? `Join “${previewState.preview.workspace_name}” through this invitation link as ${({
                          owner: 'Owner',
                          admin: 'Administrator',
                          data_manager: 'Data manager',
                          reviewer: 'Reviewer',
                          analyst: 'Analyst',
                          viewer: 'Viewer',
                        }[previewState.preview.role] ?? previewState.preview.role)}.`
                      : `通过邀请链接加入「${previewState.preview.workspace_name}」，你的角色是${
                          workspaceRoleLabels[previewState.preview.role] ??
                          previewState.preview.role
                        }。`)
                  : (english
                      ? 'Create a member account with an invitation link from an administrator.'
                      : '通过管理员分发的邀请链接创建成员账号。')}
              </p>
            </div>

            {previewState.status === 'loading' && (
              <p className="invitation-form__status" role="status">
                {english ? 'Checking invitation link…' : '正在校验邀请链接……'}
              </p>
            )}

            {unusable ? (
              <div
                className="invitation-invalid"
                role="alert"
                aria-labelledby="join-invalid-heading"
              >
                <strong id="join-invalid-heading">
                  {english ? 'This invitation link cannot be used' : '无法使用此邀请链接'}
                </strong>
                <p>{unusable}</p>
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
                  <label htmlFor="join-email">
                    {english ? 'Email' : '邮箱'} <span aria-hidden="true">*</span>
                  </label>
                  <div
                    className={`login-input-shell${visibleFieldError('email') ? ' is-invalid' : ''}`}
                  >
                    <Mail aria-hidden="true" size={18} strokeWidth={1.8} />
                    <input
                      id="join-email"
                      name="email"
                      type="email"
                      value={email}
                      onChange={(event) => {
                        setEmail(event.target.value)
                        clearRequestError()
                      }}
                      onBlur={() => markTouched('email')}
                      autoComplete="email"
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
                  <label htmlFor="join-display-name">
                    {english ? 'Display name' : '显示名称'} <span aria-hidden="true">*</span>
                  </label>
                  <div
                    className={`login-input-shell${visibleFieldError('display_name') ? ' is-invalid' : ''}`}
                  >
                    <UserRound aria-hidden="true" size={18} strokeWidth={1.8} />
                    <input
                      id="join-display-name"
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
                  <label htmlFor="join-password">
                    {english ? 'Password' : '密码'} <span aria-hidden="true">*</span>
                  </label>
                  <div
                    className={`login-input-shell login-input-shell--password${visibleFieldError('password') ? ' is-invalid' : ''}`}
                  >
                    <LockKeyhole aria-hidden="true" size={18} strokeWidth={1.8} />
                    <input
                      id="join-password"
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
                  <label htmlFor="join-password-confirmation">
                    {english ? 'Confirm password' : '确认密码'} <span aria-hidden="true">*</span>
                  </label>
                  <div
                    className={`login-input-shell login-input-shell--plain${visibleFieldError('passwordConfirmation') ? ' is-invalid' : ''}`}
                  >
                    <input
                      id="join-password-confirmation"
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
                    <LoaderCircle className="login-spinner" aria-hidden="true" />
                  )}
                  {isSubmitting
                    ? (english ? 'Joining workspace…' : '正在加入工作区…')
                    : (english ? 'Join workspace' : '加入工作区')}
                </button>
              </form>
            )}
          </div>
        </div>
        <JoinMedia english={english} />
      </section>
    </main>
  )
}
