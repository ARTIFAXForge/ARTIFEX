import type { AgentReasoningEffort } from '../../agent/types'

/**
 * 工作台自己的偏好。
 *
 * 主题不在这里——它是全站的，走 components/shell/theme.ts 那一份，
 * 在这一页里改主题应该和在顶栏里改是同一件事。
 */
export type WorkbenchSettings = {
  /** 正文字号（px），12–17；界面所有字阶按同一增量随动。 */
  fontSize: number
  /**
   * 新建运行时默认带上的推理档位。
   * `''` 表示不显式指定，由服务端的模型 profile 决定。
   */
  defaultEffort: AgentReasoningEffort | ''
  /** 运行结束时是否把标题栏的运行胶囊留在原地（关掉更安静）。 */
  keepRunPill: boolean
}

export const fontSizeMin = 12
export const fontSizeMax = 17

export const defaultWorkbenchSettings: WorkbenchSettings = {
  fontSize: 14,
  defaultEffort: '',
  keepRunPill: true,
}

const storageKey = 'artifex:agent-workbench:settings'

const efforts: readonly (AgentReasoningEffort | '')[] = [
  '',
  'off',
  'minimal',
  'low',
  'medium',
  'high',
  'xhigh',
  'max',
]

export function isReasoningEffort(
  value: unknown,
): value is AgentReasoningEffort | '' {
  return efforts.some((effort) => effort === value)
}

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
    return {
      fontSize: clampFontSize(record.fontSize),
      defaultEffort: isReasoningEffort(record.defaultEffort)
        ? record.defaultEffort
        : defaultWorkbenchSettings.defaultEffort,
      keepRunPill:
        typeof record.keepRunPill === 'boolean'
          ? record.keepRunPill
          : defaultWorkbenchSettings.keepRunPill,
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

export function clampFontSize(value: unknown): number {
  if (typeof value !== 'number' || !Number.isFinite(value)) {
    return defaultWorkbenchSettings.fontSize
  }
  return Math.min(fontSizeMax, Math.max(fontSizeMin, Math.round(value)))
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

export const reasoningEffortOptions: readonly (AgentReasoningEffort | '')[] =
  efforts
