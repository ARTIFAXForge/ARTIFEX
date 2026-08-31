/**
 * 三栏框架的纯让位求解器。
 *
 * 让位顺序由契约固定：先压缩「详情」栏保住中栏的下限，压到底还不够就把详情栏
 * 收成 0（**派生**的 0，不回写用户的宽度偏好，所以窗口变宽会自动恢复），最后
 * 由中栏吸收剩下的亏空。侧栏永远不让位——它的渲染宽度要么是拖拽偏好，要么是
 * 收起后的固定导轨。
 *
 * 求解器本身不含断点：`SIDEBAR_AUTO_COLLAPSE` 由 AppFrame 消费，在调用之前就
 * 决定好侧栏的有效偏好。函数是纯的，没有迟滞——输出只是 (可用宽度, 偏好) 的
 * 函数，所以窗口变宽时的恢复是自动的。
 */

/** 一帧解出来的三个宽度。中栏只有在最后兜底那一步才可能低于 CENTER_MIN。 */
export type Columns = {
  sidebar: number
  center: number
  details: number
}

/** 中栏下限；只有最后的兜底分支允许突破。 */
export const CENTER_MIN = 640
/** 侧栏拖拽下限。 */
export const SIDEBAR_MIN = 264
/** 侧栏拖拽上限。 */
export const SIDEBAR_MAX = 420
/** 侧栏未被拖拽过时的宽度。 */
export const SIDEBAR_DEFAULT = 280
/** 收起后的导轨：16px 边距之间放一列 24px 图标。 */
export const SIDEBAR_COLLAPSED = 56
/** 低于这个可用宽度侧栏自动收成导轨；此宽度下手动展开会挤压中栏。 */
export const SIDEBAR_AUTO_COLLAPSE = 1024
/** 详情栏拖拽下限。 */
export const DETAILS_MIN = 300
/** 详情栏拖拽上限。 */
export const DETAILS_MAX = 520
/** 详情栏未被拖拽过时的宽度。 */
export const DETAILS_DEFAULT = 360

/** 把请求宽度夹进契约区间。 */
export function clampWidth(px: number, min: number, max: number): number {
  return Math.min(max, Math.max(min, Math.round(px)))
}

/**
 * 解一帧的三栏宽度。
 *
 * @param viewport 框架自身的可用宽度（不是窗口宽度：收起侧栏会加宽这一列而
 *   窗口没变，所以必须量框架）。
 * @param sidebar 侧栏宽度偏好，0 表示收起。
 * @param details 详情栏宽度偏好，0 表示关闭。
 * @returns 解出的三个宽度；details 为 0 表示视觉上关闭（但从不卸载子树）。
 */
export function computeColumns(
  viewport: number,
  sidebar: number,
  details: number,
): Columns {
  const s =
    sidebar === 0
      ? SIDEBAR_COLLAPSED
      : clampWidth(sidebar, SIDEBAR_MIN, SIDEBAR_MAX)
  const d0 = details === 0 ? 0 : clampWidth(details, DETAILS_MIN, DETAILS_MAX)

  // 第一步：按偏好宽度就放得下。
  if (s + d0 + CENTER_MIN <= viewport) {
    return { sidebar: s, center: viewport - s - d0, details: d0 }
  }

  // 第二步：把详情栏往下限压。
  const d1 = d0 === 0 ? 0 : Math.max(DETAILS_MIN, viewport - s - CENTER_MIN)
  if (s + d1 + CENTER_MIN <= viewport) {
    return { sidebar: s, center: CENTER_MIN, details: d1 }
  }

  // 第三步：收掉详情栏（派生值，不动偏好），中栏吸收剩余亏空。
  return { sidebar: s, center: Math.max(0, viewport - s), details: 0 }
}
