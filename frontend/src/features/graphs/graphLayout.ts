/**
 * 图谱工作区分栏几何。拖拽、键盘微调与容器尺寸变化三条路径此前各自复制了
 * 同一套钳制规则，任何一处漏改都会让画布被挤到不可用宽度；这里收敛成唯一
 * 的纯函数，组件只负责把测量到的容器宽度喂进来。
 */

/** 左侧页面栏的下限；低于它内容会开始横向裁切。 */
export const graphPanelMinWidth = 320
/** 首次进入分栏时的页面栏宽度。 */
export const graphPanelDefaultWidth = 360
/** 画布仍能承载星云布局的下限；再窄就折叠画布而不是继续压缩。 */
export const graphCanvasMinWidth = 360
/** 分隔条（resizer）自身占据的列宽。 */
export const graphSplitDividerWidth = 10

export type GraphPanelGeometry = {
  /** 钳制后的页面栏宽度。 */
  width: number
  /** 画布是否因页面栏过宽而折叠。 */
  collapsed: boolean
  /** 分隔条 aria-valuemax 应当播报的上限。 */
  ariaMax: number
}

/**
 * 页面栏在展开/折叠两种形态下各自的宽度上限。
 * splitWidth 为 0（尚未挂载或被隐藏）时退化为下限，避免播报负数。
 */
export function getGraphPanelAriaMaxWidth(
  splitWidth: number,
  collapsed: boolean,
): number {
  const maxWidth = collapsed
    ? splitWidth - graphSplitDividerWidth
    : splitWidth - graphSplitDividerWidth - graphCanvasMinWidth

  return Math.max(graphPanelMinWidth, Math.floor(maxWidth))
}

/**
 * 把一次「期望宽度」翻译成实际可落地的分栏几何。
 * 超过画布下限允许的最大值时不再继续压缩画布，而是折叠画布并让页面栏
 * 独占整行——折叠态由此成为拖拽的自然终点，而非一个独立的开关。
 */
export function clampPanelGeometry(
  splitWidth: number,
  requestedWidth: number,
): GraphPanelGeometry {
  const expandedMaxWidth = Math.floor(
    splitWidth - graphSplitDividerWidth - graphCanvasMinWidth,
  )
  const collapsedMaxWidth = Math.floor(splitWidth - graphSplitDividerWidth)
  const requested = Math.round(requestedWidth)

  if (requested > expandedMaxWidth) {
    return {
      width: Math.min(
        Math.max(graphPanelMinWidth, collapsedMaxWidth),
        Math.max(graphPanelMinWidth, requested),
      ),
      collapsed: true,
      ariaMax: getGraphPanelAriaMaxWidth(splitWidth, true),
    }
  }

  return {
    width: Math.max(
      graphPanelMinWidth,
      Math.min(expandedMaxWidth, requested),
    ),
    collapsed: false,
    ariaMax: getGraphPanelAriaMaxWidth(splitWidth, false),
  }
}
