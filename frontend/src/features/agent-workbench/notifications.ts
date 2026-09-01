import type { AgentRunStatus } from '../agent/types'

export type BrowserNotificationPermission = NotificationPermission | 'unsupported'
export type AgentAttentionKind =
  | 'waiting_input'
  | 'waiting_approval'
  | 'completed'
  | 'failed'

export function getBrowserNotificationPermission(): BrowserNotificationPermission {
  if (typeof window === 'undefined' || !('Notification' in window)) {
    return 'unsupported'
  }
  return Notification.permission
}

export async function requestBrowserNotificationPermission(): Promise<boolean> {
  if (getBrowserNotificationPermission() === 'unsupported') return false
  try {
    return await Notification.requestPermission() === 'granted'
  } catch {
    return false
  }
}

export function showAgentDesktopNotification(title: string, body: string): void {
  if (getBrowserNotificationPermission() !== 'granted') return
  try {
    new Notification(title, { body, tag: 'artifex-agent-status' })
  } catch {
    // 浏览器或宿主拒绝系统通知时，页签提示仍然可用。
  }
}

export function playAgentNotificationTone(): void {
  if (typeof window === 'undefined') return
  const AudioContextClass = window.AudioContext
    ?? (window as typeof window & {
      webkitAudioContext?: typeof AudioContext
    }).webkitAudioContext
  if (!AudioContextClass) return
  try {
    const context = new AudioContextClass()
    const oscillator = context.createOscillator()
    const gain = context.createGain()
    oscillator.type = 'sine'
    oscillator.frequency.value = 660
    gain.gain.setValueAtTime(0.0001, context.currentTime)
    gain.gain.exponentialRampToValueAtTime(0.08, context.currentTime + 0.015)
    gain.gain.exponentialRampToValueAtTime(0.0001, context.currentTime + 0.14)
    oscillator.connect(gain)
    gain.connect(context.destination)
    oscillator.start()
    oscillator.stop(context.currentTime + 0.15)
    oscillator.addEventListener('ended', () => void context.close(), {
      once: true,
    })
  } catch {
    // 自动播放策略可能拒绝非手势触发的音频；不影响其他通知渠道。
  }
}

export function attentionKindForStatus(
  status: AgentRunStatus,
): AgentAttentionKind | null {
  if (status === 'waiting_input') return 'waiting_input'
  if (status === 'waiting_decision') return 'waiting_approval'
  if (status === 'completed') return 'completed'
  if (status === 'failed' || status === 'manual_repair') return 'failed'
  return null
}
