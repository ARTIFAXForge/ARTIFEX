import { act, cleanup, fireEvent, render, screen } from '@testing-library/react'
import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest'
import { createViewportStore, type HitTarget } from '../interaction'
import type { Scene } from '../renderer'
import { GraphStage, type GraphStageProps } from './GraphStage'
import type { GraphStageEngine } from './graphStageEngine'

const bounds = { x: 10, y: 20, left: 10, top: 20, right: 810, bottom: 620, width: 800, height: 600, toJSON: () => ({}) }

function setup(overrides: Partial<GraphStageProps> = {}) {
  let frameListener: ((scene: Scene) => void) | undefined
  const unsubscribe = vi.fn()
  const engine = {
    viewport: createViewportStore(),
    attach: vi.fn(), attachSurface: vi.fn(), focusSurface: vi.fn(),
    setSize: vi.fn(), setInput: vi.fn(), setSimulationEnabled: vi.fn(),
    warm: vi.fn(), reheat: vi.fn(), setPinnedNode: vi.fn(),
    invalidatePositions: vi.fn(), requestDraw: vi.fn(),
    subscribeFrame: vi.fn((listener: (scene: Scene) => void) => {
      frameListener = listener
      return unsubscribe
    }),
    size: () => ({ width: 800, height: 600 }), lastScene: () => null,
    hitNode: vi.fn<GraphStageEngine['hitNode']>(() => 'n0'),
    hit: vi.fn<GraphStageEngine['hit']>(() => ({ type: 'node', id: 'n0' })),
    screenOf: vi.fn(() => null), pan: vi.fn(), zoomStep: vi.fn(), zoomBy: vi.fn(),
    fit: vi.fn(), reset: vi.fn(), focusNode: vi.fn(), ensureVisible: vi.fn(), dispose: vi.fn(),
  } satisfies GraphStageEngine
  const props: GraphStageProps = {
    engine,
    nodes: [0, 1].map((i) => ({ id: `n${i}`, kind: 'Skill', label: `Skill ${i}`, x: i * 100, y: 0, vx: 0, vy: 0, radius: 6, degree: 1, axisTokenIndex: 0 })),
    edges: [], selection: { nodeId: null, edgeId: null },
    emphasis: { pivotId: null, expandableNodeIds: new Set(), expandedNodeIds: new Set(), hubNodeIds: new Set() },
    filters: { search: '', searchMatchIds: new Set() }, showAllLabels: false,
    label: 'Test graph', roleDescription: 'graph', keyboardFocusId: null,
    describeNode: (id) => `Description ${id}`,
    onFocusNodeChange: vi.fn(), onSelectNode: vi.fn(), onActivateNode: vi.fn(),
    onTogglePivot: vi.fn(), onClearSelection: vi.fn(), onAnnounce: vi.fn(), onEscape: vi.fn(() => true),
    ...overrides,
  }
  const view = render(<GraphStage {...props} />)
  const surface = screen.getByRole('application')
  const captures = new Set<number>()
  surface.setPointerCapture = vi.fn((id) => { captures.add(id) })
  surface.hasPointerCapture = (id) => captures.has(id)
  surface.releasePointerCapture = vi.fn((id) => { captures.delete(id) })
  return { ...view, engine, props, surface, unsubscribe, frame: (scene: Scene) => frameListener?.(scene) }
}

function pointer(surface: HTMLElement, type: string, x: number, y: number, pointerId = 1, pointerType = 'mouse', button = 0) {
  const event = new MouseEvent(type, { bubbles: true, clientX: x + 10, clientY: y + 20, button })
  Object.defineProperties(event, { pointerId: { value: pointerId }, pointerType: { value: pointerType } })
  fireEvent(surface, event)
}

beforeEach(() => {
  vi.useFakeTimers()
  window.localStorage.clear()
  vi.spyOn(HTMLElement.prototype, 'getBoundingClientRect').mockReturnValue(bounds)
  vi.stubGlobal('ResizeObserver', undefined)
})
afterEach(() => { cleanup(); vi.useRealTimers(); vi.unstubAllGlobals() })

describe('graph stage input wiring', () => {
  it('measures the canvas, caps DPR, and detaches on unmount', () => {
    vi.stubGlobal('devicePixelRatio', 3)
    const { engine, unmount, unsubscribe } = setup()
    expect(engine.setSize).toHaveBeenCalledWith(800, 600, 2)
    expect(engine.attach).toHaveBeenCalledWith(expect.any(HTMLCanvasElement))
    unmount()
    expect(engine.attachSurface).toHaveBeenLastCalledWith(null)
    expect(unsubscribe).toHaveBeenCalledOnce()
  })

  it('ignores zero-sized surfaces and disconnects the resize observer', () => {
    const disconnect = vi.fn()
    const observe = vi.fn()
    vi.stubGlobal('ResizeObserver', class { observe = observe; disconnect = disconnect })
    vi.mocked(HTMLElement.prototype.getBoundingClientRect).mockReturnValue({ ...bounds, width: 0, height: 0 })
    const { engine, unmount } = setup()
    expect(engine.setSize).not.toHaveBeenCalled()
    expect(observe).toHaveBeenCalledOnce()
    unmount()
    expect(disconnect).toHaveBeenCalledOnce()
  })

  it('selects immediately, delays the inspector, and cancels the delay on double click', () => {
    const { surface, props } = setup()
    pointer(surface, 'pointerdown', 0, 0)
    pointer(surface, 'pointerup', 0, 0)
    expect(props.onSelectNode).toHaveBeenCalledWith('n0')
    expect(props.onActivateNode).not.toHaveBeenCalled()
    act(() => vi.advanceTimersByTime(280))
    expect(props.onActivateNode).toHaveBeenCalledOnce()
    pointer(surface, 'pointerdown', 0, 0)
    pointer(surface, 'pointerup', 0, 0)
    fireEvent.doubleClick(surface, { clientX: 10, clientY: 20 })
    act(() => vi.advanceTimersByTime(280))
    expect(props.onActivateNode).toHaveBeenCalledOnce()
    expect(props.onTogglePivot).toHaveBeenCalledWith('n0')
  })

  it('cancels a pending inspector when unmounted and ignores background double clicks', () => {
    const { surface, props, engine, unmount } = setup()
    pointer(surface, 'pointerdown', 0, 0)
    pointer(surface, 'pointerup', 0, 0)
    engine.hitNode.mockReturnValue(null)
    fireEvent.doubleClick(surface)
    expect(props.onTogglePivot).not.toHaveBeenCalled()
    unmount()
    act(() => vi.runAllTimers())
    expect(props.onActivateNode).not.toHaveBeenCalled()
  })

  it('moves nodes in world coordinates without selecting or opening an inspector', () => {
    const { surface, props, engine } = setup()
    engine.viewport.set({ x: 0, y: 0, scale: 2 })
    pointer(surface, 'pointerdown', 0, 0)
    pointer(surface, 'pointermove', 20, 10)
    expect(props.nodes[0]).toMatchObject({ x: 10, y: 5, vx: 0, vy: 0 })
    expect(engine.setPinnedNode).toHaveBeenCalledWith('n0')
    expect(engine.reheat).toHaveBeenCalledOnce()
    expect(engine.invalidatePositions).toHaveBeenCalledOnce()
    pointer(surface, 'pointerup', 20, 10)
    expect(engine.setPinnedNode).toHaveBeenLastCalledWith(null)
    expect(surface.releasePointerCapture).toHaveBeenCalledWith(1)
    expect(props.onSelectNode).not.toHaveBeenCalled()
  })

  it.each<HitTarget>([{ type: 'background' }, { type: 'edge', id: 'e0' }])('pans instead of selecting %j', (target) => {
    const { surface, props, engine } = setup()
    engine.hit.mockReturnValue(target)
    pointer(surface, 'pointerdown', 0, 0)
    pointer(surface, 'pointermove', 20, 10)
    expect(engine.pan).toHaveBeenCalledWith(20, 10)
    pointer(surface, 'pointerup', 20, 10)
    pointer(surface, 'pointerdown', 0, 0)
    pointer(surface, 'pointerup', 0, 0)
    expect(props.onClearSelection).toHaveBeenCalledOnce()
    expect(props.onActivateNode).not.toHaveBeenCalled()
  })

  it('does not start right-button drags and safely ignores a node removed during drag', () => {
    const { surface, props, engine, rerender } = setup()
    pointer(surface, 'pointerdown', 0, 0, 1, 'mouse', 2)
    expect(engine.hit).not.toHaveBeenCalled()
    pointer(surface, 'pointerdown', 0, 0)
    rerender(<GraphStage {...props} nodes={[]} />)
    pointer(surface, 'pointermove', 20, 10)
    expect(engine.reheat).not.toHaveBeenCalled()
    pointer(surface, 'pointercancel', 20, 10)
    expect(engine.setPinnedNode).toHaveBeenLastCalledWith(null)
  })

  it('updates hover only when the hit changes, and clears it on blur', () => {
    const { surface, engine } = setup()
    engine.setInput.mockClear()
    pointer(surface, 'pointermove', 1, 1)
    pointer(surface, 'pointermove', 2, 2)
    expect(engine.setInput).toHaveBeenCalledTimes(1)
    expect(engine.setInput).toHaveBeenLastCalledWith(expect.objectContaining({ hoverNodeId: 'n0' }))
    fireEvent.blur(surface)
    expect(engine.setInput).toHaveBeenLastCalledWith(expect.objectContaining({ hoverNodeId: null }))
    engine.hitNode.mockReturnValue(null)
    pointer(surface, 'pointermove', 5, 5)
    expect(engine.setInput).toHaveBeenCalledTimes(2)
  })

})

describe('graph stage zoom and accessibility', () => {
  it('zooms at the local cursor and handles two-finger pinch without a zero-distance jump', () => {
    const { surface, engine } = setup()
    fireEvent.wheel(surface, { clientX: 40, clientY: 60, deltaY: -10 })
    expect(engine.zoomStep).toHaveBeenLastCalledWith(1, { x: 30, y: 40 })
    fireEvent.wheel(surface, { clientX: 40, clientY: 60, deltaY: 10 })
    expect(engine.zoomStep).toHaveBeenLastCalledWith(-1, { x: 30, y: 40 })
    pointer(surface, 'pointerdown', 0, 0, 1, 'touch')
    pointer(surface, 'pointerdown', 0, 0, 2, 'touch')
    pointer(surface, 'pointermove', 20, 0, 2, 'touch')
    expect(engine.zoomBy).not.toHaveBeenCalled()
    pointer(surface, 'pointermove', 40, 0, 2, 'touch')
    expect(engine.zoomBy).toHaveBeenCalledWith(2, { x: 20, y: 0 })
    pointer(surface, 'pointerup', 40, 0, 2, 'touch')
    pointer(surface, 'pointercancel', 0, 0, 1, 'touch')
  })

  it('positions the accessible focus descriptor and announces only LOD transitions', () => {
    const { frame, props } = setup({ keyboardFocusId: 'n0' })
    const scene: Scene = {
      width: 800, height: 600, devicePixelRatio: 1, background: '',
      nodes: [], edges: [], rings: [], labels: [],
      focus: [{ kind: 'focus', id: 'n0', x: 30, y: 40, radius: 2, color: '', opacity: 1, strokeWidth: 1 }],
      stats: { tier: 'S', labelPolicy: 'all', nodeCount: 2, edgeCount: 0, culledEdgeCount: 0, culledNodeCount: 0, droppedLabelCount: 1, aggregated: false },
    }
    frame(scene)
    expect(screen.getByRole('img')).toHaveStyle({ insetInlineStart: '24px', insetBlockStart: '34px', inlineSize: '12px' })
    expect(props.onAnnounce).toHaveBeenCalledTimes(1)
    frame(scene)
    expect(props.onAnnounce).toHaveBeenCalledTimes(1)
    frame({ ...scene, focus: [], stats: { ...scene.stats, droppedLabelCount: 0 } })
    expect(props.onAnnounce).toHaveBeenLastCalledWith('已恢复完整显示。')
  })

  it('supports keyboard focus, selection, pivot and viewport shortcuts', () => {
    const { surface, engine, props, rerender } = setup()
    fireEvent.keyDown(surface, { key: 'ArrowRight' })
    expect(props.onFocusNodeChange).toHaveBeenCalledWith('n0')
    rerender(<GraphStage {...props} keyboardFocusId="n0" />)
    fireEvent.keyDown(surface, { key: 'ArrowRight' })
    expect(engine.ensureVisible).toHaveBeenLastCalledWith('n1')
    fireEvent.keyDown(surface, { key: 'Enter' })
    expect(props.onActivateNode).toHaveBeenCalledWith('n0')
    fireEvent.keyDown(surface, { key: ' ' })
    expect(props.onTogglePivot).toHaveBeenCalledWith('n0')
    for (const key of ['+', '=', '-']) fireEvent.keyDown(surface, { key })
    expect(engine.zoomStep.mock.calls.map(([direction]) => direction)).toEqual([1, 1, -1])
    fireEvent.keyDown(surface, { key: '0' })
    expect(engine.fit).toHaveBeenCalledOnce()
    for (const key of ['ArrowLeft', 'ArrowRight', 'ArrowUp', 'ArrowDown']) fireEvent.keyDown(surface, { key, shiftKey: true })
    expect(engine.pan.mock.calls).toEqual([[80, 0], [-80, 0], [0, 80], [0, -80]])
    fireEvent.keyDown(surface, { key: 'Escape' })
    expect(props.onEscape).toHaveBeenCalledOnce()
    fireEvent.keyDown(surface, { key: 'ArrowLeft' })
    expect(props.onAnnounce).toHaveBeenLastCalledWith('该方向没有更多节点。')
    rerender(<GraphStage {...props} nodes={[]} />)
    fireEvent.keyDown(surface, { key: 'ArrowRight' })
    fireEvent.keyDown(surface, { key: 'Enter' })
    expect(props.onActivateNode).toHaveBeenCalledOnce()
  })
})
