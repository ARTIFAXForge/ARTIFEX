/**
 * 侧栏（`.workspace-navigation`）在 `max-width: 959px` 下被 CSS 隐藏，顶栏的
 * `.app-topbar__workbench-user` 正好在同一断点显示——两者是互补的，任何时刻只有
 * 一个用户菜单在屏幕上。
 *
 * SSO 绑定回调此前只挂在侧栏那个菜单上，于是在 <960px 绑定完成后：回调被一个
 * 不可见的组件消费掉，用户看不到任何结果，sessionStorage 的标记又已清除，
 * 连重放都不行。要把回调交给「当前真正可见的那个菜单」，就必须让 JS 知道
 * 这个断点，而 `display: none` 是读不出来的。
 *
 * 断点值必须与 WorkspaceRail.css / App.css 里的 959px 保持一致。
 */
export const RAIL_HIDDEN_QUERY = '(max-width: 959px)'

function getMediaQueryList(): MediaQueryList | null {
  if (typeof window === 'undefined' || typeof window.matchMedia !== 'function') {
    return null
  }
  return window.matchMedia(RAIL_HIDDEN_QUERY)
}

export function subscribeToRailVisibility(onChange: () => void): () => void {
  const query = getMediaQueryList()
  if (!query) return () => undefined
  query.addEventListener('change', onChange)
  return () => query.removeEventListener('change', onChange)
}

/**
 * 读快照。`matchMedia` 缺席时返回 false——桌面宽度是默认布局，把侧栏当作可见比
 * 反过来更安全：顶栏菜单此时本来就是 `display: none`。
 */
export function isRailHidden(): boolean {
  return getMediaQueryList()?.matches ?? false
}
