import assert from 'node:assert/strict'
import { test } from 'node:test'

import { buildGraphModel } from './buildGraphModel.ts'
import { applyGraphFilters, emptyGraphFilters } from './filters.ts'
import { graphSnapshotFixture } from '../../../test/graphModelFixtures.ts'

test('applyGraphFilters 按技术栈筛选只影响技能，不连带隐藏岗位与领域', () => {
  const model = buildGraphModel(graphSnapshotFixture())
  const filters = emptyGraphFilters(model)
  filters.skillCategories = new Set(['data_ai'])
  const filtered = applyGraphFilters(model, filters)
  assert.deepEqual(
    filtered.nodes.map((node) => node.label).sort(),
    ['AI 应用工程师', 'RAG', '人工智能'],
  )
  // Python 被筛掉后，指向它的 REQUIRES 边也必须一起消失。
  assert.deepEqual(filtered.edges.map((edge) => edge.relType).sort(), ['BELONGS_TO_FIELD', 'PREFERS'])
})

test('applyGraphFilters 按级别筛选只影响岗位', () => {
  const model = buildGraphModel(graphSnapshotFixture())
  const filters = emptyGraphFilters(model)
  filters.jobLevels = new Set(['senior'])
  const filtered = applyGraphFilters(model, filters)
  assert.equal(filtered.nodes.some((node) => node.kind === 'Job'), false)
  assert.equal(filtered.nodes.filter((node) => node.kind === 'Skill').length, 2)
  // 岗位没了，所有以岗位为端点的边都不该保留。
  assert.equal(filtered.edges.length, 0)
})

test('applyGraphFilters 取消勾选关系类型只隐藏边，不隐藏节点', () => {
  const model = buildGraphModel(graphSnapshotFixture())
  const filters = emptyGraphFilters(model)
  filters.relTypes = new Set(['REQUIRES'])
  const filtered = applyGraphFilters(model, filters)
  assert.equal(filtered.nodes.length, 4)
  assert.deepEqual(filtered.edges.map((edge) => edge.relType), ['REQUIRES'])
})

test('applyGraphFilters 搜索匹配展示名与属性值', () => {
  const model = buildGraphModel(graphSnapshotFixture())
  const filters = emptyGraphFilters(model)
  filters.search = 'rag'
  assert.deepEqual(
    applyGraphFilters(model, filters).nodes.map((node) => node.label),
    ['RAG'],
  )
  filters.search = 'artificial_intelligence'
  assert.deepEqual(
    applyGraphFilters(model, filters).nodes.map((node) => node.label),
    ['人工智能'],
  )
})
