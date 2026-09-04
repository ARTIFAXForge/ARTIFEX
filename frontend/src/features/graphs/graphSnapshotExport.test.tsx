import { describe, expect, it } from 'vitest'

import { getCompleteGraphSnapshotExport } from './api.ts'
import type { GraphSnapshotExportResult } from './types.ts'

function exportPage(
  id: string,
  hasMore: boolean,
  nextCursor: string | null,
): GraphSnapshotExportResult {
  return {
    snapshot_id: 'snapshot_1',
    label: null,
    created_at: '2026-09-04T00:00:00Z',
    nodes: [{ element_id: id, labels: ['Skill'], properties: { skill_id: id } }],
    edges: [],
    stats: {
      job_count: 0,
      field_count: 0,
      skill_count: 2,
      evidence_count: 0,
      source_count: 0,
      edge_count: 0,
    },
    part: 'all',
    included: [],
    omitted: [],
    redacted_fields: [],
    page: {
      returned_node_count: 1,
      returned_edge_count: 0,
      total_node_count: 2,
      total_edge_count: 0,
      has_more: hasMore,
      next_cursor: nextCursor,
    },
  }
}

describe('complete graph snapshot export', () => {
  it('consumes every cursor page and returns a complete payload', async () => {
    const calls: Array<string | undefined> = []
    const result = await getCompleteGraphSnapshotExport(
      'snapshot_1',
      undefined,
      async (_snapshotId, paramsOrSignal) => {
        const cursor = paramsOrSignal instanceof AbortSignal
          ? undefined
          : paramsOrSignal?.cursor
        calls.push(cursor)
        return cursor
          ? exportPage('skill_2', false, null)
          : exportPage('skill_1', true, 'page_2')
      },
    )

    expect(calls).toEqual([undefined, 'page_2'])
    expect(result.nodes.map((node) => node.element_id)).toEqual(['skill_1', 'skill_2'])
    expect(result.page.has_more).toBe(false)
    expect(result.page.returned_node_count).toBe(2)
  })

  it('fails loudly instead of returning a truncated payload without a cursor', async () => {
    await expect(
      getCompleteGraphSnapshotExport(
        'snapshot_1',
        undefined,
        async () => exportPage('skill_1', true, null),
      ),
    ).rejects.toThrow(/未返回分页游标/)
  })
})
