import {
  INVITATION_DISPLAY_NAME_MAX_LENGTH,
  INVITATION_PASSWORD_MAX_LENGTH,
  INVITATION_PASSWORD_MIN_LENGTH,
  type InvitationLocation,
} from './invitationValidation.ts'
import type { LanguagePreference } from '../settings/settingsPreferences.ts'

export const INVITE_LINK_CODE_MIN_LENGTH = 32
export const INVITE_LINK_CODE_MAX_LENGTH = 200

export type InviteLinkJoinFormInput = {
  code: string
  email: string
  display_name: string
  password: string
  passwordConfirmation: string
}

export type InviteLinkJoinField = keyof InviteLinkJoinFormInput

export type InviteLinkJoinValidationErrors = Partial<
  Record<InviteLinkJoinField, string>
>

export type ConsumedInviteLinkCode = {
  code: string | null
  sanitizedHref: string
  changed: boolean
}

/**
 * The server accepts any RFC-valid address; this only catches obviously
 * malformed input before a round trip.
 */
function looksLikeEmail(value: string): boolean {
  return /^[^\s@]+@[^\s@]+\.[^\s@]+$/.test(value)
}

export function validateInviteLinkJoinInput(
  input: InviteLinkJoinFormInput,
  language: LanguagePreference = 'zh-CN',
): InviteLinkJoinValidationErrors {
  const english = language === 'en-US'
  const errors: InviteLinkJoinValidationErrors = {}
  const displayName = input.display_name.trim()
  const email = input.email.trim()

  if (
    input.code.length < INVITE_LINK_CODE_MIN_LENGTH ||
    input.code.length > INVITE_LINK_CODE_MAX_LENGTH
  ) {
    errors.code = english
      ? 'This invitation link is invalid. Ask an administrator for a new one.'
      : '邀请链接无效，请向管理员获取新的链接。'
  }

  if (!email) {
    errors.email = english ? 'Enter your email.' : '请输入邮箱。'
  } else if (!looksLikeEmail(email)) {
    errors.email = english ? 'Enter a valid email address.' : '邮箱格式不正确。'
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
    errors.passwordConfirmation = english
      ? 'Enter your password again.'
      : '请再次输入密码。'
  } else if (
    input.passwordConfirmation.length > INVITATION_PASSWORD_MAX_LENGTH
  ) {
    errors.passwordConfirmation = english
      ? `Password confirmation cannot exceed ${INVITATION_PASSWORD_MAX_LENGTH} characters.`
      : `确认密码不能超过 ${INVITATION_PASSWORD_MAX_LENGTH} 个字符。`
  } else if (input.passwordConfirmation !== input.password) {
    errors.passwordConfirmation = english
      ? 'The passwords do not match.'
      : '两次输入的密码不一致。'
  }

  return errors
}

export function hasInviteLinkValidationErrors(
  errors: InviteLinkJoinValidationErrors,
): boolean {
  return Object.keys(errors).length > 0
}

/**
 * Same treatment the one-time token gets: read the code once, then strip it
 * from the address bar so it does not survive in history or a shared screenshot.
 */
export function consumeInviteLinkCodeFromLocation(
  location: InvitationLocation,
): ConsumedInviteLinkCode {
  const parameters = new URLSearchParams(location.search)

  if (!parameters.has('code')) {
    return {
      code: null,
      sanitizedHref: `${location.pathname}${location.search}${location.hash}`,
      changed: false,
    }
  }

  const code = parameters.get('code') ?? ''
  parameters.delete('code')

  const remainingQuery = parameters.toString()
  const sanitizedSearch = remainingQuery ? `?${remainingQuery}` : ''

  return {
    code,
    sanitizedHref: `${location.pathname}${sanitizedSearch}${location.hash}`,
    changed: true,
  }
}
