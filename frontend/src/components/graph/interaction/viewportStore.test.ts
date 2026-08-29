import assert from 'node:assert/strict'
import { test } from 'node:test'

import { createViewportStore } from './viewportStore.ts'
import { identityViewport, panBy, zoomAt } from './viewport.ts'

test('相同视口不通知订阅者，也不换对象引用', () => {
  const store = createViewportStore()
  let notified = 0
  store.subscribe(() => {
    notified += 1
  })

  const first = store.get()
  store.set({ scale: 1, x: 0, y: 0 })
  assert.equal(notified, 0)
  assert.equal(store.get(), first, 'getSnapshot 必须返回同一引用')

  store.set({ scale: 1.25, x: 0, y: 0 })
  assert.equal(notified, 1)
  assert.notEqual(store.get(), first)
})

test('update 基于当前值推进，可直接串接视口内核的纯函数', () => {
  const store = createViewportStore(identityViewport)
  store.update((current) => panBy(current, 40, -20))
  assert.deepEqual(store.get(), { scale: 1, x: 40, y: -20 })

  const size = { width: 800, height: 600 }
  store.update((current) => zoomAt(current, { x: 400, y: 300 }, 2, size))
  assert.equal(store.get().scale, 2)
})

test('退订后不再收到通知，且计数归零', () => {
  const store = createViewportStore()
  let notified = 0
  const unsubscribe = store.subscribe(() => {
    notified += 1
  })
  assert.equal(store.listenerCount, 1)

  store.set({ scale: 2, x: 0, y: 0 })
  unsubscribe()
  store.set({ scale: 3, x: 0, y: 0 })

  assert.equal(notified, 1)
  assert.equal(store.listenerCount, 0)
})

test('通知期间退订不会漏掉其余订阅者', () => {
  const store = createViewportStore()
  const seen: string[] = []
  const unsubscribeFirst = store.subscribe(() => {
    seen.push('first')
    unsubscribeFirst()
  })
  store.subscribe(() => {
    seen.push('second')
  })

  store.set({ scale: 1.5, x: 0, y: 0 })
  assert.deepEqual(seen, ['first', 'second'])
})
