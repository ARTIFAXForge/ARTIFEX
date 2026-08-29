import assert from 'node:assert/strict'
import { describe, it } from 'node:test'

import {
  applyGraphJobQuery,
  buildFieldGraphSnapshot,
  buildJobGraphSnapshot,
  buildGraphJobsPath,
  graphExplorerJobPageSize,
  readGraphJobQuery,
  selectDefaultField,
} from './graphExplorerLogic.ts'
import type { FieldGraphData, JobGraphData } from './types'

describe('graph explorer pure logic', () => {
  it('prefers the artificial intelligence field for a no-id entry', () => {
    const fields = [
      { code: 'other', display_name: '其他', description: null, status: 'published' as const },
      { code: 'artificial_intelligence', display_name: '人工智能', description: null, status: 'published' as const },
    ]

    assert.equal(selectDefaultField(fields)?.code, 'artificial_intelligence')
    assert.equal(selectDefaultField([]), null)
  })

  it('builds a browseable field snapshot with skill requirement facts', () => {
    const data: FieldGraphData = {
      field: { code: 'artificial_intelligence', display_name: '人工智能' },
      jobs: [{ job_id: 'job-1', name: 'AI 工程师', level: 'senior' }],
      skill_edges: [{
        relationship: {
          job_id: 'job-1',
          type: 'REQUIRES',
          weight: 0.9,
          confidence: 0.8,
          evidence_ids: ['evidence-1'],
        },
        skill: {
          skill_id: 'skill-python',
          name: 'Python',
          category: 'software_development',
        },
      }],
      evidences_by_job: {
        'job-1': [{
          evidence: { evidence_id: 'evidence-1', text_span: 'Python' },
          source: { source_id: 'source-1', name: '岗位描述' },
        }],
      },
    }

    const snapshot = buildFieldGraphSnapshot(data, 'artificial_intelligence')
    const skill = snapshot.nodes.find((node) => node.labels.includes('Skill'))

    assert.equal(snapshot.stats.job_count, 1)
    assert.equal(snapshot.stats.skill_count, 1)
    assert.deepEqual({
      required: skill?.properties.required,
      weight: skill?.properties.weight,
      confidence: skill?.properties.confidence,
      evidence_count: skill?.properties.evidence_count,
    }, {
      required: '必备',
      weight: 0.9,
      confidence: 0.8,
      evidence_count: 1,
    })
    assert.equal(snapshot.edges.some((edge) => edge.rel_type === 'SUPPORTED_BY'), true)
  })

  it('keeps the browse filters in the real jobs query shape', () => {
    assert.equal(buildGraphJobsPath({
      keyword: 'AI 工程师',
      field: 'artificial_intelligence',
      level: 'senior',
    }), '/jobs?page=1&page_size=100&keyword=AI+%E5%B7%A5%E7%A8%8B%E5%B8%88&field=artificial_intelligence&level=senior')
  })

})

describe('graph explorer sidebar job query', () => {
  it('carries the sidebar keyword and page into the real request path', () => {
    // 侧栏面板发出的就是这一条 URL：关键词在服务端生效，而不是在当前页的
    // 内存里做 substring —— 后者会让「共 N 项」和列表内容分属两套口径。
    assert.equal(buildGraphJobsPath({
      keyword: '  策略  ',
      field: 'artificial_intelligence',
      level: '',
      page: 2,
      pageSize: graphExplorerJobPageSize,
    }), '/jobs?page=2&page_size=50&keyword=%E7%AD%96%E7%95%A5&field=artificial_intelligence')

    // 清空输入框等于「没有这个过滤条件」，不能发一个 keyword= 的空串。
    assert.equal(buildGraphJobsPath({
      keyword: '   ',
      field: 'artificial_intelligence',
      level: '',
      page: 1,
      pageSize: graphExplorerJobPageSize,
    }), '/jobs?page=1&page_size=50&field=artificial_intelligence')
  })

  it('round-trips the sidebar keyword through the address bar without touching other params', () => {
    const href = applyGraphJobQuery(
      '/app/graphs/live/field/artificial_intelligence?view=graph#canvas',
      ' 深度学习 ',
    )

    assert.equal(readGraphJobQuery(new URL(href, 'http://x.invalid').search), '深度学习')
    assert.equal(href.includes('view=graph'), true)
    assert.equal(href.endsWith('#canvas'), true)

    const cleared = applyGraphJobQuery(href, '   ')
    assert.equal(cleared.includes('jobq'), false)
    assert.equal(cleared.includes('view=graph'), true)
    assert.equal(readGraphJobQuery('?view=graph'), '')
  })
})

describe('graph explorer evidence de-duplication', () => {
  it('collapses repeated evidence rows with the same evidence_id but preserves same-text evidence with distinct IDs', () => {
    const duplicateEvidence = {
      evidence_id: 'evidence-same',
      text_span: '负责相关数据的采集及录入。',
    }
    const data: JobGraphData = {
      job: { job_id: 'job-1', name: '岗位一' },
      field: null,
      skills: [],
      evidences: [
        {
          evidence: duplicateEvidence,
          source: { source_id: 'source-1', name: '来源一' },
        },
        {
          evidence: duplicateEvidence,
          source: { source_id: 'source-1', name: '来源一' },
        },
        {
          evidence: {
            evidence_id: 'evidence-independent',
            text_span: duplicateEvidence.text_span,
          },
          source: { source_id: 'source-2', name: '来源二' },
        },
      ],
    }

    const snapshot = buildJobGraphSnapshot(data, 'job-1')
    const supportedEdges = snapshot.edges.filter((edge) => edge.rel_type === 'SUPPORTED_BY')
    const sourceEdges = snapshot.edges.filter((edge) => edge.rel_type === 'FROM_SOURCE')

    assert.equal(supportedEdges.length, 2)
    assert.equal(sourceEdges.length, 2)
    assert.equal(snapshot.nodes.filter((node) => node.labels.includes('Evidence')).length, 2)
  })
})
