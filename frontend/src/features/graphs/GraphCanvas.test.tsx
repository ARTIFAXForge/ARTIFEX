import { fireEvent, render, screen, waitFor } from '@testing-library/react'
import userEvent from '@testing-library/user-event'
import { describe, expect, it } from 'vitest'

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

describe('GraphCanvas compact controls', () => {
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

  it('supports zoom reset, scales edges, and focuses a selected node with its direct neighbors', async () => {
    const user = userEvent.setup()
    render(<GraphCanvas snapshot={snapshot} />)

    const zoomOutput = screen.getByLabelText('当前缩放比例')
    const edge = document.querySelector('.graph-canvas__edge') as SVGLineElement
    const initialEdgeWidth = Number(edge.style.strokeWidth)
    const initialEdgeOpacity = Number(edge.style.opacity)
    expect(zoomOutput).toHaveTextContent('100%')
    await user.click(screen.getByRole('button', { name: '放大图谱' }))
    expect(zoomOutput).toHaveTextContent('115%')
    expect(Number(edge.style.strokeWidth)).toBeLessThan(initialEdgeWidth)
    expect(Number(edge.style.opacity)).toBeLessThan(initialEdgeOpacity)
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
    expect(screen.getByRole('complementary', { name: 'AI 应用工程师' })).toBeVisible()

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
    expect(screen.getByRole('complementary', { name: 'AI 应用工程师' })).toBeVisible()
    await user.click(screen.getByRole('button', { name: /AI 应用工程师/ }))
    expect(document.querySelector('.graph-canvas__pivot-chip')).toBeNull()
    expect(document.querySelector('.graph-canvas__node.is-selected')).toBeNull()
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
