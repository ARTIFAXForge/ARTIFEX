import { fireEvent, render, screen, within } from '@testing-library/react'
import userEvent from '@testing-library/user-event'
import { describe, expect, it, vi } from 'vitest'

import { GraphCanvas } from './GraphCanvas'
import {
  detailSnapshot,
  fullEvidenceText,
  snapshot,
} from '../../test/graphCanvasDetailFixture'

function stage(): HTMLElement {
  return screen.getByRole('application')
}

describe('GraphCanvas 检查器', () => {
  it('按类型给出岗位、技能、领域与证据详情，并保留可路由的下钻链接', async () => {
    const user = userEvent.setup()
    const onDrillDownNode = vi.fn(() => true)
    const view = render(
      <GraphCanvas
        snapshot={detailSnapshot}
        focusNodeId="detail-job"
        onDrillDownNode={onDrillDownNode}
      />,
    )

    fireEvent.keyDown(stage(), { key: 'Enter' })
    const jobInspector = screen.getByRole('complementary', { name: '安全策略工程师' })
    expect(within(jobInspector).getByText('必备技能数')).toBeVisible()
    const jobLink = within(jobInspector).getByRole('link', { name: '在图谱中下钻' })
    expect(jobLink).toHaveAttribute('href', '/app/graphs/live/jobs/job_detail')
    const jobCatalogLink = within(jobInspector).getByRole('link', {
      name: '打开岗位详情（离开图谱）',
    })
    expect(jobCatalogLink).toHaveAttribute('href', '/app/resources/jobs/job_detail')
    await user.click(jobLink)
    expect(onDrillDownNode).toHaveBeenLastCalledWith(expect.objectContaining({
      kind: 'Job',
      properties: expect.objectContaining({ job_id: 'job_detail' }),
    }))
    fireEvent.click(within(jobInspector).getByRole('button', { name: '关闭节点详情' }))

    view.rerender(
      <GraphCanvas
        snapshot={detailSnapshot}
        focusNodeId="detail-skill"
        onDrillDownNode={onDrillDownNode}
      />,
    )
    fireEvent.keyDown(stage(), { key: 'Enter' })
    const skillInspector = screen.getByRole('complementary', { name: '安全策略' })
    expect(within(skillInspector).getByText('技术栈')).toBeVisible()
    expect(within(skillInspector).getByText('证据数')).toBeVisible()
    fireEvent.click(within(skillInspector).getByRole('button', { name: '关闭节点详情' }))

    view.rerender(
      <GraphCanvas
        snapshot={detailSnapshot}
        focusNodeId="detail-evidence"
        onDrillDownNode={onDrillDownNode}
      />,
    )
    fireEvent.keyDown(stage(), { key: 'Enter' })
    const evidenceInspector = screen.getByRole('complementary', { name: '证据详情' })
    expect(within(evidenceInspector).getByText(fullEvidenceText)).toBeVisible()
  })

  it('上报当前活跃节点，并支持从检查器跳到相邻节点', () => {
    const onActiveNodeChange = vi.fn()
    render(
      <GraphCanvas
        snapshot={snapshot}
        focusNodeId="field-1"
        onActiveNodeChange={onActiveNodeChange}
      />,
    )

    fireEvent.keyDown(stage(), { key: 'Enter' })
    expect(onActiveNodeChange).toHaveBeenLastCalledWith(expect.objectContaining({
      kind: 'Field',
      properties: expect.objectContaining({ code: 'artificial_intelligence' }),
    }))

    const inspector = screen.getByRole('complementary', { name: '人工智能' })
    fireEvent.click(within(inspector).getByRole('button', { name: 'AI 应用工程师' }))
    expect(screen.getByRole('complementary', { name: 'AI 应用工程师' })).toBeVisible()
  })
})
