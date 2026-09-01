import {
  disableAgentPushSubscription,
  upsertAgentPushSubscription,
} from '../agent/api'

export function supportsAgentPushNotifications(): boolean {
  return typeof navigator !== 'undefined'
    && 'serviceWorker' in navigator
    && 'PushManager' in window
}

export async function enableAgentPushNotifications(
  vapidPublicKey: string,
): Promise<boolean> {
  if (!supportsAgentPushNotifications()) return false
  try {
    await navigator.serviceWorker.register('/agent-notifications-sw.js', {
      scope: '/',
    })
    const registration = await navigator.serviceWorker.ready
    let subscription = await registration.pushManager.getSubscription()
    subscription ??= await registration.pushManager.subscribe({
      userVisibleOnly: true,
      applicationServerKey: decodeBase64Url(vapidPublicKey),
    })
    const json = subscription.toJSON()
    const p256dh = json.keys?.p256dh
    const auth = json.keys?.auth
    if (!p256dh || !auth) return false
    await upsertAgentPushSubscription({
      endpoint: subscription.endpoint,
      keys: { p256dh, auth },
    })
    return true
  } catch {
    return false
  }
}

export async function disableAgentPushNotifications(): Promise<void> {
  if (!supportsAgentPushNotifications()) return
  try {
    const registration = await navigator.serviceWorker.getRegistration(
      '/agent-notifications-sw.js',
    )
    const subscription = await registration?.pushManager.getSubscription()
    if (!subscription) return
    await disableAgentPushSubscription(subscription.endpoint).catch(() => undefined)
    await subscription.unsubscribe()
  } catch {
    // Disabling the local preference must not be blocked by browser cleanup.
  }
}

function decodeBase64Url(value: string): Uint8Array<ArrayBuffer> {
  const padding = '='.repeat((4 - value.length % 4) % 4)
  const base64 = (value + padding).replace(/-/g, '+').replace(/_/g, '/')
  const raw = window.atob(base64)
  const bytes = new Uint8Array(new ArrayBuffer(raw.length))
  for (let index = 0; index < raw.length; index += 1) {
    bytes[index] = raw.charCodeAt(index)
  }
  return bytes
}
