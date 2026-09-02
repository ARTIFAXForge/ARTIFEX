import assert from 'node:assert/strict'
import { afterEach, describe, it } from 'node:test'

import {
  attentionKindForStatus,
  getBrowserNotificationPermission,
  requestBrowserNotificationPermission,
} from './notifications.ts'

afterEach(() => {
  delete (globalThis as { window?: unknown }).window
  delete (globalThis as { Notification?: unknown }).Notification
})

describe('agent browser notifications', () => {
  it('maps only attention-worthy run boundaries', () => {
    assert.equal(attentionKindForStatus('waiting_input'), 'waiting_input')
    assert.equal(attentionKindForStatus('waiting_decision'), 'waiting_approval')
    assert.equal(attentionKindForStatus('completed'), 'completed')
    assert.equal(attentionKindForStatus('failed'), 'failed')
    assert.equal(attentionKindForStatus('manual_repair'), 'failed')
    assert.equal(attentionKindForStatus('running'), null)
    assert.equal(attentionKindForStatus('cancelled'), null)
  })

  it('fails closed when the browser has no Notification API', async () => {
    ;(globalThis as { window?: unknown }).window = {}
    assert.equal(getBrowserNotificationPermission(), 'unsupported')
    assert.equal(await requestBrowserNotificationPermission(), false)
  })

  it('requests browser permission without persisting any server preference', async () => {
    class NotificationStub {
      static permission: NotificationPermission = 'default'
      static async requestPermission(): Promise<NotificationPermission> {
        NotificationStub.permission = 'granted'
        return 'granted'
      }
    }
    ;(globalThis as { window?: unknown }).window = {
      Notification: NotificationStub,
    }
    ;(globalThis as { Notification?: unknown }).Notification = NotificationStub

    assert.equal(await requestBrowserNotificationPermission(), true)
    assert.equal(getBrowserNotificationPermission(), 'granted')
  })
})
