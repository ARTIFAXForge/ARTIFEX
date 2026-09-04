import { render, screen, waitFor, within } from '@testing-library/react'
import userEvent from '@testing-library/user-event'
import { beforeEach, describe, expect, it, vi } from 'vitest'

import { apiRequest } from '../../api/client'
import { resourceClient } from '../../api/resource'
import { GraphExplorer } from './GraphExplorer'
import type { GraphSnapshotExport } from './types'

vi.mock('../../api/client', async (importOriginal) => {
  const original = await importOriginal<typeof import('../../api/client')>()
  return { ...original, apiRequest: vi.fn() }
})

vi.mock('./GraphCanvas', () => ({
  GraphCanvas: ({ snapshot }: { snapshot: GraphSnapshotExport }) => (
    <div data-testid="graph-canvas">{snapshot.snapshot_id}</div>
  ),
}))

/**
 * 断言打在 `apiRequest` 的 path 上，而不是打在 `getJobs` 的入参上：这条测试要
 * 证明的正是「关键词进了真实请求 URL」，在更上层 mock 就等于把待验证的那一段
 * 换成了信任。
 */
type ApiRequestMock = (path: string, init?: unknown) => Promise<unknown>
const mockedApiRequest = vi.mocked(apiRequest as unknown as ApiRequestMock)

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

function jobSummary(jobId: string, name: string) {
  return {
    job_id: jobId,
    job_number: jobId,
    note: null,
    job_name: name,
    normalized_name: name,
    field: 'artificial_intelligence',
    level: 'senior' as const,
    status: 'published' as const,
    confidence: 0.9,
    published_at: null,
    updated_at: null,
  }
}

const fieldGraph = {
  field: { code: 'artificial_intelligence', display_name: '人工智能' },
  jobs: [
    { job_id: 'job-1', name: 'AI 应用工程师', level: 'senior' },
    { job_id: 'job-2', name: 'AI 实习生', level: 'intern' },
  ],
  skill_edges: [
    {
      relationship: { job_id: 'job-1', type: 'REQUIRES' },
      skill: {
        skill_id: 'skill-nlp',
        name: 'NLP',
        category: 'software_development',
      },
    },
  ],
  evidences_by_job: {},
}

/** 每条 apiRequest 的 path，按发生顺序。 */
let requestedPaths: string[] = []
/** keyword 命中时返回的岗位页，逐条测试自己覆盖。 */
let keywordJobsPage = {
  items: [jobSummary('job-1', 'AI 应用工程师')],
  page: 1,
  page_size: 50,
  total: 1,
  has_next: false,
}

const unfilteredJobsPage = {
  items: [
    jobSummary('job-1', 'AI 应用工程师'),
    jobSummary('job-2', 'AI 实习生'),
    jobSummary('job-3', 'AI 数据标注'),
  ],
  page: 1,
  page_size: 50,
  total: 3,
  has_next: false,
}

const skillNeighbors = {
  center: {
    node_id: 'skill:skill_python',
    node_type: 'skill' as const,
    label: 'Python',
    degree: 0,
  },
  nodes: [],
  edges: [],
  truncation: {
    returned_node_count: 0,
    total_neighbor_count: 0,
    truncated: false,
    next_cursor: null,
    by_kind: [],
    by_rel_type: [],
  },
}

beforeEach(() => {
  // 查询层是模块级单例；不清掉的话上一条用例的缓存会让下一条根本不发请求。
  resourceClient.clear()
  requestedPaths = []
  keywordJobsPage = {
    items: [jobSummary('job-1', 'AI 应用工程师')],
    page: 1,
    page_size: 50,
    total: 1,
    has_next: false,
  }
  window.history.replaceState(null, '', '/app/graphs/live/field/artificial_intelligence')

  mockedApiRequest.mockImplementation(async (path: string) => {
    requestedPaths.push(path)
    if (path.startsWith('/fields')) return fieldsPage
    if (path.startsWith('/jobs')) {
      return path.includes('keyword=') ? keywordJobsPage : unfilteredJobsPage
    }
    if (path.startsWith('/graphs/fields/')) return fieldGraph
    if (path.startsWith('/graphs/nodes/skill%3Askill_python/neighbors')) {
      return skillNeighbors
    }
    throw new Error(`unexpected path ${path}`)
  })
})

function renderExplorer(
  onJobSearchQueryChange = vi.fn(),
  jobSearchQuery?: string,
) {
  return render(
    <GraphExplorer
      graphField="artificial_intelligence"
      jobSearchQuery={jobSearchQuery}
      onJobSearchQueryChange={onJobSearchQueryChange}
      onManualQuery={vi.fn()}
    />,
  )
}

const jobsPaths = () => requestedPaths.filter((path) => path.startsWith('/jobs'))

describe('GraphExplorer 岗位面板', () => {
  it('允许编辑 URL 恢复出的岗位关键词，不会在输入时回弹到旧值', async () => {
    const user = userEvent.setup()
    const onJobSearchQueryChange = vi.fn()
    renderExplorer(onJobSearchQueryChange, '旧词')

    const sidebar = screen.getByRole('complementary', { name: '图谱下钻导航' })
    const search = within(sidebar).getByRole('searchbox', { name: '筛选岗位列表' })
    expect(search).toHaveValue('旧词')

    await user.clear(search)
    await user.type(search, '应用')
    expect(search).toHaveValue('应用')
    await waitFor(() => {
      expect(onJobSearchQueryChange).toHaveBeenLastCalledWith('应用')
    })
  })

  it('把关键词发到服务端并让「显示 / 共」两个数字一起变', async () => {
    const user = userEvent.setup()
    const onJobSearchQueryChange = vi.fn()
    renderExplorer(onJobSearchQueryChange)

    await waitFor(() => {
      expect(jobsPaths()).toContain(
        '/jobs?page=1&page_size=50&field=artificial_intelligence',
      )
    })
    const sidebar = screen.getByRole('complementary', { name: '图谱下钻导航' })
    expect(await within(sidebar).findByText(/显示 3/)).toBeInTheDocument()
    expect(within(sidebar).getByText(/共 3/)).toBeInTheDocument()

    await user.type(
      within(sidebar).getByRole('searchbox', { name: '筛选岗位列表' }),
      '应用',
    )

    await waitFor(() => {
      expect(jobsPaths()).toContain(
        '/jobs?page=1&page_size=50&keyword=%E5%BA%94%E7%94%A8&field=artificial_intelligence',
      )
    })
    // 逐字符输入被防抖折叠成一次请求，而不是「应」「应用」各来一次。
    expect(jobsPaths().filter((path) => path.includes('keyword='))).toHaveLength(1)

    expect(await within(sidebar).findByText(/显示 1/)).toBeInTheDocument()
    expect(within(sidebar).getByText(/共 1/)).toBeInTheDocument()
    expect(within(sidebar).queryByText('AI 数据标注')).not.toBeInTheDocument()
    expect(onJobSearchQueryChange).toHaveBeenLastCalledWith('应用')
  })

  it('搜索框始终可用，无命中时点名关键词而不是说这一页没有', async () => {
    const user = userEvent.setup()
    keywordJobsPage = {
      items: [],
      page: 1,
      page_size: 50,
      total: 0,
      has_next: false,
    }
    renderExplorer()

    const sidebar = screen.getByRole('complementary', { name: '图谱下钻导航' })
    // 旧实现只在 total > 12 时才渲染搜索框，小领域根本没有入口。
    const search = within(sidebar).getByRole('searchbox', { name: '筛选岗位列表' })
    await user.type(search, '量子')

    expect(await within(sidebar).findByRole('heading', { name: '没有匹配岗位' }))
      .toBeInTheDocument()
    expect(within(sidebar).getByText(/「量子」/)).toBeInTheDocument()
    expect(within(sidebar).getByText(/显示 0/)).toBeInTheDocument()
  })

  it('退回同一个领域时不重放领域字典与岗位列表', async () => {
    const first = renderExplorer()
    await waitFor(() => {
      expect(jobsPaths().length).toBe(1)
    })
    await screen.findByTestId('graph-canvas')
    first.unmount()

    renderExplorer()
    await screen.findByTestId('graph-canvas')

    expect(requestedPaths.filter((path) => path.startsWith('/fields'))).toHaveLength(1)
    expect(jobsPaths()).toHaveLength(1)
  })
})

describe('GraphExplorer 图谱计数', () => {
  it('把切片计数标成分母，并标明这是实时投影而非快照', async () => {
    renderExplorer()
    await screen.findByTestId('graph-canvas')

    // 画布工具条上的「当前显示」才是筛选后的分子；这里必须写清楚是切片全量，
    // 否则勾掉一类节点之后两个数字会互相打脸。
    expect(screen.getByText(/切片共 \d+ 个节点 · \d+ 条关系/)).toBeInTheDocument()
    expect(screen.getByText('切片全量')).toBeInTheDocument()
    expect(screen.getByText(/实时投影 · 非快照/)).toBeInTheDocument()
  })
})

describe('GraphExplorer 技能透镜', () => {
  it('用稳定技能 ID 直读邻域，并在 hops 改变时重取', async () => {
    const view = render(
      <GraphExplorer
        graphSkillId="skill_python"
        hops={2}
        onManualQuery={vi.fn()}
      />,
    )

    await screen.findByTestId('graph-canvas')
    expect(requestedPaths).toContain(
      '/graphs/nodes/skill%3Askill_python/neighbors?hops=2&limit=500',
    )

    view.rerender(
      <GraphExplorer
        graphSkillId="skill_python"
        hops={3}
        onManualQuery={vi.fn()}
      />,
    )
    await waitFor(() => {
      expect(requestedPaths).toContain(
        '/graphs/nodes/skill%3Askill_python/neighbors?hops=3&limit=500',
      )
    })
  })
})
