/**
 * 视口的外部存储。
 *
 * 视口必须离开 React state：旧实现每次 pointermove 都 `setViewport`，
 * 一次拖拽就是几十次整棵子树重渲染（1485 条边的快照约 4500 个 DOM 元素）。
 * 这里把视口存在组件之外，绘制走 rAF 直接读，只有真正需要显示倍率的那一小块
 * UI 通过 `useSyncExternalStore` 选择性订阅。
 *
 * 纯逻辑：不碰 DOM、不认识 React，`subscribe/getSnapshot` 只是恰好符合
 * `useSyncExternalStore` 的形状。
 */

import { identityViewport, type Viewport } from './viewport.ts'

export type ViewportStore = {
  /** getSnapshot：同一视口下必须返回同一个对象引用，否则会触发无限重渲染。 */
  get(): Viewport
  set(next: Viewport): void
  update(updater: (current: Viewport) => Viewport): void
  subscribe(listener: () => void): () => void
  /** 当前订阅者数量，供测试断言卸载后没有泄漏。 */
  readonly listenerCount: number
}

function sameViewport(left: Viewport, right: Viewport): boolean {
  return left.scale === right.scale && left.x === right.x && left.y === right.y
}

export function createViewportStore(
  initial: Viewport = identityViewport,
): ViewportStore {
  let current: Viewport = initial
  const listeners = new Set<() => void>()

  const set = (next: Viewport): void => {
    if (sameViewport(current, next)) return
    current = next
    for (const listener of [...listeners]) listener()
  }

  return {
    get(): Viewport {
      return current
    },
    set,
    update(updater: (value: Viewport) => Viewport): void {
      set(updater(current))
    },
    subscribe(listener: () => void): () => void {
      listeners.add(listener)
      return () => {
        listeners.delete(listener)
      }
    },
    get listenerCount(): number {
      return listeners.size
    },
  }
}
