import { fireEvent, render, screen, waitFor, within } from '@testing-library/react'
import userEvent from '@testing-library/user-event'
import { describe, expect, it, vi } from 'vitest'

import { GraphCanvas } from './GraphCanvas'
import type { GraphSnapshotExport } from './types'

const snapshot: GraphSnapshotExport = {
  snapshot_id: 'snapshot_canvas_test',
  label: '组件测试',
  created_at: '2026-08-16T01:46:00Z',
  nodes: [
    {
      element_id: 'job-1',
      labels: ['Job'],
      properties: {
        job_id: 'job_ai_engineer',
        name: 'AI 应用工程师',
        level: 'junior',
      },
    },
    {
      element_id: 'skill-1',
      labels: ['Skill'],
      properties: {
        skill_id: 'skill_python',
        name: 'Python',
        category: 'software_development',
      },
    },
    {
      element_id: 'field-1',
      labels: ['Field'],
      properties: {
        code: 'artificial_intelligence',
        display_name: '人工智能',
      },
    },
    {
      element_id: 'field-2',
      labels: ['Field'],
      properties: {
        code: 'finance',
        display_name: '金融',
      },
    },
  ],
  edges: [
    {
      source_element_id: 'job-1',
      target_element_id: 'skill-1',
      relationship_id: 'edge-1',
      rel_type: 'REQUIRES',
      properties: { weight: 0.9 },
    },
    {
      source_element_id: 'job-1',
      target_element_id: 'field-1',
      relationship_id: 'edge-2',
      rel_type: 'BELONGS_TO_FIELD',
      properties: {},
    },
    {
      source_element_id: 'skill-1',
      target_element_id: 'field-2',
      relationship_id: 'edge-3',
      rel_type: 'SIMILAR_TO',
      properties: {},
    },
  ],
  stats: {
    job_count: 1,
    skill_count: 1,
    field_count: 2,
    evidence_count: 0,
    source_count: 0,
    edge_count: 3,
  },
}

function denseSnapshot(nodeCount = 260): GraphSnapshotExport {
  const skillCount = nodeCount - 1
  return {
    snapshot_id: 'snapshot_dense_nebula',
    label: '高密度星云',
    created_at: '2026-08-20T08:00:00Z',
    nodes: [
      {
        element_id: 'field-hub',
        labels: ['Field'],
        properties: { code: 'dense', display_name: '密度中心' },
      },
      ...Array.from({ length: skillCount }, (_, index) => ({
        element_id: `skill-${index}`,
        labels: ['Skill'],
        properties: {
          skill_id: `skill-${index}`,
          name: `技能 ${index}`,
          category: index % 2 === 0 ? 'software_development' : 'data_ai',
        },
      })),
    ],
    edges: Array.from({ length: skillCount }, (_, index) => ({
      source_element_id: 'field-hub',
      target_element_id: `skill-${index}`,
      relationship_id: `edge-dense-${index}`,
      rel_type: 'SIMILAR_TO',
      properties: {},
    })),
    stats: {
      job_count: 0,
      skill_count: skillCount,
      field_count: 1,
      evidence_count: 0,
      source_count: 0,
      edge_count: skillCount,
    },
  }
}

const fullEvidenceText = '负责为工作重大项目提供安全解决方案，并维护风险识别与响应流程。'

const detailSnapshot: GraphSnapshotExport = {
  snapshot_id: 'snapshot_detail_test',
  label: '语义详情测试',
  created_at: '2026-08-20T08:00:00Z',
  nodes: [
    {
      element_id: 'detail-job',
      labels: ['Job'],
      properties: {
        job_id: 'job_detail',
        job_number: 'ART-001',
        name: '安全策略工程师',
        level: 'senior',
        confidence: 0.91,
      },
    },
    {
      element_id: 'detail-field',
      labels: ['Field'],
      properties: { code: 'artificial_intelligence', display_name: '人工智能' },
    },
    {
      element_id: 'detail-skill',
      labels: ['Skill'],
      properties: {
        skill_id: 'skill_security',
        name: '安全策略',
        category: 'software_development',
        evidence_ids: ['detail-evidence'],
      },
    },
    {
      element_id: 'detail-evidence',
      labels: ['Evidence'],
      properties: { evidence_id: 'detail-evidence', text_span: fullEvidenceText },
    },
    {
      element_id: 'detail-source',
      labels: ['Source'],
      properties: { source_id: 'source-detail', name: '岗位原始描述' },
    },
  ],
  edges: [
    {
      source_element_id: 'detail-job',
      target_element_id: 'detail-field',
      relationship_id: 'detail-belongs',
      rel_type: 'BELONGS_TO_FIELD',
      properties: {},
    },
    {
      source_element_id: 'detail-job',
      target_element_id: 'detail-skill',
      relationship_id: 'detail-requires',
      rel_type: 'REQUIRES',
      properties: { evidence_ids: ['detail-evidence'] },
    },
    {
      source_element_id: 'detail-skill',
      target_element_id: 'detail-evidence',
      relationship_id: 'detail-supported',
      rel_type: 'SUPPORTED_BY',
      properties: {},
    },
    {
      source_element_id: 'detail-evidence',
      target_element_id: 'detail-source',
      relationship_id: 'detail-source-edge',
      rel_type: 'FROM_SOURCE',
      properties: {},
    },
  ],
  stats: {
    job_count: 1,
    skill_count: 1,
    field_count: 1,
    evidence_count: 1,
    source_count: 1,
    edge_count: 4,
  },
}

describe('GraphCanvas compact controls', () => {
  it('defaults snapshot switching to the full nebula and preserves filters across modes', async () => {
    const user = userEvent.setup()
    render(
      <GraphCanvas
        snapshot={snapshot}
        allowDisclosureModeSwitch
        allowColorModeSwitch
      />,
    )

    const overviewMode = screen.getByRole('button', { name: '星云全景' })
    const progressiveMode = screen.getByRole('button', { name: '逐层展开' })
    expect(overviewMode).toHaveAttribute('aria-pressed', 'true')
    expect(progressiveMode).toHaveAttribute('aria-pressed', 'false')
    expect(screen.getByRole('group', { name: /图谱总览，4 个节点、3 条关系/ })).toBeVisible()

    const technologyMode = screen.getByRole('button', { name: '按技术栈' })
    const levelMode = screen.getByRole('button', { name: '按级别' })
    expect(technologyMode).toHaveAttribute('aria-pressed', 'true')
    expect(screen.getByRole('button', { name: /技能：Python/ }).parentElement)
      .toHaveClass('is-axis-1')

    await user.click(levelMode)
    expect(levelMode).toHaveAttribute('aria-pressed', 'true')
    expect(technologyMode).toHaveAttribute('aria-pressed', 'false')
    expect(screen.getByRole('button', { name: /岗位：AI 应用工程师/ }).parentElement)
      .toHaveClass('is-axis-1')

    const kindsTrigger = screen.getByRole('button', { name: /节点类型\s*全部/ })
    await user.click(kindsTrigger)
    await user.click(screen.getByRole('checkbox', { name: /技能/ }))
    expect(kindsTrigger).toHaveAccessibleName(/节点类型\s*2\/3/)

    await user.click(progressiveMode)
    expect(progressiveMode).toHaveAttribute('aria-pressed', 'true')
    expect(screen.getByRole('group', { name: /分层展开图/ })).toBeVisible()
    expect(kindsTrigger).toHaveAccessibleName(/节点类型\s*2\/3/)

    await user.click(overviewMode)
    expect(overviewMode).toHaveAttribute('aria-pressed', 'true')
    expect(screen.getByRole('group', { name: /图谱总览/ })).toBeVisible()
    expect(kindsTrigger).toHaveAccessibleName(/节点类型\s*2\/3/)
  })

  it('keeps dense overview nodes legible, fades default edges, and labels hubs or hovered nodes', async () => {
    render(<GraphCanvas snapshot={denseSnapshot()} />)

    const graphNodes = screen.getAllByRole('button', { name: /方向键切换节点/ })
    expect(graphNodes).toHaveLength(260)

    const hubNode = screen.getByRole('button', { name: /领域：密度中心/ })
    expect(Number(hubNode.getAttribute('r'))).toBeGreaterThanOrEqual(5)
    expect(hubNode.parentElement?.querySelector('text')).toHaveTextContent('密度中心')

    const firstEdge = document.querySelector('.graph-canvas__edge') as SVGLineElement
    expect(Number(firstEdge.style.strokeOpacity)).toBeLessThanOrEqual(0.25)

    const lastSkill = screen.getByRole('button', { name: /技能：技能 258/ })
    expect(lastSkill.parentElement?.querySelector('text')).toBeNull()
    fireEvent.pointerEnter(lastSkill)
    await waitFor(() => {
      expect(lastSkill.parentElement?.querySelector('text')).toHaveTextContent('技能 258')
    })

    fireEvent.pointerLeave(lastSkill)
    const zoomIn = screen.getByRole('button', { name: '放大图谱' })
    for (let index = 0; index < 47; index += 1) fireEvent.click(zoomIn)
    expect(screen.getByLabelText('当前缩放比例')).toHaveTextContent('800%')
    expect(document.querySelectorAll('.graph-canvas__node text').length).toBeLessThanOrEqual(96)
  })

  it('keeps the complete filtered relationships available in table view', async () => {
    const user = userEvent.setup()
    render(<GraphCanvas snapshot={snapshot} progressiveDisclosure />)

    expect(screen.getByRole('group', { name: /分层展开图，2 个节点、1 条关系/ })).toBeVisible()
    await user.click(screen.getByRole('button', { name: '表格' }))

    expect(screen.getByRole('table', { name: '关系列表（3 条）' })).toBeVisible()
    expect(screen.getAllByRole('row')).toHaveLength(4)
  })

  it('starts with the field and jobs, then expands and collapses a job progressively', async () => {
    render(<GraphCanvas snapshot={snapshot} progressiveDisclosure />)

    expect(screen.getAllByRole('button', { name: /方向键切换节点/ })).toHaveLength(2)
    const jobNode = screen.getByRole('button', { name: /AI 应用工程师/ })
    expect(jobNode).toHaveAttribute('aria-expanded', 'false')
    expect(screen.queryByRole('button', { name: /Python/ })).toBeNull()

    fireEvent.click(jobNode)
    await new Promise((resolve) => window.setTimeout(resolve, 300))
    fireEvent.click(jobNode)
    fireEvent.doubleClick(jobNode)
    await waitFor(() => {
      expect(screen.getAllByRole('button', { name: /方向键切换节点/ })).toHaveLength(3)
      expect(screen.getByRole('button', { name: /Python/ })).toBeVisible()
      expect(jobNode).toHaveAttribute('aria-expanded', 'true')
    })

    fireEvent.keyDown(jobNode, { key: 'Enter' })
    expect(screen.getByRole('button', { name: '折叠此分支' })).toBeVisible()
    fireEvent.click(screen.getByRole('button', { name: '关闭节点详情' }))

    const leafSkill = screen.getByRole('button', { name: /技能：Python/ })
    fireEvent.keyDown(leafSkill, { key: 'Enter' })
    expect(screen.getByRole('complementary', { name: 'Python' })).toBeVisible()
    expect(screen.queryByRole('button', { name: /展开下一层|折叠此分支|以此为支点展开/ })).toBeNull()
    fireEvent.keyDown(document, { key: 'Escape' })

    fireEvent.click(screen.getByRole('button', { name: '重置图谱视图' }))
    expect(screen.getAllByRole('button', { name: /方向键切换节点/ })).toHaveLength(2)
    expect(screen.queryByRole('button', { name: /Python/ })).toBeNull()

    fireEvent.click(jobNode)
    await new Promise((resolve) => window.setTimeout(resolve, 300))
    fireEvent.click(jobNode)
    fireEvent.doubleClick(jobNode)
    await waitFor(() => {
      expect(screen.getAllByRole('button', { name: /方向键切换节点/ })).toHaveLength(3)
      expect(screen.getByRole('button', { name: /Python/ })).toBeVisible()
    })

    fireEvent.click(jobNode)
    await new Promise((resolve) => window.setTimeout(resolve, 300))
    fireEvent.click(jobNode)
    fireEvent.doubleClick(jobNode)
    await waitFor(() => {
      expect(screen.getAllByRole('button', { name: /方向键切换节点/ })).toHaveLength(2)
      expect(screen.queryByRole('button', { name: /Python/ })).toBeNull()
    })
  })

  it('keeps one filter menu open, closes it with Escape, and resets filters', async () => {
    const user = userEvent.setup()
    render(<GraphCanvas snapshot={snapshot} />)

    const kindsTrigger = screen.getByRole('button', { name: /节点类型\s*全部/ })
    const levelsTrigger = screen.getByRole('button', { name: /岗位级别\s*全部/ })

    expect(kindsTrigger).toHaveAttribute('aria-expanded', 'false')
    await user.click(kindsTrigger)
    expect(kindsTrigger).toHaveAttribute('aria-expanded', 'true')
    expect(screen.getByRole('group', { name: '节点类型' })).toBeVisible()

    await user.click(levelsTrigger)
    expect(kindsTrigger).toHaveAttribute('aria-expanded', 'false')
    expect(levelsTrigger).toHaveAttribute('aria-expanded', 'true')
    expect(screen.queryByRole('group', { name: '节点类型' })).toBeNull()

    fireEvent.keyDown(document, { key: 'Escape' })
    expect(levelsTrigger).toHaveAttribute('aria-expanded', 'false')
    expect(levelsTrigger).toHaveFocus()

    await user.click(kindsTrigger)
    await user.click(screen.getByRole('checkbox', { name: /岗位/ }))
    expect(screen.getByRole('button', { name: '重置' })).toBeVisible()
    await user.click(screen.getByRole('button', { name: '重置' }))
    expect(kindsTrigger).toHaveAccessibleName(/节点类型\s*全部/)
    expect(screen.queryByRole('button', { name: '重置' })).toBeNull()
  })

  it('shows node details in an inline inspector and consumes the first Escape', () => {
    render(<GraphCanvas snapshot={snapshot} />)

    const graphNodes = screen.getAllByRole('button', { name: /回车查看详情/ })
    expect(graphNodes.filter((node) => node.tabIndex === 0)).toHaveLength(1)
    const jobNode = screen.getByRole('button', { name: /AI 应用工程师/ })
    fireEvent.keyDown(jobNode, { key: 'Enter' })

    const inspector = screen.getByRole('complementary', {
      name: 'AI 应用工程师',
    })
    expect(inspector).toBeVisible()
    expect(screen.queryByRole('dialog')).toBeNull()
    expect(inspector).toHaveFocus()

    fireEvent.keyDown(document, { key: 'Escape' })
    expect(screen.queryByRole('complementary')).toBeNull()
    expect(jobNode).toHaveFocus()
  })

  it('renders type-specific job, skill, field, and evidence details with route-safe links', async () => {
    const user = userEvent.setup()
    const onDrillDownNode = vi.fn(() => true)
    render(<GraphCanvas snapshot={detailSnapshot} onDrillDownNode={onDrillDownNode} />)

    const jobNode = screen.getByRole('button', { name: /岗位：安全策略工程师/ })
    fireEvent.keyDown(jobNode, { key: 'Enter' })
    const jobInspector = screen.getByRole('complementary', { name: '安全策略工程师' })
    expect(within(jobInspector).queryByText('岗位编号')).not.toBeInTheDocument()
    expect(within(jobInspector).queryByText('ART-001')).not.toBeInTheDocument()
    expect(within(jobInspector).getByText('必备技能数')).toBeVisible()
    expect(within(jobInspector).getByText('加分技能数')).toBeVisible()
    const jobLink = within(jobInspector).getByRole('link', { name: '打开岗位详情' })
    expect(jobLink).toHaveAttribute('href', '/app/graphs/jobs/job_detail')
    await user.click(jobLink)
    expect(onDrillDownNode).toHaveBeenLastCalledWith(expect.objectContaining({
      kind: 'Job',
      properties: expect.objectContaining({ job_id: 'job_detail' }),
    }))

    fireEvent.click(within(jobInspector).getByRole('button', { name: '关闭节点详情' }))
    const skillNode = screen.getByRole('button', { name: /技能：安全策略/ })
    fireEvent.keyDown(skillNode, { key: 'Enter' })
    const skillInspector = screen.getByRole('complementary', { name: '安全策略' })
    expect(within(skillInspector).getByText('技术栈')).toBeVisible()
    expect(within(skillInspector).getByText('关联岗位数')).toBeVisible()
    expect(within(skillInspector).getByText('证据数')).toBeVisible()

    fireEvent.click(within(skillInspector).getByRole('button', { name: '关闭节点详情' }))
    const fieldNode = screen.getByRole('button', { name: /领域：人工智能/ })
    fireEvent.keyDown(fieldNode, { key: 'Enter' })
    const fieldInspector = screen.getByRole('complementary', { name: '人工智能' })
    expect(within(fieldInspector).getByText('显示名')).toBeVisible()
    expect(within(fieldInspector).getByText('领域代码')).toBeVisible()
    expect(within(fieldInspector).getByText('岗位数')).toBeVisible()
    const fieldLink = within(fieldInspector).getByRole('link', { name: '下钻到该领域' })
    expect(fieldLink).toHaveAttribute('href', '/app/graphs/fields/artificial_intelligence')

    fireEvent.click(within(fieldInspector).getByRole('button', { name: '关闭节点详情' }))
    const evidenceNode = screen.getByRole('button', { name: /证据：负责为工作重大项目/ })
    expect(evidenceNode.parentElement?.querySelector('text')).toBeNull()
    expect(evidenceNode.parentElement?.querySelector('title')).toHaveTextContent(fullEvidenceText)
    fireEvent.keyDown(evidenceNode, { key: 'Enter' })
    const evidenceInspector = screen.getByRole('complementary', { name: '证据详情' })
    expect(within(evidenceInspector).getByText('完整证据')).toBeVisible()
    expect(within(evidenceInspector).getByText(fullEvidenceText)).toBeVisible()
    expect(within(evidenceInspector).getAllByText('岗位原始描述')).not.toHaveLength(0)
  })

  it('gives double click priority over deferred detail opening, including an active pivot', async () => {
    const user = userEvent.setup()
    render(<GraphCanvas snapshot={snapshot} progressiveDisclosure />)

    const jobNode = screen.getByRole('button', { name: /岗位：AI 应用工程师/ })
    await user.dblClick(jobNode)

    await waitFor(() => {
      expect(screen.getByRole('button', { name: /技能：Python/ })).toBeVisible()
      expect(screen.queryByRole('complementary')).toBeNull()
    })

    await user.dblClick(screen.getByRole('button', { name: /岗位：AI 应用工程师/ }))
    await waitFor(() => {
      expect(screen.queryByRole('button', { name: /技能：Python/ })).toBeNull()
      expect(screen.queryByRole('complementary')).toBeNull()
    })
  })

  it('keeps an overview double click on its original node before the detail dock can reflow', async () => {
    const user = userEvent.setup()
    render(<GraphCanvas snapshot={snapshot} />)

    const jobNode = screen.getByRole('button', { name: /岗位：AI 应用工程师/ })
    await user.dblClick(jobNode)

    await waitFor(() => {
      expect(document.querySelector('.graph-canvas__pivot-chip')).not.toBeNull()
      expect(screen.queryByRole('complementary')).toBeNull()
    })
  })

  it('reports the active node and exposes route-safe field drill-down links', async () => {
    const user = userEvent.setup()
    const onActiveNodeChange = vi.fn()
    const onDrillDownNode = vi.fn(() => true)
    render(
      <GraphCanvas
        snapshot={snapshot}
        onActiveNodeChange={onActiveNodeChange}
        onDrillDownNode={onDrillDownNode}
      />,
    )

    const fieldNode = screen.getByRole('button', { name: /领域：人工智能/ })
    fireEvent.keyDown(fieldNode, { key: 'Enter' })

    expect(onActiveNodeChange).toHaveBeenLastCalledWith(expect.objectContaining({
      kind: 'Field',
      properties: expect.objectContaining({ code: 'artificial_intelligence' }),
    }))

    const fieldLink = screen.getByRole('link', { name: '下钻到该领域' })
    expect(fieldLink).toHaveAttribute('href', '/app/graphs/fields/artificial_intelligence')
    await user.click(fieldLink)
    expect(onDrillDownNode).toHaveBeenCalledWith(expect.objectContaining({
      kind: 'Field',
      properties: expect.objectContaining({ code: 'artificial_intelligence' }),
    }))
  })

  it('supports zoom reset, adjusts edge strokes with zoom, and focuses a selected node with its direct neighbors', async () => {
    const user = userEvent.setup()
    render(<GraphCanvas snapshot={snapshot} />)

    const zoomOutput = screen.getByLabelText('当前缩放比例')
    const edge = document.querySelector('.graph-canvas__edge') as SVGLineElement
    const initialEdgeWidth = Number(edge.style.strokeWidth)
    const initialEdgeOpacity = Number(edge.style.strokeOpacity)
    expect(zoomOutput).toHaveTextContent('100%')
    await user.click(screen.getByRole('button', { name: '放大图谱' }))
    expect(zoomOutput).toHaveTextContent('115%')
    expect(Number(edge.style.strokeWidth)).not.toBe(initialEdgeWidth)
    expect(Number(edge.style.strokeOpacity)).toBe(initialEdgeOpacity)
    await user.click(screen.getByRole('button', { name: '重置图谱视图' }))
    expect(zoomOutput).toHaveTextContent('100%')

    const zoomIn = screen.getByRole('button', { name: '放大图谱' })
    for (let index = 0; index < 47; index += 1) {
      await user.click(zoomIn)
    }
    expect(zoomOutput).toHaveTextContent('800%')
    expect(zoomIn).toBeDisabled()

    await user.click(screen.getByRole('button', { name: /AI 应用工程师/ }))
    await waitFor(() => {
      expect(document.querySelectorAll('.graph-canvas__edge.is-focused')).toHaveLength(2)
      expect(document.querySelectorAll('.graph-canvas__edge.is-muted')).toHaveLength(1)
      expect(document.querySelectorAll('.graph-canvas__node.is-muted')).toHaveLength(1)
    })
  })

  it('opens node details and clears selection from blank space or a second active-pivot click', async () => {
    const user = userEvent.setup()
    render(<GraphCanvas snapshot={snapshot} />)

    const svg = screen.getByRole('group', { name: /图谱总览/ })
    const node = screen.getByRole('button', { name: /AI 应用工程师/ })
    await user.click(node)
    await waitFor(() => {
      expect(screen.getByRole('complementary', { name: 'AI 应用工程师' })).toBeVisible()
    })

    fireEvent.pointerDown(svg, {
      button: 0,
      pointerId: 11,
      clientX: 40,
      clientY: 40,
    })
    fireEvent.pointerUp(svg, { pointerId: 11 })
    expect(screen.queryByRole('complementary', { name: 'AI 应用工程师' })).toBeNull()
    expect(document.querySelector('.graph-canvas__node.is-selected')).toBeNull()

    fireEvent.doubleClick(node)
    await waitFor(() => {
      expect(document.querySelector('.graph-canvas__pivot-chip')).not.toBeNull()
    })
    await user.click(screen.getByRole('button', { name: /AI 应用工程师/ }))
    await waitFor(() => {
      expect(screen.getByRole('complementary', { name: 'AI 应用工程师' })).toBeVisible()
    })
    await user.click(screen.getByRole('button', { name: /AI 应用工程师/ }))
    expect(document.querySelector('.graph-canvas__pivot-chip')).toBeNull()
    expect(document.querySelector('.graph-canvas__node.is-selected')).toBeNull()
  })

  it('keeps a pointer click available for node details while preparing a drag', async () => {
    render(<GraphCanvas snapshot={snapshot} />)

    const node = screen.getByRole('button', { name: /AI 应用工程师/ })
    const pointerDownWasNotCancelled = fireEvent.pointerDown(node, {
      button: 0,
      pointerId: 19,
      clientX: 120,
      clientY: 160,
    })
    fireEvent.pointerUp(node, { pointerId: 19 })
    fireEvent.click(node)

    expect(pointerDownWasNotCancelled).toBe(true)
    await waitFor(() => {
      expect(screen.getByRole('complementary', { name: 'AI 应用工程师' })).toBeVisible()
    })
  })

  it('selects a node with an accent and lets the node move independently', async () => {
    render(<GraphCanvas snapshot={snapshot} />)

    const svg = screen.getByRole('group', { name: /图谱总览/ })
    const node = screen.getByRole('button', { name: /AI 应用工程师/ })
    const nodeGroup = node.parentElement!
    const initialTransform = nodeGroup.getAttribute('transform')
    Object.defineProperty(svg, 'getBoundingClientRect', {
      configurable: true,
      value: () => ({
        width: 1000,
        height: 600,
        top: 0,
        right: 1000,
        bottom: 600,
        left: 0,
        x: 0,
        y: 0,
        toJSON: () => ({}),
      }),
    })

    fireEvent.pointerDown(node, {
      button: 0,
      pointerId: 7,
      clientX: 120,
      clientY: 160,
    })
    fireEvent.pointerMove(node, {
      pointerId: 7,
      clientX: 210,
      clientY: 220,
    })
    fireEvent.pointerUp(node, { pointerId: 7 })

    await waitFor(() => {
      expect(nodeGroup.getAttribute('transform')).not.toBe(initialTransform)
      expect(nodeGroup).toHaveClass('is-selected')
    })
  })
})
