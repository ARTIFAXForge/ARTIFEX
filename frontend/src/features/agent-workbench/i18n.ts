import { useCallback } from 'react'
import { useLanguagePreference } from '../settings/useLanguagePreference'

export type AgentWorkbenchLanguage = 'zh-CN' | 'en-US'

export function pickAgentText(
  language: AgentWorkbenchLanguage,
  zh: string,
  en: string,
): string {
  return language === 'en-US' ? en : zh
}

export function agentErrorText(
  message: string | null,
  language: AgentWorkbenchLanguage,
  englishFallback: string,
): string | null {
  if (message === null || language !== 'en-US') return message
  return /[\p{Script=Han}]/u.test(message) ? englishFallback : message
}

export function useAgentWorkbenchLanguage() {
  const language = useLanguagePreference()
  const text = useCallback(
    (zh: string, en: string) => pickAgentText(language, zh, en),
    [language],
  )
  return {
    language,
    locale: language === 'en-US' ? 'en-US' : 'zh-CN',
    isEnglish: language === 'en-US',
    text,
  }
}

const runStatusEnglish: Record<string, string> = {
  queued: 'Queued',
  running: 'Running',
  waiting_input: 'Waiting for input',
  waiting_decision: 'Waiting for approval',
  paused: 'Paused',
  completed: 'Completed',
  failed: 'Failed',
  manual_repair: 'Needs manual repair',
  cancelling: 'Cancelling',
  cancelled: 'Cancelled',
}

const streamStatusEnglish: Record<string, string> = {
  idle: 'Disconnected',
  connecting: 'Connecting',
  open: 'Live connection active',
  reconnecting: 'Connection lost, reconnecting',
  recovering: 'Recovering missed events',
  unauthorized: 'Session expired. Sign in again',
  forbidden: 'Your role cannot subscribe to this workspace',
  stopped: 'Live connection stopped. Refresh the page',
}

const effortEnglish: Record<string, string> = {
  '': 'Model default',
  none: 'None',
  minimal: 'Minimal',
  low: 'Low',
  medium: 'Medium',
  high: 'High',
  xhigh: 'Extra high',
}

const effortDescriptionEnglish: Record<string, string> = {
  '': 'Use the model profile default',
  none: 'Skip additional reasoning',
  minimal: 'Fastest response with minimal reasoning',
  low: 'Light reasoning for straightforward tasks',
  medium: 'Balanced speed and depth',
  high: 'Deeper reasoning for complex tasks',
  xhigh: 'Maximum depth for the hardest tasks',
}

export function agentRunStatusLabel(
  status: string,
  language: AgentWorkbenchLanguage,
  chineseLabel: string,
): string {
  return language === 'en-US'
    ? runStatusEnglish[status] ?? status
    : chineseLabel
}

export function agentStreamStatusLabel(
  status: string,
  language: AgentWorkbenchLanguage,
  chineseLabel: string,
): string {
  return language === 'en-US'
    ? streamStatusEnglish[status] ?? status
    : chineseLabel
}

export function agentEffortLabel(
  effort: string,
  language: AgentWorkbenchLanguage,
  chineseLabel: string,
): string {
  return language === 'en-US'
    ? effortEnglish[effort] ?? effort
    : chineseLabel
}

export function agentEffortDescription(
  effort: string,
  language: AgentWorkbenchLanguage,
  chineseDescription: string,
): string {
  return language === 'en-US'
    ? effortDescriptionEnglish[effort] ?? effort
    : chineseDescription
}

export function agentWorkspaceRoleLabel(
  role: string,
  language: AgentWorkbenchLanguage,
): string {
  if (language !== 'en-US') return role
  return ({ owner: 'Owner', admin: 'Admin', member: 'Member' } as Record<string, string>)[role]
    ?? role
}
