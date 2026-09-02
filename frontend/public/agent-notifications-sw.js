self.addEventListener('push', (event) => {
  let payload = {}
  try {
    payload = event.data ? event.data.json() : {}
  } catch {
    payload = { body: event.data ? event.data.text() : '' }
  }
  const title = payload.title || 'ARTIFEX Agent'
  const options = {
    body: payload.body || 'Agent 运行状态已更新。',
    icon: '/artifex-agent-mark.png',
    badge: '/artifex-agent-mark.png',
    tag: payload.tag || 'artifex-agent-status',
    renotify: true,
    data: payload.data || { url: '/app/agent' },
  }
  event.waitUntil(self.registration.showNotification(title, options))
})

self.addEventListener('notificationclick', (event) => {
  event.notification.close()
  const target = event.notification.data?.url || '/app/agent'
  event.waitUntil((async () => {
    const windows = await self.clients.matchAll({
      type: 'window',
      includeUncontrolled: true,
    })
    const absoluteTarget = new URL(target, self.location.origin).href
    for (const client of windows) {
      if ('focus' in client) {
        if ('navigate' in client) await client.navigate(absoluteTarget)
        return client.focus()
      }
    }
    return self.clients.openWindow(absoluteTarget)
  })())
})
