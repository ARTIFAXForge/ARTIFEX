export const INVITATION_TOKEN_MIN_LENGTH = 32
export const INVITATION_TOKEN_MAX_LENGTH = 200
export const INVITATION_DISPLAY_NAME_MAX_LENGTH = 200
export const INVITATION_PASSWORD_MIN_LENGTH = 15
export const INVITATION_PASSWORD_MAX_LENGTH = 128

export type InvitationAcceptInput = {
  token: string
  display_name: string
  password: string
  passwordConfirmation: string
}

export type InvitationAcceptField = keyof InvitationAcceptInput

export type InvitationAcceptValidationErrors = Partial<
  Record<InvitationAcceptField, string>
>

export type InvitationLocation = Readonly<{
  pathname: string
  search: string
  hash: string
}>

export type ConsumedInvitationToken = {
  token: string | null
  sanitizedHref: string
  changed: boolean
}

export function validateInvitationAcceptInput(
  input: InvitationAcceptInput,
): InvitationAcceptValidationErrors {
  const errors: InvitationAcceptValidationErrors = {}
  const displayName = input.display_name.trim()

  if (
    input.token.length < INVITATION_TOKEN_MIN_LENGTH ||
    input.token.length > INVITATION_TOKEN_MAX_LENGTH
  ) {
    errors.token = '邀请链接无效，请向管理员获取新的邀请。'
  }

  if (!displayName) {
    errors.display_name = '请输入显示名称。'
  } else if (displayName.length > INVITATION_DISPLAY_NAME_MAX_LENGTH) {
    errors.display_name = `显示名称不能超过 ${INVITATION_DISPLAY_NAME_MAX_LENGTH} 个字符。`
  }

  if (!input.password) {
    errors.password = '请输入密码。'
  } else if (input.password.length < INVITATION_PASSWORD_MIN_LENGTH) {
    errors.password = `密码至少需要 ${INVITATION_PASSWORD_MIN_LENGTH} 个字符。`
  } else if (input.password.length > INVITATION_PASSWORD_MAX_LENGTH) {
    errors.password = `密码不能超过 ${INVITATION_PASSWORD_MAX_LENGTH} 个字符。`
  }

  if (!input.passwordConfirmation) {
    errors.passwordConfirmation = '请再次输入密码。'
  } else if (
    input.passwordConfirmation.length > INVITATION_PASSWORD_MAX_LENGTH
  ) {
    errors.passwordConfirmation = `确认密码不能超过 ${INVITATION_PASSWORD_MAX_LENGTH} 个字符。`
  } else if (input.passwordConfirmation !== input.password) {
    errors.passwordConfirmation = '两次输入的密码不一致。'
  }

  return errors
}

export function hasInvitationValidationErrors(
  errors: InvitationAcceptValidationErrors,
): boolean {
  return Object.keys(errors).length > 0
}

export function consumeInvitationTokenFromLocation(
  location: InvitationLocation,
): ConsumedInvitationToken {
  const parameters = new URLSearchParams(location.search)

  if (!parameters.has('token')) {
    return {
      token: null,
      sanitizedHref: `${location.pathname}${location.search}${location.hash}`,
      changed: false,
    }
  }

  const token = parameters.get('token') ?? ''
  parameters.delete('token')

  const remainingQuery = parameters.toString()
  const sanitizedSearch = remainingQuery ? `?${remainingQuery}` : ''

  return {
    token,
    sanitizedHref: `${location.pathname}${sanitizedSearch}${location.hash}`,
    changed: true,
  }
}
