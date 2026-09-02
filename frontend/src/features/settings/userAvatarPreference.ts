import { useCallback, useSyncExternalStore } from 'react'

const legacyAvatarStoragePrefix = 'artifex:user-avatar:v1:'
const avatarChangeEvent = 'artifex:user-avatar-change'
const supportedAvatarTypes = new Set(['image/jpeg', 'image/png', 'image/webp'])
const avatarOverrides = new Map<string, string | null>()

export const maxUserAvatarBytes = 1024 * 1024

export type UserAvatarPreferenceErrorCode =
  | 'unsupported_type'
  | 'file_too_large'
  | 'read_failed'
  | 'upload_failed'

export class UserAvatarPreferenceError extends Error {
  readonly code: UserAvatarPreferenceErrorCode

  constructor(code: UserAvatarPreferenceErrorCode) {
    super(code)
    this.name = 'UserAvatarPreferenceError'
    this.code = code
  }
}

function legacyAvatarStorageKey(userId: string): string {
  return `${legacyAvatarStoragePrefix}${encodeURIComponent(userId)}`
}

function isSupportedAvatarDataUrl(value: string): boolean {
  return /^data:image\/(?:jpeg|png|webp);base64,/i.test(value)
}

function isSupportedAvatarUrl(value: string): boolean {
  return (
    isSupportedAvatarDataUrl(value)
    || value.startsWith('blob:')
    || /^\/api\/v1\/auth\/me\/avatar(?:\?|$)/.test(value)
  )
}

export function readLegacyUserAvatar(userId: string): string | null {
  if (!userId) return null
  try {
    const value = window.localStorage.getItem(legacyAvatarStorageKey(userId))
    return value && isSupportedAvatarDataUrl(value) ? value : null
  } catch {
    return null
  }
}

export function removeLegacyUserAvatar(userId: string): void {
  if (!userId) return
  try {
    window.localStorage.removeItem(legacyAvatarStorageKey(userId))
  } catch {
    // 迁移成功后清理旧缓存失败不应覆盖服务端已经保存好的头像。
  }
}

function notifyUserAvatarChanged(userId: string): void {
  window.dispatchEvent(new CustomEvent<{ userId: string }>(avatarChangeEvent, {
    detail: { userId },
  }))
}

export function setUserAvatarOverride(userId: string, avatarUrl: string | null): void {
  if (!userId || (avatarUrl !== null && !isSupportedAvatarUrl(avatarUrl))) {
    throw new UserAvatarPreferenceError('read_failed')
  }
  avatarOverrides.set(userId, avatarUrl)
  notifyUserAvatarChanged(userId)
}

export function clearUserAvatarOverride(userId: string): void {
  if (!userId) return
  avatarOverrides.delete(userId)
  notifyUserAvatarChanged(userId)
}

export function readUserAvatar(
  userId: string,
  serverAvatarUrl: string | null = null,
): string | null {
  if (!userId) return null
  if (avatarOverrides.has(userId)) {
    return avatarOverrides.get(userId) ?? null
  }
  return serverAvatarUrl || readLegacyUserAvatar(userId)
}

export function validateUserAvatarFile(file: File): void {
  if (!supportedAvatarTypes.has(file.type)) {
    throw new UserAvatarPreferenceError('unsupported_type')
  }
  if (!file.size || file.size > maxUserAvatarBytes) {
    throw new UserAvatarPreferenceError('file_too_large')
  }
}

export function legacyUserAvatarToFile(dataUrl: string): File {
  if (!isSupportedAvatarDataUrl(dataUrl)) {
    throw new UserAvatarPreferenceError('read_failed')
  }
  const [metadata, encoded] = dataUrl.split(',', 2)
  const contentType = metadata?.match(/^data:([^;]+);base64$/i)?.[1]
  if (!contentType || !encoded || !supportedAvatarTypes.has(contentType)) {
    throw new UserAvatarPreferenceError('read_failed')
  }
  try {
    const binary = window.atob(encoded)
    const content = new Uint8Array(binary.length)
    for (let index = 0; index < binary.length; index += 1) {
      content[index] = binary.charCodeAt(index)
    }
    const extension = contentType === 'image/jpeg' ? 'jpg' : contentType.slice(6)
    return new File([content], `avatar.${extension}`, { type: contentType })
  } catch {
    throw new UserAvatarPreferenceError('read_failed')
  }
}

function subscribeUserAvatar(userId: string, listener: () => void): () => void {
  function handleChange(event: Event): void {
    if (
      event instanceof CustomEvent
      && (event.detail as { userId?: unknown } | null)?.userId === userId
    ) {
      listener()
    }
  }

  window.addEventListener(avatarChangeEvent, handleChange)
  return () => window.removeEventListener(avatarChangeEvent, handleChange)
}

export function useUserAvatar(
  userId: string,
  serverAvatarUrl: string | null = null,
): string | null {
  const subscribe = useCallback(
    (listener: () => void) => subscribeUserAvatar(userId, listener),
    [userId],
  )
  const getSnapshot = useCallback(
    () => readUserAvatar(userId, serverAvatarUrl),
    [serverAvatarUrl, userId],
  )
  return useSyncExternalStore(subscribe, getSnapshot, () => serverAvatarUrl)
}
