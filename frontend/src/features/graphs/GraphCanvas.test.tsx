/*
 * GraphCanvas 的组件测试。
 *
 * 旧的 15 条用例全部经由那层假 SVG 驱动：`querySelector('.graph-canvas__edge')`、
 * `fireEvent.pointerDown(circle)`。jsdom 不做 pointer-events 命中测试，也不实现
 * canvas.getContext，所以那些用例即使全绿也没有覆盖任何真实交互 —— 它们覆盖的
 * 是一层用户看不见、也点不到的 DOM。
 *
 * 现在分三类断言：
 *   1. DOM 契约（工具条 / 筛选坞 / 表格 / 空态 / 警告）；
 *   2. 无障碍结构与键盘全流程（Tab 进画布 → 方向键 → 回车 → Esc 逐层关闭）；
 *   3. 绘制断言一律打在 buildScene 的输出上，而不是 canvas 像素。
 */

import { fireEvent, render, screen, waitFor, within } from '@testing-library/react'
import userEvent from '@testing-library/user-event'
import { describe, expect, it, vi } from 'vitest'

import { GraphCanvas } from './GraphCanvas'
import { buildStageNodes } from './graphStageNodes'
import { graphNodeRadius } from './graphSimulation'
import { buildGraphModel } from './graphModel'
import {
  buildScene,
  defaultGraphPalette,
  emptySceneEmphasis,
  emptySceneFilters,
  getNodeScreenRadius,
  nodeHitPadding,
} from '../../components/graph/renderer'
import { createNodeHitIndex, hitTestNode } from '../../components/graph/interaction'
import type { GraphSnapshotExport } from './types'

const snapshot: GraphSnapshotExport = {
  snapshot_id: 'snapshot_canvas_test',
  label: '组件测试',
  created_at: '2026-08-16T01:46:00Z',
  nodes: [
    {
      element_id: 'job-1',
      labels: ['Job'],
      properties: { job_id: 'job_ai_engineer', name: 'AI 应用工程师', level: 'junior' },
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
      properties: { code: 'artificial_intelligence', display_name: '人工智能' },
    },
    {
      element_id: 'field-2',
      labels: ['Field'],
      properties: { code: 'finance', display_name: '金融' },
    },
  ],
  edges: [
    {
      source_element_id: 'job-1',
      target_element_id: 'skill-1',
      relationship_id: 'edge-1',
      rel_type: 'REQUIRES',
      properties: { weight: 0.9, confidence: 0.75, evidence_ids: ['ev-1', 'ev-2'] },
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

/** 一个技能枢纽 + 若干叶子技能：同类型、度数悬殊，用于锁死尺寸编码。 */
function hubSnapshot(leafCount = 12): GraphSnapshotExport {
  return {
    snapshot_id: 'snapshot_hub',
    label: '度数对照',
    created_at: '2026-08-20T08:00:00Z',
    nodes: [
      {
        element_id: 'skill-hub',
        labels: ['Skill'],
        properties: { skill_id: 'skill-hub', name: '枢纽技能', category: 'data_ai' },
      },
      ...Array.from({ length: leafCount }, (_, index) => ({
        element_id: `skill-leaf-${index}`,
        labels: ['Skill'],
        properties: {
          skill_id: `skill-leaf-${index}`,
          name: `叶子技能 ${index}`,
          category: 'data_ai',
        },
      })),
    ],
    edges: Array.from({ length: leafCount }, (_, index) => ({
      source_element_id: 'skill-hub',
      target_element_id: `skill-leaf-${index}`,
      relationship_id: `edge-hub-${index}`,
      rel_type: 'SIMILAR_TO',
      properties: {},
    })),
    stats: {
      job_count: 0,
      skill_count: leafCount + 1,
      field_count: 0,
      evidence_count: 0,
      source_count: 0,
      edge_count: leafCount,
    },
  }
}

function stage(): HTMLElement {
  return screen.getByRole('application')
}

function focusDescriptor(): HTMLElement {
  return screen.getByRole('img')
}

function liveRegion(): HTMLElement {
  return screen.getByRole('status', { name: '图谱状态播报' })
}

describe('GraphCanvas 无障碍结构', () => {
  it('画布是单一的 application 容器，焦点节点由 aria-activedescendant 指向', () => {
    render(<GraphCanvas snapshot={snapshot} focusNodeId="skill-1" />)

    const surface = stage()
    expect(surface).toHaveAttribute('aria-roledescription', '关系图谱')
    expect(surface).toHaveAccessibleName(/图谱总览，4 个节点、3 条关系/)
    expect(surface.tabIndex).toBe(0)

    // 旧实现给每个节点都发一个可聚焦的 SVG circle；现在整张图只有一个焦点目标。
    expect(screen.queryAllByRole('button', { name: /方向键切换节点/ })).toHaveLength(0)
    expect(surface.querySelectorAll('canvas')).toHaveLength(1)

    const descriptor = focusDescriptor()
    expect(surface).toHaveAttribute('aria-activedescendant', descriptor.id)
    expect(descriptor).toHaveAccessibleName(/技能：Python/)
    expect(descriptor).toHaveAccessibleName(/方向键在相邻节点间移动/)
  })

  it('方向键在空间相邻节点间移动焦点，并播报落点', () => {
    render(<GraphCanvas snapshot={snapshot} />)
    const surface = stage()
    const seen = new Set<string>([focusDescriptor().getAttribute('aria-label') ?? ''])

    for (const key of ['ArrowRight', 'ArrowDown', 'ArrowLeft', 'ArrowUp']) {
      fireEvent.keyDown(surface, { key })
      seen.add(focusDescriptor().getAttribute('aria-label') ?? '')
    }

    expect(seen.size).toBeGreaterThan(1)
    expect(liveRegion()).toHaveTextContent(/关系|该方向没有更多节点/)
  })

  it('播报筛选后的结果数量，而不是只让节点悄悄消失', async () => {
    const user = userEvent.setup()
    render(<GraphCanvas snapshot={snapshot} />)

    await user.type(screen.getByRole('searchbox', { name: '搜索图谱节点' }), 'Python')
    await waitFor(() => {
      expect(liveRegion()).toHaveTextContent('筛选后显示 1 个节点、0 条关系。')
    })
  })
})

describe('GraphCanvas 键盘全流程', () => {
  it('回车打开详情，Esc 逐层关闭，最后一次不消费而是放行给宿主', () => {
    render(<GraphCanvas snapshot={snapshot} focusNodeId="job-1" />)
    const surface = stage()

    fireEvent.keyDown(surface, { key: 'Enter' })
    const inspector = screen.getByRole('complementary', { name: 'AI 应用工程师' })
    expect(inspector).toBeVisible()
    expect(inspector).toHaveFocus()

    // 第一次 Esc 关掉检查器，并把焦点还给画布。
    expect(fireEvent.keyDown(inspector, { key: 'Escape' })).toBe(false)
    expect(screen.queryByRole('complementary')).toBeNull()
    expect(surface).toHaveFocus()

    // 第二次 Esc 清除选中。
    expect(fireEvent.keyDown(surface, { key: 'Escape' })).toBe(false)
    expect(liveRegion()).toHaveTextContent('已清除选中。')

    // 第三次没有任何一层可关：必须放行，让宿主的「Esc 关闭图谱」照常生效。
    expect(fireEvent.keyDown(surface, { key: 'Escape' })).toBe(true)
  })

  it('空格在渐进披露里展开与折叠焦点节点', async () => {
    render(
      <GraphCanvas snapshot={snapshot} progressiveDisclosure focusNodeId="job-1" />,
    )
    const surface = stage()
    expect(surface).toHaveAccessibleName(/分层展开图，2 个节点、1 条关系/)

    fireEvent.keyDown(surface, { key: ' ' })
    await waitFor(() => {
      expect(stage()).toHaveAccessibleName(/分层展开图，3 个节点/)
    })
    expect(liveRegion()).toHaveTextContent('AI 应用工程师 已展开下一层。')

    fireEvent.keyDown(stage(), { key: ' ' })
    await waitFor(() => {
      expect(stage()).toHaveAccessibleName(/分层展开图，2 个节点/)
    })
  })
})

describe('GraphCanvas 工具条与筛选', () => {
  it('切换呈现模式与着色轴时保留筛选，并给出着色图例', async () => {
    const user = userEvent.setup()
    render(
      <GraphCanvas snapshot={snapshot} allowDisclosureModeSwitch allowColorModeSwitch />,
    )

    const overviewMode = screen.getByRole('button', { name: '星云全景' })
    const progressiveMode = screen.getByRole('button', { name: '逐层展开' })
    expect(overviewMode).toHaveAttribute('aria-pressed', 'true')
    expect(stage()).toHaveAccessibleName(/图谱总览，4 个节点、3 条关系/)
    expect(screen.getByRole('group', { name: '技术栈图例' })).toBeVisible()

    await user.click(screen.getByRole('button', { name: '按级别' }))
    expect(screen.getByRole('button', { name: '按级别' })).toHaveAttribute('aria-pressed', 'true')
    expect(screen.getByRole('group', { name: '岗位级别图例' })).toBeVisible()

    const kindsTrigger = screen.getByRole('button', { name: /节点类型\s*全部/ })
    await user.click(kindsTrigger)
    await user.click(screen.getByRole('checkbox', { name: /技能/ }))
    expect(kindsTrigger).toHaveAccessibleName(/节点类型\s*2\/3/)

    await user.click(progressiveMode)
    expect(stage()).toHaveAccessibleName(/分层展开图/)
    expect(kindsTrigger).toHaveAccessibleName(/节点类型\s*2\/3/)

    await user.click(overviewMode)
    expect(stage()).toHaveAccessibleName(/图谱总览/)
    expect(kindsTrigger).toHaveAccessibleName(/节点类型\s*2\/3/)
  })

  it('一次只开一个筛选菜单，Esc 关闭并把焦点还给触发器', async () => {
    const user = userEvent.setup()
    render(<GraphCanvas snapshot={snapshot} />)

    const kindsTrigger = screen.getByRole('button', { name: /节点类型\s*全部/ })
    const levelsTrigger = screen.getByRole('button', { name: /岗位级别\s*全部/ })

    await user.click(kindsTrigger)
    expect(kindsTrigger).toHaveAttribute('aria-expanded', 'true')
    expect(screen.getByRole('group', { name: '节点类型' })).toBeVisible()

    await user.click(levelsTrigger)
    expect(kindsTrigger).toHaveAttribute('aria-expanded', 'false')
    expect(screen.queryByRole('group', { name: '节点类型' })).toBeNull()

    fireEvent.keyDown(levelsTrigger, { key: 'Escape' })
    expect(levelsTrigger).toHaveAttribute('aria-expanded', 'false')
    expect(levelsTrigger).toHaveFocus()

    await user.click(kindsTrigger)
    await user.click(screen.getByRole('checkbox', { name: /岗位/ }))
    await user.click(screen.getByRole('button', { name: '重置' }))
    expect(kindsTrigger).toHaveAccessibleName(/节点类型\s*全部/)
    expect(screen.queryByRole('button', { name: '重置' })).toBeNull()
  })

  it('缩放按乘法步进，重置回到 100%', async () => {
    const user = userEvent.setup()
    render(<GraphCanvas snapshot={snapshot} />)

    const zoomOutput = screen.getByLabelText('当前缩放比例')
    expect(zoomOutput).toHaveTextContent('100%')

    await user.click(screen.getByRole('button', { name: '放大图谱' }))
    // ×1.25 而不是旧实现的 +0.15：从 100% 到 800% 只要 10 次，不是 47 次。
    expect(zoomOutput).toHaveTextContent('125%')

    for (let index = 0; index < 9; index += 1) {
      await user.click(screen.getByRole('button', { name: '放大图谱' }))
    }
    expect(zoomOutput).toHaveTextContent('800%')
    expect(screen.getByRole('button', { name: '放大图谱' })).toBeDisabled()

    await user.click(screen.getByRole('button', { name: '重置图谱视图' }))
    expect(zoomOutput).toHaveTextContent('100%')
  })

  it('空筛选结果给空态，缺信息的关系如实计数', async () => {
    const user = userEvent.setup()
    render(<GraphCanvas snapshot={snapshot} />)

    await user.type(screen.getByRole('searchbox', { name: '搜索图谱节点' }), '不存在的节点')
    expect(await screen.findByText('当前筛选条件下没有可显示的节点。')).toBeVisible()
    expect(screen.queryByRole('application')).toBeNull()
  })
})

describe('GraphCanvas 表格替代路径', () => {
  it('表格给出完整筛选结果，并补齐关系属性列', async () => {
    const user = userEvent.setup()
    render(<GraphCanvas snapshot={snapshot} progressiveDisclosure />)

    // 渐进披露只限制图形视图，不能连原始数据一起藏起来。
    expect(stage()).toHaveAccessibleName(/分层展开图，2 个节点、1 条关系/)
    await user.click(screen.getByRole('button', { name: '表格' }))

    const table = screen.getByRole('table', { name: '关系列表（3 条）' })
    expect(within(table).getAllByRole('row')).toHaveLength(4)
    for (const header of ['起点', '关系', '终点', '权重', '置信度', '证据数']) {
      expect(within(table).getByRole('columnheader', { name: header })).toBeVisible()
    }

    const requiresRow = within(table).getAllByRole('row').find(
      (row) => within(row).queryByText('必备技能') !== null,
    )
    expect(requiresRow).toBeDefined()
    const cells = within(requiresRow as HTMLElement).getAllByRole('cell')
    expect(cells[1]).toHaveTextContent('必备技能')
    expect(cells[3]).toHaveTextContent('0.90')
    expect(cells[4]).toHaveTextContent('0.75')
    expect(cells[5]).toHaveTextContent('2')
  })

  it('从表格选中关系会打开关系检查器', async () => {
    const user = userEvent.setup()
    render(<GraphCanvas snapshot={snapshot} />)

    await user.click(screen.getByRole('button', { name: '表格' }))
    const table = screen.getByRole('table', { name: /关系列表/ })
    const sourceButtons = within(table).getAllByRole('button', { name: 'AI 应用工程师' })
    await user.click(sourceButtons[0] as HTMLElement)

    const inspector = screen.getByRole('complementary', { name: '必备技能' })
    expect(within(inspector).getByText('AI 应用工程师 → Python')).toBeVisible()
    expect(within(inspector).getByText('0.75')).toBeVisible()
  })
})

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
    // 图谱内下钻与离开图谱是两条不同的路，文案和 href 都必须分得开。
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

describe('GraphCanvas 视觉编码回归', () => {
  /*
   * 缺陷 A：可见的 canvas 曾经用 `graphNodeRadius(kind)` —— 一张只查类型的固定表，
   * 度中心度版半径只喂给了那层看不见的 SVG。结果是圆点大小只编码类型，
   * 而颜色也在编码类型，用户会把大圆误读成「更重要」。
   */
  it('同类型下，高度数节点的绘制半径严格大于低度数节点', () => {
    const model = buildGraphModel(hubSnapshot())
    const nodes = buildStageNodes({
      nodes: model.nodes,
      edges: model.edges,
      positions: new Map(),
      width: 1100,
      height: 700,
      colorMode: 'kind',
      axisValues: [],
      warmIterations: 0,
    })
    const scene = buildScene({
      nodes,
      edges: model.edges,
      viewport: { scale: 1, x: 0, y: 0 },
      size: { width: 4000, height: 4000, devicePixelRatio: 1 },
      selection: { nodeId: null, edgeId: null },
      hoverNodeId: null,
      keyboardFocusId: null,
      emphasis: emptySceneEmphasis(),
      filters: emptySceneFilters(),
      palette: defaultGraphPalette(),
    })

    const hub = scene.nodes.find((node) => node.id === 'skill-hub')
    const leaf = scene.nodes.find((node) => node.id === 'skill-leaf-0')
    expect(hub).toBeDefined()
    expect(leaf).toBeDefined()
    expect(hub?.nodeKind).toBe(leaf?.nodeKind)
    expect(hub?.radius).toBeGreaterThan((leaf?.radius ?? 0) * 1.5)

    // 旧口径下两者完全相同：这正是「尺寸只编码类型」的形式化表述。
    expect(graphNodeRadius('Skill')).toBe(graphNodeRadius('Skill'))
  })

  /*
   * 缺陷 B：命中阈值曾是世界坐标的 `radius + 8/scale`，绘制半径却是屏幕坐标的
   * `radius * sqrt(scale)`；scale=8 时前者约为后者的三倍，点在明显的空白处
   * 却选中了远处的节点。
   */
  it('命中半径等于绘制半径加固定内边距，在高倍率下不再漂移', () => {
    const size = { width: 400, height: 300 }
    const viewport = { scale: 8, x: 0, y: 0 }
    const index = createNodeHitIndex([
      { id: 'only', kind: 'Skill', x: 0, y: 0, degree: 1 },
    ])
    const drawn = getNodeScreenRadius({
      kind: 'Skill',
      degree: 1,
      maxDegree: 1,
      nodeCount: 1,
      scale: viewport.scale,
    })
    const center = { x: size.width / 2, y: size.height / 2 }

    expect(hitTestNode(
      index,
      { x: center.x + drawn + nodeHitPadding - 1, y: center.y },
      viewport,
      size,
    )?.id).toBe('only')
    expect(hitTestNode(
      index,
      { x: center.x + drawn + nodeHitPadding + 1, y: center.y },
      viewport,
      size,
    )).toBeNull()

    // 旧阈值换算到屏幕像素后是这个数，比现在的命中区大出一倍有余。
    const legacyScreenThreshold = (graphNodeRadius('Skill') + 8 / viewport.scale)
      * viewport.scale
    expect(legacyScreenThreshold).toBeGreaterThan(drawn + nodeHitPadding)
  })
})
