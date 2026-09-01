import type { AgentReasoningEffort } from '../../agent/types'

export type AgentNotificationSettings = {
  desktop: boolean
  webPush: boolean
  email: boolean
  sound: boolean
  tabBadge: boolean
  waitingInput: boolean
  waitingApproval: boolean
  completed: boolean
  failed: boolean
}

export type AgentContextSettings = {
  historyEnabled: boolean
  historyRetentionDays: number
}

export const defaultAgentNotificationSettings: AgentNotificationSettings = {
  desktop: false,
  webPush: false,
  email: false,
  sound: false,
  tabBadge: true,
  waitingInput: true,
  waitingApproval: true,
  completed: true,
  failed: true,
}

export const defaultAgentContextSettings: AgentContextSettings = {
  historyEnabled: true,
  historyRetentionDays: 90,
}

/**
 * 工作台自己的偏好。
 *
 * 主题不在这里——它由全站设置统一管理，走 components/shell/theme.ts。
 */
export type WorkbenchSettings = {
  /** 运行结束时是否把标题栏的运行胶囊留在原地（关掉更安静）。 */
  keepRunPill: boolean
  /** 服务端同步的通知偏好。桌面权限本身仍由当前浏览器管理。 */
  notifications: AgentNotificationSettings
  /** 服务端实际执行的会话历史引用策略。 */
  context: AgentContextSettings
}

export const defaultWorkbenchSettings: WorkbenchSettings = {
  keepRunPill: true,
  notifications: defaultAgentNotificationSettings,
  context: defaultAgentContextSettings,
}

const storageKey = 'artifex:agent-workbench:settings'

/**
 * 读回持久化偏好。任何一个字段坏掉都只回退**那一个**字段，
 * 而不是把整份设置丢掉——用户改过的其他项没有理由跟着一起消失。
 */
export function readWorkbenchSettings(): WorkbenchSettings {
  try {
    const raw = window.localStorage.getItem(storageKey)
    if (raw === null) return defaultWorkbenchSettings
    const parsed: unknown = JSON.parse(raw)
    if (typeof parsed !== 'object' || parsed === null) {
      return defaultWorkbenchSettings
    }
    const record = parsed as Record<string, unknown>
    const notifications = readNotifications(record.notifications)
    const context = readContext(record.context)
    return {
      keepRunPill:
        typeof record.keepRunPill === 'boolean'
          ? record.keepRunPill
          : defaultWorkbenchSettings.keepRunPill,
      notifications,
      context,
    }
  } catch {
    // 隐私模式读不到存储，或者存的是坏 JSON：默认值是安全的退路。
    return defaultWorkbenchSettings
  }
}

export function writeWorkbenchSettings(settings: WorkbenchSettings): void {
  try {
    window.localStorage.setItem(storageKey, JSON.stringify(settings))
  } catch {
    // 存不下只影响下次打开时的记忆，不影响本次生效。
  }
}

function readNotifications(value: unknown): AgentNotificationSettings {
  if (typeof value !== 'object' || value === null) {
    return defaultAgentNotificationSettings
  }
  const record = value as Record<string, unknown>
  const read = (
    key: keyof AgentNotificationSettings,
  ): boolean => typeof record[key] === 'boolean'
    ? record[key]
    : defaultAgentNotificationSettings[key]
  return {
    desktop: read('desktop'),
    webPush: read('webPush'),
    email: read('email'),
    sound: read('sound'),
    tabBadge: read('tabBadge'),
    waitingInput: read('waitingInput'),
    waitingApproval: read('waitingApproval'),
    completed: read('completed'),
    failed: read('failed'),
  }
}

function readContext(value: unknown): AgentContextSettings {
  if (typeof value !== 'object' || value === null) {
    return defaultAgentContextSettings
  }
  const record = value as Record<string, unknown>
  const historyRetentionDays = record.historyRetentionDays
  return {
    historyEnabled: typeof record.historyEnabled === 'boolean'
      ? record.historyEnabled
      : defaultAgentContextSettings.historyEnabled,
    historyRetentionDays:
      typeof historyRetentionDays === 'number'
      && Number.isInteger(historyRetentionDays)
      && historyRetentionDays >= 1
      && historyRetentionDays <= 365
        ? historyRetentionDays
        : defaultAgentContextSettings.historyRetentionDays,
  }
}

/** 档位在界面上的说法。空串是「不指定」。 */
export const effortLabels: Record<AgentReasoningEffort | '', string> = {
  '': '默认档位',
  off: '关闭推理',
  minimal: '极简',
  low: '低',
  medium: '中',
  high: '高',
  xhigh: '很高',
  max: '最高',
}

export const effortDescriptions: Record<AgentReasoningEffort | '', string> = {
  '': '由服务端的模型 profile 决定',
  off: '不做额外推理，最快',
  minimal: '只做必要的推理',
  low: '轻量推理，适合检索类任务',
  medium: '默认强度的推理',
  high: '更长的推理，适合分析与规划',
  xhigh: '很长的推理，明显更慢',
  max: '最长推理，只在难题上值得',
}
