import { ApiRequestError } from '../../api/client.ts'
import type { CreateWorkspaceInput } from './types.ts'

export type WorkspaceNameValidation =
  | { ok: true; value: CreateWorkspaceInput }
  | { ok: false; reason: 'required' | 'too-long' }

export type WorkspaceCreationError = {
  message: string
  safeToRetry: boolean
}

export function validateWorkspaceName(name: string): WorkspaceNameValidation {
  const trimmed = name.trim()
  if (!trimmed) return { ok: false, reason: 'required' }
  if (trimmed.length > 200) return { ok: false, reason: 'too-long' }
  return { ok: true, value: { name: trimmed } }
}

export function createWorkspaceIdempotencyKey(): string {
  const suffix =
    typeof crypto !== 'undefined' && typeof crypto.randomUUID === 'function'
      ? crypto.randomUUID()
      : `${Date.now().toString(36)}-${Math.random().toString(36).slice(2)}`
  return `artifex-workspace-create-${suffix}`
}

export function describeWorkspaceCreationError(
  error: unknown,
  english: boolean,
): WorkspaceCreationError {
  if (error instanceof ApiRequestError) {
    if (error.status === 0 || error.status >= 500) {
      return {
        message: english
          ? 'The result is uncertain. You can safely retry this same creation request.'
          : '本次创建结果尚不明确，可以安全重试同一次创建请求。',
        safeToRetry: true,
      }
    }
    if (error.status === 403) {
      return {
        message: english
          ? 'Your Organization role no longer allows creating workspaces. Refresh access before trying again.'
          : '你的 Organization 角色已无法创建工作区，请刷新访问权限后再试。',
        safeToRetry: false,
      }
    }
    if (error.status === 404) {
      return {
        message: english
          ? 'This Organization does not exist or you no longer have access to it.'
          : '这个 Organization 不存在，或你已无权访问。',
        safeToRetry: false,
      }
    }
    if (error.status === 409) {
      return { message: error.message, safeToRetry: false }
    }
    return { message: error.message, safeToRetry: false }
  }

  if (error instanceof TypeError) {
    return {
      message: english
        ? 'The result is uncertain. You can safely retry this same creation request.'
        : '本次创建结果尚不明确，可以安全重试同一次创建请求。',
      safeToRetry: true,
    }
  }

  if (error instanceof Error) {
    return { message: error.message, safeToRetry: false }
  }
  return {
    message: english ? 'An unknown error occurred.' : '发生未知错误。',
    safeToRetry: false,
  }
}
