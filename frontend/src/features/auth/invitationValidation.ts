import type { LanguagePreference } from '../settings/settingsPreferences.ts'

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
  language: LanguagePreference = 'zh-CN',
): InvitationAcceptValidationErrors {
  const english = language === 'en-US'
  const errors: InvitationAcceptValidationErrors = {}
  const displayName = input.display_name.trim()

  if (
    input.token.length < INVITATION_TOKEN_MIN_LENGTH ||
    input.token.length > INVITATION_TOKEN_MAX_LENGTH
  ) {
    errors.token = english
      ? 'This invitation link is invalid. Ask an administrator for a new one.'
      : '邀请链接无效，请向管理员获取新的邀请。'
  }

  if (!displayName) {
    errors.display_name = english ? 'Enter a display name.' : '请输入显示名称。'
  } else if (displayName.length > INVITATION_DISPLAY_NAME_MAX_LENGTH) {
    errors.display_name = english
      ? `Display name cannot exceed ${INVITATION_DISPLAY_NAME_MAX_LENGTH} characters.`
      : `显示名称不能超过 ${INVITATION_DISPLAY_NAME_MAX_LENGTH} 个字符。`
  }

  if (!input.password) {
    errors.password = english ? 'Enter a password.' : '请输入密码。'
  } else if (input.password.length < INVITATION_PASSWORD_MIN_LENGTH) {
    errors.password = english
      ? `Password must be at least ${INVITATION_PASSWORD_MIN_LENGTH} characters.`
      : `密码至少需要 ${INVITATION_PASSWORD_MIN_LENGTH} 个字符。`
  } else if (input.password.length > INVITATION_PASSWORD_MAX_LENGTH) {
    errors.password = english
      ? `Password cannot exceed ${INVITATION_PASSWORD_MAX_LENGTH} characters.`
      : `密码不能超过 ${INVITATION_PASSWORD_MAX_LENGTH} 个字符。`
  }

  if (!input.passwordConfirmation) {
    errors.passwordConfirmation = english ? 'Enter your password again.' : '请再次输入密码。'
  } else if (
    input.passwordConfirmation.length > INVITATION_PASSWORD_MAX_LENGTH
  ) {
    errors.passwordConfirmation = english
      ? `Password confirmation cannot exceed ${INVITATION_PASSWORD_MAX_LENGTH} characters.`
      : `确认密码不能超过 ${INVITATION_PASSWORD_MAX_LENGTH} 个字符。`
  } else if (input.passwordConfirmation !== input.password) {
    errors.passwordConfirmation = english ? 'The passwords do not match.' : '两次输入的密码不一致。'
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
