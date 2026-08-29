import assert from 'node:assert/strict'
import { test } from 'node:test'

import {
  getGraphEdgePresentation,
  getGraphNodeRadius,
} from './presentation.ts'

test('高密度节点与连线呈现计算保持可读且随缩放调整', () => {
  const medianSkillRadius = getGraphNodeRadius({
    kind: 'Skill',
    degree: 1,
    maxDegree: 12,
    nodeCount: 764,
  })
  const hubRadius = getGraphNodeRadius({
    kind: 'Skill',
    degree: 12,
    maxDegree: 12,
    nodeCount: 764,
  })
  const defaultEdge = getGraphEdgePresentation({
    nodeCount: 764,
    zoom: 1,
    isFocused: false,
    isMuted: false,
    isSpoke: false,
  })
  const focusedEdge = getGraphEdgePresentation({
    nodeCount: 764,
    zoom: 1,
    isFocused: true,
    isMuted: false,
    isSpoke: false,
  })
  const zoomedEdge = getGraphEdgePresentation({
    nodeCount: 764,
    zoom: 2,
    isFocused: false,
    isMuted: false,
    isSpoke: false,
  })

  assert.ok(medianSkillRadius >= 3, '高密度节点中位尺寸不能退化为像素噪声')
  assert.ok(hubRadius > medianSkillRadius * 1.5, '枢纽节点应明显大于普通节点')
  assert.ok(defaultEdge.strokeOpacity >= 0.12 && defaultEdge.strokeOpacity <= 0.25)
  assert.ok(focusedEdge.strokeOpacity >= 0.9, 'hover/选中关系应显著加深')
  assert.notEqual(zoomedEdge.strokeWidth, defaultEdge.strokeWidth, '边宽必须随缩放调整')
})
