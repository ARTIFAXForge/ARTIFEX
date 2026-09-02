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
    expect(within(jobInspector).getByRole('link', { name: '在图谱中下钻' })).not.toBeVisible()
    await user.click(within(jobInspector).getByText('更多'))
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

  it('摘要不重复名称，更多菜单可用 Escape 收起而不关闭面板', async () => {
    const user = userEvent.setup()
    render(<GraphCanvas snapshot={detailSnapshot} focusNodeId="detail-job" />)
    fireEvent.keyDown(stage(), { key: 'Enter' })
    const inspector = screen.getByRole('complementary', { name: '安全策略工程师' })
    expect(within(inspector).getAllByText('安全策略工程师')).toHaveLength(1)
    expect(within(inspector).getByText('91%')).toBeVisible()
    await user.click(within(inspector).getByText('更多'))
    expect(within(inspector).getByRole('button', { name: '以此为支点展开' })).toBeVisible()
    await user.keyboard('{Escape}')
    expect(inspector).toBeVisible()
    expect(within(inspector).getByRole('button', { name: '以此为支点展开' })).not.toBeVisible()
    expect(within(inspector).getByText('更多')).toHaveFocus()
  })

  it('证据默认折叠，重复原文不去重，展开可读取完整原文并打开证据节点', async () => {
    const user = userEvent.setup()
    const withDuplicateEvidence = {
      ...detailSnapshot,
      nodes: [...detailSnapshot.nodes, {
        element_id: 'evidence-copy', labels: ['Evidence'],
        properties: { evidence_id: 'copy', text_span: fullEvidenceText },
      }],
      edges: [...detailSnapshot.edges, {
        source_element_id: 'detail-skill', target_element_id: 'evidence-copy',
        relationship_id: 'duplicate-evidence-edge', rel_type: 'SUPPORTED_BY', properties: {},
      }],
    }
    render(<GraphCanvas snapshot={withDuplicateEvidence} focusNodeId="detail-skill" />)
    fireEvent.keyDown(stage(), { key: 'Enter' })
    const inspector = screen.getByRole('complementary', { name: '安全策略' })
    expect(within(inspector).getByRole('region', { name: '入向 · 必备技能' })).toBeVisible()
    expect(within(inspector).queryByText(fullEvidenceText)).not.toBeInTheDocument()
    await user.click(within(inspector).getByText('→ 证据支撑'))
    const evidenceOne = await within(inspector).findByText('证据 1')
    expect(within(inspector).getByText('证据 2')).toBeVisible()
    await user.click(evidenceOne)
    const firstExcerpt = evidenceOne.closest('details')!
    const evidenceLink = within(firstExcerpt).getByRole('button', { name: '查看证据详情' })
    expect(evidenceLink).toBeVisible()
    const evidenceParagraph = firstExcerpt.querySelector('p')
    expect(evidenceParagraph).toHaveTextContent(fullEvidenceText)
    await user.click(evidenceLink)
    expect(screen.getByRole('complementary', { name: '证据详情' })).toBeVisible()
  })
})
