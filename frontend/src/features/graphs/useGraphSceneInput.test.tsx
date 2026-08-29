/**
 * 场景输入里的键盘焦点落点。
 *
 * 回归：这里曾经把 `keyboardFocusId` 兜底成 `stageNodes[0].id`，
 * 于是图一渲染出来就必然有一个焦点环，落在节点列表的第一个上——
 * 与用户的任何操作无关、不随选中变化，而且那个节点被别人的选中态压暗后，
 * 画面上就是一个里面看不到东西的悬空空心圈。
 *
 * 我为这个环连修了四轮，前三轮都在堵指针路径（select / openDetail / 双击设支点），
 * 而真正的成因根本不是「谁把焦点设上去了」，是**根本没人设也会有**。
 * 所以这条测试钉的是最容易被忽略的那种 bug：默认值造出来的假状态。
 */
import { renderHook } from '@testing-library/react'
import { describe, expect, it } from 'vitest'

import { useGraphSceneInput } from './useGraphSceneInput.ts'
import type { GraphSceneInputOptions } from './useGraphSceneInput.ts'

function options(
  overrides: Partial<GraphSceneInputOptions> = {},
): GraphSceneInputOptions {
  const stageNodes = [
    { id: 'a', kind: 'Skill', label: 'A', degree: 2, x: 0, y: 0 },
    { id: 'b', kind: 'Job', label: 'B', degree: 1, x: 10, y: 0 },
  ]
  const nodeById = new Map(stageNodes.map((node) => [node.id, node]))
  return {
    stageNodes,
    filteredNodes: stageNodes,
    nodeById,
    search: '',
    selectedNodeId: null,
    selectedEdgeId: null,
    keyboardNodeId: null,
    activePivotId: null,
    expandableNodeIds: new Set<string>(),
    expandedNodeIds: new Set<string>(),
    ego: null,
    colorMode: 'kind',
    isProgressive: false,
    ...overrides,
  } as unknown as GraphSceneInputOptions
}

describe('键盘焦点落点', () => {
  it('没有键盘焦点时是 null，不兜底到第一个节点', () => {
    const { result } = renderHook(() => useGraphSceneInput(options()))

    expect(result.current.keyboardFocusId).toBeNull()
  })

  it('选中某个节点也不会凭空产生键盘焦点', () => {
    const { result } = renderHook(
      () => useGraphSceneInput(options({ selectedNodeId: 'b' })),
    )

    expect(result.current.selection.nodeId).toBe('b')
    expect(result.current.keyboardFocusId).toBeNull()
  })

  it('有真实键盘焦点时如实透传', () => {
    const { result } = renderHook(
      () => useGraphSceneInput(options({ keyboardNodeId: 'b' })),
    )

    expect(result.current.keyboardFocusId).toBe('b')
  })

  it('焦点节点已不在当前可见集合里时归零，而不是改落到别人头上', () => {
    const { result } = renderHook(
      () => useGraphSceneInput(options({ keyboardNodeId: '已被筛掉的节点' })),
    )

    expect(result.current.keyboardFocusId).toBeNull()
  })
})
