import { cleanup, render } from '@testing-library/react'
import {
  afterAll,
  afterEach,
  beforeAll,
  beforeEach,
  vi,
} from 'vitest'

import { getAllOccupationFields, getOccupationFields } from '../features/fields/api'
import { getJobs } from '../features/jobs/api'
import {
  createGraphSnapshot,
  getFieldGraph,
  getGraphSnapshotExport,
  getJobGraph,
} from '../features/graphs/api'
import { GraphsPage, type GraphsPageProps } from '../features/graphs/GraphsPage'
import type {
  GraphSnapshotBuildResult,
  GraphSnapshotExport,
} from '../features/graphs/types'

vi.mock('../features/graphs/api', async (importOriginal) => ({
  ...await importOriginal<typeof import('../features/graphs/api')>(),
  createGraphSnapshot: vi.fn(),
  getFieldGraph: vi.fn(),
  getGraphSnapshotExport: vi.fn(),
  getJobGraph: vi.fn(),
}))
vi.mock('../features/fields/api', async (importOriginal) => ({
  ...await importOriginal<typeof import('../features/fields/api')>(),
  getAllOccupationFields: vi.fn(),
  getOccupationFields: vi.fn(),
}))
vi.mock('../features/jobs/api', async (importOriginal) => ({
  ...await importOriginal<typeof import('../features/jobs/api')>(),
  getJobs: vi.fn(),
}))
vi.mock('../features/graphs/GraphCanvas', async () => {
  const { useState } = await import('react')
  return {
    GraphCanvas: ({
      snapshot,
      allowDisclosureModeSwitch,
      allowColorModeSwitch,
      progressiveDisclosure,
      colorMode = 'technology',
      immersiveHint,
    }: {
      snapshot: GraphSnapshotExport
      allowDisclosureModeSwitch?: boolean
      allowColorModeSwitch?: boolean
      progressiveDisclosure?: boolean
      colorMode?: 'technology' | 'level'
      immersiveHint?: string
    }) => {
      const [disclosureMode, setDisclosureMode] = useState(
        progressiveDisclosure ? 'progressive' : 'overview',
      )
      const [activeColorMode, setActiveColorMode] = useState(colorMode)
      return (
        <section data-testid="graph-canvas" aria-label="图谱画布">
          <span>{snapshot.snapshot_id}</span>
          {allowDisclosureModeSwitch && (
            <div role="group" aria-label="图谱呈现模式">
              <button
                type="button"
                aria-pressed={disclosureMode === 'overview'}
                onClick={() => setDisclosureMode('overview')}
              >
                星云全景
              </button>
              <button
                type="button"
                aria-pressed={disclosureMode === 'progressive'}
                onClick={() => setDisclosureMode('progressive')}
              >
                逐层展开
              </button>
            </div>
          )}
          {allowColorModeSwitch && (
            <div role="group" aria-label="图谱颜色维度">
              <button
                type="button"
                aria-pressed={activeColorMode === 'technology'}
                onClick={() => setActiveColorMode('technology')}
              >
                按技术栈
              </button>
              <button
                type="button"
                aria-pressed={activeColorMode === 'level'}
                onClick={() => setActiveColorMode('level')}
              >
                按级别
              </button>
            </div>
          )}
          {immersiveHint && <small>{immersiveHint}</small>}
        </section>
      )
    },
  }
})

export const buildResult: GraphSnapshotBuildResult = {
  snapshot_id: 'snapshot_created',
  job_count: 1,
  skill_count: 1,
  field_count: 1,
  evidence_count: 0,
  source_count: 0,
  edge_count: 2,
  created_at: '2026-08-20T07:55:00Z',
  rebuild_performed: false,
}

export const snapshotExport: GraphSnapshotExport = {
  snapshot_id: 'snapshot_loaded',
  label: '布局验收',
  created_at: '2026-08-20T07:55:00Z',
  nodes: [
    { element_id: 'job-1', labels: ['Job'], properties: { job_id: 'job-1', name: 'AI 应用工程师', level: 'senior' } },
    { element_id: 'job-2', labels: ['Job'], properties: { job_id: 'job-2', name: 'AI 实习生', level: 'intern' } },
    { element_id: 'field-1', labels: ['Field'], properties: { code: 'ai', display_name: '人工智能' } },
    { element_id: 'skill-1', labels: ['Skill'], properties: { skill_id: 'skill-1', name: 'TypeScript', category: 'software_development' } },
    { element_id: 'skill-2', labels: ['Skill'], properties: { skill_id: 'skill-2', name: 'Python', category: 'software_development' } },
    { element_id: 'skill-3', labels: ['Skill'], properties: { skill_id: 'skill-3', name: '机器学习', category: 'data_ai' } },
    { element_id: 'evidence-1', labels: ['Evidence'], properties: { evidence_id: 'evidence-1', text_span: '证据一' } },
    { element_id: 'evidence-2', labels: ['Evidence'], properties: { evidence_id: 'evidence-2', text_span: '证据二' } },
    { element_id: 'source-1', labels: ['Source'], properties: { source_id: 'source-1', name: '来源文档' } },
  ],
  edges: [
    { source_element_id: 'job-1', target_element_id: 'field-1', relationship_id: 'edge-1', rel_type: 'BELONGS_TO_FIELD', properties: {} },
    { source_element_id: 'job-1', target_element_id: 'skill-1', relationship_id: 'edge-2', rel_type: 'REQUIRES', properties: {} },
    { source_element_id: 'job-2', target_element_id: 'skill-2', relationship_id: 'edge-3', rel_type: 'PREFERS', properties: {} },
    { source_element_id: 'job-1', target_element_id: 'evidence-1', relationship_id: 'edge-4', rel_type: 'SUPPORTED_BY', properties: {} },
    { source_element_id: 'evidence-1', target_element_id: 'source-1', relationship_id: 'edge-5', rel_type: 'FROM_SOURCE', properties: {} },
  ],
  stats: {
    job_count: 2,
    skill_count: 3,
    field_count: 1,
    evidence_count: 2,
    source_count: 1,
    edge_count: 5,
  },
}

export const fieldGraph = {
  field: { code: 'artificial_intelligence', display_name: '人工智能' },
  jobs: [{ job_id: 'job-ai-intern', name: '机审策略 (AI方向) 实习', level: 'intern' }],
  skill_edges: [{
    relationship: { job_id: 'job-ai-intern', type: 'REQUIRES' },
    skill: { skill_id: 'skill-nlp', name: 'NLP' },
  }],
  evidences_by_job: {},
}
export const jobGraph = {
  job: { job_id: 'job-outside-first-page', name: '机审策略 (AI方向) 实习', level: 'intern' },
  field: { code: 'artificial_intelligence', display_name: '人工智能' },
  skills: [{
    relationship: { type: 'REQUIRES' },
    skill: { skill_id: 'skill-nlp', name: 'NLP', category: 'design_creative' },
  }],
  evidences: [],
}
export const emptyJobsPage = {
  items: [],
  page: 1,
  page_size: 100,
  total: 0,
  has_next: false,
}
export const jobDirectResult = {
  job_id: 'job-direct-hit',
  job_number: 'J-0001',
  note: null,
  job_name: '机审策略 (AI方向) 实习',
  normalized_name: '机审策略 (ai方向) 实习',
  field: 'artificial_intelligence',
  level: 'intern' as const,
  status: 'published' as const,
  confidence: 0.92,
  published_at: null,
  updated_at: null,
}
const fieldsPage = {
  items: [{
    code: 'artificial_intelligence',
    display_name: '人工智能',
    description: null,
    status: 'published' as const,
  }],
  page: 1,
  page_size: 100,
  total: 1,
  has_next: false,
}

export const mockedCreateGraphSnapshot = vi.mocked(createGraphSnapshot)
export const mockedGetFieldGraph = vi.mocked(getFieldGraph)
export const mockedGetGraphSnapshotExport = vi.mocked(getGraphSnapshotExport)
export const mockedGetJobGraph = vi.mocked(getJobGraph)
export const mockedGetJobs = vi.mocked(getJobs)
const mockedGetOccupationFields = vi.mocked(getOccupationFields)
const mockedGetAllOccupationFields = vi.mocked(getAllOccupationFields)
export const recentSnapshotKey = (workspaceId: string) => (
  `artifex.graphs.recent-snapshot:${workspaceId}`
)

const showModalDescriptor = Object.getOwnPropertyDescriptor(HTMLDialogElement.prototype, 'showModal')
const closeDescriptor = Object.getOwnPropertyDescriptor(HTMLDialogElement.prototype, 'close')
beforeAll(() => {
  Object.defineProperty(HTMLDialogElement.prototype, 'showModal', {
    configurable: true,
    value(this: HTMLDialogElement) { this.setAttribute('open', '') },
  })
  Object.defineProperty(HTMLDialogElement.prototype, 'close', {
    configurable: true,
    value(this: HTMLDialogElement) {
      if (!this.open) return
      this.removeAttribute('open')
      this.dispatchEvent(new Event('close'))
    },
  })
})
afterAll(() => {
  if (showModalDescriptor) {
    Object.defineProperty(HTMLDialogElement.prototype, 'showModal', showModalDescriptor)
  } else Reflect.deleteProperty(HTMLDialogElement.prototype, 'showModal')
  if (closeDescriptor) {
    Object.defineProperty(HTMLDialogElement.prototype, 'close', closeDescriptor)
  } else Reflect.deleteProperty(HTMLDialogElement.prototype, 'close')
})
afterEach(() => cleanup())
beforeEach(() => {
  vi.clearAllMocks()
  window.localStorage.clear()
  mockedCreateGraphSnapshot.mockResolvedValue(buildResult)
  mockedGetGraphSnapshotExport.mockImplementation(async (snapshotId) => ({
    ...snapshotExport,
    snapshot_id: snapshotId,
    part: 'all',
    included: [],
    omitted: ['evidence_text', 'source_url', 'job_definition'],
    redacted_fields: [],
    page: {
      returned_node_count: snapshotExport.nodes.length,
      returned_edge_count: snapshotExport.edges.length,
      total_node_count: snapshotExport.nodes.length,
      total_edge_count: snapshotExport.edges.length,
      next_cursor: null,
      has_more: false,
    },
  }))
  mockedGetOccupationFields.mockResolvedValue(fieldsPage)
  mockedGetAllOccupationFields.mockResolvedValue(fieldsPage.items)
  mockedGetJobs.mockResolvedValue(emptyJobsPage)
  mockedGetFieldGraph.mockResolvedValue(fieldGraph)
  mockedGetJobGraph.mockResolvedValue(jobGraph)
})

export function renderGraphsPage(props: Partial<GraphsPageProps> = {}) {
  const navigation = {
    onOpenOverview: vi.fn(),
    onOpenSnapshot: vi.fn(),
    onOpenField: vi.fn(),
    onOpenJob: vi.fn(),
  }
  return { ...render(<GraphsPage {...navigation} {...props} />), ...navigation }
}
