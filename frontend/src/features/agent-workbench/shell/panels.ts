import { DETAILS_DEFAULT, SIDEBAR_DEFAULT } from './columns'

/** 三栏的宽度偏好。0 表示收起 / 关闭；渲染宽度由 columns.ts 解出来。 */
export type PanelState = {
  sidebar: number
  details: number
  /** 窄视口下手动展开侧栏的覆盖位。 */
  narrowExpanded: boolean
}

export const defaultPanelState: PanelState = {
  sidebar: SIDEBAR_DEFAULT,
  details: 0,
  narrowExpanded: false,
}

/**
 * 切换侧栏。
 *
 * 窄视口下翻的是「手动展开」的覆盖位而不是宽度偏好：自动收起是**派生**的，
 * 把它写回偏好会让窗口变宽时恢复不回来。
 */
export function togglePanelSidebar(
  panels: PanelState,
  narrow: boolean,
): PanelState {
  if (narrow) return { ...panels, narrowExpanded: !panels.narrowExpanded }
  return { ...panels, sidebar: panels.sidebar === 0 ? SIDEBAR_DEFAULT : 0 }
}

export function togglePanelDetails(panels: PanelState): PanelState {
  return { ...panels, details: panels.details === 0 ? DETAILS_DEFAULT : 0 }
}
