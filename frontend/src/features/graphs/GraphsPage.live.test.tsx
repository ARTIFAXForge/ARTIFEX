import { screen, waitFor, within } from '@testing-library/react'
import userEvent from '@testing-library/user-event'
import { describe, expect, it } from 'vitest'

import {
  emptyJobsPage,
  jobGraph,
  mockedGetFieldGraph,
  mockedGetGraphSnapshotExport,
  mockedGetJobGraph,
  mockedGetJobs,
  renderGraphsPage,
} from '../../test/graphsPageTestSupport'

describe('GraphsPage 实时领域与岗位切片', () => {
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
    })).toHaveAttribute('aria-current', 'page')
    expect(mockedGetGraphSnapshotExport).not.toHaveBeenCalled()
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
    expect(screen.queryByRole('navigation', { name: '图谱下钻路径' })).toBeNull()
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
    expect(screen.getByRole('heading', { name: '机审策略 (AI方向) 实习' })).toBeInTheDocument()
    const sidebar = screen.getByRole('complementary', { name: '图谱下钻导航' })
    expect(within(sidebar).getByText('技能点入口')).toBeInTheDocument()
    expect(within(sidebar).getByRole('button', { name: /NLP/ })).toBeInTheDocument()
    expect(document.querySelector('.graph-explorer__divider')).toBeInTheDocument()
    const breadcrumb = screen.getByRole('navigation', { name: '图谱下钻路径' })
    expect(within(breadcrumb).getByRole('combobox', {
      name: '选择图谱领域，当前为人工智能',
    })).toBeInTheDocument()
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
    })).toHaveAttribute('title', 'artificial_intelligence')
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
})
