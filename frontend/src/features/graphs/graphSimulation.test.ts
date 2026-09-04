import assert from 'node:assert/strict'
import { test } from 'node:test'
import {
  graphDistanceToSegment,
  graphLabelBox,
  graphLabelBoxesOverlap,
  graphNodeRadius,
  graphRelationRestLength,
  initializeSimulationNodes,
  stableHash,
  stepGraphSimulation,
  warmGraphSimulation,
  type SimulationNode,
} from './graphSimulation.ts'
import type { GraphViewEdge, GraphViewNode } from './graphModel.ts'

function node(id: string, kind: GraphViewNode['kind'] = 'Skill'): GraphViewNode {
  return {
    id,
    kind,
    label: id,
    properties: {},
    skillCategory: null,
    jobLevel: null,
    searchText: id,
  }
}

function edge(source: string, target: string, relType = 'REQUIRES'): GraphViewEdge {
  return { id: `${source}-${target}`, source, target, relType, properties: {} }
}

function simulationNode(
  id: string,
  x: number,
  y: number,
): SimulationNode {
  return { id, kind: 'Skill', x, y, vx: 0, vy: 0, radius: 7 }
}

test('stableHash and seeded positions are deterministic', () => {
  assert.equal(stableHash('node-1'), stableHash('node-1'))
  assert.notEqual(stableHash('node-1'), stableHash('node-2'))
  const nodes = [node('skill-a'), node('skill-b', 'Job')]
  const first = initializeSimulationNodes(nodes, new Map(), 800, 600)
  const second = initializeSimulationNodes(nodes, new Map(), 800, 600)
  assert.deepEqual(first, second)
})

test('reference radii and relationship rest lengths are preserved', () => {
  assert.deepEqual(
    ['Field', 'Job', 'Skill', 'Evidence', 'Source'].map((kind) => (
      graphNodeRadius(kind as GraphViewNode['kind'])
    )),
    [12, 10, 7, 5, 9],
  )
  assert.equal(graphRelationRestLength('SUPPORTED_BY'), 135)
  assert.equal(graphRelationRestLength('PREFERS'), 210)
  assert.equal(graphRelationRestLength('other'), 180)
})

test('force step moves connected nodes and separates coincident nodes without randomness', () => {
  const nodes = [simulationNode('a', 0, 0), simulationNode('b', 0, 0)]
  const repeated = nodes.map((item) => ({ ...item }))
  stepGraphSimulation(nodes, [edge('a', 'b')], 0.9)
  stepGraphSimulation(repeated, [edge('a', 'b')], 0.9)
  assert.deepEqual(repeated, nodes)
  assert.notDeepEqual([nodes[0].x, nodes[0].y], [nodes[1].x, nodes[1].y])
  assert.ok(nodes.every((item) => Number.isFinite(item.x) && Number.isFinite(item.y)))
  const before = nodes.map((item) => ({ ...item }))
  warmGraphSimulation(nodes, [edge('a', 'b')], 5)
  assert.ok(nodes.some((item, index) => item.x !== before[index].x || item.y !== before[index].y))
})

test('collision lookup keeps pairs that straddle neighboring spatial cells', () => {
  const left = { ...simulationNode('a', 47, 0), radius: 12 }
  const right = { ...simulationNode('b', 49, 0), radius: 12 }
  stepGraphSimulation([left, right], [], 1)
  assert.ok(left.x < 47)
  assert.ok(right.x > 49)
})

test('label collision and segment hit helpers are pure', () => {
  const first = graphLabelBox(10, 10, 40)
  const overlapping = graphLabelBox(45, 10, 30)
  const separated = graphLabelBox(60, 10, 30)
  assert.equal(graphLabelBoxesOverlap(overlapping, [first]), true)
  assert.equal(graphLabelBoxesOverlap(separated, [first], 0), false)
  assert.equal(graphDistanceToSegment(5, 5, 0, 0, 10, 0), 5)
})
