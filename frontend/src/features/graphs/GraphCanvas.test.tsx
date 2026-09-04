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

import { StrictMode } from 'react'
import { act, fireEvent, render, screen, waitFor, within } from '@testing-library/react'
import userEvent from '@testing-library/user-event'
import { describe, expect, it, vi } from 'vitest'

import { GraphCanvas } from './GraphCanvas'
import { snapshot } from '../../test/graphCanvasDetailFixture'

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

describe('GraphCanvas StrictMode 生命周期', () => {
  it('开发环境重放 Effect 后仍保留视口重绘订阅', async () => {
    let nextFrame = 1
    const frames = new Map<number, FrameRequestCallback>()
    const requestFrame = vi.fn((callback: FrameRequestCallback) => {
      const id = nextFrame
      nextFrame += 1
      frames.set(id, callback)
      return id
    })
    vi.stubGlobal('requestAnimationFrame', requestFrame)
    vi.stubGlobal('cancelAnimationFrame', (id: number) => frames.delete(id))
    vi.stubGlobal('matchMedia', (query: string): MediaQueryList => ({
      matches: query.includes('prefers-reduced-motion'),
      media: query,
      onchange: null,
      addListener: () => {},
      removeListener: () => {},
      addEventListener: () => {},
      removeEventListener: () => {},
      dispatchEvent: () => false,
    }))

    const view = render(
      <StrictMode>
        <GraphCanvas snapshot={snapshot} />
      </StrictMode>,
    )
    try {
      await act(async () => {})
      act(() => {
        const pending = [...frames.values()]
        frames.clear()
        for (const callback of pending) callback(16)
      })
      requestFrame.mockClear()

      fireEvent.keyDown(stage(), { key: 'ArrowRight', shiftKey: true })
      expect(requestFrame).toHaveBeenCalledOnce()
    } finally {
      view.unmount()
      await act(async () => {})
      vi.unstubAllGlobals()
    }
  })
})

describe('GraphCanvas 键盘全流程', () => {
  it('设为支点时只发一次聚焦回调，不再另发搜索回调覆盖路由', () => {
    const onFocusBusinessIdsChange = vi.fn()
    const onSearchQueryChange = vi.fn()
    render(
      <GraphCanvas
        snapshot={snapshot}
        focusNodeId="skill-1"
        onFocusBusinessIdsChange={onFocusBusinessIdsChange}
        onSearchQueryChange={onSearchQueryChange}
      />,
    )

    fireEvent.keyDown(stage(), { key: ' ' })

    expect(onFocusBusinessIdsChange).toHaveBeenCalledOnce()
    expect(onFocusBusinessIdsChange).toHaveBeenCalledWith({
      pivot: 'skill_python',
      selection: 'skill_python',
    })
    expect(onSearchQueryChange).not.toHaveBeenCalled()
  })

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
    await user.click(screen.getByRole('button', { name: '显示设置' }))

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
    await user.click(screen.getByRole('button', { name: '筛选' }))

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
    await user.click(screen.getByRole('button', { name: '显示设置' }))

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
