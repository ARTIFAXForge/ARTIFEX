import { cleanup, fireEvent, render, screen, waitFor, within } from '@testing-library/react'
import userEvent from '@testing-library/user-event'
import {
  afterAll,
  afterEach,
  beforeAll,
  beforeEach,
  describe,
  expect,
  it,
  vi,
} from 'vitest'

import { getOccupationFields } from '../fields/api'
import { getJobs } from '../jobs/api'
import {
  createGraphSnapshot,
  getFieldGraph,
  getGraphSnapshotExport,
  getJobGraph,
} from './api'
import { GraphsPage } from './GraphsPage'
import type {
  GraphSnapshotBuildResult,
  GraphSnapshotExport,
} from './types'

vi.mock('./api', async (importOriginal) => {
  const original = await importOriginal<typeof import('./api')>()
  return {
    ...original,
    createGraphSnapshot: vi.fn(),
    getFieldGraph: vi.fn(),
    getGraphSnapshotExport: vi.fn(),
    getJobGraph: vi.fn(),
  }
})

vi.mock('../fields/api', async (importOriginal) => {
  const original = await importOriginal<typeof import('../fields/api')>()
  return { ...original, getOccupationFields: vi.fn() }
})

vi.mock('../jobs/api', async (importOriginal) => {
  const original = await importOriginal<typeof import('../jobs/api')>()
  return { ...original, getJobs: vi.fn() }
})

vi.mock('./GraphCanvas', async () => {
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

const buildResult: GraphSnapshotBuildResult = {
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

const snapshotExport: GraphSnapshotExport = {
  snapshot_id: 'snapshot_loaded',
  label: '布局验收',
  created_at: '2026-08-20T07:55:00Z',
  nodes: [
    {
      element_id: 'job-1',
      labels: ['Job'],
      properties: {
        job_id: 'job-1',
        name: 'AI 应用工程师',
        level: 'senior',
      },
    },
    {
      element_id: 'job-2',
      labels: ['Job'],
      properties: {
        job_id: 'job-2',
        name: 'AI 实习生',
        level: 'intern',
      },
    },
    {
      element_id: 'field-1',
      labels: ['Field'],
      properties: { code: 'ai', display_name: '人工智能' },
    },
    {
      element_id: 'skill-1',
      labels: ['Skill'],
      properties: {
        skill_id: 'skill-1',
        name: 'TypeScript',
        category: 'software_development',
      },
    },
    {
      element_id: 'skill-2',
      labels: ['Skill'],
      properties: {
        skill_id: 'skill-2',
        name: 'Python',
        category: 'software_development',
      },
    },
    {
      element_id: 'skill-3',
      labels: ['Skill'],
      properties: {
        skill_id: 'skill-3',
        name: '机器学习',
        category: 'data_ai',
      },
    },
    {
      element_id: 'evidence-1',
      labels: ['Evidence'],
      properties: { evidence_id: 'evidence-1', text_span: '证据一' },
    },
    {
      element_id: 'evidence-2',
      labels: ['Evidence'],
      properties: { evidence_id: 'evidence-2', text_span: '证据二' },
    },
    {
      element_id: 'source-1',
      labels: ['Source'],
      properties: { source_id: 'source-1', name: '来源文档' },
    },
  ],
  edges: [
    {
      source_element_id: 'job-1',
      target_element_id: 'field-1',
      relationship_id: 'edge-1',
      rel_type: 'BELONGS_TO_FIELD',
      properties: {},
    },
    {
      source_element_id: 'job-1',
      target_element_id: 'skill-1',
      relationship_id: 'edge-2',
      rel_type: 'REQUIRES',
      properties: {},
    },
    {
      source_element_id: 'job-2',
      target_element_id: 'skill-2',
      relationship_id: 'edge-3',
      rel_type: 'PREFERS',
      properties: {},
    },
    {
      source_element_id: 'job-1',
      target_element_id: 'evidence-1',
      relationship_id: 'edge-4',
      rel_type: 'SUPPORTED_BY',
      properties: {},
    },
    {
      source_element_id: 'evidence-1',
      target_element_id: 'source-1',
      relationship_id: 'edge-5',
      rel_type: 'FROM_SOURCE',
      properties: {},
    },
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

const fieldGraph = {
  field: {
    code: 'artificial_intelligence',
    display_name: '人工智能',
  },
  jobs: [
    {
      job_id: 'job-ai-intern',
      name: '机审策略 (AI方向) 实习',
      level: 'intern',
    },
  ],
  skill_edges: [
    {
      relationship: { job_id: 'job-ai-intern', type: 'REQUIRES' },
      skill: { skill_id: 'skill-nlp', name: 'NLP' },
    },
  ],
  evidences_by_job: {},
}

const jobGraph = {
  job: {
    job_id: 'job-outside-first-page',
    name: '机审策略 (AI方向) 实习',
    level: 'intern',
  },
  field: {
    code: 'artificial_intelligence',
    display_name: '人工智能',
  },
  skills: [
    {
      relationship: { type: 'REQUIRES' },
      skill: { skill_id: 'skill-nlp', name: 'NLP', category: 'design_creative' },
    },
  ],
  evidences: [],
}

const emptyJobsPage = {
  items: [],
  page: 1,
  page_size: 100,
  total: 0,
  has_next: false,
}

const fieldsPage = {
  items: [
    {
      code: 'artificial_intelligence',
      display_name: '人工智能',
      description: null,
      status: 'published' as const,
    },
  ],
  page: 1,
  page_size: 100,
  total: 1,
  has_next: false,
}

const mockedCreateGraphSnapshot = vi.mocked(createGraphSnapshot)
const mockedGetFieldGraph = vi.mocked(getFieldGraph)
const mockedGetGraphSnapshotExport = vi.mocked(getGraphSnapshotExport)
const mockedGetJobGraph = vi.mocked(getJobGraph)
const mockedGetOccupationFields = vi.mocked(getOccupationFields)
const mockedGetJobs = vi.mocked(getJobs)
const recentSnapshotKey = (workspaceId: string) =>
  `artifex.graphs.recent-snapshot:${workspaceId}`

const showModalDescriptor = Object.getOwnPropertyDescriptor(
  HTMLDialogElement.prototype,
  'showModal',
)
const closeDescriptor = Object.getOwnPropertyDescriptor(
  HTMLDialogElement.prototype,
  'close',
)

beforeAll(() => {
  Object.defineProperty(HTMLDialogElement.prototype, 'showModal', {
    configurable: true,
    value(this: HTMLDialogElement) {
      this.setAttribute('open', '')
    },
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
    Object.defineProperty(
      HTMLDialogElement.prototype,
      'showModal',
      showModalDescriptor,
    )
  } else {
    Reflect.deleteProperty(HTMLDialogElement.prototype, 'showModal')
  }

  if (closeDescriptor) {
    Object.defineProperty(
      HTMLDialogElement.prototype,
      'close',
      closeDescriptor,
    )
  } else {
    Reflect.deleteProperty(HTMLDialogElement.prototype, 'close')
  }
})

afterEach(() => cleanup())

beforeEach(() => {
  vi.clearAllMocks()
  window.localStorage.clear()

  mockedCreateGraphSnapshot.mockResolvedValue(buildResult)
  mockedGetGraphSnapshotExport.mockImplementation(async (snapshotId) => ({
    ...snapshotExport,
    snapshot_id: snapshotId,
  }))
  mockedGetOccupationFields.mockResolvedValue(fieldsPage)
  mockedGetJobs.mockResolvedValue(emptyJobsPage)
  mockedGetFieldGraph.mockResolvedValue(fieldGraph)
  mockedGetJobGraph.mockResolvedValue(jobGraph)
})

describe('GraphsPage Batch 5 information architecture', () => {
  it('explains why the overview is empty and offers snapshot creation without requesting a live field', () => {
    render(<GraphsPage workspaceId="workspace-empty" />)

    expect(screen.getByText('全景视图需要一次图谱快照。')).toBeInTheDocument()
    expect(screen.getByText(/后端没有实时全景接口/)).toBeInTheDocument()
    expect(screen.getByRole('button', { name: '创建快照' })).toBeInTheDocument()
    expect(mockedGetGraphSnapshotExport).not.toHaveBeenCalled()
    expect(mockedGetFieldGraph).not.toHaveBeenCalled()
    expect(mockedGetJobGraph).not.toHaveBeenCalled()
  })

  it('loads an explicit snapshot into the overview, reports its source and opens the nebula with both view switches', async () => {
    const user = userEvent.setup()
    render(
      <GraphsPage
        workspaceId="workspace-snapshot"
        snapshotId="snapshot_fcdf8881c2a349f1"
      />,
    )

    await waitFor(() => {
      expect(mockedGetGraphSnapshotExport).toHaveBeenCalledWith(
        'snapshot_fcdf8881c2a349f1',
        expect.any(AbortSignal),
      )
    })

    const source = await screen.findByLabelText('全景数据来源')
    expect(source).toHaveTextContent('snapshot_fcdf8881')
    expect(source).toHaveTextContent('9 节点')
    expect(source).toHaveTextContent('5 关系')
    expect(source).toHaveTextContent('1 个领域')
    expect(screen.getByLabelText('快照全景')).toHaveTextContent('构成概览')

    const canvas = await screen.findByTestId('graph-canvas')
    const nebula = within(canvas).getByRole('button', { name: '星云全景' })
    const progressive = within(canvas).getByRole('button', { name: '逐层展开' })
    const technology = within(canvas).getByRole('button', { name: '按技术栈' })
    const level = within(canvas).getByRole('button', { name: '按级别' })

    expect(nebula).toHaveAttribute('aria-pressed', 'true')
    expect(progressive).toHaveAttribute('aria-pressed', 'false')
    expect(technology).toHaveAttribute('aria-pressed', 'true')
    expect(level).toHaveAttribute('aria-pressed', 'false')

    await user.click(progressive)
    expect(progressive).toHaveAttribute('aria-pressed', 'true')
    expect(nebula).toHaveAttribute('aria-pressed', 'false')

    await user.click(level)
    expect(level).toHaveAttribute('aria-pressed', 'true')
    expect(technology).toHaveAttribute('aria-pressed', 'false')
  })

  it('offers breadcrumb, button, and Escape exits from the immersive nebula', async () => {
    const user = userEvent.setup()
    const first = render(
      <GraphsPage
        workspaceId="workspace-close-nebula"
        snapshotId="snapshot_close_nebula"
      />,
    )

    await screen.findByTestId('graph-canvas')
    const overview = screen.getByLabelText('快照全景')
    const viewer = screen.getByRole('main', { name: '星云图谱' })
    const breadcrumb = within(viewer).getByRole('navigation', { name: '图谱查看路径' })
    const overviewCrumb = within(breadcrumb).getByRole('button', { name: '能力图谱' })
    const close = within(viewer).getByRole('button', { name: '关闭图谱' })

    expect(close).toHaveClass('graphs-immersive-canvas__close')
    expect(within(viewer).getByText('按 Esc 关闭图谱。')).toBeVisible()

    await user.click(overviewCrumb)
    await waitFor(() => {
      expect(screen.queryByRole('main', { name: '星云图谱' })).toBeNull()
      expect(overview).toHaveFocus()
    })

    first.unmount()
    render(
      <GraphsPage
        workspaceId="workspace-close-nebula-escape"
        snapshotId="snapshot_close_nebula_escape"
      />,
    )
    await screen.findByTestId('graph-canvas')
    fireEvent.keyDown(window, { key: 'Escape' })
    await waitFor(() => {
      expect(screen.queryByRole('main', { name: '星云图谱' })).toBeNull()
    })
  })

  it('lets a native dialog consume Escape before closing the immersive nebula', async () => {
    const user = userEvent.setup()
    render(
      <GraphsPage
        workspaceId="workspace-dialog-escape"
        snapshotId="snapshot_dialog_escape"
      />,
    )

    await screen.findByTestId('graph-canvas')
    const viewer = screen.getByRole('main', { name: '星云图谱' })
    await user.click(screen.getAllByRole('button', { name: '岗位直达' })[0])

    const dialog = screen.getByRole('dialog', { name: '岗位直达' })
    const closeDialog = within(dialog).getByRole('button', { name: '关闭岗位直达' })
    closeDialog.focus()
    fireEvent.keyDown(closeDialog, { key: 'Escape' })

    expect(viewer).toBeInTheDocument()
    expect(dialog).toHaveAttribute('open')

    // jsdom 不会在 keydown 后自动派发原生 cancel；显式模拟浏览器的后续步骤。
    fireEvent(dialog, new Event('cancel', { cancelable: true }))
    await waitFor(() => {
      expect(screen.queryByRole('dialog', { name: '岗位直达' })).toBeNull()
    })
    expect(screen.getByRole('main', { name: '星云图谱' })).toBeInTheDocument()

    fireEvent.keyDown(window, { key: 'Escape' })
    await waitFor(() => {
      expect(screen.queryByRole('main', { name: '星云图谱' })).toBeNull()
    })
  })

  it('restores the most recent successful snapshot per workspace and lets an explicit snapshot win', async () => {
    const first = render(
      <GraphsPage
        workspaceId="workspace-a"
        snapshotId="snapshot_first"
      />,
    )

    await screen.findByLabelText('全景数据来源')
    expect(window.localStorage.getItem(recentSnapshotKey('workspace-a')))
      .toBe('snapshot_first')
    first.unmount()
    mockedGetGraphSnapshotExport.mockClear()

    const restored = render(<GraphsPage workspaceId="workspace-a" />)
    await waitFor(() => {
      expect(mockedGetGraphSnapshotExport).toHaveBeenCalledWith(
        'snapshot_first',
        expect.any(AbortSignal),
      )
    })
    restored.unmount()
    mockedGetGraphSnapshotExport.mockClear()

    render(
      <GraphsPage
        workspaceId="workspace-a"
        snapshotId="snapshot_explicit"
      />,
    )
    await waitFor(() => {
      expect(mockedGetGraphSnapshotExport).toHaveBeenCalledWith(
        'snapshot_explicit',
        expect.any(AbortSignal),
      )
    })
    expect(mockedGetGraphSnapshotExport).not.toHaveBeenCalledWith(
      'snapshot_first',
      expect.anything(),
    )
    expect(window.localStorage.getItem(recentSnapshotKey('workspace-a')))
      .toBe('snapshot_explicit')
    expect(window.localStorage.getItem(recentSnapshotKey('workspace-b'))).toBeNull()
  })

  it('opens a live field route with breadcrumb and the three-part graph workspace without requesting a snapshot', async () => {
    render(
      <GraphsPage
        graphField="artificial_intelligence"
        onOpenOverview={vi.fn()}
        onOpenField={vi.fn()}
      />,
    )

    await waitFor(() => {
      expect(mockedGetFieldGraph).toHaveBeenCalledWith(
        'artificial_intelligence',
        expect.any(AbortSignal),
      )
    })

    expect(screen.getByRole('heading', { name: '实时领域切片' })).toBeInTheDocument()
    expect(screen.getByRole('region', { name: '能力图谱工作区' })).toHaveClass('is-drilldown')
    expect(screen.queryByText('运行时事实边界')).not.toBeInTheDocument()
    expect(screen.queryByText(/冻结快照全景进入实时领域切片/)).not.toBeInTheDocument()
    expect(document.querySelector('.graph-explorer__divider')).toBeInTheDocument()
    const sidebar = screen.getByRole('complementary', { name: '图谱下钻导航' })
    expect(within(sidebar).getByText('岗位入口')).toBeInTheDocument()
    expect(sidebar.querySelector('.graph-explorer__job-filters')).toBeNull()
    expect(within(sidebar).queryByText('图谱领域')).toBeNull()

    const breadcrumb = screen.getByRole('navigation', { name: '图谱下钻路径' })
    expect(within(breadcrumb).getByRole('button', { name: '全景' })).toBeInTheDocument()
    expect(within(breadcrumb).getByRole('combobox', {
      name: '选择图谱领域，当前为人工智能',
    }))
      .toHaveAttribute('aria-current', 'page')
    expect(mockedGetGraphSnapshotExport).not.toHaveBeenCalled()
  })

  it('opens a job route from its graph response even when the job is outside the first list page', async () => {
    mockedGetJobs.mockResolvedValue({ ...emptyJobsPage, page_size: 100 })

    render(
      <GraphsPage
        graphJobId="job-outside-first-page"
        onOpenOverview={vi.fn()}
        onOpenField={vi.fn()}
        onOpenJob={vi.fn()}
      />,
    )

    await waitFor(() => {
      expect(mockedGetJobGraph).toHaveBeenCalledWith(
        'job-outside-first-page',
        expect.any(AbortSignal),
      )
    })

    expect(screen.getByRole('heading', { name: '实时岗位切片' })).toBeInTheDocument()
    expect(screen.getByRole('region', { name: '能力图谱工作区' })).toHaveClass('is-drilldown')
    expect(screen.getByRole('heading', { name: '机审策略 (AI方向) 实习' }))
      .toBeInTheDocument()
    const sidebar = screen.getByRole('complementary', { name: '图谱下钻导航' })
    expect(within(sidebar).getByText('技能点入口')).toBeInTheDocument()
    expect(within(sidebar).getByRole('button', { name: /NLP/ })).toBeInTheDocument()
    expect(within(sidebar).queryByText('设计与创意')).not.toBeInTheDocument()
    expect(document.querySelector('.graph-explorer__divider')).toBeInTheDocument()
    const breadcrumb = screen.getByRole('navigation', { name: '图谱下钻路径' })
    expect(within(breadcrumb).getByRole('combobox', {
      name: '选择图谱领域，当前为人工智能',
    }))
      .toBeInTheDocument()
    expect(within(breadcrumb).getByRole('button', { name: '机审策略 (AI方向) 实习' }))
      .toHaveAttribute('aria-current', 'page')
    expect(screen.getByText('技能点入口')).toBeInTheDocument()
    expect(mockedGetGraphSnapshotExport).not.toHaveBeenCalled()
  })

  it('uses the field directory display name in a job breadcrumb when the job graph only has its code', async () => {
    mockedGetJobGraph.mockResolvedValue({
      ...jobGraph,
      field: { code: 'artificial_intelligence' },
    })

    render(
      <GraphsPage
        graphJobId="job-outside-first-page"
        onOpenOverview={vi.fn()}
        onOpenField={vi.fn()}
        onOpenJob={vi.fn()}
      />,
    )

    await waitFor(() => {
      expect(mockedGetJobGraph).toHaveBeenCalledWith(
        'job-outside-first-page',
        expect.any(AbortSignal),
      )
    })

    const breadcrumb = screen.getByRole('navigation', { name: '图谱下钻路径' })
    expect(within(breadcrumb).getByRole('combobox', {
      name: '选择图谱领域，当前为人工智能',
    }))
      .toHaveAttribute('title', 'artificial_intelligence')
    expect(within(breadcrumb).queryByRole('button', { name: 'artificial_intelligence' }))
      .toBeNull()
  })

  it('turns the Field composition count into a field directory and opens the selected field', async () => {
    const user = userEvent.setup()
    const onOpenField = vi.fn()
    render(
      <GraphsPage
        snapshotId="snapshot_loaded"
        onOpenField={onOpenField}
      />,
    )

    const composition = await screen.findByLabelText('快照全景')
    const nodeTypes = within(composition).getByRole('region', { name: '节点类型' })
    await user.click(within(nodeTypes).getByRole('button', { name: /领域/ }))

    expect(screen.getByText(/领域下钻/).closest('details')).toHaveAttribute('open')
    await user.click(screen.getByRole('button', { name: /人工智能/ }))
    expect(onOpenField).toHaveBeenCalledWith('ai')
  })

  it('routes a successful snapshot creation and supplies an AbortController signal', async () => {
    const user = userEvent.setup()
    const onOpenSnapshot = vi.fn()
    render(
      <GraphsPage
        workspaceId="workspace-create"
        onOpenSnapshot={onOpenSnapshot}
      />,
    )

    await user.click(screen.getByRole('button', { name: '创建快照' }))
    const dialog = screen.getByRole('dialog', { name: '创建图谱快照' })
    await user.type(within(dialog).getByLabelText('快照标签'), '首轮验收')
    await user.click(within(dialog).getByRole('button', { name: '创建快照' }))

    await waitFor(() => {
      expect(mockedCreateGraphSnapshot).toHaveBeenCalledWith(
        { rebuild: false, label: '首轮验收' },
        expect.any(AbortSignal),
      )
      expect(onOpenSnapshot).toHaveBeenCalledWith('snapshot_created')
    })
    expect(window.localStorage.getItem(recentSnapshotKey('workspace-create')))
      .toBe('snapshot_created')
  })

  it('keeps the job direct entry on the overview for known IDs and cancellable name search', async () => {
    const user = userEvent.setup()
    const onOpenJob = vi.fn()
    render(
      <GraphsPage
        workspaceId="workspace-job-direct"
        onOpenJob={onOpenJob}
      />,
    )

    await user.click(screen.getByRole('button', { name: '岗位直达' }))
    let dialog = screen.getByRole('dialog', { name: '岗位直达' })
    const query = within(dialog).getByLabelText('岗位名称或 ID')
    await user.type(query, 'job-known-id')
    await user.click(within(dialog).getByRole('button', { name: '按 ID 打开' }))
    expect(onOpenJob).toHaveBeenCalledWith('job-known-id')

    await user.click(screen.getByRole('button', { name: '岗位直达' }))
    dialog = screen.getByRole('dialog', { name: '岗位直达' })
    const searchQuery = within(dialog).getByLabelText('岗位名称或 ID')
    await user.clear(searchQuery)
    await user.type(searchQuery, '机审策略')
    await user.click(within(dialog).getByRole('button', { name: '搜索名称' }))

    await waitFor(() => {
      expect(mockedGetJobs).toHaveBeenCalledWith({
        page: 1,
        pageSize: 20,
        keyword: '机审策略',
        signal: expect.any(AbortSignal),
      })
    })
  })

  it('hides creation for readers while keeping snapshot switching available', async () => {
    const user = userEvent.setup()
    render(<GraphsPage canRebuild={false} workspaceId="workspace-reader" />)

    expect(screen.queryByRole('button', { name: /创建.*快照/ })).not.toBeInTheDocument()
    const switchSnapshot = screen.getByRole('button', {
      name: /(?:打开已有|切换)快照/,
    })
    expect(switchSnapshot).toBeInTheDocument()

    await user.click(switchSnapshot)
    expect(screen.getByRole('dialog', { name: '切换图谱快照' })).toBeInTheDocument()
    expect(screen.getByLabelText('快照 ID')).toBeInTheDocument()
  })
})
