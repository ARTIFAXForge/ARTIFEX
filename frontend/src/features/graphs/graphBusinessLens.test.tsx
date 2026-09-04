import { describe, expect, it } from 'vitest'

import { loadGraphBusinessLens } from './graphBusinessLens.ts'
import type { GraphNeighborsResult } from './types.ts'

function neighborPage(
  nodeId: string,
  edgeId: string,
  nextCursor: string | null,
): GraphNeighborsResult {
  return {
    center: { node_id: 'skill:exact', node_type: 'skill', label: 'Exact', degree: 2 },
    nodes: [{
      node_id: nodeId,
      node_type: 'job',
      label: nodeId,
      sublabel: null,
      field: 'ai',
      level: 'senior',
      category: null,
      degree: 1,
      has_more_neighbors: false,
      business_id: nodeId,
      properties: {},
    }],
    edges: [{
      edge_id: edgeId,
      source_node_id: nodeId,
      target_node_id: 'skill:exact',
      edge_type: 'requires',
      weight: 1,
      confidence: 0.9,
      evidence_count: 1,
    }],
    truncation: {
      returned_node_count: 1,
      total_neighbor_count: 2,
      truncated: nextCursor !== null,
      next_cursor: nextCursor,
      by_kind: [],
      by_rel_type: [],
    },
  }
}

describe('business-id graph lens', () => {
  it('uses the public composite node id and consumes every neighbor cursor page', async () => {
    const nodeIds: string[] = []
    const hops: Array<number | undefined> = []
    const cursors: Array<string | undefined> = []
    const result = await loadGraphBusinessLens(
      'Skill',
      'skill_python',
      new AbortController().signal,
      3,
      {
        neighbors: async (nodeId, params = {}) => {
          nodeIds.push(nodeId)
          hops.push(params.hops)
          cursors.push(params.cursor)
          return params.cursor
            ? neighborPage('job:2', 'edge:2', null)
            : neighborPage('job:1', 'edge:1', 'cursor-2')
        },
      },
    )

    expect(nodeIds).toEqual(['skill:skill_python', 'skill:skill_python'])
    expect(hops).toEqual([3, 3])
    expect(cursors).toEqual([undefined, 'cursor-2'])
    expect(result.nodes).toHaveLength(3)
    expect(result.edges).toHaveLength(2)
    expect(result.nodes[0]?.properties.skill_id).toBe('skill_python')
  })

  it('rejects a truncated neighborhood that omits its next cursor', async () => {
    const brokenPage = neighborPage('job:1', 'edge:1', null)
    brokenPage.truncation.truncated = true

    await expect(loadGraphBusinessLens(
      'Skill',
      'skill_python',
      new AbortController().signal,
      1,
      { neighbors: async () => brokenPage },
    )).rejects.toThrow('未提供下一页游标')
  })
})
