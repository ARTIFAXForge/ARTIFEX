/**
 * 解析设置的**本机偏好**存储。
 *
 * 每一次解析真正生效的设置由后端持久化在对应的 parse run 上。这里存的只是
 * 「这台浏览器上，下次打开导入页
 * 时的默认勾选」——它不是服务端设置，也不跨设备同步。需要跨设备的用户级默认时
 * 必须新增后端存储，不能把 localStorage 假装成服务端配置。
 *
 * 键按 workspace 隔离，避免一个工作区的解析偏好影响另一个工作区。
 */

import { getApiRequestContext } from '../../api/client.ts'
import type { ParseSettings } from './types.ts'

export const defaultParseSettings: ParseSettings = {
  normalize_skills: true,
  hallucination_guard: true,
}

/** 带版本号，形状变更时旧值直接失效而不是被误读。 */
const storageKeyPrefix = 'artifex.resume-parse.settings.v3'

/** 没有活跃工作区时用一个独立的键，避免污染任何真实工作区的偏好。 */
export function parseSettingsStorageKey(workspaceId?: string | null): string {
  const scope = workspaceId?.trim() || 'anonymous'
  return `${storageKeyPrefix}.${scope}`
}

function activeStorageKey(workspaceId?: string | null): string {
  return parseSettingsStorageKey(
    workspaceId === undefined ? getApiRequestContext().workspaceId : workspaceId,
  )
}

/**
 * 隐私模式 / 禁用站点数据时，仅仅是读取 window.localStorage 这个属性就可能抛
 * SecurityError，因此访问器本身也要包在 try 里，不能只包 getItem。
 */
function storage(): Storage | null {
  try {
    return globalThis.localStorage ?? null
  } catch {
    return null
  }
}

function boolean(value: unknown, fallback: boolean): boolean {
  return typeof value === 'boolean' ? value : fallback
}

/** 读不到与读出错在这一层都等价于「没有存过」。 */
function storedText(store: Storage, key: string): string | null {
  try {
    return store.getItem(key)
  } catch {
    return null
  }
}

function parseJson(raw: string): unknown {
  try {
    return JSON.parse(raw)
  } catch {
    return null
  }
}

/**
 * 读取本机偏好。存储内容是上一次会话写下的、不受信任的字符串，
 * 所以逐字段校验后再落到默认值，不整体 as ParseSettings。
 */
export function readParseSettings(workspaceId?: string | null): ParseSettings {
  const store = storage()
  if (store === null) return { ...defaultParseSettings }
  const raw = storedText(store, activeStorageKey(workspaceId))
  if (raw === null) return { ...defaultParseSettings }
  const parsed = parseJson(raw)
  if (parsed === null || typeof parsed !== 'object' || Array.isArray(parsed)) {
    return { ...defaultParseSettings }
  }
  const record = parsed as Record<string, unknown>
  return {
    normalize_skills: boolean(
      record.normalize_skills,
      defaultParseSettings.normalize_skills,
    ),
    hallucination_guard: boolean(
      record.hallucination_guard,
      defaultParseSettings.hallucination_guard,
    ),
  }
}

/** 写失败（隐私模式、配额满）不应影响本次解析，静默降级为不持久化。 */
export function writeParseSettings(
  settings: ParseSettings,
  workspaceId?: string | null,
): void {
  const store = storage()
  if (store === null) return
  try {
    store.setItem(activeStorageKey(workspaceId), JSON.stringify(settings))
  } catch {
    // 忽略：设置仍在内存中生效，只是下次进入页面会回到默认值。
  }
}

/** 供测试与「恢复默认」使用；清除失败同样静默。 */
export function clearParseSettings(workspaceId?: string | null): void {
  const store = storage()
  if (store === null) return
  try {
    store.removeItem(activeStorageKey(workspaceId))
  } catch {
    // 忽略：清不掉旧值不影响当前会话。
  }
}
