import { render, screen } from '@testing-library/react'
import { describe, expect, it, vi } from 'vitest'

import { ApiRequestError } from '../../api/client'
import type { GraphSnapshotExport } from './types'
import { GraphExplorerGraphPanel } from './GraphExplorerGraphPanel'
import type { GraphExplorerController } from './useGraphExplorerController'

vi.mock('./GraphCanvas', () => ({
  GraphCanvas: () => <div data-testid="graph-canvas" />,
}))

const staleSnapshot: GraphSnapshotExport = {
  snapshot_id: 'stale-snapshot',
  label: '缓存图谱',
  created_at: '2026-08-31T00:00:00Z',
  nodes: [],
  edges: [],
  stats: {
    job_count: 0,
    skill_count: 0,
    field_count: 0,
    evidence_count: 0,
    source_count: 0,
    edge_count: 0,
  },
}

describe('GraphExplorerGraphPanel', () => {
  it('keeps a cached graph visible alongside a refresh error', () => {
    const controller = {
      actions: {
        focusedNodeId: null,
        handleActiveNodeChange: vi.fn(),
        handleNodeDrillDown: vi.fn(),
      },
      activeView: 'technology',
      base: {
        graphSource: 'field',
        selectedFieldCode: 'artificial_intelligence',
        selectedJobId: '',
      },
      graph: {
        failed: true,
        legend: [],
        loading: false,
        model: { nodes: [], edges: [], danglingEdgeCount: 0 },
        query: {
          error: new ApiRequestError(
            503,
            'UPSTREAM',
            '图谱服务暂时不可用',
            [],
            null,
            'req_stale',
          ),
          refetch: vi.fn(),
        },
        resolvedFieldName: '人工智能',
        resolvedJobName: '',
        snapshot: staleSnapshot,
      },
      setActiveView: vi.fn(),
    } as unknown as GraphExplorerController

    render(<GraphExplorerGraphPanel controller={controller} />)

    expect(screen.getByText('服务暂时不可用')).toBeInTheDocument()
    expect(screen.getByTestId('graph-canvas')).toBeInTheDocument()
  })
})
