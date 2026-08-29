/**
 * 指针选中与键盘焦点的分离。
 *
 * 回归背景：焦点环（`radius + 8`，背景环 + 高亮环双描边）本来只该在键盘导航时出现，
 * 但 `selectNode` / `openDetail` 里各自调了一次 `setKeyboardNodeId`，
 * 于是鼠标点一个节点也会在它外面套一圈大光环。
 *
 * 这个文件把契约钉在**出问题的那一层**：修第一遍时我只改了 GraphStage 里
 * 那句 `onFocusNodeChange`，而 `onSelectNode` 自己又把焦点设了回去，
 * 改动完全无效。只测组件层或只测场景层都抓不到这个。
 */
import { renderHook, act } from '@testing-library/react'
import { describe, expect, it, vi } from 'vitest'

import { useGraphInteraction } from './useGraphInteraction.ts'
import type { GraphModel } from '../../components/graph/model/index.ts'

function makeModel(): GraphModel {
  const nodes = [
    { id: 'n1', kind: 'Skill', label: 'Kubernetes', degree: 3 },
    { id: 'n2', kind: 'Job', label: '云原生工程师', degree: 1 },
  ]
  return {
    nodes,
    edges: [{ id: 'e1', source: 'n1', target: 'n2', relType: 'REQUIRES' }],
    danglingEdgeCount: 0,
  } as unknown as GraphModel
}

function setup() {
  const model = makeModel()
  const nodeById = new Map(model.nodes.map((node) => [node.id, node]))
  // 引擎在这条链路上只被用来定位/聚焦，桩掉即可。
  const engine = {
    focusNode: vi.fn(),
    ensureVisible: vi.fn(),
    focusSurface: vi.fn(),
  }
  return renderHook(() => useGraphInteraction({
    model,
    nodeById,
    engine,
    isProgressive: false,
    onActiveNodeChange: undefined,
  } as unknown as Parameters<typeof useGraphInteraction>[0]))
}

describe('指针选中不设置键盘焦点', () => {
  it('selectNode 只改选中，不产生键盘焦点', () => {
    const { result } = setup()

    act(() => result.current.selectNode('n1'))

    expect(result.current.selectedNodeId).toBe('n1')
    expect(result.current.keyboardNodeId).toBeNull()
  })

  it('openDetail 同样不产生键盘焦点', () => {
    const { result } = setup()

    act(() => result.current.openDetail('n1'))

    expect(result.current.detailId).toBe('n1')
    expect(result.current.keyboardNodeId).toBeNull()
  })

  it('键盘导航仍然能设置焦点', () => {
    const { result } = setup()

    act(() => result.current.setKeyboardNodeId('n2'))

    expect(result.current.keyboardNodeId).toBe('n2')
  })

  it('外部定位保留焦点提示：那是「它在这儿」的指示，不是指针交互', () => {
    const { result } = setup()

    act(() => result.current.focusExternal('n2'))

    expect(result.current.selectedNodeId).toBe('n2')
    expect(result.current.keyboardNodeId).toBe('n2')
  })
})

/**
 * 这一组是按「路径」而不是按「函数」组织的：
 * 焦点环这个 bug 我连修三轮才对，每一轮都是只堵住一条指针路径
 * （GraphStage 的 select → selectNode → openDetail → 双击设支点），
 * 剩下的那条继续把焦点设回去。所以这里把**所有**会被指针触发的入口
 * 列在同一个用例里，漏掉任何一条都会红。
 */
describe('所有指针入口都不得设置键盘焦点', () => {
  it('selectNode / openDetail / togglePivot 逐个走一遍，焦点始终为空', () => {
    const { result } = setup()

    act(() => result.current.selectNode('n1'))
    expect(result.current.keyboardNodeId).toBeNull()

    act(() => result.current.openDetail('n2'))
    expect(result.current.keyboardNodeId).toBeNull()

    act(() => result.current.togglePivot('n1', false))
    expect(result.current.keyboardNodeId).toBeNull()

    act(() => result.current.showOnlyNeighbors('n1', false))
    expect(result.current.keyboardNodeId).toBeNull()
  })
})

