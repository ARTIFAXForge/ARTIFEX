import { act, cleanup, fireEvent, render, screen } from '@testing-library/react'
import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest'
import { useGraphPanelController } from './useGraphPanelController'

let splitWidth = 1200
function Harness({ snapshot = 's1', available = true }: { snapshot?: string; available?: boolean }) {
  const {
    graphSplitRef, snapshotOverviewRef, graphViewerTitleRef,
    toggleGraphCanvasVisibility, toggleGraphPanelVisibility,
    adjustGraphPanelWidth, setIsResizingGraphPanel,
    isCanvasStageOpen, isGraphPanelVisible, graphPanelWidth,
    isResizingGraphPanel, graphPanelAriaMaxWidth,
  } = useGraphPanelController(snapshot, available)
  return <div ref={graphSplitRef}>
    <section ref={snapshotOverviewRef} tabIndex={-1} aria-label="Overview" />
    <h2 ref={graphViewerTitleRef} tabIndex={-1}>Graph</h2>
    <button onClick={toggleGraphCanvasVisibility}>Toggle canvas</button>
    <button onClick={toggleGraphPanelVisibility}>Toggle panel</button>
    <button onClick={() => adjustGraphPanelWidth(20)}>Widen</button>
    <button onClick={() => setIsResizingGraphPanel(true)}>Resize</button>
    <input aria-label="Search" />
    <dialog open><button>Dialog control</button></dialog>
    <output data-testid="panel-state">{JSON.stringify({ open: isCanvasStageOpen, visible: isGraphPanelVisible, width: graphPanelWidth, resizing: isResizingGraphPanel, max: graphPanelAriaMaxWidth })}</output>
  </div>
}
const state = () => JSON.parse(screen.getByTestId('panel-state').textContent!) as { open: boolean; visible: boolean; width: number; resizing: boolean; max: number }
const click = (name: string) => fireEvent.click(screen.getByRole('button', { name }))
beforeEach(() => {
  splitWidth = 1200
  vi.useFakeTimers()
  vi.stubGlobal('ResizeObserver', undefined)
  vi.spyOn(HTMLElement.prototype, 'getBoundingClientRect').mockImplementation(() => ({ x: 10, y: 0, left: 10, top: 0, right: splitWidth + 10, bottom: 700, width: splitWidth, height: 700, toJSON: () => ({}) }))
})
afterEach(() => { cleanup(); vi.useRealTimers(); vi.unstubAllGlobals() })

describe('graph panel layout controller', () => {
  it('moves focus into the canvas and restores it on collapse without hiding the remaining panel', () => {
    render(<Harness />)
    act(() => vi.runAllTimers())
    expect(screen.getByRole('heading')).toHaveFocus()
    expect(state()).toMatchObject({ open: true, visible: true, width: 360, max: 830 })
    click('Toggle canvas')
    act(() => vi.runAllTimers())
    expect(screen.getByRole('region', { name: 'Overview' })).toHaveFocus()
    click('Toggle panel')
    expect(state()).toMatchObject({ open: false, visible: true })
    click('Toggle canvas')
    click('Toggle panel')
    expect(state()).toMatchObject({ open: true, visible: false })
  })

  it('ignores shortcuts in fields and dialogs, and respects already-consumed Escape', () => {
    render(<Harness />)
    fireEvent.keyDown(screen.getByRole('textbox'), { key: 'Escape' })
    expect(state().open).toBe(true)
    screen.getByRole('button', { name: 'Dialog control' }).focus()
    fireEvent.keyDown(window, { key: 'Escape' })
    expect(state().open).toBe(true)
    screen.getByRole('heading').focus()
    const consumed = new KeyboardEvent('keydown', { key: 'Escape', cancelable: true })
    consumed.preventDefault()
    fireEvent(window, consumed)
    expect(state().open).toBe(true)
    fireEvent.keyDown(window, { key: 'B', ctrlKey: true, altKey: true })
    expect(state().visible).toBe(false)
    fireEvent.keyDown(window, { key: 'g', ctrlKey: true, altKey: true })
    expect(state()).toMatchObject({ open: false, visible: true })
    fireEvent.keyDown(window, { key: 'Escape' })
    expect(state().open).toBe(false)
    fireEvent.keyDown(window, { key: 'g', ctrlKey: true, altKey: true })
    fireEvent.keyDown(window, { key: 'Escape' })
    expect(state().open).toBe(false)
  })

  it('resizes with pointer and keyboard controls and stops tracking on release or cancellation', () => {
    render(<Harness />)
    click('Widen')
    expect(state().width).toBe(380)
    click('Resize')
    fireEvent(window, new MouseEvent('pointermove', { clientX: 450 }))
    expect(state()).toMatchObject({ width: 440, resizing: true })
    fireEvent.pointerUp(window)
    fireEvent(window, new MouseEvent('pointermove', { clientX: 650 }))
    expect(state()).toMatchObject({ width: 440, resizing: false })
    click('Resize')
    fireEvent(window, new MouseEvent('pointermove', { clientX: 1000 }))
    expect(state()).toMatchObject({ width: 990, open: false })
    fireEvent.pointerCancel(window)
    expect(state().resizing).toBe(false)
  })

  it('collapses at narrow widths, expands without squeezing the canvas, and disconnects observers', () => {
    const callbacks: Array<() => void> = []
    const disconnect = vi.fn()
    vi.stubGlobal('ResizeObserver', class {
      constructor(callback: () => void) { callbacks.push(callback) }
      observe = vi.fn()
      disconnect = disconnect
    })
    const { unmount } = render(<Harness />)
    splitWidth = 500
    act(() => callbacks.at(-1)!())
    expect(state()).toMatchObject({ open: false, max: 490 })
    click('Toggle canvas')
    expect(state()).toMatchObject({ open: true, visible: false })
    unmount()
    expect(disconnect).toHaveBeenCalled()
  })

  it('resets collapsed state for another snapshot and does not install shortcuts without a canvas', () => {
    const { rerender } = render(<Harness />)
    click('Toggle canvas')
    rerender(<Harness snapshot="s2" />)
    expect(state()).toMatchObject({ open: true, visible: true })
    rerender(<Harness snapshot="s2" available={false} />)
    fireEvent.keyDown(window, { key: 'b', ctrlKey: true, altKey: true })
    expect(state()).toMatchObject({ open: false, visible: true })
  })
})
