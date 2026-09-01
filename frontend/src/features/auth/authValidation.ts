import type { BootstrapCompleteInput, LoginInput } from './api'

export const AUTH_EMAIL_MAX_LENGTH = 254
export const AUTH_NAME_MAX_LENGTH = 200
export const AUTH_PASSWORD_MAX_LENGTH = 128
export const AUTH_BOOTSTRAP_PASSWORD_MIN_LENGTH = 15

export type LoginField = keyof LoginInput
export type LoginValidationErrors = Partial<Record<LoginField, string>>

export type BootstrapFormInput = BootstrapCompleteInput & {
  passwordConfirmation: string
}

export type BootstrapField = keyof BootstrapFormInput
export type BootstrapValidationErrors = Partial<
  Record<BootstrapField, string>
>

const emailPattern = /^[^\s@]+@[^\s@]+\.[^\s@]+$/u

function getEmailError(value: string, english: boolean): string | undefined {
  const email = value.trim()
  if (!email) return english ? 'Enter your email.' : '请输入邮箱。'
  if (email.length > AUTH_EMAIL_MAX_LENGTH || !emailPattern.test(email)) {
    return english ? 'Enter a valid email address.' : '请输入有效的邮箱地址。'
  }
  return undefined
}

function getRequiredNameError(value: string, label: string, english: boolean) {
  const normalized = value.trim()
  if (!normalized) return english ? `Enter ${label.toLowerCase()}.` : `请输入${label}。`
  if (normalized.length > AUTH_NAME_MAX_LENGTH) {
    return english ? `${label} cannot exceed ${AUTH_NAME_MAX_LENGTH} characters.` : `${label}不能超过 ${AUTH_NAME_MAX_LENGTH} 个字符。`
  }
  return undefined
}

export function validateLoginInput(input: LoginInput, english = false): LoginValidationErrors {
  const errors: LoginValidationErrors = {}
  const emailError = getEmailError(input.email, english)
  if (emailError) errors.email = emailError

  if (!input.password) {
    errors.password = english ? 'Enter your password.' : '请输入密码。'
  } else if (input.password.length > AUTH_PASSWORD_MAX_LENGTH) {
    errors.password = english ? `Password cannot exceed ${AUTH_PASSWORD_MAX_LENGTH} characters.` : `密码不能超过 ${AUTH_PASSWORD_MAX_LENGTH} 个字符。`
  }

  return errors
}

export function validateBootstrapInput(
  input: BootstrapFormInput,
  english = false,
): BootstrapValidationErrors {
  const errors: BootstrapValidationErrors = {}
  const emailError = getEmailError(input.email, english)
  if (emailError) errors.email = emailError

  const nameErrors: Array<
    [keyof Pick<
      BootstrapCompleteInput,
      'display_name' | 'organization_name' | 'workspace_name'
    >, string]
  > = [
    ['display_name', english ? 'Display name' : '显示名称'],
    ['organization_name', english ? 'Organization name' : '组织名称'],
    ['workspace_name', english ? 'Workspace name' : '工作区名称'],
  ]
  for (const [field, label] of nameErrors) {
    const error = getRequiredNameError(input[field], label, english)
    if (error) errors[field] = error
  }

  if (!input.password) {
    errors.password = english ? 'Set a password.' : '请设置密码。'
  } else if (input.password.length < AUTH_BOOTSTRAP_PASSWORD_MIN_LENGTH) {
    errors.password = english ? `Password must contain at least ${AUTH_BOOTSTRAP_PASSWORD_MIN_LENGTH} characters.` : `密码至少需要 ${AUTH_BOOTSTRAP_PASSWORD_MIN_LENGTH} 个字符。`
  } else if (input.password.length > AUTH_PASSWORD_MAX_LENGTH) {
    errors.password = english ? `Password cannot exceed ${AUTH_PASSWORD_MAX_LENGTH} characters.` : `密码不能超过 ${AUTH_PASSWORD_MAX_LENGTH} 个字符。`
  }

  if (!input.passwordConfirmation) {
    errors.passwordConfirmation = english ? 'Enter the password again.' : '请再次输入密码。'
  } else if (input.password !== input.passwordConfirmation) {
    errors.passwordConfirmation = english ? 'The passwords do not match.' : '两次输入的密码不一致。'
  }

  return errors
}

export function hasValidationErrors(
  errors: LoginValidationErrors | BootstrapValidationErrors,
): boolean {
  return Object.keys(errors).length > 0
}
