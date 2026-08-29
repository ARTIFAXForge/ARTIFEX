/**
 * 交互内核的对外出口。全部是纯逻辑：没有事件监听、没有 ref、没有 setState。
 */

export {
  backgroundTarget,
  createEdgeHitIndex,
  createNodeHitIndex,
  defaultEdgeHitThreshold,
  hitTest,
  hitTestNode,
  nodeHitRadius,
  type EdgeHitIndex,
  type EdgeHitIndexOptions,
  type HitTarget,
  type HitTestContext,
  type HitTestEdge,
  type HitTestNode,
  type NodeHitIndex,
} from './hitTest.ts'

export {
  createLabelGrid,
  defaultLabelHeight,
  estimateLabelWidth,
  labelBoxAt,
  layoutLabels,
  type LabelBox,
  type LabelCandidate,
  type LabelGrid,
  type LabelLayoutOptions,
  type LabelLayoutResult,
  type PlacedLabel,
} from './labelLayout.ts'

export {
  backgroundHit,
  dragThreshold,
  initialPointerState,
  pointerMachineReducer,
  runPointerMachine,
  sameTarget,
  type PointerCursor,
  type PointerEffect,
  type PointerMachineEvent,
  type PointerState,
  type PointerTransition,
} from './pointerMachine.ts'

export { createQuadtree, type Quadtree, type QuadtreeBounds, type QuadtreePoint } from './quadtree.ts'

export {
  createSpatialNavigator,
  type NavigationDirection,
  type SpatialNavigationNode,
  type SpatialNavigator,
} from './spatialNavigation.ts'

export { createViewportStore, type ViewportStore } from './viewportStore.ts'

export {
  clampZoom,
  computeBounds,
  distanceToSegment,
  fitToBounds,
  identityViewport,
  maxZoom,
  minZoom,
  panBy,
  pointInRect,
  safeScale,
  segmentIntersectsRect,
  toScreen,
  toWorld,
  viewportRect,
  zoomAt,
  zoomAtCenter,
  zoomByStep,
  zoomFactor,
  type FitToBoundsOptions,
  type Viewport,
  type ViewportBounds,
  type ViewportRect,
  type ViewportSize,
} from './viewport.ts'
