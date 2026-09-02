/**
 * 拖拽手感回归。
 *
 * 画布重写后曾经丢过一次「拖动节点时邻居跟着让位」的力学动效，成因有三处，
 * 单独看每一处都像是合理的性能取舍：
 *   1. 力导向只在 tier S 推进，M/L 档整个不跑，300 个节点以上永远没有动效；
 *   2. 拖拽只改坐标、不给力导向升温，于是即使在 S 档，初始 alpha 衰减完（约 5.7 秒）
 *      之后再拖也只是让节点瞬移；
 *   3. 单步没有收到被拖节点的 id，力导向会把它从指针下拽走。
 *
 * 这个文件把三处分别钉住。放在 vitest（`.test.tsx`）而不是 node --test，
 * 是因为引擎要跑 requestAnimationFrame 与 getComputedStyle。
 */
import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest'

import {
  createGraphStageEngine,
  type GraphStageEngine,
  type StageInput,
  type StageNode,
} from './graphStageEngine.ts'

let frames: FrameRequestCallback[] = []
let engines: GraphStageEngine[] = []

beforeEach(() => {
  vi.useFakeTimers({ toFake: ['setTimeout', 'clearTimeout'] })
  frames = []
  engines = []
  vi.stubGlobal('requestAnimationFrame', (callback: FrameRequestCallback) => {
    frames.push(callback)
    return frames.length
  })
  vi.stubGlobal('cancelAnimationFrame', () => {})
})

afterEach(() => {
  for (const engine of engines) engine.dispose()
  vi.useRealTimers()
  vi.unstubAllGlobals()
})

/** 跑一轮已排期的帧；step 会自续帧，所以每轮只放行一次。 */
function flushFrame(timestamp = 0): void {
  const pending = frames
  frames = []
  for (const callback of pending) callback(timestamp)
}

function makeInput(nodeCount: number): StageInput {
  const nodes: StageNode[] = Array.from({ length: nodeCount }, (_, index) => ({
    id: `n${index}`,
    kind: 'Skill',
    x: index * 12,
    y: 0,
    label: `节点 ${index}`,
    degree: 1,
    axisTokenIndex: 0,
    vx: 0,
    vy: 0,
    radius: 6,
  }))
  return {
    nodes,
    edges: nodeCount > 1
      ? [{ id: 'e0', source: 'n0', target: 'n1', relType: 'REQUIRES' }]
      : [],
    selection: { nodeId: null, edgeId: null },
    emphasis: {
      pivotId: null,
      expandableNodeIds: new Set<string>(),
      expandedNodeIds: new Set<string>(),
      hubNodeIds: new Set<string>(),
    },
    filters: { search: '', searchMatchIds: new Set<string>() },
    hoverNodeId: null,
    keyboardFocusId: null,
    showAllLabels: false,
  }
}

/** nodeCount 决定 LOD 档位：<300 = S，300–1500 = M，>5000 = XL。 */
function setup(nodeCount: number) {
  const step = vi.fn()
  const engine = createGraphStageEngine({ step })
  engines.push(engine)
  engine.attach(document.createElement('canvas'))
  engine.setSize(800, 600, 1)
  engine.setInput(makeInput(nodeCount))
  flushFrame()
  step.mockClear()
  return { engine, step }
}

describe('力导向的推进时机', () => {
  it('布局以 60Hz 调度，更早的交互帧只重绘、不重复推进模拟', () => {
    const { engine, step } = setup(10)
    engine.warm(0.9)
    flushFrame(0)
    expect(step).toHaveBeenCalledTimes(1)

    engine.requestDraw()
    flushFrame(8)
    expect(step).toHaveBeenCalledTimes(1)

    vi.advanceTimersByTime(17)
    expect(frames).toHaveLength(1)
    flushFrame(17)
    expect(step).toHaveBeenCalledTimes(2)

    engine.requestDraw()
    flushFrame(25)
    expect(step).toHaveBeenCalledTimes(2)

    vi.advanceTimersByTime(17)
    expect(frames).toHaveLength(1)
    flushFrame(34)
    expect(step).toHaveBeenCalledTimes(3)
  })

  it('暂停会取消已排期的模拟，不再持续请求绘制', () => {
    const { engine, step } = setup(10)
    engine.warm(0.9)
    flushFrame(0)
    expect(vi.getTimerCount()).toBe(1)

    engine.setSimulationEnabled(false)
    flushFrame(17)
    expect(vi.getTimerCount()).toBe(0)
    vi.advanceTimersByTime(100)
    expect(frames).toHaveLength(0)
    expect(step).toHaveBeenCalledTimes(1)
  })

  it('S 档常驻：环境预热会推进力导向', () => {
    const { engine, step } = setup(10)
    engine.warm(0.9)
    flushFrame()
    expect(step).toHaveBeenCalled()
  })

  it('M 档冻结：环境预热不推进，换一次筛选不会让整图重排', () => {
    const { engine, step } = setup(400)
    engine.warm(0.9)
    flushFrame()
    expect(step).not.toHaveBeenCalled()
  })

  it('M 档冻结：拖拽升温仍然推进 —— 冻结是「不自行漂移」，不是「拖了也不动」', () => {
    const { engine, step } = setup(400)
    engine.reheat()
    flushFrame()
    expect(step).toHaveBeenCalled()
  })

  it('XL 档关闭力导向：升温也不推进', () => {
    const { engine, step } = setup(6000)
    engine.reheat()
    flushFrame()
    expect(step).not.toHaveBeenCalled()
  })

  it('暂停力导向后升温无效', () => {
    const { engine, step } = setup(10)
    engine.setSimulationEnabled(false)
    engine.reheat()
    flushFrame()
    expect(step).not.toHaveBeenCalled()
  })
})

describe('拖拽期间的钉住', () => {
  it('被拖的节点 id 会传给力导向，避免它被从指针下拽走', () => {
    const { engine, step } = setup(400)
    engine.setPinnedNode('n3')
    engine.reheat()
    flushFrame()
    expect(step).toHaveBeenCalled()
    expect(step.mock.calls[0]?.[3]).toBe('n3')
  })

  it('松手后解除钉住', () => {
    const { engine, step } = setup(400)
    engine.setPinnedNode('n3')
    engine.setPinnedNode(null)
    engine.reheat()
    flushFrame()
    expect(step.mock.calls[0]?.[3]).toBeNull()
  })
})
