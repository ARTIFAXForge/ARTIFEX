/**
 * 渲染内核的对外出口。上层只 import 这里，不直接 import 具体文件。
 */

export {
  buildScene,
  emptySceneEmphasis,
  emptySceneFilters,
  type BuildSceneInput,
  type NodeVisual,
  type SceneEdgeInput,
  type SceneEmphasis,
  type SceneFilters,
  type ScenePositionedNode,
  type SceneSelection,
  type SceneSize,
} from './buildScene.ts'

export { truncateNodeLabel } from './sceneLabels.ts'

export {
  createCanvas2DRenderer,
  type Canvas2DRendererOptions,
} from './canvas2d/Canvas2DRenderer.ts'

export {
  contrastRatio,
  nonTextContrastFloor,
  parseHexColor,
  relativeLuminance,
  type Rgb,
} from './contrast.ts'

export {
  aggregateScaleThreshold,
  denseSmallLabelBudget,
  fitLabelBudgetToViewport,
  fullLabelNodeThreshold,
  labelViewportAreaPerItem,
  labelBudgetByTier,
  minimumViewportLabelBudget,
  labelFullScaleThreshold,
  labelHideScaleThreshold,
  resolveLodPlan,
  resolveLodTier,
  type LodPlan,
  type LodPlanInput,
} from './lod.ts'

export {
  getNodeHitRadius,
  getNodeScreenRadius,
  getNodeWorldRadius,
  minScreenNodeRadius,
  nodeHitPadding,
  type NodeRadiusInput,
} from './nodeRadius.ts'

export {
  axisColor,
  createGraphPaletteSource,
  defaultGraphPalette,
  graphAxisTokenCount,
  graphAuxiliaryTokenNames,
  graphPaletteTokenNames,
  graphTokenNames,
  normalizeTokenValue,
  resolveGraphPalette,
  type GraphPalette,
  type GraphPaletteSource,
  type TokenReader,
} from './palette.ts'

export {
  emptyScene,
  flattenScene,
  type DrawCommand,
  type EdgeDrawCommand,
  type FocusDrawCommand,
  type GraphLodTier,
  type GraphRenderer,
  type LabelDrawCommand,
  type LabelPolicy,
  type NodeDrawCommand,
  type RingDrawCommand,
  type Scene,
  type SceneStats,
} from './types.ts'
