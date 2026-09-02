import { fireEvent, render, screen } from '@testing-library/react'
import { beforeEach, describe, expect, it, vi } from 'vitest'
import type { WorkspaceRoute } from '../../components/navigation/workspaceLocation'
import { GraphWorkbenchRail } from './GraphWorkbenchRail'
import { useGraphRoute, type GraphNavigate } from './useGraphRoute'
import { graphRailMaxWidth, graphRailMinWidth } from './graphPreferences'

function Harness({ route = { section: 'graphs' }, navigate, onWidth, recent = [] }: { route?: WorkspaceRoute; navigate: GraphNavigate; onWidth: (width: number) => void; recent?: string[] }) {
  const graphRoute = useGraphRoute(route, navigate)
  return <GraphWorkbenchRail graphRoute={graphRoute} railWidth={320} onRailWidthChange={onWidth} recentSnapshots={recent} />
}
beforeEach(() => window.localStorage.setItem('artifex:language', 'en-US'))

describe('retained context rail component contracts', () => {
  it('writes view, coloring and search to replaceable URL state', () => {
    const navigate = vi.fn()
    render(<Harness navigate={navigate} onWidth={vi.fn()} />)
    expect(screen.getByRole('button', { name: 'Graph' })).toHaveAttribute('aria-pressed', 'true')
    expect(screen.queryByRole('group', { name: 'Expansion depth' })).toBeNull()
    for (const [name, query] of [
      ['Table', { view: 'table' }], ['Graph', { view: 'graph' }],
      ['Technology', { color: 'tech' }], ['Level', { color: 'level' }], ['Type', { color: 'kind' }],
    ] as const) {
      fireEvent.click(screen.getByRole('button', { name }))
      expect(navigate).toHaveBeenLastCalledWith(expect.objectContaining({ graphQuery: query }), { replace: true })
    }
    fireEvent.change(screen.getByRole('searchbox'), { target: { value: 'Python' } })
    expect(navigate).toHaveBeenLastCalledWith(expect.objectContaining({ graphQuery: { q: 'Python' } }), { replace: true })
  })

  it.each([{ graphField: 'ai' }, { graphJobId: 'job1' }, { graphSkillId: 'skill1' }])('exposes lens depth and selected snapshot for %j', (lens) => {
    const navigate = vi.fn()
    render(<Harness route={{ section: 'graphs', snapshotId: 's1', ...lens, graphQuery: { view: 'table', color: 'tech', hops: 2, q: 'Python' } }} navigate={navigate} onWidth={vi.fn()} recent={['s1', 's2']} />)
    expect(screen.getByRole('button', { name: 'Table' })).toHaveAttribute('aria-pressed', 'true')
    expect(screen.getByRole('button', { name: '2 hops' })).toHaveAttribute('aria-pressed', 'true')
    fireEvent.click(screen.getByRole('button', { name: '1 hop' }))
    expect(navigate).toHaveBeenLastCalledWith(expect.objectContaining({ graphQuery: expect.objectContaining({ hops: 1 }) }), { replace: true })
    expect(screen.getByRole('button', { name: 's1' })).toHaveAttribute('aria-current', 'true')
    fireEvent.click(screen.getByRole('button', { name: 's2' }))
    expect(navigate).toHaveBeenLastCalledWith(expect.objectContaining({ snapshotId: 's2' }))
  })

  it('resizes by pointer and keyboard without writing width into shared URLs', () => {
    const onWidth = vi.fn()
    const navigate = vi.fn()
    render(<Harness navigate={navigate} onWidth={onWidth} />)
    const separator = screen.getByRole('separator')
    separator.setPointerCapture = vi.fn()
    separator.hasPointerCapture = vi.fn(() => true)
    separator.releasePointerCapture = vi.fn()
    const pointer = (type: string, clientX: number) => {
      const event = new MouseEvent(type, { bubbles: true, clientX })
      Object.defineProperty(event, 'pointerId', { value: 1 })
      fireEvent(separator, event)
    }
    pointer('pointermove', 120)
    expect(onWidth).not.toHaveBeenCalled()
    pointer('pointerdown', 100)
    pointer('pointermove', 140)
    expect(onWidth).toHaveBeenLastCalledWith(360)
    pointer('pointerup', 140)
    expect(separator.releasePointerCapture).toHaveBeenCalledWith(1)
    pointer('pointerdown', 100)
    fireEvent.pointerCancel(separator)
    onWidth.mockClear()
    pointer('pointermove', 180)
    expect(onWidth).not.toHaveBeenCalled()
    for (const [key, width] of [['ArrowLeft', 296], ['ArrowRight', 344], ['Home', graphRailMinWidth], ['End', graphRailMaxWidth]] as const) {
      fireEvent.keyDown(separator, { key })
      expect(onWidth).toHaveBeenLastCalledWith(width)
    }
    fireEvent.keyDown(separator, { key: 'Enter' })
    expect(onWidth).toHaveBeenCalledTimes(4)
    expect(navigate).not.toHaveBeenCalled()
  })
})
