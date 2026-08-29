import assert from 'node:assert/strict'
import { test } from 'node:test'

import {
  getNodeHitRadius,
  getNodeScreenRadius,
  getNodeWorldRadius,
  minScreenNodeRadius,
  nodeHitPadding,
} from './nodeRadius.ts'

const base = { kind: 'Skill' as const, maxDegree: 40, nodeCount: 600 }

test('半径随度中心度单调增长，而不是只看节点类型', () => {
  const leaf = getNodeWorldRadius({ ...base, degree: 1 })
  const middle = getNodeWorldRadius({ ...base, degree: 12 })
  const hub = getNodeWorldRadius({ ...base, degree: 40 })

  assert.ok(leaf < middle, `${leaf} 应小于 ${middle}`)
  assert.ok(middle < hub, `${middle} 应小于 ${hub}`)
  // 增益要肉眼可辨，不能是四舍五入级别的差异。
  assert.ok(hub / leaf > 1.5, `枢纽与叶子的半径比只有 ${hub / leaf}`)
})

test('屏幕半径随缩放增长但保持最小可辨识尺寸', () => {
  const small = getNodeScreenRadius({ ...base, degree: 4, scale: 0.25 })
  const large = getNodeScreenRadius({ ...base, degree: 4, scale: 4 })

  assert.ok(large > small)
  assert.ok(small >= minScreenNodeRadius)
  assert.equal(
    getNodeScreenRadius({
      kind: 'Evidence',
      degree: 0,
      maxDegree: 200,
      nodeCount: 5000,
      scale: 0.05,
    }),
    minScreenNodeRadius,
  )
})

test('命中半径恒等于绘制半径加固定内边距', () => {
  for (const scale of [0.3, 1, 2.5, 8]) {
    for (const degree of [0, 3, 40]) {
      const input = { ...base, degree, scale }
      assert.equal(
        getNodeHitRadius(input),
        getNodeScreenRadius(input) + nodeHitPadding,
        `scale=${scale} degree=${degree} 时命中半径与绘制半径脱钩`,
      )
    }
  }
})

test('高倍率下命中半径不再是绘制半径的数倍', () => {
  const input = { ...base, degree: 8, scale: 8 }
  const drawn = getNodeScreenRadius(input)
  const hit = getNodeHitRadius(input)

  // 旧实现在 scale=8 时命中阈值约为绘制半径的三倍（世界坐标 radius+8/scale
  // 对上屏幕坐标 radius*sqrt(scale)），点空白处会选中远处节点。
  assert.ok(hit / drawn < 1.6, `命中半径是绘制半径的 ${hit / drawn} 倍`)
})

test('非法缩放值降级为最小倍率而不是产生 NaN', () => {
  const radius = getNodeScreenRadius({ ...base, degree: 5, scale: Number.NaN })
  assert.ok(Number.isFinite(radius))
  assert.ok(radius >= minScreenNodeRadius)
})
