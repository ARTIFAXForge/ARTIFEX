/** 草稿框的 DOM id。外部只通过它把光标放回去，不需要持有组件引用。 */
export const composerInputId = 'dsh-composer-input'

/**
 * 把光标放回草稿框（新建对话、点了起手提示之后）。
 *
 * 延一帧：这些调用点都紧跟着一次会导致重渲染的状态更新，同一轮里聚焦会落在
 * 即将被替换掉的那个节点上。
 */
export function focusComposer(): void {
  window.requestAnimationFrame(() => {
    document.getElementById(composerInputId)?.focus()
  })
}
