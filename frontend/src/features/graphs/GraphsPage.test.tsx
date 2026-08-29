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

import { ApiRequestError } from '../../api/client'
import { getOccupationFields } from '../fields/api'
import { getJobs } from '../jobs/api'
import {
  createGraphSnapshot,
  getFieldGraph,
  getGraphSnapshotExport,
  getJobGraph,
} from './api'
import { GraphsPage, type GraphsPageProps } from './GraphsPage'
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

/** 岗位直达搜索命中的最小 JobSummary，用于验证点击结果后的路由回调。 */
const jobDirectResult = {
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
    // 导出回执的三个敏感字段清单是互斥的：默认调用什么都没请求，
    // 所以三项全落在 omitted 上，included / redacted_fields 为空。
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
  mockedGetJobs.mockResolvedValue(emptyJobsPage)
  mockedGetFieldGraph.mockResolvedValue(fieldGraph)
  mockedGetJobGraph.mockResolvedValue(jobGraph)
})

/**
 * WorkbenchRoute 在生产中永远同时注入四个导航回调，页面没有「回调缺席」这
 * 一形态。测试若省掉它们，验证的就是生产不可达的分支，等于给死代码上锁；
 * 统一从这里渲染，并把 spy 一并返回给用例做「点击 → 回调 + 参数」断言。
 */
function renderGraphsPage(props: Partial<GraphsPageProps> = {}) {
  const navigation = {
    onOpenOverview: vi.fn(),
    onOpenSnapshot: vi.fn(),
    onOpenField: vi.fn(),
    onOpenJob: vi.fn(),
  }
  const view = render(<GraphsPage {...navigation} {...props} />)

  return { ...view, ...navigation }
}

describe('GraphsPage Batch 5 information architecture', () => {
  it('offers snapshot creation without exposing implementation details', () => {
    const view = renderGraphsPage({ workspaceId: 'workspace-empty' })

    expect(screen.getByText('暂无全景快照')).toBeInTheDocument()
    expect(screen.getByRole('button', { name: '创建快照' })).toBeInTheDocument()
    expect(mockedGetGraphSnapshotExport).not.toHaveBeenCalled()
    expect(mockedGetFieldGraph).not.toHaveBeenCalled()
    expect(mockedGetJobGraph).not.toHaveBeenCalled()
    // 空态只是在等人建快照，不该自己把路由挪走。
    expect(view.onOpenOverview).not.toHaveBeenCalled()
    expect(view.onOpenSnapshot).not.toHaveBeenCalled()
    expect(view.onOpenField).not.toHaveBeenCalled()
    expect(view.onOpenJob).not.toHaveBeenCalled()
  })

  it('paints a loading frame instead of a false empty state on a deep link', () => {
    renderGraphsPage({
      workspaceId: 'workspace-first-frame',
      snapshotId: 'snapshot_first_frame',
    })

    // 首帧断言必须同步执行：任何 await 都会放过「先闪一次空态」的回归。
    expect(screen.getAllByText('正在读取全景快照……').length).toBeGreaterThan(0)
    expect(screen.getByLabelText('全景读取状态')).toBeInTheDocument()
    expect(screen.queryByText('暂无全景快照')).toBeNull()
    expect(screen.queryByRole('button', { name: '创建快照' })).toBeNull()
  })

  it('loads an explicit snapshot into the overview, reports its source and opens the nebula with both view switches', async () => {
    const user = userEvent.setup()
    renderGraphsPage({
      workspaceId: 'workspace-snapshot',
      snapshotId: 'snapshot_fcdf8881c2a349f1',
    })

    await waitFor(() => {
      expect(mockedGetGraphSnapshotExport).toHaveBeenCalledWith(
        'snapshot_fcdf8881c2a349f1',
        expect.any(AbortSignal),
      )
    })

    const source = await screen.findByLabelText('全景数据来源')
    expect(source).not.toHaveTextContent('snapshot_fcdf8881')
    expect(source).toHaveTextContent('快照时间')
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

  it('collapses the canvas from the button, breadcrumb or Escape and always keeps a way back', async () => {
    const user = userEvent.setup()
    renderGraphsPage({
      workspaceId: 'workspace-close-nebula',
      snapshotId: 'snapshot_close_nebula',
    })

    await screen.findByTestId('graph-canvas')
    const overview = screen.getByLabelText('快照全景')
    // 画布不再是越权的 <main> 沉浸层，而是工作区里由标题命名的常驻区域。
    const viewer = screen.getByRole('region', { name: '星云图谱' })
    const breadcrumb = within(viewer).getByRole('navigation', { name: '图谱查看路径' })

    expect(within(breadcrumb).getByRole('button', { name: '能力图谱' }))
      .toBeVisible()
    // 「关闭图谱」已删除：它调的就是右侧开合按钮的 collapseGraphCanvas，
    // 两个控件在收起方向上完全等价。现在只留成对的两个开合按钮。
    expect(within(viewer).queryByRole('button', { name: '关闭图谱' }))
      .toBeNull()
    expect(within(viewer).getByRole('button', { name: '收起图谱栏' }))
      .toBeVisible()
    expect(within(viewer).getByText('按 Esc 收起图谱栏。')).toBeVisible()

    // 折叠会卸掉画布区，展开后是一棵新子树；每一轮都必须重新查询节点，
    // 拿旧引用去点只会点在已脱离文档的元素上。
    async function reopenCanvas() {
      const entry = screen.getByRole('button', { name: '显示图谱栏' })
      expect(entry).toBeVisible()
      await user.click(entry)
      return screen.findByRole('region', { name: '星云图谱' })
    }

    // 1) 按钮折叠：焦点回到快照落地页，且立刻出现常驻展开入口。
    await user.click(within(viewer).getByRole('button', { name: '收起图谱栏' }))
    await waitFor(() => {
      expect(screen.queryByRole('region', { name: '星云图谱' })).toBeNull()
      expect(overview).toHaveFocus()
    })
    const reopened = await reopenCanvas()

    // 2) 面包屑折叠。
    await user.click(
      within(reopened).getByRole('button', { name: '能力图谱' }),
    )
    await waitFor(() => {
      expect(screen.queryByRole('region', { name: '星云图谱' })).toBeNull()
    })
    await reopenCanvas()

    // 3) Esc 折叠——同样只是折叠，不会把重开入口一起卸掉。
    fireEvent.keyDown(window, { key: 'Escape' })
    await waitFor(() => {
      expect(screen.queryByRole('region', { name: '星云图谱' })).toBeNull()
    })
    expect(screen.getByRole('button', { name: '显示图谱栏' })).toBeVisible()
  })

  it('keeps a persistent re-entry after the canvas is hidden from the panel bar', async () => {
    const user = userEvent.setup()
    renderGraphsPage({
      workspaceId: 'workspace-canvas-toggle',
      snapshotId: 'snapshot_canvas_toggle',
    })

    await screen.findByTestId('graph-canvas')
    const viewer = screen.getByRole('region', { name: '星云图谱' })

    // 之前逃逸的缺陷：关掉画布后连同展开入口一起消失，整页再也回不到图谱。
    await user.click(within(viewer).getByRole('button', { name: '收起图谱栏' }))
    await waitFor(() => {
      expect(screen.queryByTestId('graph-canvas')).toBeNull()
    })

    const reopen = screen.getByRole('button', { name: '显示图谱栏' })
    expect(reopen).toBeVisible()
    expect(reopen).toHaveAttribute('aria-controls', 'graphs-split-canvas')

    await user.click(reopen)
    expect(await screen.findByTestId('graph-canvas')).toBeInTheDocument()
    expect(screen.getByRole('region', { name: '星云图谱' })).toBeInTheDocument()
  })

  it('lets a native dialog consume Escape before collapsing the canvas', async () => {
    const user = userEvent.setup()
    renderGraphsPage({
      workspaceId: 'workspace-dialog-escape',
      snapshotId: 'snapshot_dialog_escape',
    })

    await screen.findByTestId('graph-canvas')
    const viewer = screen.getByRole('region', { name: '星云图谱' })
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
    expect(screen.getByRole('region', { name: '星云图谱' })).toBeInTheDocument()

    fireEvent.keyDown(window, { key: 'Escape' })
    await waitFor(() => {
      expect(screen.queryByRole('region', { name: '星云图谱' })).toBeNull()
    })
    expect(screen.getByRole('button', { name: '显示图谱栏' })).toBeVisible()
  })

  it('restores the most recent successful snapshot per workspace and lets an explicit snapshot win', async () => {
    const first = renderGraphsPage({
      workspaceId: 'workspace-a',
      snapshotId: 'snapshot_first',
    })

    await screen.findByLabelText('全景数据来源')
    expect(window.localStorage.getItem(recentSnapshotKey('workspace-a')))
      .toBe('snapshot_first')
    first.unmount()
    mockedGetGraphSnapshotExport.mockClear()

    const restored = renderGraphsPage({ workspaceId: 'workspace-a' })
    await waitFor(() => {
      expect(mockedGetGraphSnapshotExport).toHaveBeenCalledWith(
        'snapshot_first',
        expect.any(AbortSignal),
      )
    })
    // 恢复本地记忆只是重新取数，不该顺手触发一次路由跳转。
    expect(restored.onOpenSnapshot).not.toHaveBeenCalled()
    expect(restored.onOpenOverview).not.toHaveBeenCalled()
    restored.unmount()
    mockedGetGraphSnapshotExport.mockClear()

    renderGraphsPage({
      workspaceId: 'workspace-a',
      snapshotId: 'snapshot_explicit',
    })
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
    const user = userEvent.setup()
    const view = renderGraphsPage({ graphField: 'artificial_intelligence' })

    await waitFor(() => {
      expect(mockedGetFieldGraph).toHaveBeenCalledWith(
        'artificial_intelligence',
        expect.any(AbortSignal),
      )
    })

    expect(screen.getByRole('heading', { name: '实时领域切片' })).toBeInTheDocument()
    expect(screen.getByRole('region', { name: '能力图谱工作区' })).toHaveClass('is-drilldown')
    expect(document.querySelector('.graph-explorer__divider')).toBeInTheDocument()
    const sidebar = screen.getByRole('complementary', { name: '图谱下钻导航' })
    expect(within(sidebar).getByText('岗位入口')).toBeInTheDocument()

    const breadcrumb = screen.getByRole('navigation', { name: '图谱下钻路径' })
    expect(within(breadcrumb).getByRole('combobox', {
      name: '选择图谱领域，当前为人工智能',
    }))
      .toHaveAttribute('aria-current', 'page')
    expect(mockedGetGraphSnapshotExport).not.toHaveBeenCalled()

    // 面包屑的「全景」是回程路由，验证它落到 onOpenOverview 而非只是存在。
    await user.click(within(breadcrumb).getByRole('button', { name: '全景' }))
    expect(view.onOpenOverview).toHaveBeenCalledTimes(1)
  })

  it('外壳接管面包屑后不再留下第二条 navigation 地标，但换领域的入口留着', async () => {
    renderGraphsPage({ graphField: 'artificial_intelligence', showBreadcrumb: false })

    await waitFor(() => {
      expect(mockedGetFieldGraph).toHaveBeenCalledWith(
        'artificial_intelligence',
        expect.any(AbortSignal),
      )
    })

    // 「图谱下钻路径」讲的是 GraphWorkbench 顶栏那条「图谱层级路径」的同一件事。
    expect(screen.queryByRole('navigation', { name: '图谱下钻路径' })).toBeNull()
    // 领域下拉不是路径的一段而是控件：顶栏没有对应入口，删掉它就没法换领域了。
    expect(screen.getByRole('combobox', {
      name: '选择图谱领域，当前为人工智能',
    })).toBeInTheDocument()
  })

  it('opens a job route from its graph response even when the job is outside the first list page', async () => {
    mockedGetJobs.mockResolvedValue({ ...emptyJobsPage, page_size: 100 })

    renderGraphsPage({ graphJobId: 'job-outside-first-page' })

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
    expect(document.querySelector('.graph-explorer__divider')).toBeInTheDocument()
    const breadcrumb = screen.getByRole('navigation', { name: '图谱下钻路径' })
    expect(within(breadcrumb).getByRole('combobox', {
      name: '选择图谱领域，当前为人工智能',
    }))
      .toBeInTheDocument()
    expect(within(breadcrumb).getByRole('button', { name: '机审策略 (AI方向) 实习' }))
      .toHaveAttribute('aria-current', 'page')
    expect(mockedGetGraphSnapshotExport).not.toHaveBeenCalled()
  })

  it('uses the field directory display name in a job breadcrumb when the job graph only has its code', async () => {
    mockedGetJobGraph.mockResolvedValue({
      ...jobGraph,
      field: { code: 'artificial_intelligence' },
    })

    renderGraphsPage({ graphJobId: 'job-outside-first-page' })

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
    const { onOpenField } = renderGraphsPage({ snapshotId: 'snapshot_loaded' })

    const composition = await screen.findByLabelText('快照全景')
    const nodeTypes = within(composition).getByRole('region', { name: '节点类型' })
    await user.click(within(nodeTypes).getByRole('button', { name: /领域/ }))

    expect(screen.getByText(/领域下钻/).closest('details')).toHaveAttribute('open')
    await user.click(screen.getByRole('button', { name: /人工智能/ }))
    expect(onOpenField).toHaveBeenCalledWith('ai')
  })

  it('routes a successful snapshot creation and supplies an AbortController signal', async () => {
    const user = userEvent.setup()
    const { onOpenSnapshot } = renderGraphsPage({
      workspaceId: 'workspace-create',
    })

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

  it('快照读不出来时给出 requestId 和一条回目录的出口，而不是一堵墙', async () => {
    mockedGetGraphSnapshotExport.mockRejectedValueOnce(
      new ApiRequestError(
        404,
        'SNAPSHOT_NOT_FOUND',
        '图谱快照不存在: snapshot_gone',
        [],
        null,
        'req_snap_404',
      ),
    )

    renderGraphsPage({ snapshotId: 'snapshot_gone' })

    expect(await screen.findByText('快照不存在或已被删除')).toBeInTheDocument()
    // requestId 以前在 apiRequest 解析完就被丢掉，页面报错在服务端日志里定位不到。
    expect(screen.getByText('req_snap_404')).toBeInTheDocument()
    expect(screen.getByRole('link', { name: '回到快照目录' }))
      .toHaveAttribute('href', '/app/graphs')
    // 旁路仍然在：目录之外还有一条直达岗位的路。
    expect(screen.getByRole('button', { name: /岗位直达/ })).toBeInTheDocument()
    // 404 不该给重试：同一个请求再撞一遍还是同一个 404。
    expect(screen.queryByRole('button', { name: /^重试/ })).toBeNull()
  })

  it('服务端抖动时的重试是真的再发一次请求，不是只把错误框擦掉', async () => {
    const user = userEvent.setup()
    mockedGetGraphSnapshotExport.mockRejectedValueOnce(
      new ApiRequestError(503, 'UPSTREAM', '图谱服务暂时不可用', [], null, 'req_503'),
    )

    renderGraphsPage({ snapshotId: 'snapshot_loaded' })

    expect(await screen.findByText('服务暂时不可用')).toBeInTheDocument()
    mockedGetGraphSnapshotExport.mockClear()

    await user.click(screen.getByRole('button', { name: /^重试/ }))
    await waitFor(() => {
      expect(mockedGetGraphSnapshotExport).toHaveBeenCalledWith(
        'snapshot_loaded',
        expect.any(AbortSignal),
      )
    })
    expect(await screen.findByLabelText('快照全景')).toBeInTheDocument()
  })

  it('被限流时禁用重试并倒计时，而不是让用户对着必然再失败一次的按钮猛点', async () => {
    mockedGetGraphSnapshotExport.mockRejectedValueOnce(
      new ApiRequestError(429, 'RATE_LIMITED', '请求过于频繁', [], 45, 'req_429'),
    )

    renderGraphsPage({ snapshotId: 'snapshot_limited' })

    expect(await screen.findByText('请求过于频繁')).toBeInTheDocument()
    expect(screen.getByRole('button', { name: /重试（45 秒后）/ })).toBeDisabled()
  })

  it('keeps name-based job direct search without exposing IDs', async () => {
    const user = userEvent.setup()
    renderGraphsPage({ workspaceId: 'workspace-job-direct' })

    await user.click(screen.getByRole('button', { name: '岗位直达' }))
    const dialog = screen.getByRole('dialog', { name: '岗位直达' })
    const searchQuery = within(dialog).getByLabelText('岗位名称')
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

  it('hides snapshot mutation for readers while keeping job direct routing', async () => {
    const user = userEvent.setup()
    mockedGetJobs.mockResolvedValue({
      ...emptyJobsPage,
      items: [jobDirectResult],
      total: 1,
    })
    const { onOpenJob } = renderGraphsPage({
      canRebuild: false,
      workspaceId: 'workspace-reader',
    })

    expect(screen.queryByRole('button', { name: /创建.*快照/ })).not.toBeInTheDocument()
    expect(screen.queryByRole('button', { name: /(?:打开已有|切换)快照/ })).not.toBeInTheDocument()
    expect(screen.queryByText(/快照.*(?:ID|标识)/)).not.toBeInTheDocument()

    // 只读角色照样要能下钻：走岗位直达，命中结果后落到 onOpenJob。
    await user.click(screen.getByRole('button', { name: '岗位直达' }))
    const dialog = screen.getByRole('dialog', { name: '岗位直达' })
    await user.type(within(dialog).getByLabelText('岗位名称'), '机审策略')
    await user.click(within(dialog).getByRole('button', { name: '搜索名称' }))
    await user.click(
      await within(dialog).findByRole('button', { name: /机审策略/ }),
    )

    expect(onOpenJob).toHaveBeenCalledWith('job-direct-hit')
  })
})
