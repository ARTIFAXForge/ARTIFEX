import { describe, expect, it } from 'vitest'

import { buildStageNodes } from './graphStageNodes'
import { graphNodeRadius } from './graphSimulation'
import { buildGraphModel } from './graphModel'
import {
  buildScene,
  defaultGraphPalette,
  emptySceneEmphasis,
  emptySceneFilters,
  getNodeScreenRadius,
  nodeHitPadding,
} from '../../components/graph/renderer'
import { createNodeHitIndex, hitTestNode } from '../../components/graph/interaction'
import type { GraphSnapshotExport } from './types'

function hubSnapshot(leafCount = 12): GraphSnapshotExport {
  return {
    snapshot_id: 'snapshot_hub',
    label: '度数对照',
    created_at: '2026-08-20T08:00:00Z',
    nodes: [
      {
        element_id: 'skill-hub',
        labels: ['Skill'],
        properties: { skill_id: 'skill-hub', name: '枢纽技能', category: 'data_ai' },
      },
      ...Array.from({ length: leafCount }, (_, index) => ({
        element_id: `skill-leaf-${index}`,
        labels: ['Skill'],
        properties: {
          skill_id: `skill-leaf-${index}`,
          name: `叶子技能 ${index}`,
          category: 'data_ai',
        },
      })),
    ],
    edges: Array.from({ length: leafCount }, (_, index) => ({
      source_element_id: 'skill-hub',
      target_element_id: `skill-leaf-${index}`,
      relationship_id: `edge-hub-${index}`,
      rel_type: 'SIMILAR_TO',
      properties: {},
    })),
    stats: {
      job_count: 0,
      skill_count: leafCount + 1,
      field_count: 0,
      evidence_count: 0,
      source_count: 0,
      edge_count: leafCount,
    },
  }
}

describe('GraphCanvas 视觉编码回归', () => {
  it('同类型下，高度数节点的绘制半径严格大于低度数节点', () => {
    const model = buildGraphModel(hubSnapshot())
    const nodes = buildStageNodes({
      nodes: model.nodes,
      edges: model.edges,
      positions: new Map(),
      width: 1100,
      height: 700,
      colorMode: 'kind',
      axisValues: [],
      warmIterations: 0,
    })
    const scene = buildScene({
      nodes,
      edges: model.edges,
      viewport: { scale: 1, x: 0, y: 0 },
      size: { width: 4000, height: 4000, devicePixelRatio: 1 },
      selection: { nodeId: null, edgeId: null },
      hoverNodeId: null,
      keyboardFocusId: null,
      emphasis: emptySceneEmphasis(),
      filters: emptySceneFilters(),
      palette: defaultGraphPalette(),
    })

    const hub = scene.nodes.find((node) => node.id === 'skill-hub')
    const leaf = scene.nodes.find((node) => node.id === 'skill-leaf-0')
    expect(hub).toBeDefined()
    expect(leaf).toBeDefined()
    expect(hub?.nodeKind).toBe(leaf?.nodeKind)
    expect(hub?.radius).toBeGreaterThan((leaf?.radius ?? 0) * 1.5)
    expect(graphNodeRadius('Skill')).toBe(graphNodeRadius('Skill'))
  })

  it('命中半径等于绘制半径加固定内边距，在高倍率下不再漂移', () => {
    const size = { width: 400, height: 300 }
    const viewport = { scale: 8, x: 0, y: 0 }
    const index = createNodeHitIndex([
      { id: 'only', kind: 'Skill', x: 0, y: 0, degree: 1 },
    ])
    const drawn = getNodeScreenRadius({
      kind: 'Skill',
      degree: 1,
      maxDegree: 1,
      nodeCount: 1,
      scale: viewport.scale,
    })
    const center = { x: size.width / 2, y: size.height / 2 }

    expect(hitTestNode(
      index,
      { x: center.x + drawn + nodeHitPadding - 1, y: center.y },
      viewport,
      size,
    )?.id).toBe('only')
    expect(hitTestNode(
      index,
      { x: center.x + drawn + nodeHitPadding + 1, y: center.y },
      viewport,
      size,
    )).toBeNull()

    const legacyScreenThreshold = (graphNodeRadius('Skill') + 8 / viewport.scale)
      * viewport.scale
    expect(legacyScreenThreshold).toBeGreaterThan(drawn + nodeHitPadding)
  })
})
